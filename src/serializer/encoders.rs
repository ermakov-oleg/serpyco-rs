use rustc_hash::FxHashMap;
use smallvec::{smallvec, SmallVec};
use std::cell::{Cell, RefCell};
use std::cmp::Ordering;
use std::fmt;
use std::fmt::Debug;
use std::os::raw::c_uint;
use std::sync::atomic::{AtomicU32, Ordering as AtomicOrdering};
use std::sync::{Arc, OnceLock};

use dyn_clone::{clone_trait_object, DynClone};
use nohash_hasher::IntMap;
use num_bigint::BigInt;
use pyo3::exceptions::{PyAttributeError, PyRuntimeError};
use pyo3::types::{
    PyBool, PyByteArray, PyBytes, PyDate, PyDateTime, PyDict, PyFloat, PyInt, PyList, PyMapping,
    PyMappingProxy, PyMemoryView, PySequence, PySet, PyString, PyTime, PyTuple, PyType,
};
use pyo3::{intern, Bound, Py, PyAny, PyResult};
use pyo3::{prelude::*, IntoPyObjectExt};
use uuid::Uuid;

use super::child::{with_child, Child};
use crate::errors::{ToPyErr, ValidationError};
use crate::format::bridge::{
    invalid_number_err, parse_any, parse_map_key_any, write_any, write_non_str_map_key,
    write_py_float, write_py_int, wrong_enum_at_cursor, wrong_type_at_cursor, wrong_type_err,
    wrong_type_shared_err,
};
use crate::format::{EncodedKey, Kind, Len, ParsedInt, ParsedNumber, Parser, Writer};
use crate::python::slots::{
    read_slot, resolve as slots_resolve, store_slot, version_of as type_version,
};
use crate::python::{
    create_instance, create_py_dict_known_size, create_py_list, create_py_string, create_py_tuple,
    dump_date, dump_datetime, dump_time, generic_set_attr, parse_date, parse_datetime, parse_time,
    py_dict_set_item, py_list_get_item, py_list_set_item, py_tuple_set_item, set_attr_unchecked,
};
use crate::python::{get_load_member, DecimalTypeInfo, FloatTypeInfo, IntegerTypeInfo, StrLoadMap};
use crate::serde_error::{Message, SchemaError, SerdeError, SerdeResult};
use crate::validator::validators::{
    check_bounds, check_int_bounds, check_sequence_size, invalid_enum_item, invalid_type,
    invalid_type_dump, invalid_type_dump_err, invalid_type_dump_err_with_cause, invalid_type_err,
    missing_required_property, no_encoder_for_discriminator, no_encoder_for_discriminator_obj,
    sequence_size_err, sequence_size_ordering, str_as_bool, Constraint,
};
use crate::validator::Context;

pub type TEncoder = dyn Encoder + Send + Sync;

pub(crate) trait Encoder: DynClone + Debug {
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>>;
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>>;

    /// Default: bridges through `dump` + `write_any`. Override only where a
    /// direct per-field streaming path is faster; the bridge error is already
    /// correct for pass-throughs, runtime redirects, and wire-less types.
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        let dumped = self.dump(value, ctx)?;
        write_any(&dumped, writer, ctx)
    }

    /// Default: bridges through `parse_any` + `load`; see `dump_format`.
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        let value = parse_any(py, parser, ctx)?;
        self.load(&value, ctx)
    }

    /// Must stay conservative: returning `false` for a kind the encoder would
    /// accept turns a valid document into an error. Default accepts everything.
    fn accepts_kind(&self, _kind: Kind) -> bool {
        true
    }

    /// Union dump guard: `false` skips this member without running it. Override where
    /// `dump` would take a value of another type (scalar pass-through, duck-typed
    /// entity); keep it allocation-free. Default: try the member.
    #[inline(always)]
    fn dump_accepts(&self, _value: &Bound<'_, PyAny>) -> bool {
        true
    }

    /// Whether `dump` takes `value` all the way down, not only its outer type: an untagged
    /// union whose members take the same outer type picks by it (#332). Never stricter than
    /// `dump`; runs no callbacks.
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult;

    fn as_container_encoder(&self) -> Option<&dyn ContainerEncoder> {
        None
    }
    fn is_sequence(&self) -> bool {
        false
    }
}

/// Why `dump_matches` gave no answer.
pub(crate) enum MatchStop {
    /// The walk reached the depth limit: the union leaves this member to `dump`, after the
    /// members that matched. Unwinds at once, so siblings above are not walked.
    DepthLimit,
    Error(SerdeError),
}

impl From<SerdeError> for MatchStop {
    fn from(e: SerdeError) -> Self {
        MatchStop::Error(e)
    }
}

impl From<PyErr> for MatchStop {
    fn from(e: PyErr) -> Self {
        MatchStop::Error(e.into())
    }
}

pub(crate) type MatchResult = Result<bool, MatchStop>;

/// One union's deep match of one value.
pub(crate) struct DeepMatch {
    /// An entity must also be of its class, not only of its shape.
    pub(crate) entity_class: bool,
    /// Results at recursive slots by (slot, value), so a recursive type walks each value once
    /// instead of once per union member above it.
    results: RefCell<FxHashMap<(usize, usize), Known>>,
    /// (slot, value) pairs being matched, with their place on the stack: a pair met again is a
    /// cycle, which `dump` would only end at the depth limit.
    active: RefCell<FxHashMap<(usize, usize), usize>>,
    /// Deepest depth the current walk reached, for the headroom a result needs.
    deepest: Cell<usize>,
    /// Lowest stack place a cycle in the current walk went back to: a result under it depends
    /// on what is still on the stack, so it is not kept.
    cycle_to: Cell<usize>,
    /// Results computed but not kept; bounds the walks of a value with many cycles.
    unkept: Cell<u32>,
    /// Keeps the keyed values alive, so their addresses stay theirs for the whole match.
    retained: RefCell<Vec<Py<PyAny>>>,
}

#[derive(Clone, Copy)]
enum Known {
    /// Holds from any depth with `headroom` levels left below it.
    Matched { matched: bool, headroom: usize },
    /// Reached the depth limit from this depth, so from any deeper one too.
    Limited(usize),
}

/// See `DeepMatch::unkept`.
const MAX_UNKEPT: u32 = 1 << 14;

impl DeepMatch {
    fn new(entity_class: bool) -> Self {
        DeepMatch {
            entity_class,
            results: RefCell::default(),
            active: RefCell::default(),
            deepest: Cell::new(0),
            cycle_to: Cell::new(usize::MAX),
            unkept: Cell::new(0),
            retained: RefCell::default(),
        }
    }

    /// `ctx.enter_depth` that records how deep the walk went.
    fn enter_depth<'c>(&self, ctx: &'c Context) -> Result<impl Sized + 'c, MatchStop> {
        match ctx.enter_depth() {
            Ok(guard) => {
                self.deepest.set(self.deepest.get().max(ctx.depth()));
                Ok(guard)
            }
            Err(_) => {
                self.deepest.set(ctx.max_depth());
                Err(MatchStop::DepthLimit)
            }
        }
    }

    /// `encode` matched at recursive slot `slot`, reusing a result for the same value.
    fn at_slot(
        &self,
        slot: usize,
        value: &Bound<'_, PyAny>,
        ctx: &Context,
        encode: impl FnOnce() -> MatchResult,
    ) -> MatchResult {
        let pair = (slot, value.as_ptr() as usize);
        let depth = ctx.depth();
        match self.results.borrow().get(&pair) {
            Some(&Known::Matched { matched, headroom }) if depth + headroom <= ctx.max_depth() => {
                self.deepest.set(self.deepest.get().max(depth + headroom));
                return Ok(matched);
            }
            Some(&Known::Limited(from)) if depth >= from => {
                self.deepest.set(ctx.max_depth());
                return Err(MatchStop::DepthLimit);
            }
            _ => {}
        }
        let place = {
            let mut active = self.active.borrow_mut();
            if let Some(&place) = active.get(&pair) {
                self.cycle_to.set(self.cycle_to.get().min(place));
                return Err(MatchStop::DepthLimit);
            }
            let place = active.len();
            active.insert(pair, place);
            place
        };
        let outer_deepest = self.deepest.replace(depth);
        let outer_cycle_to = self.cycle_to.replace(usize::MAX);
        let result = encode();
        self.active.borrow_mut().remove(&pair);
        let deepest = self.deepest.get();
        let cycle_to = self.cycle_to.get();
        self.deepest.set(outer_deepest.max(deepest));
        let open_cycle = cycle_to < place;
        self.cycle_to
            .set(outer_cycle_to.min(if open_cycle { cycle_to } else { usize::MAX }));
        let known = match result {
            Err(MatchStop::Error(_)) => return result,
            _ if open_cycle => {
                let unkept = self.unkept.get() + 1;
                self.unkept.set(unkept);
                if unkept > MAX_UNKEPT {
                    return Err(MatchStop::Error(SerdeError::Py(
                        pyo3::exceptions::PyRecursionError::new_err(
                            "too many cycles in the value to pick an untagged union member",
                        ),
                    )));
                }
                return result;
            }
            Ok(matched) => Known::Matched {
                matched,
                headroom: deepest - depth,
            },
            Err(MatchStop::DepthLimit) => Known::Limited(depth),
        };
        self.retained.borrow_mut().push(value.clone().unbind());
        self.results.borrow_mut().insert(pair, known);
        result
    }
}

/// `dump_matches` of an encoder whose union guard is its whole check on dump.
macro_rules! dump_matches_by_guard {
    () => {
        #[inline]
        fn dump_matches(
            &self,
            value: &Bound<'_, PyAny>,
            _ctx: &Context,
            _m: &DeepMatch,
        ) -> MatchResult {
            Ok(self.dump_accepts(value))
        }
    };
}

pub struct EncoderField<'a> {
    pub(crate) name: &'a Py<PyString>,
    pub(crate) is_sequence: bool,
}

pub enum QueryFields<'a> {
    Object(Vec<EncoderField<'a>>),
    Dict(bool), // is_sequence
}

pub trait ContainerEncoder: Encoder {
    fn get_fields(&self) -> QueryFields<'_>;
}

clone_trait_object!(Encoder);

/// Adds value constraints to a base encoder so the base's load loop stays constraint-free.
#[derive(Debug, Clone)]
pub struct Checked<E> {
    pub(crate) inner: E,
    pub(crate) constraints: Box<[Constraint]>,
}

impl<E> Checked<E> {
    #[inline(always)]
    fn check(&self, value: &Bound<'_, PyAny>) -> SerdeResult<()> {
        for constraint in self.constraints.iter() {
            constraint.check(value)?;
        }
        Ok(())
    }
}

impl<E: Encoder + Clone> Encoder for Checked<E> {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        self.inner.dump_matches(value, ctx, m)
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        self.inner.dump(value, ctx)
    }

    /// Input checked before `inner` runs: a list length error fails fast, before any item is loaded.
    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        self.check(value)?;
        self.inner.load(value, ctx)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        self.inner.dump_format(value, writer, ctx)
    }

    /// A streamed array's length is only known at its closing bracket, so the result is
    /// checked after `inner`: an item error surfaces before a length error here.
    #[inline]
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        let value = self.inner.load_format(py, parser, ctx)?;
        self.check(&value)?;
        Ok(value)
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        self.inner.accepts_kind(kind)
    }

    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        self.inner.dump_accepts(value)
    }

    // `load_query_params` reads only the field layout from this view; it loads through `self`.
    fn as_container_encoder(&self) -> Option<&dyn ContainerEncoder> {
        self.inner.as_container_encoder()
    }

    fn is_sequence(&self) -> bool {
        self.inner.is_sequence()
    }
}

#[derive(Debug, Clone)]
pub struct NoopEncoder;

impl Encoder for NoopEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        Ok(value.clone())
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        Ok(value.clone())
    }
}

#[derive(Debug, Clone)]
pub struct NoneEncoder;

impl Encoder for NoneEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        Ok(value.clone())
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if value.is_none() {
            return Ok(value.clone());
        }
        invalid_type!("None", value)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        if value.is_none() {
            writer.write_null();
            return Ok(());
        }
        invalid_type_dump!("None", value)
    }

    #[inline]
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        _ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Null {
            parser.take_null_known()?;
            return Ok(py.None().into_bound(py));
        }
        Err(wrong_type_at_cursor(parser, "None"))
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Null)
    }

    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        value.is_none()
    }
}

#[derive(Debug, Clone)]
pub struct NeverEncoder;

impl Encoder for NeverEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        invalid_type_dump!("Never", value)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        invalid_type!("Never (no value allowed)", value)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        _writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        invalid_type_dump!("Never", value)
    }

    #[inline]
    fn load_format<'py>(
        &self,
        _py: Python<'py>,
        parser: &mut Parser<'_>,
        _ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        Err(wrong_type_at_cursor(parser, "Never (no value allowed)"))
    }

    #[inline]
    fn accepts_kind(&self, _kind: Kind) -> bool {
        false
    }
}

/// `type(value)` is `cls` or a subclass, read from the object's type: unlike `isinstance`, no
/// `__class__` attribute of `value` runs.
#[inline]
fn is_subtype_of(value: &Bound<'_, PyAny>, cls: &Bound<'_, PyAny>) -> bool {
    cls.cast::<PyType>()
        .is_ok_and(|cls| value.get_type().is_subclass(cls).unwrap_or(false))
}

/// Narrow to an `int` subclass that is not `bool`: `IntEnum`/`IntFlag` dump as
/// plain ints on the dict path, so the codec accepts them too; `bool` stays a
/// mismatch on a numeric field.
#[inline]
fn cast_int_subclass<'a, 'py>(value: &'a Bound<'py, PyAny>) -> Option<&'a Bound<'py, PyInt>> {
    if value.is_instance_of::<PyBool>() {
        return None;
    }
    value.cast::<PyInt>().ok()
}

#[derive(Debug, Clone)]
pub struct IntEncoder {
    pub(crate) type_info: IntegerTypeInfo,
}

