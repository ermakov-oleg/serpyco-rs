use std::collections::HashMap;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::{PyKeyError, PyRuntimeError, PyTypeError};
use pyo3::prelude::*;
use pyo3::types::{
    PyBool, PyByteArray, PyBytes, PyDict, PyFloat, PyInt, PyList, PyMapping, PyMemoryView,
    PyString, PyType,
};
use pyo3::{intern, PyAny, PyResult};

use crate::format::{EncodedKey, Parser, Writer};
use crate::python::{
    get_object_type, load_map_bools, BaseTypeInfo, EntityFieldInfo, StrLoadMap, StringTypeInfo,
    Type,
};
use crate::serde_error::SerdeError;
use crate::serializer::encoders::{
    BytesEncoder, Checked, CustomTypeEncoder, DiscriminatorKey, Encoder, FloatEncoder, IntEncoder,
    LiteralEncoder, NeverEncoder, NoneEncoder, QueryFields, StringEncoder, TypedDictEncoder,
    UnionEncoder,
};
use crate::validator::validators::{discriminator_keys_repr, Constraint};
use crate::validator::Context;

use super::child::Child;
use super::encoders::{
    AnyMappingEncoder, AnySequenceEncoder, ArrayEncoder, DecimalEncoder, DictionaryEncoder,
    EntityEncoder, EnumEncoder, Field, MapKeyForm, NoopEncoder, OptionalEncoder, TupleEncoder,
    UUIDEncoder, VarTupleEncoder,
};
use super::encoders::{
    CustomEncoder, DateEncoder, DateTimeEncoder, DiscriminatedUnionEncoder, LazyEncoder, LazySlot,
    PostLoadEncoder, TEncoder, TimeEncoder,
};

type CustomEncoderFns = (Option<Py<PyAny>>, Option<Py<PyAny>>);

#[pyclass(frozen, module = "serpyco_rs")]
#[derive(Debug)]
pub struct Serializer {
    pub(crate) encoder: Box<TEncoder>,
    pub(crate) max_recursion_depth: usize,
    hide_input_in_errors: bool,
    /// Byte length of the last `dump_bytes` output, used to pre-size the next
    /// one's buffer. Relaxed: a stale value only costs a re-grow.
    /// Measured: dropping this costs ~0.5% Ir dumping an 8.5KB github-issue payload (mean of 5 runs); see PR #272.
    last_dump_len: AtomicUsize,
}

impl Serializer {
    #[cold]
    fn py_err(&self, err: SerdeError) -> PyErr {
        err.into_py_err(self.hide_input_in_errors)
    }
}

/// Floor for the dump buffer, and the slack added on top of the size hint so a
/// payload that grew slightly since the last dump still fits without a re-grow.
const DUMP_BUF_MIN: usize = 1024;

#[pymethods]
impl Serializer {
    #[new]
    fn new(
        type_info: &Bound<'_, PyAny>,
        naive_datetime_to_utc: bool,
        max_recursion_depth: usize,
        hide_input_in_errors: bool,
    ) -> PyResult<Self> {
        let obj_type = get_object_type(type_info)?;
        let mut encoder_state = EncoderState::new();

        let serializer = Self {
            encoder: get_encoder(
                type_info.py(),
                obj_type,
                &mut encoder_state,
                naive_datetime_to_utc,
            )?
            // Boxed root: an inlined Child match in the pymethods made PyO3 trampoline inlining
            // depend on the PGO training mix.
            .into_dyn(),
            max_recursion_depth,
            hide_input_in_errors,
            last_dump_len: AtomicUsize::new(0),
        };
        Ok(serializer)
    }

