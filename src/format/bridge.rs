use pyo3::prelude::*;
use pyo3::types::{PyBool, PyBytes, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple};
use pyo3::IntoPyObjectExt;

use crate::errors::{ToPyErr, ValidationError};
use crate::format::{Encoded, Kind, Len, ParsedInt, ParsedNumber, Parser, Writer};
use crate::python::{create_py_dict_known_size, create_py_string, py_list_get_item};
use std::sync::Arc;

use crate::serde_error::{Message, SchemaError, SerdeError, SerdeResult};
use crate::validator::Context;

/// Schema type-mismatch straight from the stream. The rendered value differs from
/// the dict path (raw JSON vs Python repr); `expected` and instance_path match.
#[cold]
#[inline(never)]
pub(crate) fn wrong_type_err(expected: &'static str, raw: &str) -> SerdeError {
    // Owned copy: `raw` borrows the parser buffer, which the error outlives.
    wire_not_of_type(expected, raw.as_bytes().into())
}

/// [`wrong_type_err`] for a value already captured by `Parser::value_repr`, against a
/// runtime-built expectation (a union's repr).
#[cold]
#[inline(never)]
pub(crate) fn wrong_type_shared_err(expected: &Arc<str>, raw: Box<[u8]>) -> SerdeError {
    SchemaError::deferred(Message::WireNotOfTypeShared {
        raw,
        expected: Arc::clone(expected),
    })
    .into()
}

#[cold]
#[inline(never)]
fn wire_not_of_type(expected: &'static str, raw: Box<[u8]>) -> SerdeError {
    SchemaError::deferred(Message::WireNotOfType { raw, expected }).into()
}

/// [`wrong_type_err`] for the value at the cursor. A parser/decode error while
/// taking that value takes priority over the schema mismatch it would otherwise render.
#[inline]
pub(crate) fn wrong_type_at_cursor(parser: &mut Parser<'_>, expected: &'static str) -> SerdeError {
    match parser.take_value_repr() {
        Ok(raw) => wire_not_of_type(expected, raw),
        Err(e) => e,
    }
}

/// Enum-variant of [`wrong_type_at_cursor`]: same shape as the dict-path enum
/// error (`… is not one of <items>`).
#[inline]
pub(crate) fn wrong_enum_at_cursor(parser: &mut Parser<'_>, items: &Arc<str>) -> SerdeError {
    match parser.take_value_repr() {
        Ok(raw) => wire_not_one_of(items, raw),
        Err(e) => e,
    }
}

#[cold]
#[inline(never)]
fn wire_not_one_of(items: &Arc<str>, raw: Box<[u8]>) -> SerdeError {
    SchemaError::deferred(Message::WireNotOneOf {
        raw,
        items: Arc::clone(items),
    })
    .into()
}

/// `ValidationError("invalid number: …")` — the shared fallback for number text
/// that fails to parse (only reachable on genuinely malformed input).
#[inline]
pub(crate) fn invalid_number_err(raw: &str) -> SerdeError {
    SerdeError::Py(ValidationError::new_err(format!("invalid number: {raw}")))
}

/// Stream a Python `int` to the writer: `i64` fast path, decimal-string fallback beyond i64.
#[inline(always)]
pub(crate) fn write_py_int(writer: &mut Writer, v: &Bound<'_, PyInt>) -> SerdeResult<()> {
    match v.extract::<i64>() {
        Ok(i) => writer.write_i64(i),
        Err(_) => writer
            .write_big_int(v.str()?.to_str()?)
            .map_err(|msg| SerdeError::Py(ValidationError::new_err(msg)))?,
    }
    Ok(())
}

/// An exact `str`, `bool` or `int` rendered ahead. `None` for other types, whose output can
/// change between dumps, and for a value some format rejects: dumping it raises the error.
pub(crate) fn encode_scalar(value: &Bound<'_, PyAny>) -> Option<Encoded> {
    let immutable = value.is_exact_instance_of::<PyString>()
        || value.is_exact_instance_of::<PyBool>()
        || value.is_exact_instance_of::<PyInt>();
    if !immutable {
        return None;
    }
    let ctx = Context::new(false, 1);
    Encoded::value(|writer| write_any(value, writer, &ctx)).ok()
}