impl Encoder for IntEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        Ok(value.clone())
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(val) = value.cast_exact::<PyInt>() {
            check_int_bounds(val, &self.type_info)?;
            return Ok(value.clone());
        }
        if ctx.try_cast_from_string {
            if let Ok(val) = value.cast::<PyString>() {
                if let Ok(val) = val.to_str()?.parse::<i64>() {
                    check_bounds!(val, self.type_info)?;
                    return Ok(val.into_bound_py_any(value.py())?);
                }
            }
        }
        invalid_type!("integer", value)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        if let Ok(v) = value.cast_exact::<PyInt>() {
            write_py_int(writer, v)?;
            return Ok(());
        }
        if let Some(v) = cast_int_subclass(value) {
            write_py_int(writer, v)?;
            return Ok(());
        }
        invalid_type_dump!("integer", value)
    }

    #[inline]
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Num {
            // Keep this `let`: it removed a measured stack reload in inlined per-item loops (PGO).
            let v = match parser.take_int_known() {
                Ok(ParsedInt::I64(v)) => v,
                other => return self.load_format_cold(py, parser, ctx, Some(other)),
            };
            check_bounds!(v, self.type_info)?;
            return Ok(v.into_bound_py_any(py)?);
        }
        self.load_format_cold(py, parser, ctx, None)
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Num)
    }

    // Same acceptance as `dump_format`.
    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        cast_int_subclass(value).is_some()
    }
}

impl IntEncoder {
    // `num` is the non-I64 `take_int_known` result, or `None` when the token is not a number.
    #[cold]
    #[inline(never)]
    fn load_format_cold<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
        num: Option<Result<ParsedInt, SerdeError>>,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        match num {
            Some(Ok(ParsedInt::Big(big))) => {
                // Unbounded: accept as-is (the i64 bounds-check would overflow).
                if self.type_info.min.is_none() && self.type_info.max.is_none() {
                    return Ok(big.into_bound_py_any(py)?);
                }
                // Bounded: defer to `load` for the standard bounds check.
                let materialized = big.into_bound_py_any(py)?;
                self.load(&materialized, ctx)
            }
            Some(Err(_)) => {
                // jiter rejects a float-shaped token without advancing the cursor; re-read
                // the raw number natively (no PyFloat materialization) to classify
                // DecodeError (malformed) vs SchemaValidationError (float-shaped).
                // The error renders that raw wire text rather than Python's float repr
                // (`1e3` vs `1000.0`), diverging from the dict path — reviewer-
                // waived, crit round 2 task 10; do not "fix" back.
                let raw = parser.take_number_str_known()?;
                Err(wrong_type_err("integer", raw))
            }
            Some(Ok(ParsedInt::I64(_))) => unreachable!("handled on the hot path"),
            None => Err(wrong_type_at_cursor(parser, "integer")),
        }
    }
}

#[derive(Debug, Clone)]
pub struct FloatEncoder {
    pub(crate) type_info: FloatTypeInfo,
}

impl Encoder for FloatEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        Ok(value.clone())
    }
    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(val) = value.cast::<PyInt>() {
            check_int_bounds(val, &self.type_info)?;
            return Ok(value.clone());
        }
        if let Ok(val) = value.cast::<PyFloat>() {
            check_bounds!(val.extract()?, self.type_info)?;
            return Ok(value.clone());
        }
        if ctx.try_cast_from_string {
            if let Ok(val) = value.cast::<PyString>() {
                if let Ok(val) = val.to_str()?.parse::<f64>() {
                    check_bounds!(val, self.type_info)?;
                    return Ok(val.into_bound_py_any(value.py())?);
                }
            }
        }
        invalid_type!("number", value)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        if let Ok(v) = value.cast::<PyFloat>() {
            write_py_float(writer, v)?;
            return Ok(());
        }
        if let Ok(v) = value.cast_exact::<PyInt>() {
            write_py_int(writer, v)?;
            return Ok(());
        }
        // Every int but `bool`: a bool on a float field is a "number" mismatch
        // (the codec dump validates types; the dict path is lenient).
        if let Some(v) = cast_int_subclass(value) {
            write_py_int(writer, v)?;
            return Ok(());
        }
        invalid_type_dump!("number", value)
    }

    // Integer-shaped values defer to `load`, so a float field returns an int (not
    // 1.0) for `b'1'`, like the dict path; float-shaped values load directly.
    #[inline]
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Num {
            match parser.take_number_known()? {
                ParsedNumber::Int(ParsedInt::I64(v)) => {
                    let materialized = v.into_bound_py_any(py)?;
                    return self.load(&materialized, ctx);
                }
                ParsedNumber::F64(v) => {
                    check_bounds!(v, self.type_info)?;
                    return Ok(PyFloat::new(py, v).into_any());
                }
                ParsedNumber::Int(ParsedInt::Big(big)) => {
                    return self.load_format_cold(py, parser, ctx, Some(big));
                }
            }
        }
        self.load_format_cold(py, parser, ctx, None)
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Num)
    }

    // Same acceptance as `dump_format`.
    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        value.is_instance_of::<PyFloat>() || cast_int_subclass(value).is_some()
    }
}

impl FloatEncoder {
    // `big` is a bigint token; `None` means the token is not a number.
    #[cold]
    #[inline(never)]
    fn load_format_cold<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
        big: Option<BigInt>,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        match big {
            Some(big) => {
                let materialized = big.into_bound_py_any(py)?;
                self.load(&materialized, ctx)
            }
            None => Err(wrong_type_at_cursor(parser, "number")),
        }
    }
}

/// A decimal string as the f64 its bounds are checked on. `Decimal` writes NaNs that `f64`
/// does not parse, signalling (`sNaN`) or with a payload (`NaN5`): they check as NaN (#351).
fn decimal_str_as_f64(s: &str) -> Option<f64> {
    s.parse::<f64>()
        .ok()
        .or_else(|| is_decimal_nan(s).then_some(f64::NAN))
}

/// `[+-]?s?nan[0-9]*`, case-insensitive: the NaN forms `decimal.Decimal` reads.
fn is_decimal_nan(s: &str) -> bool {
    let s = s.strip_prefix(['+', '-']).unwrap_or(s).as_bytes();
    let s = match s.first() {
        Some(b's' | b'S') => &s[1..],
        _ => s,
    };
    s.len() >= 3 && s[..3].eq_ignore_ascii_case(b"nan") && s[3..].iter().all(u8::is_ascii_digit)
}

#[derive(Debug, Clone)]
pub struct DecimalEncoder {
    pub(crate) type_info: DecimalTypeInfo,
    pub(crate) decimal_cls: Py<PyAny>,
}

impl Encoder for DecimalEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        Ok(value.str()?.into_any())
    }

    // `dump` stringifies anything: in a union, take only what `load` reads as a decimal (#333).
    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        value.is_instance_of::<PyString>()
            || value.is_instance_of::<PyFloat>()
            || cast_int_subclass(value).is_some()
            || is_subtype_of(value, self.decimal_cls.bind(value.py()))
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let valid = if let Ok(val) = value.cast::<PyFloat>() {
            check_bounds!(val.value(), self.type_info)?;
            true
        } else if let Some(val) = cast_int_subclass(value) {
            // Not `bool`: `Decimal('True')` is no number (#333).
            check_int_bounds(val, &self.type_info)?;
            true
        } else if let Ok(val) = value.cast::<PyString>() {
            match decimal_str_as_f64(val.to_str()?) {
                Some(val_f64) => {
                    check_bounds!(val_f64, self.type_info)?;
                    true
                }
                None => false,
            }
        } else {
            false
        };
        if valid {
            let str_value = value.str()?;
            Ok(self.decimal_cls.bind(value.py()).call1((str_value,))?)
        } else {
            invalid_type!("decimal", value)
        }
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        if !self.dump_accepts(value) {
            invalid_type_dump!("decimal", value)
        }
        writer.write_str(value.str()?.to_str()?);
        Ok(())
    }

    // Build Decimal from the raw JSON text (not an f64 round-trip) so precision
    // survives; the f64 parse is only for the bounds check.
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        match parser.peek()? {
            Kind::Num => {
                let raw = parser.take_number_str_known()?;
                match raw.parse::<f64>() {
                    Ok(v) => {
                        check_bounds!(v, self.type_info)?;
                        Ok(self.decimal_cls.bind(py).call1((PyString::new(py, raw),))?)
                    }
                    // Unreachable: jiter only yields valid JSON numbers.
                    Err(_) => Err(invalid_number_err(raw)),
                }
            }
            Kind::Str => {
                let s = parser.take_str_known()?;
                match decimal_str_as_f64(s) {
                    Some(v) => {
                        check_bounds!(v, self.type_info)?;
                        Ok(self.decimal_cls.bind(py).call1((PyString::new(py, s),))?)
                    }
                    None => {
                        // Not a decimal-shaped string -> same error as `load`.
                        let materialized = PyString::new(py, s).into_any();
                        self.load(&materialized, ctx)
                    }
                }
            }
            _ => Err(wrong_type_at_cursor(parser, "decimal")),
        }
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Num | Kind::Str)
    }
}

#[derive(Debug, Clone)]
pub struct StringEncoder;

impl Encoder for StringEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        Ok(value.clone())
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if value.cast::<PyString>().is_ok() {
            Ok(value.clone())
        } else {
            invalid_type!("string", value)
        }
    }

    #[inline(always)]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        if let Ok(v) = value.cast::<PyString>() {
            writer.write_str(v.to_str()?);
            return Ok(());
        }
        invalid_type_dump!("string", value)
    }

    #[inline(always)]
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        _ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Str {
            return Ok(parser.take_pystring_known(py)?.into_any());
        }
        Err(wrong_type_at_cursor(parser, "string"))
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Str)
    }

    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        value.is_instance_of::<PyString>()
    }
}

#[derive(Debug, Clone)]
pub struct BooleanEncoder {}

impl Encoder for BooleanEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        Ok(value.clone())
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(_val) = value.cast::<PyBool>() {
            return Ok(value.clone());
        }
        if ctx.try_cast_from_string {
            if let Ok(val) = value.cast::<PyString>() {
                if let Some(val) = str_as_bool(val.to_str()?) {
                    return Ok(val.into_bound_py_any(value.py())?);
                }
            }
        }

        invalid_type!("boolean", value)
    }

    #[inline(always)]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        if let Ok(v) = value.cast::<PyBool>() {
            writer.write_bool(v.is_true());
            return Ok(());
        }
        invalid_type_dump!("boolean", value)
    }

    #[inline(always)]
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        _ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Bool {
            let b = parser.take_bool_known()?;
            return Ok(PyBool::new(py, b).to_owned().into_any());
        }
        Err(wrong_type_at_cursor(parser, "boolean"))
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Bool)
    }

    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        value.is_instance_of::<PyBool>()
    }
}

#[derive(Debug, Clone)]
pub struct BytesEncoder {}

impl Encoder for BytesEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        Ok(value.clone())
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(_val) = value.cast::<PyBytes>() {
            Ok(value.clone())
        } else {
            invalid_type!("bytes", value)
        }
    }

    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        if let Ok(value) = value.cast::<PyBytes>() {
            writer
                .write_bytes(value.as_bytes())
                .map_err(|msg| SerdeError::Py(ValidationError::new_err(msg)))?;
            return Ok(());
        }
        invalid_type_dump!("bytes", value)
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        _ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Bytes {
            return Ok(PyBytes::new(py, parser.take_bytes_known()?).into_any());
        }
        Err(wrong_type_at_cursor(parser, "bytes"))
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Bytes)
    }

    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        value.is_instance_of::<PyBytes>()
    }
}

/// omit_none for a fixed-key field: write key+value, then roll back if the value
/// encoded null — the streaming equivalent of the dict path's `is_none()`.
#[inline(always)]
fn dump_field_unless_null(
    writer: &mut Writer,
    key: &EncodedKey,
    encoder: &Child,
    value: &Bound<'_, PyAny>,
    ctx: &Context,
) -> SerdeResult<()> {
    let cp = writer.checkpoint();
    writer.map_key_encoded(key);
    let value_start = writer.position();
    encoder.dump_format(value, writer, ctx)?;
    if writer.tail_is_null(value_start) {
        writer.rollback(cp);
    } else {
        writer.item_end();
    }
    Ok(())
}

/// Stream an enum/literal value directly by its concrete Python type; anything
/// exotic falls back to `write_any` for byte-identical output.
fn write_scalar_item(
    item: &Bound<'_, PyAny>,
    writer: &mut Writer,
    ctx: &Context,
) -> SerdeResult<()> {
    if let Ok(v) = item.cast::<PyString>() {
        writer.write_str(v.to_str()?);
        return Ok(());
    }
    // bool is a subtype of int in Python, so it must be checked first.
    if let Ok(v) = item.cast::<PyBool>() {
        writer.write_bool(v.is_true());
        return Ok(());
    }
    if let Ok(v) = item.cast::<PyInt>() {
        write_py_int(writer, v)?;
        return Ok(());
    }
    if let Ok(v) = item.cast::<PyFloat>() {
        write_py_float(writer, v)?;
        return Ok(());
    }
    write_any(item, writer, ctx)
}

/// Read a scalar enum/literal member, then delegate the map lookup and error
/// handling to `load` for dict-path parity.
#[inline(always)]
fn load_enum_scalar<'py>(
    py: Python<'py>,
    parser: &mut Parser<'_>,
    ctx: &Context,
    enum_items: &Arc<str>,
    str_load_map: &StrLoadMap,
    load: impl Fn(&Bound<'py, PyAny>, &Context) -> SerdeResult<Bound<'py, PyAny>>,
) -> SerdeResult<Bound<'py, PyAny>> {
    match parser.peek()? {
        Kind::Str => {
            let text = parser.take_str_known()?;
            // A hit skips building the Python `str` and hashing it; a miss
            // rebuilds it and takes the ordinary path, so int members,
            // `try_cast_from_string` and the error text are untouched.
            if let Some(member) = str_load_map.get(text) {
                return Ok(member.bind(py).clone());
            }
            let key = create_py_string(py, text)?.into_any();
            load(&key, ctx)
        }
        Kind::Num => {
            let key = match parser.take_number_known()? {
                ParsedNumber::Int(ParsedInt::I64(v)) => v.into_bound_py_any(py)?,
                ParsedNumber::Int(ParsedInt::Big(big)) => big.into_bound_py_any(py)?,
                ParsedNumber::F64(v) => PyFloat::new(py, v).into_any(),
            };
            load(&key, ctx)
        }
        Kind::Bool => {
            let key = PyBool::new(py, parser.take_bool_known()?)
                .to_owned()
                .into_any();
            load(&key, ctx)
        }
        _ => Err(wrong_enum_at_cursor(parser, enum_items)),
    }
}