    #[inline]
    pub fn dump<'py>(&'py self, value: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
        let ctx = Context::new(false, self.max_recursion_depth);
        self.encoder.dump(value, &ctx).map_err(|e| self.py_err(e))
    }

    #[inline]
    pub fn load<'py>(&'py self, value: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
        let ctx = Context::new(false, self.max_recursion_depth);
        self.encoder.load(value, &ctx).map_err(|e| self.py_err(e))
    }

    #[inline]
    pub fn dump_bytes<'py>(
        &self,
        py: Python<'py>,
        value: &Bound<'py, PyAny>,
        format: u8,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let ctx = Context::new(false, self.max_recursion_depth);
        let hint = self.last_dump_len.load(Ordering::Relaxed);
        let mut writer = Writer::with_capacity(format, hint.max(DUMP_BUF_MIN) + hint / 8)?;
        self.encoder
            .dump_format(value, &mut writer, &ctx)
            .map_err(|e| self.py_err(e))?;
        let out = writer.as_bytes();
        self.last_dump_len.store(out.len(), Ordering::Relaxed);
        Ok(PyBytes::new(py, out))
    }

    #[inline]
    pub fn load_bytes<'py>(
        &self,
        py: Python<'py>,
        data: &Bound<'py, PyAny>,
        format: u8,
    ) -> PyResult<Bound<'py, PyAny>> {
        let buf = InputBuffer::extract(data)?;
        let mut parser = Parser::new(format, buf.as_slice())?;
        let ctx = Context::new(false, self.max_recursion_depth);
        match self.encoder.load_format(py, &mut parser, &ctx) {
            Ok(value) => {
                parser.finish().map_err(|e| self.py_err(e))?;
                Ok(value)
            }
            // No finish() on error: a schema error leaves the cursor mid-document, so
            // finish() would mask it with a spurious trailing-garbage DecodeError.
            Err(err) => Err(self.py_err(err)),
        }
    }

    #[inline]
    pub fn load_query_params<'py>(
        &'py self,
        data: &Bound<'py, PyAny>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let ctx = Context::new(true, self.max_recursion_depth);
        let py = data.py();

        let encoder = if let Some(encoder) = self.encoder.as_container_encoder() {
            encoder
        } else {
            Err(PyRuntimeError::new_err(
                "This type is not deserializable from query params",
            ))?
        };

        let data = data.cast::<PyMapping>()?;
        let fields = encoder.get_fields();

        let new_data = match fields {
            QueryFields::Object(fields) => {
                let new_data = PyDict::new(py);
                for field in fields {
                    let field_value = if field.is_sequence {
                        data.call_method1(intern!(py, "getall"), (field.name,))
                    } else {
                        data.get_item(field.name)
                    };

                    match field_value {
                        Ok(val) => new_data.set_item(field.name, val)?,
                        Err(e) if e.is_instance_of::<PyKeyError>(py) => {}
                        Err(e) => return Err(e),
                    }
                }
                new_data.into_any()
            }
            QueryFields::Dict(true) => {
                let new_data = PyDict::new(py);
                for key in data.keys()?.iter() {
                    let field_value = data.call_method1(intern!(py, "getall"), (&key,))?;
                    new_data.set_item(&key, field_value)?;
                }
                new_data.into_any()
            }
            QueryFields::Dict(false) => {
                let new_data = PyDict::from_sequence(&data.items()?.into_any())?;
                new_data.into_any()
            }
        };

        // Through the root, not the container view: a `Checked` root forwards the view to
        // its inner encoder, so loading via the view would skip the root's constraints.
        self.encoder
            .load(&new_data, &ctx)
            .map_err(|e| self.py_err(e))
    }
}

/// load_bytes input: bytes/str borrowed without copy; bytearray/memoryview copied
/// (safety: the buffer could mutate during parsing).
enum InputBuffer<'a> {
    Borrowed(&'a [u8]),
    Owned(Vec<u8>),
}

impl<'a> InputBuffer<'a> {
    fn extract(data: &'a Bound<'a, PyAny>) -> PyResult<Self> {
        if let Ok(b) = data.cast::<PyBytes>() {
            return Ok(InputBuffer::Borrowed(b.as_bytes()));
        }
        if let Ok(s) = data.cast::<PyString>() {
            return Ok(InputBuffer::Borrowed(s.to_str()?.as_bytes()));
        }
        if let Ok(b) = data.cast::<PyByteArray>() {
            return Ok(InputBuffer::Owned(b.to_vec()));
        }
        if data.cast::<PyMemoryView>().is_ok() {
            let buffer: PyBuffer<u8> = PyBuffer::get(data)?;
            return Ok(InputBuffer::Owned(buffer.to_vec(data.py())?));
        }
        Err(PyTypeError::new_err(
            "expected bytes, bytearray, memoryview or str",
        ))
    }