/// Stream a Python `float` to the writer, mapping the format's "cannot represent"
/// signal (JSON: NaN/Infinity) to a `ValidationError`.
#[inline(always)]
pub(crate) fn write_py_float(writer: &mut Writer, v: &Bound<'_, PyFloat>) -> SerdeResult<()> {
    writer
        .write_f64(v.value())
        .map_err(|msg| SerdeError::Py(ValidationError::new_err(msg)))
}

/// Parser events -> plain Python objects (dict/list/str/int/float/bool/None).
/// The point where the schema ends: Any fields, CustomType.load input, dict_flatten.
pub(crate) fn parse_any<'py>(
    py: Python<'py>,
    parser: &mut Parser<'_>,
    ctx: &Context,
) -> SerdeResult<Bound<'py, PyAny>> {
    let _guard = ctx.enter_depth()?;
    match parser.peek()? {
        Kind::Null => {
            parser.take_null_known()?;
            Ok(py.None().into_bound(py))
        }
        Kind::Bool => Ok(PyBool::new(py, parser.take_bool_known()?)
            .to_owned()
            .into_any()),
        Kind::Num => match parser.take_number_known()? {
            ParsedNumber::Int(ParsedInt::I64(v)) => Ok(v.into_bound_py_any(py)?),
            ParsedNumber::Int(ParsedInt::Big(v)) => Ok(v.into_bound_py_any(py)?),
            ParsedNumber::F64(v) => Ok(PyFloat::new(py, v).into_any()),
        },
        Kind::Str => Ok(parser.take_pystring_known(py)?.into_any()),
        Kind::Bytes => Ok(PyBytes::new(py, parser.take_bytes_known()?).into_any()),
        Kind::Array => {
            let mut items: Vec<Bound<'py, PyAny>> = Vec::new();
            if parser.enter_array_known()? {
                items.reserve(parser.container_len_hint().unwrap_or(8));
                loop {
                    items.push(parse_any(py, parser, ctx)?);
                    if !parser.next_array_item()? {
                        break;
                    }
                }
            }
            Ok(PyList::new(py, items)?.into_any())
        }
        Kind::Map if parser.has_value_map_keys() => {
            // MessagePack keys are values: int/bool/float keys are written natively (#350).
            let (mut has_entry, len) = parser.enter_map_value_keys()?;
            let dict = create_py_dict_known_size(py, len)?;
            while has_entry {
                let key = parse_map_key_any(py, parser, ctx)?;
                let value = parse_any(py, parser, ctx)?;
                dict.set_item(key, value)?;
                has_entry = parser.next_map_value_key()?;
            }
            Ok(dict.into_any())
        }
        Kind::Map => {
            // Materializing the key ends its borrow of the parser buffer, freeing
            // the parser for the recursive value parse.
            let (mut key, len_hint) = parser.enter_map_known_sized()?;
            let dict = match len_hint {
                Some(len) => create_py_dict_known_size(py, len)?,
                None => PyDict::new(py),
            };
            while let Some(k) = key {
                let py_key = create_py_string(py, k)?;
                let value = parse_any(py, parser, ctx)?;
                dict.set_item(py_key, value)?;
                key = parser.next_key()?;
            }
            Ok(dict.into_any())
        }
    }
}

/// A MessagePack map key as the scalar it is; a map or array key, which no Python dict can hold,
/// is a schema mismatch.
#[inline]
pub(crate) fn parse_map_key_any<'py>(
    py: Python<'py>,
    parser: &mut Parser<'_>,
    ctx: &Context,
) -> SerdeResult<Bound<'py, PyAny>> {
    match parser.peek()? {
        Kind::Str => Ok(parser.take_pystring_known(py)?.into_any()),
        Kind::Map | Kind::Array => Err(wrong_type_at_cursor(parser, "map key")),
        _ => parse_any(py, parser, ctx),
    }
}