#[derive(Debug, Clone)]
pub struct DictionaryEncoder {
    pub(crate) key_encoder: Child,
    pub(crate) value_encoder: Child,
    pub(crate) omit_none: bool,
    pub(crate) key_form: MapKeyForm,
}

/// How the codec load path reads a dict key back. MessagePack carries a non-`str` key as its
/// own value and loads it like any other; JSON, whose keys are strings, maps the string back to
/// the raw scalar first, then runs `key_encoder.load` once on it (#350).
#[derive(Debug, Clone)]
pub(crate) enum MapKeyForm {
    /// Plain `str` key (no constraints/custom encoder): the parsed key is used directly instead
    /// of re-validating via `key_encoder`. Measured: removing this costs ~3% Ir loading a 3-key
    /// `dict[str, int]` (500k iterations); see PR #272.
    PlainStr,
    /// The JSON key string is the raw key.
    Str,
    /// `str(int)`, `str(float)`, `true`/`false`: parsed to that scalar; one that does not parse
    /// goes on as the string, to fail with the usual type error.
    Int,
    Float,
    Bool,
    /// Enum/Literal: each member value's JSON spelling to the value itself.
    Members(Arc<FxHashMap<Box<str>, Py<PyAny>>>),
    /// An Enum/Literal whose string value is another value's JSON spelling (`'1'` and `1`):
    /// JSON cannot tell them apart, so it refuses such keys.
    JsonAmbiguous,
}

/// A schema mismatch, so an untagged union still tries its other members.
#[cold]
fn ambiguous_json_key_err() -> SerdeError {
    SchemaError::deferred(Message::Text(
        "dict keys of this type cannot round-trip through JSON: a string value is another value's JSON spelling (e.g. '1' and 1)".to_owned(),
    ))
    .into()
}

impl Encoder for DictionaryEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        let Ok(dict) = value.cast::<PyDict>() else {
            return Ok(false);
        };
        let _guard = m.enter_depth(ctx)?;
        for (k, v) in dict.iter() {
            if !self.key_encoder.dump_matches(&k, ctx, m)?
                || !self.value_encoder.dump_matches(&v, ctx, m)?
            {
                return Ok(false);
            }
        }
        Ok(true)
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let _guard = ctx.enter_depth()?;
        if let Ok(dict) = value.cast::<PyDict>() {
            let result_dict = create_py_dict_known_size(dict.py(), dict.len())?;
            for (k, v) in dict.iter() {
                let key = self.key_encoder.dump(&k, ctx)?;
                let value = self.value_encoder.dump(&v, ctx)?;
                if !self.omit_none || !value.is_none() {
                    py_dict_set_item(&result_dict, key.as_ptr(), value)?;
                }
            }
            Ok(result_dict.into_any())
        } else {
            invalid_type_dump!("dict", value)
        }
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let _guard = ctx.enter_depth()?;
        if let Ok(val) = value.cast::<PyDict>() {
            let result_dict = create_py_dict_known_size(val.py(), val.len())?;
            for (k, v) in val.iter() {
                // Both errors sit under the input key, not the validated one.
                let key = self.key_encoder.load(&k, ctx).map_err(|mut e| {
                    e.push_key(&k);
                    e
                })?;
                let value = self.value_encoder.load(&v, ctx).map_err(|mut e| {
                    e.push_key(&k);
                    e
                })?;
                py_dict_set_item(&result_dict, key.as_ptr(), value)?;
            }
            Ok(result_dict.into_any())
        } else {
            Err(invalid_type_dump_err("dict", value))
        }
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        let _guard = ctx.enter_depth()?;
        if let Ok(dict) = value.cast::<PyDict>() {
            // The iterator's length, not a separate `dict.len()`: on free-threaded builds another
            // thread may resize the dict in between, and the header must match what is iterated.
            let entries = dict.iter();
            if matches!(self.key_form, MapKeyForm::JsonAmbiguous)
                && entries.len() > 0
                && !writer.has_value_map_keys()
            {
                return Err(ambiguous_json_key_err());
            }
            // omit_none may drop entries, so the length is only known without it.
            writer.begin_map(if self.omit_none {
                Len::AtMost(entries.len())
            } else {
                Len::Exact(entries.len())
            });
            for (k, v) in entries {
                if self.omit_none {
                    // Key is always dumped (validated) even when the None value is
                    // omitted; write key+value, then roll back if it encoded null.
                    let key = self.key_encoder.dump(&k, ctx)?;
                    let cp = writer.checkpoint();
                    write_typed_map_key(&key, writer)?;
                    let value_start = writer.position();
                    self.value_encoder.dump_format(&v, writer, ctx)?;
                    if writer.tail_is_null(value_start) {
                        writer.rollback(cp);
                    } else {
                        writer.item_end();
                    }
                } else {
                    let key = self.key_encoder.dump(&k, ctx)?;
                    write_typed_map_key(&key, writer)?;
                    self.value_encoder.dump_format(&v, writer, ctx)?;
                    writer.item_end();
                }
            }
            writer.end_map();
            Ok(())
        } else {
            invalid_type_dump!("dict", value)
        }
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        let _guard = ctx.enter_depth()?;
        if parser.peek()? != Kind::Map {
            return Err(wrong_type_at_cursor(parser, "dict"));
        }
        with_child!(&self.value_encoder, e => dict_load_format_entries(
            e,
            &self.key_encoder,
            &self.key_form,
            py,
            parser,
            ctx,
        ))
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Map)
    }

    fn as_container_encoder(&self) -> Option<&dyn ContainerEncoder> {
        Some(self)
    }
}

impl ContainerEncoder for DictionaryEncoder {
    fn get_fields(&self) -> QueryFields<'_> {
        QueryFields::Dict(self.value_encoder.is_sequence())
    }
}

// Out of line on purpose: one standalone loop per leaf type. Forcing these inline bloated the
// container encoders ~10x and regressed object benches on PGO builds (Ir).
#[inline(never)]
fn dict_load_format_entries<'py, E: Encoder + ?Sized>(
    value_encoder: &E,
    key_encoder: &Child,
    key_form: &MapKeyForm,
    py: Python<'py>,
    parser: &mut Parser<'_>,
    ctx: &Context,
) -> SerdeResult<Bound<'py, PyAny>> {
    let plain = matches!(key_form, MapKeyForm::PlainStr);
    if !plain && parser.has_value_map_keys() {
        return dict_load_format_value_keys(value_encoder, key_encoder, py, parser, ctx);
    }
    // Materializing the key ends its borrow of the parser buffer and then
    // serves both the error path and the insert.
    let (mut key_opt, len_hint) = parser.enter_map_known_sized()?;
    let result_dict = match len_hint {
        Some(len) => create_py_dict_known_size(py, len)?,
        None => PyDict::new(py),
    };
    while let Some(k) = key_opt {
        let py_key = create_py_string(py, k)?;
        let key_any = py_key.as_any();
        // `validated_key` keeps a non-plain key alive past the insert.
        let validated_key;
        // Attach closures only borrow `py_key`: it backs `key_ptr` until the insert.
        let key_ptr = if plain {
            key_any.as_ptr()
        } else {
            validated_key =
                load_map_key(key_encoder, key_form, k, key_any, ctx).map_err(|mut e| {
                    e.push_key(key_any);
                    e
                })?;
            validated_key.as_ptr()
        };
        let py_value = value_encoder
            .load_format(py, parser, ctx)
            .map_err(|mut e| {
                e.push_key(key_any);
                e
            })?;
        py_dict_set_item(&result_dict, key_ptr, py_value)?;
        key_opt = parser.next_key()?;
    }
    Ok(result_dict.into_any())
}

/// MessagePack map with keys loaded as values: each key is read as the scalar it is, then
/// loaded like a dict-path key, so any key type round-trips and errors name the key as sent.
fn dict_load_format_value_keys<'py, E: Encoder + ?Sized>(
    value_encoder: &E,
    key_encoder: &Child,
    py: Python<'py>,
    parser: &mut Parser<'_>,
    ctx: &Context,
) -> SerdeResult<Bound<'py, PyAny>> {
    let (mut has_entry, len) = parser.enter_map_value_keys()?;
    let result_dict = create_py_dict_known_size(py, len)?;
    while has_entry {
        let raw_key = parse_map_key_any(py, parser, ctx)?;
        let key = key_encoder.load(&raw_key, ctx).map_err(|mut e| {
            e.push_key(&raw_key);
            e
        })?;
        let value = value_encoder
            .load_format(py, parser, ctx)
            .map_err(|mut e| {
                e.push_key(&raw_key);
                e
            })?;
        py_dict_set_item(&result_dict, key.as_ptr(), value)?;
        has_entry = parser.next_map_value_key()?;
    }
    Ok(result_dict.into_any())
}

/// A typed dict key as a map key. JSON has no form for a `None` key that reads back: `"None"`
/// would load as that string.
#[inline(always)]
fn write_typed_map_key(key: &Bound<'_, PyAny>, writer: &mut Writer) -> SerdeResult<()> {
    if let Ok(s) = key.cast::<PyString>() {
        writer.map_key(s.to_str()?);
        return Ok(());
    }
    if key.is_none() && !writer.has_value_map_keys() {
        return Err(none_json_key_err());
    }
    write_non_str_map_key(key, writer)
}

#[cold]
fn none_json_key_err() -> SerdeError {
    SchemaError::deferred(Message::Text(
        "a None dict key cannot be written as a JSON key".to_owned(),
    ))
    .into()
}

/// A JSON key read back as the key type, see [`MapKeyForm`]: `key_encoder.load` runs once.
fn load_map_key<'py>(
    key_encoder: &Child,
    form: &MapKeyForm,
    key: &str,
    py_key: &Bound<'py, PyAny>,
    ctx: &Context,
) -> SerdeResult<Bound<'py, PyAny>> {
    let py = py_key.py();
    let raw = match form {
        MapKeyForm::PlainStr | MapKeyForm::Str => None,
        MapKeyForm::Int => parse_int_key(py, key)?,
        MapKeyForm::Float => key
            .parse::<f64>()
            .ok()
            .map(|v| PyFloat::new(py, v).into_any()),
        MapKeyForm::Bool => match key {
            "true" => Some(PyBool::new(py, true).to_owned().into_any()),
            "false" => Some(PyBool::new(py, false).to_owned().into_any()),
            _ => None,
        },
        MapKeyForm::Members(spellings) => spellings.get(key).map(|v| v.bind(py).clone()),
        MapKeyForm::JsonAmbiguous => return Err(ambiguous_json_key_err()),
    };
    key_encoder.load(raw.as_ref().unwrap_or(py_key), ctx)
}

/// Whether `key` is an int as `str(int)` writes it: `-?(0|[1-9][0-9]*)`, nothing else Python's
/// `int()` would take (`+1`, `01`, `1_000`, spaces).
fn is_canonical_int(key: &str) -> bool {
    match key.strip_prefix('-').unwrap_or(key).as_bytes() {
        [] => false,
        [b'0'] => true,
        [first, rest @ ..] => (b'1'..=b'9').contains(first) && rest.iter().all(u8::is_ascii_digit),
    }
}

fn parse_int_key<'py>(py: Python<'py>, key: &str) -> PyResult<Option<Bound<'py, PyAny>>> {
    if !is_canonical_int(key) {
        return Ok(None);
    }
    if let Ok(v) = key.parse::<i64>() {
        return Ok(Some(v.into_pyobject(py)?.into_any()));
    }
    // Past i64: let Python build the big int. Past its digit limit (`int_max_str_digits`) it
    // raises ValueError: no int we can read, which the string fallback then reports.
    match py.get_type::<PyInt>().call1((key,)) {
        Ok(v) => Ok(Some(v)),
        Err(e) if e.is_instance_of::<pyo3::exceptions::PyValueError>(py) => Ok(None),
        Err(e) => Err(e),
    }
}

#[inline(never)]
fn array_dump_items<'a, E: Encoder + ?Sized>(
    e: &E,
    list: &Bound<'a, PyList>,
    result: &Bound<'a, PyList>,
    size: usize,
    ctx: &Context,
) -> SerdeResult<()> {
    for index in 0..size {
        let item = py_list_get_item(list, index)?;
        let val = e.dump(&item, ctx)?;
        py_list_set_item(result, index, val);
    }
    Ok(())
}

#[inline(never)]
fn array_load_items<'a, E: Encoder + ?Sized>(
    e: &E,
    list: &Bound<'a, PyList>,
    result: &Bound<'a, PyList>,
    size: usize,
    ctx: &Context,
) -> SerdeResult<()> {
    for index in 0..size {
        let item = py_list_get_item(list, index)?;
        let val = e.load(&item, ctx).map_err(|mut err| {
            err.push_index(index);
            err
        })?;
        py_list_set_item(result, index, val);
    }
    Ok(())
}

#[inline(never)]
fn array_dump_format_items<E: Encoder + ?Sized>(
    e: &E,
    list: &Bound<'_, PyList>,
    size: usize,
    writer: &mut Writer,
    ctx: &Context,
) -> SerdeResult<()> {
    for index in 0..size {
        let item = py_list_get_item(list, index)?;
        e.dump_format(&item, writer, ctx)?;
        writer.item_end();
    }
    Ok(())
}

#[inline(never)]
fn array_load_format_items<'py, E: Encoder + ?Sized>(
    e: &E,
    items: &mut Vec<Bound<'py, PyAny>>,
    py: Python<'py>,
    parser: &mut Parser<'_>,
    ctx: &Context,
) -> SerdeResult<()> {
    // One allocation instead of the regrowth ladder; empty arrays never
    // reach here and stay allocation-free. A format that states its length
    // (MessagePack) sizes this exactly — 8 is the guess for one that doesn't.
    items.reserve(parser.container_len_hint().unwrap_or(8));
    loop {
        let index = items.len();
        items.push(e.load_format(py, parser, ctx).map_err(|mut err| {
            err.push_index(index);
            err
        })?);
        if !parser.next_array_item()? {
            break;
        }
    }
    Ok(())
}

#[derive(Debug, Clone)]
pub struct ArrayEncoder {
    pub(crate) encoder: Child,
}