    fn as_slice(&self) -> &[u8] {
        match self {
            InputBuffer::Borrowed(s) => s,
            InputBuffer::Owned(v) => v,
        }
    }
}

pub fn get_encoder(
    py: Python<'_>,
    obj_type: Type,
    encoder_state: &mut EncoderState,
    naive_datetime_to_utc: bool,
) -> PyResult<Child> {
    let encoder: Child = match obj_type {
        Type::None(base_type) => {
            let encoder = NoneEncoder {};
            wrap_with_custom_encoder(py, base_type, Child::boxed(encoder))?
        }
        Type::Never(base_type) => {
            let encoder = NeverEncoder {};
            wrap_with_custom_encoder(py, base_type, Child::boxed(encoder))?
        }
        Type::Integer(type_info, base_type) => {
            let encoder = if type_info.min.is_none() && type_info.max.is_none() {
                Child::Int
            } else {
                Child::boxed(IntEncoder { type_info })
            };
            wrap_with_custom_encoder(py, base_type, encoder)?
        }
        Type::String(type_info, base_type) => {
            let constraints = str_constraints(&type_info);
            let encoder = if constraints.is_empty() {
                Child::Str
            } else {
                Child::boxed(Checked {
                    inner: StringEncoder,
                    constraints: constraints.into(),
                })
            };
            wrap_with_custom_encoder(py, base_type, encoder)?
        }
        Type::Float(type_info, base_type) => {
            let encoder = if type_info.min.is_none() && type_info.max.is_none() {
                Child::Float
            } else {
                Child::boxed(FloatEncoder { type_info })
            };
            wrap_with_custom_encoder(py, base_type, encoder)?
        }
        Type::Decimal(type_info, base_type) => {
            let decimal_module = PyModule::import(py, "decimal")?;
            let decimal_cls = decimal_module.getattr("Decimal")?;
            let encoder = DecimalEncoder {
                type_info,
                decimal_cls: decimal_cls.unbind(),
            };
            wrap_with_custom_encoder(py, base_type, Child::boxed(encoder))?
        }
        Type::Boolean(base_type) => wrap_with_custom_encoder(py, base_type, Child::Bool)?,
        Type::Uuid(base_type) => {
            let uuid = PyModule::import(py, "uuid")?;
            let uuid_cls = uuid.getattr("UUID")?;

            let encoder = UUIDEncoder {
                uuid_cls: uuid_cls.unbind(),
            };
            wrap_with_custom_encoder(py, base_type, Child::boxed(encoder))?
        }
        Type::Time(base_type) => {
            let encoder = TimeEncoder {};
            wrap_with_custom_encoder(py, base_type, Child::boxed(encoder))?
        }
        Type::DateTime(base_type) => {
            let encoder = DateTimeEncoder {
                naive_datetime_to_utc,
            };
            wrap_with_custom_encoder(py, base_type, Child::boxed(encoder))?
        }
        Type::Date(base_type) => {
            let encoder = DateEncoder {};
            wrap_with_custom_encoder(py, base_type, Child::boxed(encoder))?
        }
        Type::Bytes(base_type) => {
            let encoder = BytesEncoder {};
            wrap_with_custom_encoder(py, base_type, Child::boxed(encoder))?
        }
        Type::Any(base_type) => wrap_with_custom_encoder(py, base_type, Child::boxed(NoopEncoder))?,
        Type::Literal(type_info, base_type) => wrap_with_custom_encoder(
            py,
            base_type,
            Child::boxed(LiteralEncoder {
                enum_items: type_info.items_repr.as_str().into(),
                load_map: type_info.load_map.clone_ref(py),
                dump_map: type_info.dump_map.clone_ref(py),
                str_load_map: clone_str_load_map(py, &type_info.str_load_map),
            }),
        )?,
        Type::Optional(type_info, base_type, python_object_id) => {
            let inner = get_object_type(type_info.inner.bind(py))?;
            let encoder = OptionalEncoder {
                encoder: get_encoder(py, inner, encoder_state, naive_datetime_to_utc)?,
            };

            encoder_state.create_and_register(py, encoder, base_type, python_object_id)?
        }
        Type::Dictionary(type_info, base_type, python_object_id) => {
            let key_type = get_object_type(type_info.key_type.bind(py))?;
            let value_type = get_object_type(type_info.value_type.bind(py))?;

            let key_form = map_key_form(py, &key_type)?;
            let key_encoder = get_encoder(py, key_type, encoder_state, naive_datetime_to_utc)?;
            // A plain `str` key lets the streaming load path use the parsed key
            // directly, skipping a re-validate + clone per key.
            let key_form = if matches!(key_encoder, Child::Str) {
                MapKeyForm::PlainStr
            } else {
                key_form
            };
            let value_encoder = get_encoder(py, value_type, encoder_state, naive_datetime_to_utc)?;

            let encoder = DictionaryEncoder {
                key_encoder,
                value_encoder,
                omit_none: type_info.omit_none,
                key_form,
            };
            let constraint = Constraint::dict_length(type_info.min_length, type_info.max_length);
            let encoder = if type_info.dump_any_mapping {
                with_constraints(AnyMappingEncoder { inner: encoder }, constraint)
            } else {
                with_constraints(encoder, constraint)
            };

            encoder_state.register(py, encoder, base_type, python_object_id)?
        }
        Type::Array(type_info, base_type, python_object_id) => {
            let item_type = get_object_type(type_info.item_type.bind(py))?;
            let items_encoder = get_encoder(py, item_type, encoder_state, naive_datetime_to_utc)?;

            let encoder = ArrayEncoder {
                encoder: items_encoder,
            };
            let constraint = Constraint::list_length(type_info.min_length, type_info.max_length);
            let encoder = if type_info.dump_any_sequence {
                with_constraints(AnySequenceEncoder { inner: encoder }, constraint)
            } else {
                with_constraints(encoder, constraint)
            };
            let encoder: Box<TEncoder> = if type_info.load_as_tuple {
                Box::new(VarTupleEncoder { inner: encoder })
            } else {
                encoder
            };

            encoder_state.register(py, encoder, base_type, python_object_id)?
        }
        Type::Tuple(type_info, base_type, python_object_id) => {
            let mut encoders = vec![];
            for item_type in &type_info.item_types {
                let item_type = item_type.bind(py);
                let encoder = get_encoder(
                    py,
                    get_object_type(item_type)?,
                    encoder_state,
                    naive_datetime_to_utc,
                )?;
                encoders.push(encoder);
            }

            let encoder = TupleEncoder { encoders };

            encoder_state.create_and_register(py, encoder, base_type, python_object_id)?
        }
        Type::Union(type_info, base_type, python_object_id) => {
            let item_types = type_info.item_types.bind(py).cast::<PyList>()?;

            let mut encoders = vec![];
            // Outer shape of each non-scalar member: its class for an entity, `None` for others.
            let mut shapes: Vec<Option<Bound<'_, PyType>>> = vec![];

            for value in item_types.iter() {
                let item_type = get_object_type(&value)?;
                if !is_scalar_type(&item_type) {
                    shapes.push(match &item_type {
                        Type::Entity(info, ..) => Some(info.cls.bind(py).clone()),
                        _ => None,
                    });
                }
                let encoder = get_encoder(py, item_type, encoder_state, naive_datetime_to_utc)?;
                encoders.push(encoder);
            }

            let mut may_overlap = false;
            for (i, a) in shapes.iter().enumerate() {
                for b in &shapes[i + 1..] {
                    may_overlap |= shapes_may_overlap(a.as_ref(), b.as_ref());
                }
            }

            let encoder = UnionEncoder {
                encoders,
                repr: type_info.repr.as_str().into(),
                may_overlap,
            };

            encoder_state.create_and_register(py, encoder, base_type, python_object_id)?
        }
        Type::DiscriminatedUnion(type_info, base_type, python_object_id) => {
            let dump_discriminator = type_info.dump_discriminator.bind(py).cast::<PyString>()?;

            let load_discriminator = type_info.load_discriminator.bind(py).cast::<PyString>()?;

            let item_types = type_info.item_types.bind(py).cast::<PyDict>()?;

            let mut encoders = rustc_hash::FxHashMap::default();
            let mut keys = vec![];

            for (key, value) in item_types.iter() {
                let key = DiscriminatorKey::try_from(&key).map_err(|e| {
                    PyRuntimeError::new_err(format!("Invalid key for DiscriminatedUnion: {e:?}"))
                })?;
                let encoder = get_encoder(
                    py,
                    get_object_type(&value)?,
                    encoder_state,
                    naive_datetime_to_utc,
                )?;
                keys.push(key.clone());
                encoders.insert(key, encoder.into_dyn());
            }

            let load_discriminator_rs: String = load_discriminator.to_string_lossy().into();
            let encoder = DiscriminatedUnionEncoder {
                encoders,
                dump_discriminator: dump_discriminator.clone().unbind(),
                load_discriminator: load_discriminator.clone().unbind(),
                load_discriminator_seg: PyString::new(py, &load_discriminator_rs).unbind(),
                load_discriminator_rs,
                keys: discriminator_keys_repr(&keys),
            };

            encoder_state.create_and_register(py, encoder, base_type, python_object_id)?
        }
        Type::Entity(type_info, base_type, python_object_id) => {
            let mut fields =
                iterate_on_fields(py, &type_info.fields, encoder_state, naive_datetime_to_utc)?;
            let slot_version = apply_slot_offsets(
                type_info.cls.bind(py).cast()?,
                &mut fields,
                type_info.is_frozen,
            );

            let format_routing = build_format_routing(&fields);
            let has_flatten = fields.iter().any(|f| f.is_flattened);
            let dump_via_dict = has_flatten || has_duplicate_keys(&fields, &format_routing);
            // omit_none can only drop entries of optional fields.
            let dump_sized = !type_info.omit_none || fields.iter().all(|f| f.required);

            let encoder = EntityEncoder {
                fields,
                omit_none: type_info.omit_none,
                dump_sized,
                is_frozen: type_info.is_frozen,
                cls: type_info.cls.clone_ref(py),
                used_keys: type_info.used_keys.clone_ref(py),
                format_routing,
                has_flatten,
                dump_via_dict,
                slot_version: std::sync::Arc::new(std::sync::atomic::AtomicU32::new(slot_version)),
            };

            encoder_state.create_and_register(py, encoder, base_type, python_object_id)?
        }
        Type::TypedDict(type_info, base_type, python_object_id) => {
            let fields =
                iterate_on_fields(py, &type_info.fields, encoder_state, naive_datetime_to_utc)?;

            let format_routing = build_format_routing(&fields);
            let has_flatten = fields.iter().any(|f| f.is_flattened);
            let dump_via_dict = has_flatten || has_duplicate_keys(&fields, &format_routing);
            // A missing NotRequired key skips its entry outright, and omit_none
            // drops optional-None entries; both make the length dynamic.
            let dump_sized = fields.iter().all(|f| f.required);

            let encoder = TypedDictEncoder {
                fields,
                omit_none: type_info.omit_none,
                dump_sized,
                used_keys: type_info.used_keys.clone_ref(py),
                format_routing,
                has_flatten,
                dump_via_dict,
            };

            encoder_state.create_and_register(py, encoder, base_type, python_object_id)?
        }
        Type::PostLoad(type_info, _base_type) => {
            let inner = get_object_type(type_info.inner.bind(py))?;
            Child::boxed(PostLoadEncoder {
                inner: get_encoder(py, inner, encoder_state, naive_datetime_to_utc)?,
                func: type_info.func,
            })
        }
        Type::RecursionHolder(type_info, base_type) => {
            let encoder_ref = encoder_state.get_encoder_ref(type_info.inner_type_id);
            wrap_with_custom_encoder(
                py,
                base_type,
                Child::boxed(LazyEncoder { inner: encoder_ref }),
            )?
        }
        Type::Enum(type_info, base_type) => wrap_with_custom_encoder(
            py,
            base_type,
            Child::boxed(EnumEncoder {
                enum_items: type_info.items_repr.as_str().into(),
                load_map: type_info.load_map.clone_ref(py),
                dump_map: type_info.dump_map.clone(),
                str_load_map: clone_str_load_map(py, &type_info.str_load_map),
            }),
        )?,
        Type::Custom(base_type) => {
            let Some(custom_encoder_py) = &base_type.custom_encoder else {
                return Err(PyRuntimeError::new_err(
                    "CustomType must have both serialize and deserialize methods",
                ));
            };
            let (Some(serialize), Some(deserialize)) =
                extract_custom_encoder(py, custom_encoder_py)?
            else {
                return Err(PyRuntimeError::new_err(
                    "CustomType must have both serialize and deserialize methods",
                ));
            };
            Child::boxed(CustomTypeEncoder {
                dump: serialize,
                load: deserialize,
            })
        }
    };

    Ok(encoder)
}