/// Arbitrary Python tree -> writer events. isinstance-based type sniffing
/// (accepts subclasses). Dict keys go through [`write_map_key`].
pub(crate) fn write_any(
    value: &Bound<'_, PyAny>,
    writer: &mut Writer,
    ctx: &Context,
) -> SerdeResult<()> {
    let _guard = ctx.enter_depth()?;
    if value.is_none() {
        writer.write_null();
        return Ok(());
    }
    // Order matters: bool is a subtype of int in Python.
    if let Ok(v) = value.cast::<PyBool>() {
        writer.write_bool(v.is_true());
        return Ok(());
    }
    if let Ok(v) = value.cast::<PyInt>() {
        write_py_int(writer, v)?;
        return Ok(());
    }
    if let Ok(v) = value.cast::<PyFloat>() {
        write_py_float(writer, v)?;
        return Ok(());
    }
    if let Ok(v) = value.cast::<PyString>() {
        writer.write_str(v.to_str()?);
        return Ok(());
    }
    if let Ok(v) = value.cast::<PyBytes>() {
        writer
            .write_bytes(v.as_bytes())
            .map_err(|msg| SerdeError::Py(ValidationError::new_err(msg)))?;
        return Ok(());
    }
    if let Ok(list) = value.cast::<PyList>() {
        // By index against one size: the iterator would stop early on a shrunk list and
        // leave the header's count unmet (#345).
        let size = list.len();
        writer.begin_array(Len::Exact(size));
        for index in 0..size {
            let item = py_list_get_item(list, index)?;
            write_any(&item, writer, ctx)?;
            writer.item_end();
        }
        writer.end_array();
        return Ok(());
    }
    if let Ok(tup) = value.cast::<PyTuple>() {
        writer.begin_array(Len::Exact(tup.len()));
        for item in tup.iter() {
            write_any(&item, writer, ctx)?;
            writer.item_end();
        }
        writer.end_array();
        return Ok(());
    }
    if let Ok(dict) = value.cast::<PyDict>() {
        let entries = dict.iter();
        writer.begin_map(Len::Exact(entries.len()));
        for (k, v) in entries {
            write_map_key(&k, writer)?;
            write_any(&v, writer, ctx)?;
            writer.item_end();
        }
        writer.end_map();
        return Ok(());
    }
    Err(SerdeError::Py(ValidationError::new_err(format!(
        "value of type '{}' is not serializable to this format",
        value.get_type().name()?
    ))))
}

/// Write a dict key as a map key: an int, bool, float, None or bytes key as that value where the
/// format allows it (MessagePack), otherwise as a string, as JSON requires (#350).
#[inline(always)]
pub(crate) fn write_map_key(key: &Bound<'_, PyAny>, writer: &mut Writer) -> SerdeResult<()> {
    if let Ok(s) = key.cast::<PyString>() {
        writer.map_key(s.to_str()?);
        return Ok(());
    }
    write_non_str_map_key(key, writer)
}

/// [`write_map_key`] past its `str` check. Out of line so the common `str` key stays a short
/// inlined path in the dict encoders (inlined, this body cost `dict[str, _]` dumps ~2.5% Ir).
#[inline(never)]
pub(crate) fn write_non_str_map_key(
    key: &Bound<'_, PyAny>,
    writer: &mut Writer,
) -> SerdeResult<()> {
    if writer.has_value_map_keys() {
        if let Ok(b) = key.cast::<PyBool>() {
            writer.write_bool(b.is_true());
            return Ok(());
        }
        if let Ok(i) = key.cast::<PyInt>() {
            return write_py_int(writer, i);
        }
        if let Ok(f) = key.cast::<PyFloat>() {
            return write_py_float(writer, f);
        }
        if key.is_none() {
            writer.write_null();
            return Ok(());
        }
        if let Ok(b) = key.cast::<PyBytes>() {
            return writer
                .write_bytes(b.as_bytes())
                .map_err(|msg| SerdeError::Py(ValidationError::new_err(msg)));
        }
    }
    if let Ok(b) = key.cast::<PyBool>() {
        // JSON's spelling, which the typed load reads back; `str()` would give `True`.
        writer.map_key(if b.is_true() { "true" } else { "false" });
    } else {
        writer.map_key(key.str()?.to_str()?);
    }
    Ok(())
}