impl Encoder for ArrayEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        let Ok(list) = value.cast::<PyList>() else {
            return Ok(false);
        };
        let _guard = m.enter_depth(ctx)?;
        for i in 0..list.len() {
            // Bounds-checked: a property read further down may shrink the list (#345).
            let item = py_list_get_item(list, i)?;
            if !self.encoder.dump_matches(&item, ctx, m)? {
                return Ok(false);
            }
        }
        Ok(true)
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let _guard = ctx.enter_depth()?;
        if let Ok(list) = value.cast::<PyList>() {
            let size = list.len();
            let result = create_py_list(value.py(), size)?;

            with_child!(&self.encoder, e => array_dump_items(e, list, &result, size, ctx))?;

            Ok(result.into_any())
        } else {
            invalid_type_dump!("list", value)
        }
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let _guard = ctx.enter_depth()?;
        if let Ok(val) = value.cast::<PyList>() {
            let size = val.len();
            let result = create_py_list(value.py(), size)?;

            with_child!(&self.encoder, e => array_load_items(
                e,
                val,
                &result,
                size,
                ctx,
            ))?;
            Ok(result.into_any())
        } else {
            invalid_type!("list", value)
        }
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        let _guard = ctx.enter_depth()?;
        if let Ok(list) = value.cast::<PyList>() {
            // One size for the header and the loop: the list may be resized meanwhile.
            let size = list.len();
            writer.begin_array(Len::Exact(size));
            with_child!(&self.encoder, e => array_dump_format_items(e, list, size, writer, ctx))?;
            writer.end_array();
            Ok(())
        } else {
            invalid_type_dump!("list", value)
        }
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        let _guard = ctx.enter_depth()?;
        if parser.peek()? != Kind::Array {
            return Err(wrong_type_at_cursor(parser, "list"));
        }
        // Measured: `PyList::empty` + `append` instead of this Vec costs ~7% Ir on a 1000-element `list[int]` load; see PR #272.
        let mut items: Vec<Bound<'py, PyAny>> = Vec::new();
        if parser.enter_array_known()? {
            with_child!(&self.encoder, e => array_load_format_items(
                e,
                &mut items,
                py,
                parser,
                ctx,
            ))?;
        }
        Ok(PyList::new(py, items)?.into_any())
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Array)
    }

    fn is_sequence(&self) -> bool {
        true
    }
}

// Tuple twins of `array_dump_items` / `array_dump_format_items`, out of line for the same reason.
#[inline(never)]
fn tuple_dump_items<'a, E: Encoder + ?Sized>(
    e: &E,
    tuple: &Bound<'a, PyTuple>,
    result: &Bound<'a, PyList>,
    ctx: &Context,
) -> SerdeResult<()> {
    for (index, item) in tuple.iter_borrowed().enumerate() {
        py_list_set_item(result, index, e.dump(&item, ctx)?);
    }
    Ok(())
}

#[inline(never)]
fn tuple_dump_format_items<E: Encoder + ?Sized>(
    e: &E,
    tuple: &Bound<'_, PyTuple>,
    writer: &mut Writer,
    ctx: &Context,
) -> SerdeResult<()> {
    for item in tuple.iter_borrowed() {
        e.dump_format(&item, writer, ctx)?;
        writer.item_end();
    }
    Ok(())
}

/// `Sequence[T]`: a list goes to the list encoder untouched; a tuple is walked in place
/// (immutable, so borrowing its items is safe without the GIL too); any other non-string
/// sequence is copied into a list once, so the length written up front (MessagePack) holds.
#[derive(Debug, Clone)]
pub struct AnySequenceEncoder {
    pub(crate) inner: ArrayEncoder,
}

impl AnySequenceEncoder {
    #[inline(never)]
    fn to_list<'py>(value: &Bound<'py, PyAny>) -> SerdeResult<Bound<'py, PyList>> {
        match copy_sequence_to_list(value) {
            Some(list) => Ok(list?),
            None => Err(invalid_type_dump_err("sequence", value)),
        }
    }
}

/// `None` unless `value` is a non-string sequence.
fn copy_sequence_to_list<'py>(value: &Bound<'py, PyAny>) -> Option<PyResult<Bound<'py, PyList>>> {
    // `str` and bytes are Sequences too, but spreading one into items is a bug, not intent
    // (pydantic rejects them as well).
    if value.is_instance_of::<PyString>()
        || value.is_instance_of::<PyBytes>()
        || value.is_instance_of::<PyByteArray>()
        || value.is_instance_of::<PyMemoryView>()
    {
        return None;
    }
    value.cast::<PySequence>().ok().map(|seq| seq.to_list())
}

impl Encoder for AnySequenceEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        if value.is_instance_of::<PyList>() {
            return self.inner.dump_matches(value, ctx, m);
        }
        if let Ok(tuple) = value.cast::<PyTuple>() {
            let _guard = m.enter_depth(ctx)?;
            for item in tuple.iter() {
                if !self.inner.encoder.dump_matches(&item, ctx, m)? {
                    return Ok(false);
                }
            }
            return Ok(true);
        }
        match Self::to_list(value) {
            Ok(list) => self.inner.dump_matches(list.as_any(), ctx, m),
            Err(SerdeError::Schema(_)) => Ok(false),
            Err(e) => Err(e.into()),
        }
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if value.is_instance_of::<PyList>() {
            return self.inner.dump(value, ctx);
        }
        if let Ok(tuple) = value.cast::<PyTuple>() {
            let _guard = ctx.enter_depth()?;
            let result = create_py_list(value.py(), tuple.len())?;
            with_child!(&self.inner.encoder, e => tuple_dump_items(e, tuple, &result, ctx))?;
            return Ok(result.into_any());
        }
        self.inner.dump(Self::to_list(value)?.as_any(), ctx)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        self.inner.load(value, ctx)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        if value.is_instance_of::<PyList>() {
            return self.inner.dump_format(value, writer, ctx);
        }
        if let Ok(tuple) = value.cast::<PyTuple>() {
            let _guard = ctx.enter_depth()?;
            writer.begin_array(Len::Exact(tuple.len()));
            with_child!(&self.inner.encoder, e => tuple_dump_format_items(e, tuple, writer, ctx))?;
            writer.end_array();
            return Ok(());
        }
        self.inner
            .dump_format(Self::to_list(value)?.as_any(), writer, ctx)
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        self.inner.load_format(py, parser, ctx)
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        self.inner.accepts_kind(kind)
    }

    #[inline]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        self.inner.dump_accepts(value)
    }

    fn as_container_encoder(&self) -> Option<&dyn ContainerEncoder> {
        self.inner.as_container_encoder()
    }

    fn is_sequence(&self) -> bool {
        self.inner.is_sequence()
    }
}

/// `Mapping[K, V]`: a dict (or subclass) goes to the dict encoder untouched; any other
/// mapping is copied into a dict once, so the length written up front (MessagePack) holds.
#[derive(Debug, Clone)]
pub struct AnyMappingEncoder {
    pub(crate) inner: DictionaryEncoder,
}

impl AnyMappingEncoder {
    #[inline(never)]
    fn to_dict<'py>(value: &Bound<'py, PyAny>) -> SerdeResult<Bound<'py, PyDict>> {
        // `MappingProxyType.copy()` copies a wrapped dict in C: ~10x cheaper than `update`, which
        // goes through the proxy's `keys()` / `__getitem__`. A proxy over another mapping falls through.
        if let Ok(proxy) = value.cast::<PyMappingProxy>() {
            match proxy.call_method0(intern!(value.py(), "copy")) {
                Ok(copied) => {
                    if let Ok(dict) = copied.cast_into::<PyDict>() {
                        return Ok(dict);
                    }
                }
                Err(err) if err.is_instance_of::<PyAttributeError>(value.py()) => {}
                Err(err) => return Err(err.into()),
            }
        }
        match value.cast::<PyMapping>() {
            Ok(mapping) => {
                let dict = PyDict::new(value.py());
                dict.update(mapping)?;
                Ok(dict)
            }
            Err(_) => Err(invalid_type_dump_err("mapping", value)),
        }
    }
}

impl Encoder for AnyMappingEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        if value.is_instance_of::<PyDict>() {
            return self.inner.dump_matches(value, ctx, m);
        }
        match Self::to_dict(value) {
            Ok(dict) => self.inner.dump_matches(dict.as_any(), ctx, m),
            Err(SerdeError::Schema(_)) => Ok(false),
            Err(e) => Err(e.into()),
        }
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if value.is_instance_of::<PyDict>() {
            return self.inner.dump(value, ctx);
        }
        self.inner.dump(Self::to_dict(value)?.as_any(), ctx)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        self.inner.load(value, ctx)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        if value.is_instance_of::<PyDict>() {
            return self.inner.dump_format(value, writer, ctx);
        }
        self.inner
            .dump_format(Self::to_dict(value)?.as_any(), writer, ctx)
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        self.inner.load_format(py, parser, ctx)
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        self.inner.accepts_kind(kind)
    }

    #[inline]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        self.inner.dump_accepts(value)
    }

    fn as_container_encoder(&self) -> Option<&dyn ContainerEncoder> {
        self.inner.as_container_encoder()
    }

    fn is_sequence(&self) -> bool {
        self.inner.is_sequence()
    }
}

/// Routing decision for one streamed object key, computed while the borrowed
/// `&str` is alive so the key is never copied to a `String`.
#[derive(Clone, Copy)]
enum Route {
    /// Key maps to `self.fields[idx]`.
    Field(usize),
    /// Unknown key — skip its value.
    Skip,
    /// End of object.
    End,
}

/// `expect` is the field following the one just filled: documents usually list
/// keys in schema order, so the common case is one string compare, not a hash
/// lookup; a miss falls through to the map.
#[inline]
fn resolve_route(
    fields: &[Field],
    routing: &FxHashMap<String, usize>,
    key: Option<&str>,
    expect: usize,
) -> Route {
    match key {
        Some(k) => {
            if let Some(field) = fields.get(expect) {
                if field.dict_key_rs == k {
                    return Route::Field(expect);
                }
            }
            match routing.get(k) {
                Some(&idx) => Route::Field(idx),
                None => Route::Skip,
            }
        }
        None => Route::End,
    }
}

/// Per-object "field seen" bitset, inline on the stack (<= 64 fields => one word).
struct SeenSet(SmallVec<[u64; 1]>);

impl SeenSet {
    #[inline(always)]
    fn new(field_count: usize) -> Self {
        SeenSet(smallvec![0u64; field_count.div_ceil(64)])
    }

    #[inline(always)]
    fn mark(&mut self, idx: usize) {
        self.0[idx >> 6] |= 1u64 << (idx & 63);
    }

    #[inline(always)]
    fn contains(&self, idx: usize) -> bool {
        self.0[idx >> 6] & (1u64 << (idx & 63)) != 0
    }
}

/// Shared by `EntityEncoder` (-> class instance) and `TypedDictEncoder` (->
/// dict): identical load/dump algorithm, only the "sink" differs. Sink hooks
/// are `#[inline(always)]` so each monomorphization is as if hand-written.
trait StreamingObject: Encoder {
    /// Schema type-mismatch label ("object" / "dict").
    const TYPE_NAME: &'static str;

    fn fields(&self) -> &[Field];
    fn format_routing(&self) -> &FxHashMap<String, usize>;
    fn used_keys(&self) -> &Py<PySet>;
    fn has_flatten(&self) -> bool;
    fn dump_via_dict(&self) -> bool;
    fn omit_none(&self) -> bool;
    /// `Exact` when every field always emits exactly one entry (no omit_none
    /// rollbacks, no skipped optional keys), else `AtMost` the field count.
    fn dump_len_hint(&self) -> Len;

    // --- load sink: container typed per encoder, so `set` needs no re-cast;
    // `finish` erases it to `Bound<PyAny>` once. ---
    type Target<'py>
    where
        Self: 'py;
    fn create<'py>(&self, py: Python<'py>) -> SerdeResult<Self::Target<'py>>;
    fn set<'py>(
        &self,
        target: &Self::Target<'py>,
        field: &Field,
        val: Bound<'py, PyAny>,
    ) -> SerdeResult<()>;
    fn finish<'py>(target: Self::Target<'py>) -> Bound<'py, PyAny>;

    // --- dump source (type-erased; each impl narrows internally) ---
    /// Validate `value` before the field loop (TypedDict: must be a dict; Entity:
    /// no-op — missing attrs error per field).
    fn check_dump_source(&self, value: &Bound<'_, PyAny>) -> SerdeResult<()>;
    /// Fetch a field's value for dumping; `None` -> skip the field (no key).
    fn fetch<'py>(
        &self,
        value: &Bound<'py, PyAny>,
        field: &Field,
    ) -> SerdeResult<Option<Bound<'py, PyAny>>>;
}

/// Stream an object into `S`'s target, avoiding the dict-path's intermediate PyDict.
fn load_object_streaming<'py, S: StreamingObject + 'py>(
    enc: &S,
    py: Python<'py>,
    parser: &mut Parser<'_>,
    ctx: &Context,
) -> SerdeResult<Bound<'py, PyAny>> {
    let _guard = ctx.enter_depth()?;
    if parser.peek()? != Kind::Map {
        return Err(wrong_type_at_cursor(parser, S::TYPE_NAME));
    }
    let target = enc.create(py)?;
    let fields = enc.fields();
    let mut seen = SeenSet::new(fields.len());
    if enc.has_flatten() {
        let unknowns = PyDict::new(py);
        let mut key = parser.enter_map_known()?;
        while let Some(k) = key {
            match enc.format_routing().get(k) {
                Some(&idx) => {
                    let field = &fields[idx];
                    let val = field
                        .encoder
                        .load_format(py, parser, ctx)
                        .map_err(|mut e| {
                            e.push_key(field.dict_key.bind(py).as_any());
                            e
                        })?;
                    enc.set(&target, field, val)?;
                    seen.mark(idx);
                }
                None => {
                    // Unknown key -> a flatten field's: materialize only this value.
                    let py_key = create_py_string(py, k)?;
                    let v = parse_any(py, parser, ctx)?;
                    unknowns.set_item(py_key, v)?;
                }
            }
            key = parser.next_key()?;
        }
        for (idx, field) in fields.iter().enumerate() {
            let val = if field.is_flattened {
                field.load_value(&unknowns, ctx, enc.used_keys())?
            } else if !seen.contains(idx) {
                field.get_default(py)?
            } else {
                continue; // already set from the stream
            };
            enc.set(&target, field, val)?;
        }
    } else {
        let mut expect = 0;
        let mut route = resolve_route(
            fields,
            enc.format_routing(),
            parser.enter_map_known()?,
            expect,
        );
        loop {
            match route {
                Route::End => break,
                Route::Field(idx) => {
                    let field = &fields[idx];
                    let val = field
                        .encoder
                        .load_format(py, parser, ctx)
                        .map_err(|mut e| {
                            e.push_key(field.dict_key.bind(py).as_any());
                            e
                        })?;
                    enc.set(&target, field, val)?;
                    seen.mark(idx);
                    expect = idx + 1;
                }
                Route::Skip => parser.skip_value()?,
            }
            route = resolve_route(fields, enc.format_routing(), parser.next_key()?, expect);
        }
        for (idx, field) in fields.iter().enumerate() {
            if !seen.contains(idx) {
                let val = field.get_default(py)?;
                enc.set(&target, field, val)?;
            }
        }
    }
    Ok(S::finish(target))
}