fn str_constraints(type_info: &StringTypeInfo) -> Vec<Constraint> {
    Constraint::str_length(type_info.min_length, type_info.max_length)
        .into_iter()
        .chain(type_info.pattern.clone().map(Constraint::Pattern))
        .collect()
}

/// Wraps in `Checked` only when there is something to check, so an unconstrained type
/// keeps the bare encoder and pays nothing.
fn with_constraints<E>(
    encoder: E,
    constraints: impl IntoIterator<Item = Constraint>,
) -> Box<TEncoder>
where
    E: Encoder + Clone + Send + Sync + 'static,
{
    let constraints: Box<[Constraint]> = constraints.into_iter().collect();
    if constraints.is_empty() {
        Box::new(encoder)
    } else {
        Box::new(Checked {
            inner: encoder,
            constraints,
        })
    }
}

/// How the JSON codec reads back a dict key of `key_type` from its string form. A custom
/// encoder gets the string as is: it owns the conversion. `Optional`/`post_load` take their
/// inner type's form (their own loader still runs once, on the raw key).
fn map_key_form(py: Python<'_>, key_type: &Type) -> PyResult<MapKeyForm> {
    Ok(match key_type {
        Type::Integer(_, b) if b.custom_encoder.is_none() => MapKeyForm::Int,
        Type::Float(_, b) if b.custom_encoder.is_none() => MapKeyForm::Float,
        Type::Boolean(b) if b.custom_encoder.is_none() => MapKeyForm::Bool,
        Type::Enum(t, b) if b.custom_encoder.is_none() => members_key_form(t.load_map.bind(py))?,
        Type::Literal(t, b) if b.custom_encoder.is_none() => members_key_form(t.load_map.bind(py))?,
        Type::Optional(t, b, _) if b.custom_encoder.is_none() => {
            map_key_form(py, &get_object_type(t.inner.bind(py))?)?
        }
        Type::PostLoad(t, b) if b.custom_encoder.is_none() => {
            map_key_form(py, &get_object_type(t.inner.bind(py))?)?
        }
        _ => MapKeyForm::Str,
    })
}