/// Stream an object to the writer, avoiding the dict-path's intermediate PyDict.
/// Flatten objects and duplicate wire keys keep parity via the bridge (materialize + `write_any`).
fn dump_object_streaming<S: StreamingObject>(
    enc: &S,
    value: &Bound<'_, PyAny>,
    writer: &mut Writer,
    ctx: &Context,
) -> SerdeResult<()> {
    if enc.dump_via_dict() {
        let dumped = enc.dump(value, ctx)?;
        return write_any(&dumped, writer, ctx);
    }
    let _guard = ctx.enter_depth()?;
    enc.check_dump_source(value)?;
    writer.begin_map(enc.dump_len_hint());
    for field in enc.fields() {
        let Some(field_val) = enc.fetch(value, field)? else {
            continue;
        };
        // Mirror the dict-path write condition: only optional fields under
        // omit_none need the dumped value first.
        if !field.required && enc.omit_none() {
            dump_field_unless_null(writer, &field.dump_key, &field.encoder, &field_val, ctx)?;
        } else {
            writer.map_key_encoded(&field.dump_key);
            field.encoder.dump_format(&field_val, writer, ctx)?;
            writer.item_end();
        }
    }
    writer.end_map();
    Ok(())
}

/// The dict-path (non-codec) object load, reusing the same `StreamingObject` sinks.
fn load_dict_path<'a, S: StreamingObject + 'a>(
    enc: &S,
    value: &Bound<'a, PyAny>,
    ctx: &Context,
) -> SerdeResult<Bound<'a, PyAny>> {
    let _guard = ctx.enter_depth()?;
    let Ok(dict) = value.cast::<PyDict>() else {
        return Err(invalid_type_err(S::TYPE_NAME, value));
    };
    let target = enc.create(value.py())?;
    for field in enc.fields() {
        let val = field.load_value(dict, ctx, enc.used_keys())?;
        enc.set(&target, field, val)?;
    }
    Ok(S::finish(target))
}

#[derive(Debug, Clone)]
pub struct EntityEncoder {
    pub(crate) cls: Py<PyType>,
    pub(crate) omit_none: bool,
    pub(crate) is_frozen: bool,
    pub(crate) fields: Vec<Field>,
    pub(crate) used_keys: Py<PySet>,
    /// JSON key -> field index (non-flatten only); used by the streaming load path.
    pub(crate) format_routing: FxHashMap<String, usize>,
    /// Cached `any(is_flattened)` so the format hot paths don't rescan per call.
    pub(crate) has_flatten: bool,
    /// Codec dump goes through the dict path: flatten, or two fields on one wire key, which
    /// the dict collapses (last wins) and a streamed map would write twice.
    pub(crate) dump_via_dict: bool,
    /// Every dump emits exactly `fields.len()` entries (no omit_none on optional
    /// fields), so sized formats can write an exact map header.
    pub(crate) dump_sized: bool,
    /// `tp_version_tag` the fields' `slot_offset`s were last verified against;
    /// 0 once the class stops qualifying. Shared between clones of this encoder
    /// so one re-validation serves all of them. See `python::slots`.
    pub(crate) slot_version: Arc<AtomicU32>,
}

#[derive(Debug, Clone)]
pub struct Field {
    pub(crate) name: Py<PyString>,
    pub(crate) dict_key: Py<PyString>,
    pub(crate) dict_key_rs: String,
    /// `dict_key_rs` pre-rendered for the streaming dump path (escaped once).
    pub(crate) dump_key: EncodedKey,
    pub(crate) encoder: Child,
    pub(crate) required: bool,
    pub(crate) default: Option<Py<PyAny>>,
    pub(crate) default_factory: Option<Py<PyAny>>,
    pub(crate) is_flattened: bool,
    pub(crate) is_dict_flatten: bool,
    /// Byte offset of this field's `__slots__` member, when the owning entity's
    /// layout was verified by `python::slots::resolve`. `None` keeps the
    /// descriptor path (TypedDict fields are always `None`).
    pub(crate) slot_offset: Option<pyo3_ffi::Py_ssize_t>,
}

impl Field {
    pub(crate) fn get_default<'a>(&self, py: Python<'a>) -> SerdeResult<Bound<'a, PyAny>> {
        match (&self.default, &self.default_factory) {
            (Some(val), _) => Ok(val.bind(py).clone()),
            (_, Some(factory)) => Ok(factory.bind(py).call0()?),
            (None, _) => Err(missing_required_property(self.dict_key.bind(py))),
        }
    }

    // Forced: PGO left this out of line in the per-field dict-path loop, a measured Ir regression.
    #[inline(always)]
    pub(crate) fn load_value<'a>(
        &self,
        val: &Bound<'a, PyDict>,
        ctx: &Context,
        used_keys: &Py<PySet>,
    ) -> SerdeResult<Bound<'a, PyAny>> {
        if self.is_flattened {
            if self.is_dict_flatten {
                let remaining_dict = create_remaining_dict(val, used_keys)?;
                self.encoder.load(&remaining_dict, ctx)
            } else {
                self.encoder.load(val, ctx)
            }
        } else {
            match val.get_item(&self.dict_key)? {
                Some(field_val) => self.encoder.load(&field_val, ctx).map_err(|mut e| {
                    e.push_key(self.dict_key.bind(val.py()).as_any());
                    e
                }),
                None => self.get_default(val.py()),
            }
        }
    }
}

impl EntityEncoder {
    /// Whether the verified slot layout still describes the class.
    ///
    /// The class stays mutable after the serializer is built: replacing a field
    /// with a `property`, or installing a `__setattr__`, must send every field
    /// back to the descriptor path. CPython bumps `tp_version_tag` on any such
    /// change, so one comparison per access is enough to notice.
    #[inline(always)]
    fn slots_usable(&self, py: Python<'_>) -> bool {
        let expected = self.slot_version.load(AtomicOrdering::Relaxed);
        if expected == 0 {
            return false; // the class never qualified, or stopped qualifying
        }
        let current = unsafe { type_version(self.cls.bind(py).as_type_ptr()) };
        expected == current || self.revalidate_slots(py, current)
    }

    /// The class changed since its layout was verified. Re-verify once: a
    /// one-off mutation (`copyreg` caching `__slotnames__` on the first pickle,
    /// say) leaves the offsets intact and only the version needs refreshing,
    /// while a real change to the attribute protocol retires the fast path.
    #[cold]
    #[inline(never)]
    fn revalidate_slots(&self, py: Python<'_>, current: c_uint) -> bool {
        let Ok(cls) = self.cls.bind(py).cast::<PyType>() else {
            self.slot_version.store(0, AtomicOrdering::Relaxed);
            return false;
        };
        let names: Vec<&Py<PyString>> = self.fields.iter().map(|f| &f.name).collect();
        let same_layout = slots_resolve(cls, &names, self.is_frozen).is_some_and(|layout| {
            self.fields
                .iter()
                .zip(layout.offsets.iter())
                .all(|(field, offset)| field.slot_offset == Some(*offset))
        });
        // `current` was read before re-resolving, so adopting it can only ever
        // under-claim: a mutation racing with this check leaves a stale value
        // that the next call notices.
        self.slot_version.store(
            if same_layout { current } else { 0 },
            AtomicOrdering::Relaxed,
        );
        same_layout
    }

    /// Set a field on the instance; frozen entities disallow the fast unchecked setattr.
    #[inline(always)]
    fn set_field(
        &self,
        obj: &Bound<'_, PyAny>,
        field: &Field,
        val: Bound<'_, PyAny>,
    ) -> SerdeResult<()> {
        if let Some(offset) = field.slot_offset {
            if self.slots_usable(obj.py()) {
                // Safety: every caller passes an instance this encoder just
                // built with `create_instance(self.cls)`, the offset was
                // verified against a probe of that same class, and the version
                // check above says the class has not changed since.
                unsafe { store_slot(obj.as_ptr(), offset, val) };
                return Ok(());
            }
        }
        if self.is_frozen {
            generic_set_attr(obj, field.name.as_ptr(), val)?;
        } else {
            set_attr_unchecked(obj, field.name.as_ptr(), val)?;
        }
        Ok(())
    }

    /// Read a field for dumping, skipping the descriptor where the layout allows.
    ///
    /// Restricted to exact instances of `cls`: a subclass may shadow the
    /// attribute with its own descriptor, and an unrelated object — which
    /// untagged-union probing feeds in on purpose — must still raise
    /// `AttributeError` rather than have its memory read at this offset.
    ///
    /// Free-threaded builds always take the descriptor path, as does a class
    /// that has been modified since its layout was verified.
    #[inline(always)]
    fn read_field<'py>(
        &self,
        value: &Bound<'py, PyAny>,
        field: &Field,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if let Some(offset) = field.slot_offset {
            let py = value.py();
            if std::ptr::eq(
                unsafe { pyo3::ffi::Py_TYPE(value.as_ptr()) },
                self.cls.bind(py).as_type_ptr(),
            ) && self.slots_usable(py)
            {
                // A null slot means the attribute was never assigned; fall
                // through so the descriptor raises the proper AttributeError.
                if let Some(val) = unsafe { read_slot(py, value.as_ptr(), offset) } {
                    return Ok(val);
                }
            }
        }
        match value.getattr(&field.name) {
            Ok(v) => Ok(v),
            // Missing attr means `value` isn't this entity's shape: surface a Schema
            // mismatch (not AttributeError) so an untagged union skips on, keeping
            // the original as `cause` since it may come from a user property.
            Err(e) if e.is_instance_of::<PyAttributeError>(value.py()) => {
                // `cls.__name__` is read only if this error is rendered.
                Err(invalid_type_dump_err_with_cause(
                    self.cls.clone_ref(value.py()),
                    value,
                    e,
                ))
            }
            Err(e) => Err(e.into()),
        }
    }
}

impl Encoder for EntityEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        if m.entity_class && !self.dump_accepts(value) {
            return Ok(false);
        }
        m.at_slot(self as *const Self as usize, value, ctx, || {
            let _guard = m.enter_depth(ctx)?;
            for field in &self.fields {
                let field_val = match self.read_field(value, field) {
                    Ok(v) => v,
                    Err(SerdeError::Schema(_)) => return Ok(false),
                    Err(e) => return Err(e.into()),
                };
                if !field.encoder.dump_matches(&field_val, ctx, m)? {
                    return Ok(false);
                }
            }
            Ok(true)
        })
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let _guard = ctx.enter_depth()?;
        let dict = create_py_dict_known_size(value.py(), self.fields.len())?;
        for field in &self.fields {
            let field_val = self.read_field(value, field)?;
            let dump_result = field.encoder.dump(&field_val, ctx)?;
            if field.required || !self.omit_none || !dump_result.is_none() {
                if field.is_flattened {
                    let mapping = dump_result
                        .cast::<pyo3::types::PyMapping>()
                        .map_err(PyErr::from)?;
                    dict.update(mapping)?;
                } else {
                    py_dict_set_item(&dict, field.dict_key.as_ptr(), dump_result)?;
                }
            }
        }
        Ok(dict.into_any())
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        load_dict_path(self, value, ctx)
    }

    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        dump_object_streaming(self, value, writer, ctx)
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        load_object_streaming(self, py, parser, ctx)
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Map)
    }

    // Duck typing is not enough here: an entity with no fields reads no attributes and
    // would take any value, `None` included (#321).
    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        let cls = self.cls.bind(value.py());
        std::ptr::eq(
            unsafe { pyo3::ffi::Py_TYPE(value.as_ptr()) },
            cls.as_type_ptr(),
        ) || value.is_instance(cls).unwrap_or(true)
    }

    fn as_container_encoder(&self) -> Option<&dyn ContainerEncoder> {
        Some(self)
    }
}

impl StreamingObject for EntityEncoder {
    type Target<'py> = Bound<'py, PyAny>;
    const TYPE_NAME: &'static str = "object";

    #[inline(always)]
    fn fields(&self) -> &[Field] {
        &self.fields
    }
    #[inline(always)]
    fn format_routing(&self) -> &FxHashMap<String, usize> {
        &self.format_routing
    }
    #[inline(always)]
    fn used_keys(&self) -> &Py<PySet> {
        &self.used_keys
    }
    #[inline(always)]
    fn has_flatten(&self) -> bool {
        self.has_flatten
    }
    #[inline(always)]
    fn dump_via_dict(&self) -> bool {
        self.dump_via_dict
    }
    #[inline(always)]
    fn omit_none(&self) -> bool {
        self.omit_none
    }
    #[inline(always)]
    fn dump_len_hint(&self) -> Len {
        if self.dump_sized {
            Len::Exact(self.fields.len())
        } else {
            Len::AtMost(self.fields.len())
        }
    }

    #[inline(always)]
    fn create<'py>(&self, py: Python<'py>) -> SerdeResult<Self::Target<'py>> {
        Ok(create_instance(self.cls.bind(py))?)
    }
    #[inline(always)]
    fn set<'py>(
        &self,
        target: &Self::Target<'py>,
        field: &Field,
        val: Bound<'py, PyAny>,
    ) -> SerdeResult<()> {
        self.set_field(target, field, val)
    }
    #[inline(always)]
    fn finish<'py>(target: Self::Target<'py>) -> Bound<'py, PyAny> {
        target
    }

    #[inline(always)]
    fn check_dump_source(&self, _value: &Bound<'_, PyAny>) -> SerdeResult<()> {
        // Any object works — a missing attribute surfaces per field in `fetch`.
        Ok(())
    }
    #[inline(always)]
    fn fetch<'py>(
        &self,
        value: &Bound<'py, PyAny>,
        field: &Field,
    ) -> SerdeResult<Option<Bound<'py, PyAny>>> {
        self.read_field(value, field).map(Some)
    }
}

fn create_remaining_dict<'a>(
    val: &Bound<'a, PyDict>,
    used_keys: &Py<PySet>,
) -> PyResult<Bound<'a, PyDict>> {
    let used_keys_set = used_keys.bind(val.py());
    let len = val.len().saturating_sub(used_keys_set.len());
    let remaining_dict = create_py_dict_known_size(val.py(), len)?;
    for (k, v) in val.iter() {
        if !used_keys_set.contains(&k)? {
            remaining_dict.set_item(k, v)?;
        }
    }
    Ok(remaining_dict)
}

fn get_fields_query(fields: &[Field]) -> QueryFields<'_> {
    QueryFields::Object(
        fields
            .iter()
            .map(|f| EncoderField {
                name: &f.dict_key,
                is_sequence: f.encoder.is_sequence(),
            })
            .collect(),
    )
}

impl ContainerEncoder for EntityEncoder {
    fn get_fields(&self) -> QueryFields<'_> {
        get_fields_query(&self.fields)
    }
}

#[derive(Debug, Clone)]
pub struct TypedDictEncoder {
    pub(crate) omit_none: bool,
    pub(crate) fields: Vec<Field>,
    pub(crate) used_keys: Py<PySet>,
    /// JSON key -> field index (non-flatten only); used by the streaming load path.
    pub(crate) format_routing: FxHashMap<String, usize>,
    /// Cached `any(is_flattened)` so the format hot paths don't rescan per call.
    pub(crate) has_flatten: bool,
    /// Codec dump goes through the dict path: flatten, or two fields on one wire key, which
    /// the dict collapses (last wins) and a streamed map would write twice.
    pub(crate) dump_via_dict: bool,
    /// Every dump emits exactly `fields.len()` entries (all fields required, so
    /// no skipped optional keys and no omit_none rollbacks).
    pub(crate) dump_sized: bool,
}

/// A required key absent from the dumped dict means `value` isn't this `TypedDict`'s
/// shape: a Schema mismatch, so an untagged union tries the next member instead of
/// aborting the dump. Shared by the dict path (`dump`) and the streaming one (`fetch`).
#[cold]
fn missing_dict_key_err(py: Python<'_>, field: &Field) -> SerdeError {
    SchemaError::deferred(Message::MissingDictKey {
        name: field.name.clone_ref(py),
    })
    .into()
}

impl Encoder for TypedDictEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        let Ok(dict) = value.cast::<PyDict>() else {
            return Ok(false);
        };
        m.at_slot(self as *const Self as usize, value, ctx, || {
            let _guard = m.enter_depth(ctx)?;
            for field in &self.fields {
                match dict.get_item(&field.name) {
                    Ok(Some(v)) => {
                        if !field.encoder.dump_matches(&v, ctx, m)? {
                            return Ok(false);
                        }
                    }
                    _ if field.required => return Ok(false),
                    _ => {}
                }
            }
            Ok(true)
        })
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let _guard = ctx.enter_depth()?;
        let value = match value.cast::<PyDict>() {
            Ok(val) => val,
            _ => invalid_type_dump!("dict", value),
        };
        let dict = create_py_dict_known_size(value.py(), self.fields.len())?;
        for field in &self.fields {
            let field_val = match value.get_item(&field.name) {
                Ok(Some(val)) => val,
                _ => {
                    if field.required {
                        return Err(missing_dict_key_err(value.py(), field));
                    }
                    continue;
                }
            };
            let dump_result = field.encoder.dump(&field_val, ctx)?;
            if field.required || !self.omit_none || !dump_result.is_none() {
                if field.is_flattened {
                    let mapping = dump_result
                        .cast::<pyo3::types::PyMapping>()
                        .map_err(PyErr::from)?;
                    dict.update(mapping)?;
                } else {
                    py_dict_set_item(&dict, field.dict_key.as_ptr(), dump_result)?;
                }
            }
        }
        Ok(dict.into_any())
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        load_dict_path(self, value, ctx)
    }

    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        dump_object_streaming(self, value, writer, ctx)
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        load_object_streaming(self, py, parser, ctx)
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Map)
    }

    fn as_container_encoder(&self) -> Option<&dyn ContainerEncoder> {
        Some(self)
    }
}

impl StreamingObject for TypedDictEncoder {
    type Target<'py> = Bound<'py, PyDict>;
    const TYPE_NAME: &'static str = "dict";

    #[inline(always)]
    fn fields(&self) -> &[Field] {
        &self.fields
    }
    #[inline(always)]
    fn format_routing(&self) -> &FxHashMap<String, usize> {
        &self.format_routing
    }
    #[inline(always)]
    fn used_keys(&self) -> &Py<PySet> {
        &self.used_keys
    }
    #[inline(always)]
    fn has_flatten(&self) -> bool {
        self.has_flatten
    }
    #[inline(always)]
    fn dump_via_dict(&self) -> bool {
        self.dump_via_dict
    }
    #[inline(always)]
    fn omit_none(&self) -> bool {
        self.omit_none
    }
    #[inline(always)]
    fn dump_len_hint(&self) -> Len {
        if self.dump_sized {
            Len::Exact(self.fields.len())
        } else {
            Len::AtMost(self.fields.len())
        }
    }

    #[inline(always)]
    fn create<'py>(&self, py: Python<'py>) -> SerdeResult<Self::Target<'py>> {
        Ok(create_py_dict_known_size(py, self.fields.len())?)
    }
    #[inline(always)]
    fn set<'py>(
        &self,
        target: &Self::Target<'py>,
        field: &Field,
        val: Bound<'py, PyAny>,
    ) -> SerdeResult<()> {
        // `target` is already the concrete `PyDict` (typed GAT), so no re-cast.
        py_dict_set_item(target, field.name.as_ptr(), val)?;
        Ok(())
    }
    #[inline(always)]
    fn finish<'py>(target: Self::Target<'py>) -> Bound<'py, PyAny> {
        target.into_any()
    }

    #[inline(always)]
    fn check_dump_source(&self, value: &Bound<'_, PyAny>) -> SerdeResult<()> {
        match value.cast::<PyDict>() {
            Ok(_) => Ok(()),
            _ => Err(invalid_type_dump_err("dict", value)),
        }
    }
    #[inline(always)]
    fn fetch<'py>(
        &self,
        value: &Bound<'py, PyAny>,
        field: &Field,
    ) -> SerdeResult<Option<Bound<'py, PyAny>>> {
        // `check_dump_source` already verified `value` is a dict; recover it.
        let dict = value.cast::<PyDict>().map_err(PyErr::from)?;
        match dict.get_item(&field.name) {
            Ok(Some(val)) => Ok(Some(val)),
            _ => {
                if field.required {
                    Err(missing_dict_key_err(dict.py(), field))
                } else {
                    // Missing optional key: skip entirely (no key emitted).
                    Ok(None)
                }
            }
        }
    }
}

impl ContainerEncoder for TypedDictEncoder {
    fn get_fields(&self) -> QueryFields<'_> {
        get_fields_query(&self.fields)
    }
}

#[derive(Debug, Clone)]
pub struct UUIDEncoder {
    pub(crate) uuid_cls: Py<PyAny>,
}

impl Encoder for UUIDEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        Ok(value.str()?.into_any())
    }

    // `dump` stringifies anything: in a union, take only what `load` reads as a UUID (#333).
    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        value.is_instance_of::<PyString>() || is_subtype_of(value, self.uuid_cls.bind(value.py()))
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(val) = value.cast::<PyString>() {
            if Uuid::parse_str(val.to_str()?).is_ok() {
                if let Ok(result) = self.uuid_cls.bind(value.py()).call1((val,)) {
                    return Ok(result);
                }
            }
        }
        invalid_type!("uuid", value)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        if !self.dump_accepts(value) {
            invalid_type_dump!("uuid", value)
        }
        writer.write_str(value.str()?.to_str()?);
        Ok(())
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        _ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Str {
            let s = parser.take_str_known()?;
            if Uuid::parse_str(s).is_ok() {
                if let Ok(result) = self.uuid_cls.bind(py).call1((s,)) {
                    return Ok(result);
                }
            }
            return Err(wrong_type_err("uuid", s));
        }
        Err(wrong_type_at_cursor(parser, "uuid"))
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Str)
    }
}

#[derive(Debug, Clone)]
pub struct EnumEncoder {
    pub(crate) enum_items: Arc<str>,
    pub(crate) load_map: Py<PyDict>,
    pub(crate) dump_map: IntMap<usize, Py<PyAny>>,
    pub(crate) str_load_map: StrLoadMap,
}

impl Encoder for EnumEncoder {
    // `dump` takes members only.
    #[inline]
    fn dump_matches(
        &self,
        value: &Bound<'_, PyAny>,
        _ctx: &Context,
        _m: &DeepMatch,
    ) -> MatchResult {
        Ok(self.dump_map.contains_key(&(value.as_ptr() as usize)))
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let id = value.as_ptr() as *const _ as usize;
        if let Some(py_item) = self.dump_map.get(&id) {
            return Ok(py_item.bind(value.py()).clone());
        }
        invalid_enum_item!(&self.enum_items, value)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        match get_load_member(self.load_map.bind(value.py()), value) {
            Some(val) => Ok(val),
            None if ctx.try_cast_from_string => {
                if let Ok(Some(val)) = self.load_map.bind(value.py()).get_item((&value, false)) {
                    return Ok(val);
                }
                invalid_enum_item!(&self.enum_items, value)
            }
            None => invalid_enum_item!(&self.enum_items, value),
        }
    }

    // Same lookup as `dump`, but streams the resolved scalar directly.
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        let id = value.as_ptr() as *const _ as usize;
        if let Some(py_item) = self.dump_map.get(&id) {
            return write_scalar_item(py_item.bind(value.py()), writer, ctx);
        }
        invalid_enum_item!(&self.enum_items, value)
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        load_enum_scalar(
            py,
            parser,
            ctx,
            &self.enum_items,
            &self.str_load_map,
            |v, c| self.load(v, c),
        )
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Str | Kind::Num | Kind::Bool)
    }
}

#[derive(Debug, Clone)]
pub struct LiteralEncoder {
    pub(crate) enum_items: Arc<str>,
    pub(crate) load_map: Py<PyDict>,
    pub(crate) dump_map: Py<PyDict>,
    pub(crate) str_load_map: StrLoadMap,
}

impl Encoder for LiteralEncoder {
    // `dump` takes members only.
    #[inline]
    fn dump_matches(
        &self,
        value: &Bound<'_, PyAny>,
        _ctx: &Context,
        _m: &DeepMatch,
    ) -> MatchResult {
        Ok(matches!(
            self.dump_map.bind(value.py()).get_item(value),
            Ok(Some(_))
        ))
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(Some(py_item)) = self.dump_map.bind(value.py()).get_item(value) {
            return Ok(py_item);
        }
        invalid_enum_item!(&self.enum_items, value)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        match get_load_member(self.load_map.bind(value.py()), value) {
            Some(val) => Ok(val),
            None if ctx.try_cast_from_string => {
                if let Ok(Some(val)) = self.load_map.bind(value.py()).get_item((&value, false)) {
                    return Ok(val);
                }
                invalid_enum_item!(&self.enum_items, value)
            }
            None => invalid_enum_item!(&self.enum_items, value),
        }
    }

    // Same lookup as `dump`, but streams the resolved scalar directly.
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        if let Ok(Some(py_item)) = self.dump_map.bind(value.py()).get_item(value) {
            return write_scalar_item(&py_item, writer, ctx);
        }
        invalid_enum_item!(&self.enum_items, value)
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        load_enum_scalar(
            py,
            parser,
            ctx,
            &self.enum_items,
            &self.str_load_map,
            |v, c| self.load(v, c),
        )
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Str | Kind::Num | Kind::Bool)
    }
}

#[derive(Debug, Clone)]
pub struct OptionalEncoder {
    pub(crate) encoder: Child,
}

impl Encoder for OptionalEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        Ok(value.is_none() || self.encoder.dump_matches(value, ctx, m)?)
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if value.is_none() {
            Ok(value.clone())
        } else {
            self.encoder.dump(value, ctx)
        }
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if value.is_none() {
            Ok(value.clone())
        } else {
            self.encoder.load(value, ctx)
        }
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        if value.is_none() {
            writer.write_null();
            Ok(())
        } else {
            self.encoder.dump_format(value, writer, ctx)
        }
    }

    #[inline]
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Null {
            parser.take_null_known()?;
            Ok(py.None().into_bound(py))
        } else {
            self.encoder.load_format(py, parser, ctx)
        }
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Null) || self.encoder.accepts_kind(kind)
    }

    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        value.is_none() || self.encoder.dump_accepts(value)
    }

    fn is_sequence(&self) -> bool {
        self.encoder.is_sequence()
    }
}

#[derive(Debug, Clone)]
pub struct TupleEncoder {
    pub(crate) encoders: Vec<Child>,
}