/// Enum/Literal keys: a table from each member value's JSON spelling (`str(int)`, `str(float)`,
/// `true`/`false`, the string itself) to that value. Two values with one spelling (`'1'` and
/// `1`) make it ambiguous.
fn members_key_form(load_map: &Bound<'_, PyDict>) -> PyResult<MapKeyForm> {
    let py = load_map.py();
    let mut spellings: rustc_hash::FxHashMap<Box<str>, Py<PyAny>> = Default::default();
    let mut ambiguous = false;
    let mut add = |spelling: &str, value: Bound<'_, PyAny>| {
        ambiguous |= spellings.insert(spelling.into(), value.unbind()).is_some();
    };
    for v in load_map.keys().iter() {
        let spelling = if let Ok(s) = v.cast::<PyString>() {
            s.to_str()?.to_owned()
        } else if v.is_instance_of::<PyInt>() || v.is_instance_of::<PyFloat>() {
            v.str()?.to_str()?.to_owned()
        } else {
            continue; // a bool sentinel, or a value JSON keys have no form for
        };
        add(&spelling, v);
    }
    let [has_false, has_true] = load_map_bools(load_map);
    if has_false {
        add("false", PyBool::new(py, false).to_owned().into_any());
    }
    if has_true {
        add("true", PyBool::new(py, true).to_owned().into_any());
    }
    Ok(if ambiguous {
        MapKeyForm::JsonAmbiguous
    } else {
        MapKeyForm::Members(Arc::new(spellings))
    })
}

/// A leaf whose dump guard is its whole check, so its dump needs no validation ahead (#332).
fn is_scalar_type(t: &Type) -> bool {
    matches!(
        t,
        Type::None(..)
            | Type::Never(..)
            | Type::Integer(..)
            | Type::Float(..)
            | Type::Decimal(..)
            | Type::String(..)
            | Type::Boolean(..)
            | Type::Uuid(..)
            | Type::Bytes(..)
            | Type::Time(..)
            | Type::DateTime(..)
            | Type::Date(..)
            | Type::Enum(..)
            | Type::Literal(..)
    )
}

/// Two entity members of unrelated classes take no value in common, so a union of them needs
/// no validation ahead (#332).
fn shapes_may_overlap(a: Option<&Bound<'_, PyType>>, b: Option<&Bound<'_, PyType>>) -> bool {
    match (a, b) {
        // `PyType_IsSubtype` reads the MRO; `issubclass` could run a metaclass hook.
        (Some(a), Some(b)) => unsafe {
            pyo3::ffi::PyType_IsSubtype(a.as_type_ptr(), b.as_type_ptr()) != 0
                || pyo3::ffi::PyType_IsSubtype(b.as_type_ptr(), a.as_type_ptr()) != 0
        },
        _ => true,
    }
}

fn wrap_with_custom_encoder(
    py: Python<'_>,
    base_type: BaseTypeInfo,
    original_encoder: Child,
) -> PyResult<Child> {
    if let Some(custom_encoder_py) = &base_type.custom_encoder {
        let (serialize, deserialize) = extract_custom_encoder(py, custom_encoder_py)?;

        if serialize.is_none() && deserialize.is_none() {
            return Ok(original_encoder);
        }

        Ok(Child::boxed(CustomEncoder {
            inner: original_encoder,
            dump: serialize,
            load: deserialize,
        }))
    } else {
        Ok(original_encoder)
    }
}