impl Encoder for TupleEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        let Ok(seq) = value.cast::<PySequence>() else {
            return Ok(false);
        };
        if seq.len()? != self.encoders.len() {
            return Ok(false);
        }
        let _guard = m.enter_depth(ctx)?;
        for (index, encoder) in self.encoders.iter().enumerate() {
            if !encoder.dump_matches(&seq.get_item(index)?, ctx, m)? {
                return Ok(false);
            }
        }
        Ok(true)
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(seq) = value.cast::<PySequence>() {
            let seq_len = seq.len()?;
            check_sequence_size(seq, seq_len, self.encoders.len())?;
            let _guard = ctx.enter_depth()?;
            let result = create_py_list(value.py(), seq_len)?;
            for (index, encoder) in self.encoders.iter().enumerate() {
                let item = seq.get_item(index)?;
                let val = encoder.dump(&item, ctx)?;
                py_list_set_item(&result, index, val);
            }

            Ok(result.into_any())
        } else {
            invalid_type_dump!("sequence", value)
        }
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        // Check sequence is not str
        if let Ok(seq) = value.cast::<PySequence>() {
            if value.is_instance_of::<PyString>() {
                invalid_type!("sequence", value);
            }
            let seq_len = seq.len()?;
            check_sequence_size(seq, seq_len, self.encoders.len())?;
            let result = create_py_tuple(value.py(), seq_len)?;
            for (index, encoder) in self.encoders.iter().enumerate() {
                let item = seq.get_item(index)?;
                let val = encoder.load(&item, ctx).map_err(|mut e| {
                    e.push_index(index);
                    e
                })?;
                py_tuple_set_item(&result, index, val);
            }
            Ok(result.into_any())
        } else {
            invalid_type!("sequence", value)
        }
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        let _guard = ctx.enter_depth()?;
        if let Ok(seq) = value.cast::<PySequence>() {
            let seq_len = seq.len()?;
            check_sequence_size(seq, seq_len, self.encoders.len())?;
            writer.begin_array(Len::Exact(seq_len));
            for (index, encoder) in self.encoders.iter().enumerate() {
                let item = seq.get_item(index)?;
                encoder.dump_format(&item, writer, ctx)?;
                writer.item_end();
            }
            writer.end_array();
            Ok(())
        } else {
            invalid_type_dump!("sequence", value)
        }
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        let _guard = ctx.enter_depth()?;
        if parser.peek()? != Kind::Array {
            return Err(wrong_type_at_cursor(parser, "sequence"));
        }
        // The schema fixes the arity, so size the buffer exactly once.
        let mut items: Vec<Bound<'py, PyAny>> = Vec::with_capacity(self.encoders.len());
        if parser.enter_array_known()? {
            loop {
                let idx = items.len();
                if idx < self.encoders.len() {
                    items.push(self.encoders[idx].load_format(py, parser, ctx).map_err(
                        |mut e| {
                            e.push_index(idx);
                            e
                        },
                    )?);
                } else {
                    // Extra items: consume generically so the final count triggers
                    // the same "has more than N items" error as check_sequence_size.
                    items.push(parse_any(py, parser, ctx)?);
                }
                if !parser.next_array_item()? {
                    break;
                }
            }
        }
        // Length is only known at the closing bracket, so an item type error
        // surfaces before a length error (dict path checks length up front).
        if sequence_size_ordering(items.len(), self.encoders.len()) != Ordering::Equal {
            // Arity mismatch is the cold path: a `PyList` is built only now,
            // solely so the error message can reuse the sequence's `str()`
            // instead of duplicating that formatting here.
            let list = PyList::new(py, items)?;
            let seq = list.cast::<PySequence>().map_err(PyErr::from)?;
            return Err(sequence_size_err(seq, list.len(), self.encoders.len()));
        }
        // Common case: sizes match, so build the tuple directly from the
        // Vec, moving each already-owned reference straight in — no
        // intermediate PyList/PySequence allocation.
        let result = create_py_tuple(py, items.len())?;
        for (index, item) in items.into_iter().enumerate() {
            py_tuple_set_item(&result, index, item);
        }
        Ok(result.into_any())
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Array)
    }

    fn is_sequence(&self) -> bool {
        true
    }
}

/// `tuple[T, ...]`: wraps the `Sequence[T]` encoder (with its length constraints), so dump
/// reuses its in-place tuple loop; load turns the loaded list into a tuple.
#[derive(Debug, Clone)]
pub struct VarTupleEncoder {
    pub(crate) inner: Box<TEncoder>,
}

impl VarTupleEncoder {
    /// The loaded list is copied into a tuple instead of adding a tuple twin of every
    /// per-leaf list loop (see `array_load_items`); constraints still see the list.
    fn into_tuple<'py>(loaded: Bound<'py, PyAny>) -> SerdeResult<Bound<'py, PyAny>> {
        let list = loaded.cast_into::<PyList>().map_err(PyErr::from)?;
        // Fallible: `PyList::to_tuple` panics if the allocation fails.
        Ok(list.as_sequence().to_tuple()?.into_any())
    }
}

impl Encoder for VarTupleEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        self.inner.dump_matches(value, ctx, m)
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        self.inner.dump(value, ctx)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        // Like a fixed-size tuple, takes any non-string sequence on the dict path.
        let loaded = if value.is_instance_of::<PyList>() {
            self.inner.load(value, ctx)?
        } else if let Ok(tuple) = value.cast::<PyTuple>() {
            // By index, like the dump loop: a tuple subclass may override `__iter__`.
            self.inner
                .load(PyList::new(value.py(), tuple)?.as_any(), ctx)?
        } else {
            match copy_sequence_to_list(value) {
                Some(list) => self.inner.load(list?.as_any(), ctx)?,
                None => invalid_type!("sequence", value),
            }
        };
        Self::into_tuple(loaded)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        self.inner.dump_format(value, writer, ctx)
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        // Checked here so the error names the same type as the dict path and fixed-size tuples.
        if parser.peek()? != Kind::Array {
            return Err(wrong_type_at_cursor(parser, "sequence"));
        }
        Self::into_tuple(self.inner.load_format(py, parser, ctx)?)
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        self.inner.accepts_kind(kind)
    }

    #[inline]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        self.inner.dump_accepts(value)
    }

    fn as_container_encoder(&self) -> Option<&dyn ContainerEncoder> {
        self.inner.as_container_encoder()
    }

    fn is_sequence(&self) -> bool {
        self.inner.is_sequence()
    }
}

#[derive(Debug, Clone)]
pub struct UnionEncoder {
    pub(crate) encoders: Vec<Child>,
    pub(crate) repr: Arc<str>,
    /// Two members may take the same outer type and differ only inside
    /// (`list[str] | list[Label]`), so such a value is matched all the way down (#332).
    pub(crate) may_overlap: bool,
}

/// Member indexes, for the union's deep match.
type Members = SmallVec<[usize; 4]>;

impl UnionEncoder {
    #[inline(always)]
    fn another_accepts_after(&self, index: usize, value: &Bound<'_, PyAny>) -> bool {
        self.may_overlap
            && self.encoders[index + 1..]
                .iter()
                .any(|e| e.dump_accepts(value))
    }

    /// The next member to dump: the first that matches the value with entity classes checked,
    /// else the first that matches it duck-typed, as the codec takes entities; then those whose
    /// match reached the depth limit. A member whose dump failed (`tried`) is not picked again.
    /// Attributes are read twice: to match, then to dump.
    fn next_overlapping(
        &self,
        value: &Bound<'_, PyAny>,
        ctx: &Context,
        tried: &Members,
    ) -> SerdeResult<Option<usize>> {
        let mut deep = Members::new();
        for entity_class in [true, false] {
            let m = DeepMatch::new(entity_class);
            for (i, encoder) in self.encoders.iter().enumerate() {
                if tried.contains(&i) || deep.contains(&i) || !encoder.dump_accepts(value) {
                    continue;
                }
                match encoder.dump_matches(value, ctx, &m) {
                    Ok(true) => return Ok(Some(i)),
                    Ok(false) => {}
                    Err(MatchStop::DepthLimit) => deep.push(i),
                    Err(MatchStop::Error(e)) => return Err(e),
                }
            }
        }
        Ok(deep.first().copied())
    }

    #[inline(never)]
    fn dump_overlapping<'a>(
        &self,
        value: &Bound<'a, PyAny>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'a, PyAny>> {
        let _pick = ctx.enter_pick(self as *const Self as usize, value.as_ptr() as usize)?;
        let mut tried = Members::new();
        while let Some(i) = self.next_overlapping(value, ctx, &tried)? {
            match self.encoders[i].dump(value, ctx) {
                Ok(v) => return Ok(v),
                Err(SerdeError::Schema(_)) => tried.push(i),
                Err(e @ SerdeError::Py(_)) => return Err(e),
            }
        }
        Err(invalid_type_dump_err(Arc::clone(&self.repr), value))
    }

    /// [`Self::dump_overlapping`] for a writer.
    #[inline(never)]
    fn dump_format_overlapping(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        let _pick = ctx.enter_pick(self as *const Self as usize, value.as_ptr() as usize)?;
        let mut tried = Members::new();
        while let Some(i) = self.next_overlapping(value, ctx, &tried)? {
            let cp = writer.checkpoint();
            match self.encoders[i].dump_format(value, writer, ctx) {
                Ok(()) => return Ok(()),
                Err(SerdeError::Schema(_)) => {
                    writer.rollback(cp);
                    tried.push(i);
                }
                Err(e @ SerdeError::Py(_)) => return Err(e),
            }
        }
        Err(invalid_type_dump_err(Arc::clone(&self.repr), value))
    }
}

impl Encoder for UnionEncoder {
    // `dump_accepts` first: scalar members pass any value through on `dump`, so
    // without it `str | Entity` would return the entity unconverted (#321).
    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        for (i, encoder) in self.encoders.iter().enumerate() {
            if !encoder.dump_accepts(value) {
                continue;
            }
            if self.another_accepts_after(i, value) {
                return self.dump_overlapping(value, ctx);
            }
            match encoder.dump(value, ctx) {
                Ok(v) => return Ok(v),
                Err(SerdeError::Schema(_)) => continue,
                Err(e @ SerdeError::Py(_)) => return Err(e),
            }
        }
        Err(invalid_type_dump_err(Arc::clone(&self.repr), value))
    }

    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        // A member that reached the depth limit makes the union's answer unknown only if no
        // other member matches.
        let mut unknown = false;
        for encoder in &self.encoders {
            if !encoder.dump_accepts(value) {
                continue;
            }
            match encoder.dump_matches(value, ctx, m) {
                Ok(true) => return Ok(true),
                Ok(false) => {}
                Err(MatchStop::DepthLimit) => unknown = true,
                Err(stop) => return Err(stop),
            }
        }
        if unknown {
            Err(MatchStop::DepthLimit)
        } else {
            Ok(false)
        }
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        for encoder in &self.encoders {
            match encoder.load(value, ctx) {
                Ok(v) => return Ok(v),
                Err(SerdeError::Schema(_)) => continue,
                Err(e @ SerdeError::Py(_)) => return Err(e),
            }
        }
        Err(invalid_type_err(Arc::clone(&self.repr), value))
    }

    // Probe each member's *validating* dump_format; the first that succeeds is
    // kept. The guard is still needed for entities, which accept any object here.
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        for (i, encoder) in self.encoders.iter().enumerate() {
            if !encoder.dump_accepts(value) {
                continue;
            }
            if self.another_accepts_after(i, value) {
                return self.dump_format_overlapping(value, writer, ctx);
            }
            let cp = writer.checkpoint();
            match encoder.dump_format(value, writer, ctx) {
                Ok(()) => return Ok(()),
                Err(SerdeError::Schema(_)) => {
                    writer.rollback(cp);
                    continue;
                }
                Err(e @ SerdeError::Py(_)) => return Err(e),
            }
        }
        Err(invalid_type_dump_err(Arc::clone(&self.repr), value))
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        // A kind that narrows the union to one member is read straight off the
        // cursor — no span capture, no re-parse. Untagged unions usually mix kinds.
        let kind = parser.peek()?;
        let mut only: Option<&Child> = None;
        let mut viable = 0usize;
        for encoder in &self.encoders {
            if encoder.accepts_kind(kind) {
                viable += 1;
                if viable > 1 {
                    break;
                }
                only = Some(encoder);
            }
        }
        if viable == 1 {
            let encoder = only.expect("viable == 1");
            // Nothing else could have matched this kind, so the member's own error
            // surfaces — more specific than the union's, and a deliberate divergence
            // from the dict path, which reports "nothing matched" at the root.
            return encoder.load_format(py, parser, ctx);
        }

        // `take_raw_value` already advanced the main cursor, so a member that
        // consumes its sub-parser only partially cannot corrupt it.
        let span = parser.take_raw_value()?;
        for encoder in &self.encoders {
            if !encoder.accepts_kind(kind) {
                continue;
            }
            let mut sub = parser.sub_parser(span);
            match encoder.load_format(py, &mut sub, ctx) {
                Ok(v) => return Ok(v),
                Err(SerdeError::Schema(_)) => continue,
                Err(e @ SerdeError::Py(_)) => return Err(e),
            }
        }
        let raw = parser.value_repr(span)?;
        Err(wrong_type_shared_err(&self.repr, raw))
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        self.encoders.iter().any(|e| e.accepts_kind(kind))
    }

    #[inline]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        self.encoders.iter().any(|e| e.dump_accepts(value))
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct DiscriminatorKey(String);

// Lets `FxHashMap<DiscriminatorKey, _>` be probed by a borrowed `&str` (no
// throwaway key alloc). Hash/Eq are `str`-consistent via the inner `String`.
impl std::borrow::Borrow<str> for DiscriminatorKey {
    fn borrow(&self) -> &str {
        &self.0
    }
}

impl TryFrom<&Bound<'_, PyAny>> for DiscriminatorKey {
    type Error = ();

    fn try_from(value: &Bound<'_, PyAny>) -> Result<Self, Self::Error> {
        if let Ok(val) = value.cast::<PyString>() {
            Ok(DiscriminatorKey(val.to_string()))
        } else if let Ok(value) = value.getattr(intern!(value.py(), "value")) {
            DiscriminatorKey::try_from(&value)
        } else {
            Err(())
        }
    }
}

impl fmt::Display for DiscriminatorKey {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.0)
    }
}

#[derive(Debug, Clone)]
pub struct DiscriminatedUnionEncoder {
    pub(crate) encoders: FxHashMap<DiscriminatorKey, Child>,
    pub(crate) dump_discriminator: Py<PyString>,
    pub(crate) load_discriminator: Py<PyString>,
    pub(crate) load_discriminator_rs: String,
    /// Exact `str` copy of `load_discriminator_rs` for the unknown-tag path segment: a `str`
    /// subclass name must not render through its own `__str__` there.
    pub(crate) load_discriminator_seg: Py<PyString>,
    /// Known tags, pre-rendered for the unknown-tag error text.
    pub(crate) keys: Arc<str>,
}

/// `str(value)` is `value`'s own text: `str` itself or a subclass keeping `str.__str__` (`StrEnum`).
#[inline(always)]
fn str_is_own_text(value: &Bound<'_, PyString>) -> bool {
    // Slots are C function addresses from the interpreter, so comparing them is exact.
    let slot = |f: Option<pyo3::ffi::reprfunc>| f.map(|f| f as usize);
    unsafe {
        let tp = pyo3::ffi::Py_TYPE(value.as_ptr());
        slot((*tp).tp_str) == slot(pyo3::ffi::PyUnicode_Type.tp_str)
    }
}

impl DiscriminatedUnionEncoder {
    /// The variant named by `value`'s discriminator attribute; shared by both dump paths.
    #[inline(always)]
    fn dump_variant(&self, value: &Bound<'_, PyAny>) -> SerdeResult<&Child> {
        let Ok(tag) = value.getattr(&self.dump_discriminator) else {
            return Err(missing_required_property(
                self.dump_discriminator.bind(value.py()),
            ));
        };
        self.variant_for_tag(&tag)
    }