fn extract_custom_encoder(
    py: Python<'_>,
    custom_encoder: &Py<PyAny>,
) -> PyResult<CustomEncoderFns> {
    let custom_encoder = custom_encoder.bind(py);
    let serialize = custom_encoder.getattr(intern!(py, "serialize"))?;
    let deserialize = custom_encoder.getattr(intern!(py, "deserialize"))?;

    Ok((
        if serialize.is_none() {
            None
        } else {
            Some(serialize.unbind())
        },
        if deserialize.is_none() {
            None
        } else {
            Some(deserialize.unbind())
        },
    ))
}

/// Maps JSON key -> field index for the streaming load path. Flatten fields are
/// excluded — they consume unclaimed keys, which that path collects separately.
fn build_format_routing(fields: &[Field]) -> rustc_hash::FxHashMap<String, usize> {
    fields
        .iter()
        .enumerate()
        .filter(|(_, f)| !f.is_flattened)
        .map(|(i, f)| (f.dict_key_rs.clone(), i))
        .collect()
}

fn has_duplicate_keys(fields: &[Field], routing: &rustc_hash::FxHashMap<String, usize>) -> bool {
    fields.iter().filter(|f| !f.is_flattened).count() != routing.len()
}

fn iterate_on_fields(
    py: Python<'_>,
    entity_fields: &Vec<EntityFieldInfo>,
    encoder_state: &mut EncoderState,
    naive_datetime_to_utc: bool,
) -> PyResult<Vec<Field>> {
    let mut fields = vec![];
    for field in entity_fields {
        let f_name = field.name.cast_bound::<PyString>(py)?;
        let dict_key = field.dict_key.cast_bound::<PyString>(py)?;
        let f_type = get_object_type(field.field_type.bind(py))?;

        let dict_key_rs: String = dict_key.to_string_lossy().into();
        let fld = Field {
            name: f_name.clone().unbind(),
            dict_key: dict_key.clone().unbind(),
            dump_key: EncodedKey::new(&dict_key_rs),
            dict_key_rs,
            encoder: get_encoder(py, f_type, encoder_state, naive_datetime_to_utc)?,
            required: field.required,
            default: field.default.as_ref().map(|value| value.clone_ref(py)),
            default_factory: field
                .default_factory
                .as_ref()
                .map(|value| value.clone_ref(py)),
            is_flattened: field.is_flattened,
            is_dict_flatten: field.is_dict_flatten,
            slot_offset: None,
        };
        fields.push(fld);
    }
    Ok(fields)
}

/// Resolve each field's `__slots__` offset so the entity encoder can address the
/// instance directly instead of going through `getattr`/`setattr`.
///
/// Silent no-op unless the whole class checks out: a single field that is not a
/// plain slot leaves every field on the descriptor path, so the two never mix.
/// Returns the class version the offsets were verified against, or 0 when the
/// class did not qualify — the encoder treats 0 as "no fast path".
fn apply_slot_offsets(
    cls: &Bound<'_, PyType>,
    fields: &mut [Field],
    is_frozen: bool,
) -> std::os::raw::c_uint {
    let names: Vec<&Py<PyString>> = fields.iter().map(|f| &f.name).collect();
    let Some(layout) = crate::python::slots::resolve(cls, &names, is_frozen) else {
        return 0;
    };
    for (field, offset) in fields.iter_mut().zip(layout.offsets.iter()) {
        field.slot_offset = Some(*offset);
    }
    layout.version
}

fn clone_str_load_map(py: Python<'_>, map: &StrLoadMap) -> StrLoadMap {
    map.iter()
        .map(|(k, v)| (k.clone(), v.clone_ref(py)))
        .collect()
}

type EncoderStateValue = Arc<LazySlot>;

#[derive(Default)]
pub struct EncoderState {
    state: HashMap<usize, EncoderStateValue>,
}

impl EncoderState {
    pub fn new() -> Self {
        Self {
            state: HashMap::new(),
        }
    }

    pub fn get_encoder_ref(&mut self, python_object_id: usize) -> EncoderStateValue {
        self.state.entry(python_object_id).or_default().clone()
    }

    pub fn create_and_register<T>(
        &mut self,
        py: Python<'_>,
        encoder: T,
        base_type: BaseTypeInfo,
        python_object_id: usize,
    ) -> PyResult<Child>
    where
        T: Clone + Encoder + Send + Sync + 'static,
    {
        self.register(py, Box::new(encoder), base_type, python_object_id)
    }

    pub fn register(
        &mut self,
        py: Python<'_>,
        encoder: Box<TEncoder>,
        base_type: BaseTypeInfo,
        python_object_id: usize,
    ) -> PyResult<Child> {
        let shared: Arc<TEncoder> = Arc::from(encoder.clone());
        let slot = self.state.entry(python_object_id).or_default();
        // Before `encoder` is set, so its own references to this slot answer `false`.
        let is_sequence = shared.is_sequence();
        // Encoder graph is built linearly during `Serializer::new`; this slot
        // is filled exactly once. Ignore the duplicate-init errors from `set`.
        let _ = slot.is_sequence.set(is_sequence);
        let _ = slot.encoder.set(shared);
        wrap_with_custom_encoder(py, base_type, Child::Dyn(encoder))
    }
}