    #[inline(always)]
    fn variant_for_tag(&self, tag: &Bound<'_, PyAny>) -> SerdeResult<&Child> {
        match tag.cast::<PyString>() {
            Ok(text) if str_is_own_text(text) => self.variant_by_str(text),
            // `DiscriminatorKey` keys other str subclasses by `str()` (`SE.A` for a `(str, Enum)`).
            Ok(_) => self.dump_variant_slow(tag),
            // A plain `Enum` member: its `.value` is the tag, as in `DiscriminatorKey::try_from`.
            Err(_) => match tag.getattr(intern!(tag.py(), "value")) {
                Ok(inner) => match inner.cast::<PyString>() {
                    Ok(text) if str_is_own_text(text) => self.variant_by_str(text),
                    _ => self.dump_variant_slow(tag),
                },
                Err(_) => self.dump_variant_slow(tag),
            },
        }
    }

    #[inline(always)]
    fn variant_by_str(&self, tag: &Bound<'_, PyString>) -> SerdeResult<&Child> {
        let tag = tag.to_string_lossy();
        match self.encoders.get(&*tag) {
            Some(encoder) => Ok(encoder),
            None => Err(no_encoder_for_discriminator(tag, &self.keys)),
        }
    }

    fn dump_variant_slow(&self, tag: &Bound<'_, PyAny>) -> SerdeResult<&Child> {
        let key = DiscriminatorKey::try_from(tag)
            .map_err(|_| no_encoder_for_discriminator_obj(tag, &self.keys))?;
        match self.encoders.get(&key) {
            Some(encoder) => Ok(encoder),
            None => Err(no_encoder_for_discriminator(key.0, &self.keys)),
        }
    }
}

impl Encoder for DiscriminatedUnionEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        match self.dump_variant(value) {
            Ok(variant) => variant.dump_matches(value, ctx, m),
            Err(SerdeError::Schema(_)) => Ok(false),
            Err(e) => Err(e.into()),
        }
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        self.dump_variant(value)?.dump(value, ctx)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(val) = value.cast::<PyDict>() {
            let key = match val.get_item(&self.load_discriminator) {
                Ok(Some(k)) => k,
                _ => {
                    return Err(missing_required_property(
                        self.load_discriminator.bind(val.py()),
                    ));
                }
            };

            let key = DiscriminatorKey::try_from(&key)
                .map_err(|_| no_encoder_for_discriminator_obj(&key, &self.keys))?;

            match self.encoders.get(&key) {
                Some(encoder) => encoder.load(value, ctx),
                None => {
                    let mut e = no_encoder_for_discriminator(key.0, &self.keys);
                    e.push_key(self.load_discriminator_seg.bind(val.py()).as_any());
                    Err(e)
                }
            }
        } else {
            invalid_type!("dict", value)
        }
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        self.dump_variant(value)?.dump_format(value, writer, ctx)
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? != Kind::Map {
            return Err(wrong_type_at_cursor(parser, "dict"));
        }
        let span = parser.take_raw_value()?;
        // Scan a throwaway sub-parser for the discriminator, regardless of key order.
        let mut tag: Option<String> = None;
        {
            let mut scan = parser.sub_parser(span);
            // Keys stay borrowed: the borrow ends at the comparison, before the
            // next `&mut scan`.
            let mut key = scan.enter_map()?;
            while let Some(k) = key {
                if k == self.load_discriminator_rs {
                    if scan.peek()? == Kind::Str {
                        // `to_owned`: the tag outlives this scan sub-parser.
                        tag = Some(scan.take_str_known()?.to_owned());
                    }
                    break;
                }
                scan.skip_value()?;
                key = scan.next_key()?;
            }
        }
        let Some(tag) = tag else {
            // Missing/non-string discriminator: re-run the object path for the exact error.
            let mut sub = parser.sub_parser(span);
            let value = parse_any(py, &mut sub, ctx)?;
            return self.load(&value, ctx);
        };
        // Select by tag; unknown tag -> same Schema error as the object path.
        match self.encoders.get(tag.as_str()) {
            Some(encoder) => {
                let mut sub = parser.sub_parser(span);
                encoder.load_format(py, &mut sub, ctx)
            }
            None => {
                let mut e = no_encoder_for_discriminator(tag, &self.keys);
                e.push_key(self.load_discriminator_seg.bind(py).as_any());
                Err(e)
            }
        }
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Map)
    }

    // The variant the tag selects decides, so a foreign object carrying a valid tag is
    // skipped. `getattr_opt`: a tagless value (`str` in `Tagged | str`) raises nothing.
    #[inline]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        match value.getattr_opt(&self.dump_discriminator) {
            Ok(Some(tag)) => self
                .variant_for_tag(&tag)
                .is_ok_and(|variant| variant.dump_accepts(value)),
            Ok(None) => false,
            // Let `dump` surface what the attribute raised.
            Err(_) => true,
        }
    }
}

#[derive(Debug, Clone)]
pub struct TimeEncoder {}

impl Encoder for TimeEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let py_time = value
            .cast::<PyTime>()
            .map_err(|_| invalid_type_dump_err("time", value))?;
        let result = dump_time(py_time)?;
        Ok(result.into_bound_py_any(value.py())?)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(val) = value.cast::<PyString>() {
            if let Ok(result) = parse_time(value.py(), val.to_str()?) {
                return Ok(result.into_any());
            }
        }
        invalid_type!("time", value)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        let py_time = value
            .cast::<PyTime>()
            .map_err(|_| invalid_type_dump_err("time", value))?;
        let result = dump_time(py_time)?;
        writer.write_str(&result);
        Ok(())
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        _ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Str {
            let s = parser.take_str_known()?;
            if let Ok(result) = parse_time(py, s) {
                return Ok(result.into_any());
            }
            return Err(wrong_type_err("time", s));
        }
        Err(wrong_type_at_cursor(parser, "time"))
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Str)
    }
}

#[derive(Debug, Clone)]
pub struct DateTimeEncoder {
    pub(crate) naive_datetime_to_utc: bool,
}

impl Encoder for DateTimeEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let py_datetime = value
            .cast::<PyDateTime>()
            .map_err(|_| invalid_type_dump_err("datetime", value))?;
        let result = dump_datetime(py_datetime, self.naive_datetime_to_utc)?;
        Ok(result.into_bound_py_any(value.py())?)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(val) = value.cast::<PyString>() {
            if let Ok(result) = parse_datetime(value.py(), val.to_str()?) {
                return Ok(result.into_any());
            }
        }
        invalid_type!("datetime", value)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        let py_datetime = value
            .cast::<PyDateTime>()
            .map_err(|_| invalid_type_dump_err("datetime", value))?;
        let result = dump_datetime(py_datetime, self.naive_datetime_to_utc)?;
        writer.write_str(&result);
        Ok(())
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        _ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Str {
            let s = parser.take_str_known()?;
            if let Ok(result) = parse_datetime(py, s) {
                return Ok(result.into_any());
            }
            return Err(wrong_type_err("datetime", s));
        }
        Err(wrong_type_at_cursor(parser, "datetime"))
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Str)
    }
}

#[derive(Debug, Clone)]
pub struct DateEncoder {}

impl Encoder for DateEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let py_date = value
            .cast::<PyDate>()
            .map_err(|_| invalid_type_dump_err("date", value))?;
        let result = dump_date(py_date);
        Ok(result.into_bound_py_any(value.py())?)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        if let Ok(val) = value.cast::<PyString>() {
            if let Ok(result) = parse_date(value.py(), val.to_str()?) {
                return Ok(result.into_any());
            }
        }
        invalid_type!("date", value)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        _ctx: &Context,
    ) -> SerdeResult<()> {
        let py_date = value
            .cast::<PyDate>()
            .map_err(|_| invalid_type_dump_err("date", value))?;
        let result = dump_date(py_date);
        writer.write_str(&result);
        Ok(())
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        _ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        if parser.peek()? == Kind::Str {
            let s = parser.take_str_known()?;
            if let Ok(result) = parse_date(py, s) {
                return Ok(result.into_any());
            }
            return Err(wrong_type_err("date", s));
        }
        Err(wrong_type_at_cursor(parser, "date"))
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        matches!(kind, Kind::Str)
    }
}

/// Placeholder for a recursive encoder: for a self-referential type we hand out
/// a `LazyEncoder` and back-fill the inner `Arc` once the outer encoder is built.
/// `OnceLock` makes the back-fill thread-safe under free-threaded Python (written
/// once during `Serializer::new`, read concurrently after).
#[derive(Debug, Clone)]
pub struct LazyEncoder {
    pub(crate) inner: Arc<OnceLock<Arc<TEncoder>>>,
}

impl Encoder for LazyEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        let Some(encoder) = self.inner.get() else {
            return Err(SerdeError::Py(PyRuntimeError::new_err(
                "[RUST] Invalid recursive encoder".to_string(),
            ))
            .into());
        };
        // Keyed by the reference cell, not by the target: the target keys its own results.
        let slot = Arc::as_ptr(&self.inner) as *const () as usize;
        m.at_slot(slot, value, ctx, || {
            let _guard = m.enter_depth(ctx)?;
            encoder.dump_matches(value, ctx, m)
        })
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let _guard = ctx.enter_depth()?;
        match self.inner.get() {
            Some(encoder) => encoder.dump(value, ctx),
            None => Err(SerdeError::Py(PyRuntimeError::new_err(
                "[RUST] Invalid recursive encoder".to_string(),
            ))),
        }
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let _guard = ctx.enter_depth()?;
        match self.inner.get() {
            Some(encoder) => encoder.load(value, ctx),
            None => Err(SerdeError::Py(PyRuntimeError::new_err(
                "[RUST] Invalid recursive encoder".to_string(),
            ))),
        }
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        let _guard = ctx.enter_depth()?;
        match self.inner.get() {
            Some(encoder) => encoder.dump_format(value, writer, ctx),
            None => Err(SerdeError::Py(PyRuntimeError::new_err(
                "[RUST] Invalid recursive encoder".to_string(),
            ))),
        }
    }

    #[inline]
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        let _guard = ctx.enter_depth()?;
        match self.inner.get() {
            Some(encoder) => encoder.load_format(py, parser, ctx),
            None => Err(SerdeError::Py(PyRuntimeError::new_err(
                "[RUST] Invalid recursive encoder".to_string(),
            ))),
        }
    }

    // Not forwarded: a self-referencing union (`type K = int | Optional[K]`) would recurse
    // here with no depth guard. The member's own dump still rejects by its shape.
    #[inline(always)]
    fn dump_accepts(&self, _value: &Bound<'_, PyAny>) -> bool {
        true
    }
}

#[derive(Debug, Clone)]
pub struct CustomEncoder {
    pub(crate) inner: Child,
    pub(crate) dump: Option<Py<PyAny>>,
    pub(crate) load: Option<Py<PyAny>>,
}

impl Encoder for CustomEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        match self.dump {
            Some(_) => Ok(true),
            None => self.inner.dump_matches(value, ctx, m),
        }
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        match self.dump {
            Some(ref dump) => dump
                .bind(value.py())
                .call1((value,))
                .map_err(SerdeError::from_user_callback),
            None => self.inner.dump(value, ctx),
        }
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        match self.load {
            Some(ref load) => load
                .bind(value.py())
                .call1((value,))
                .map_err(SerdeError::from_user_callback),
            None => self.inner.load(value, ctx),
        }
    }

    // With a user callback, materialize (run it, then bridge); without one,
    // delegate to inner's format methods to keep its direct optimization.
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        match self.dump {
            Some(_) => {
                let dumped = self.dump(value, ctx)?;
                write_any(&dumped, writer, ctx)
            }
            None => self.inner.dump_format(value, writer, ctx),
        }
    }

    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        match self.load {
            Some(_) => {
                let value = parse_any(py, parser, ctx)?;
                self.load(&value, ctx)
            }
            None => self.inner.load_format(py, parser, ctx),
        }
    }

    // A user dump callback decides on its own what it takes.
    #[inline]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        self.dump.is_some() || self.inner.dump_accepts(value)
    }

    fn is_sequence(&self) -> bool {
        self.inner.is_sequence()
    }
}

/// User hook run on the value `inner` loaded; its result replaces that value.
#[derive(Debug, Clone)]
pub struct PostLoadEncoder {
    pub(crate) inner: Child,
    pub(crate) func: Py<PyAny>,
}

impl PostLoadEncoder {
    #[inline(always)]
    fn apply<'py>(&self, value: &Bound<'py, PyAny>) -> SerdeResult<Bound<'py, PyAny>> {
        self.func
            .bind(value.py())
            .call1((value,))
            .map_err(SerdeError::from_user_callback)
    }
}

impl Encoder for PostLoadEncoder {
    fn dump_matches(&self, value: &Bound<'_, PyAny>, ctx: &Context, m: &DeepMatch) -> MatchResult {
        self.inner.dump_matches(value, ctx, m)
    }

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        self.inner.dump(value, ctx)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        let value = self.inner.load(value, ctx)?;
        self.apply(&value)
    }

    #[inline]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        self.inner.dump_format(value, writer, ctx)
    }

    #[inline]
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        let value = self.inner.load_format(py, parser, ctx)?;
        self.apply(&value)
    }

    #[inline]
    fn accepts_kind(&self, kind: Kind) -> bool {
        self.inner.accepts_kind(kind)
    }

    #[inline]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        self.inner.dump_accepts(value)
    }

    // `load_query_params` reads only the field layout from this view; it loads through `self`.
    fn as_container_encoder(&self) -> Option<&dyn ContainerEncoder> {
        self.inner.as_container_encoder()
    }

    fn is_sequence(&self) -> bool {
        self.inner.is_sequence()
    }
}

#[derive(Debug, Clone)]
pub struct CustomTypeEncoder {
    pub(crate) dump: Py<PyAny>,
    pub(crate) load: Py<PyAny>,
}

impl Encoder for CustomTypeEncoder {
    dump_matches_by_guard!();

    #[inline]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        self.dump
            .bind(value.py())
            .call1((value,))
            .map_err(SerdeError::from_user_callback)
    }

    #[inline]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, _ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        self.load
            .bind(value.py())
            .call1((value,))
            .map_err(SerdeError::from_user_callback)
    }
}
