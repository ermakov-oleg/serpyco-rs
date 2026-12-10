use crate::error_path::ErrorPath;
use crate::python::NumberTypeInfo;
use crate::serde_error::{Expected, Message, Num, SchemaError, SerdeError};

use pyo3::exceptions::{PyOverflowError, PyValueError};
use pyo3::prelude::{PyAnyMethods, PyDictMethods, PyListMethods};
use pyo3::types::{PyDict, PyInt, PyList, PySequence, PyString, PyStringMethods};
use pyo3::{Bound, FromPyObject, PyAny, PyErr, PyResult};
use std::cmp::Ordering;
use std::sync::Arc;

pub fn check_lower_bound<T>(val: T, min: Option<T>, inclusive: bool) -> Result<(), SerdeError>
where
    T: PartialOrd + Into<Num>,
{
    if let Some(min) = min {
        let violates = if inclusive { val < min } else { val <= min };
        if violates {
            return Err(below_min_err(val.into(), min.into()));
        }
    }
    Ok(())
}

pub fn check_upper_bound<T>(val: T, max: Option<T>, inclusive: bool) -> Result<(), SerdeError>
where
    T: PartialOrd + Into<Num>,
{
    if let Some(max) = max {
        let violates = if inclusive { val > max } else { val >= max };
        if violates {
            return Err(above_max_err(val.into(), max.into()));
        }
    }
    Ok(())
}

#[cold]
#[inline(never)]
fn below_min_err(value: Num, min: Num) -> SerdeError {
    SchemaError::deferred(Message::BelowMin { value, min }).into()
}

#[cold]
#[inline(never)]
fn above_max_err(value: Num, max: Num) -> SerdeError {
    SchemaError::deferred(Message::AboveMax { value, max }).into()
}

pub fn _check_bounds<T>(
    val: T,
    min: Option<T>,
    max: Option<T>,
    inclusive_min: bool,
    inclusive_max: bool,
) -> Result<(), SerdeError>
where
    T: PartialOrd + Into<Num> + Copy,
{
    if min.is_none() && max.is_none() {
        return Ok(());
    }
    check_lower_bound(val, min, inclusive_min)?;
    check_upper_bound(val, max, inclusive_max)?;
    Ok(())
}

macro_rules! check_bounds {
    ($val: expr, $type_info: expr) => {
        crate::validator::validators::_check_bounds(
            $val,
            $type_info.min,
            $type_info.max,
            $type_info.inclusive_min,
            $type_info.inclusive_max,
        )
    };
}

/// Bounds check for a Python `int` whose value may not fit the bound type `T`
/// (i64 for int fields, f64 for float/decimal fields).
#[inline(always)]
pub fn check_int_bounds<T>(
    val: &Bound<'_, PyInt>,
    type_info: &NumberTypeInfo<T>,
) -> Result<(), SerdeError>
where
    T: PartialOrd + Into<Num> + Copy + for<'a, 'py> FromPyObject<'a, 'py>,
{
    if type_info.min.is_none() && type_info.max.is_none() {
        return Ok(());
    }
    match val.extract::<T>() {
        Ok(v) => check_bounds!(v, type_info),
        Err(e) => int_overflow_bounds(val, e.into(), type_info),
    }
}

/// An int outside `T` is necessarily beyond any `max` (positive) or `min`
/// (negative), so inclusivity does not matter here.
#[cold]
#[inline(never)]
fn int_overflow_bounds<T>(
    val: &Bound<'_, PyInt>,
    err: PyErr,
    type_info: &NumberTypeInfo<T>,
) -> Result<(), SerdeError>
where
    T: Into<Num> + Copy,
{
    if !err.is_instance_of::<PyOverflowError>(val.py()) {
        return Err(err.into());
    }
    let negative = val.lt(0)?;
    let value = || Num::Int(val.clone().into_any().unbind());
    match (negative, type_info.min, type_info.max) {
        (false, _, Some(max)) => Err(above_max_err(value(), max.into())),
        (true, Some(min), _) => Err(below_min_err(value(), min.into())),
        _ => Ok(()),
    }
}

#[derive(Debug, Clone)]
pub enum Constraint {
    StrLength {
        min: Option<usize>,
        max: Option<usize>,
    },
    ListLength {
        min: Option<usize>,
        max: Option<usize>,
    },
    DictLength {
        min: Option<usize>,
        max: Option<usize>,
    },
    Pattern(Arc<StrPattern>),
}

impl Constraint {
    /// `None` when neither bound is set, so an unconstrained type gets no check at all.
    pub fn str_length(min: Option<usize>, max: Option<usize>) -> Option<Self> {
        (min.is_some() || max.is_some()).then_some(Constraint::StrLength { min, max })
    }

    pub fn list_length(min: Option<usize>, max: Option<usize>) -> Option<Self> {
        (min.is_some() || max.is_some()).then_some(Constraint::ListLength { min, max })
    }

    pub fn dict_length(min: Option<usize>, max: Option<usize>) -> Option<Self> {
        (min.is_some() || max.is_some()).then_some(Constraint::DictLength { min, max })
    }

    /// A value of another Python type passes: the wrapped encoder owns the type error.
    #[inline(always)]
    pub fn check(&self, value: &Bound<'_, PyAny>) -> Result<(), SerdeError> {
        match self {
            Constraint::StrLength { min, max } => {
                if let Ok(val) = value.cast::<PyString>() {
                    if out_of_bounds(val.len()?, *min, *max) {
                        return Err(str_length_err(val, *min, *max));
                    }
                }
            }
            Constraint::ListLength { min, max } => {
                if let Ok(val) = value.cast::<PyList>() {
                    if out_of_bounds(val.len(), *min, *max) {
                        return Err(list_length_err(val, *min, *max));
                    }
                }
            }
            Constraint::DictLength { min, max } => {
                if let Ok(val) = value.cast::<PyDict>() {
                    if out_of_bounds(val.len(), *min, *max) {
                        return Err(dict_length_err(val, *min, *max));
                    }
                }
            }
            Constraint::Pattern(pattern) => {
                if let Ok(val) = value.cast::<PyString>() {
                    check_pattern(val, pattern)?;
                }
            }
        }
        Ok(())
    }
}

#[inline(always)]
fn out_of_bounds(len: usize, min: Option<usize>, max: Option<usize>) -> bool {
    min.is_some_and(|min| len < min) || max.is_some_and(|max| len > max)
}

// The error builders re-read the length: they only run once a bound is broken, and the
// shorter-than message wins when `min` is the broken one.
#[cold]
#[inline(never)]
fn str_length_err(val: &Bound<'_, PyString>, min: Option<usize>, max: Option<usize>) -> SerdeError {
    let value = val.clone().unbind();
    let message = match min {
        Some(min) if val.len().is_ok_and(|len| len < min) => Message::StrTooShort { value, min },
        _ => Message::StrTooLong {
            value,
            max: max.unwrap_or_default(),
        },
    };
    SchemaError::deferred(message).into()
}

#[cold]
#[inline(never)]
fn list_length_err(val: &Bound<'_, PyList>, min: Option<usize>, max: Option<usize>) -> SerdeError {
    let value = val.clone().into_any().unbind();
    let message = match min {
        Some(min) if val.len() < min => Message::TooFewItems { value, min },
        _ => Message::TooManyItems {
            value,
            max: max.unwrap_or_default(),
        },
    };
    SchemaError::deferred(message).into()
}

#[cold]
#[inline(never)]
fn dict_length_err(val: &Bound<'_, PyDict>, min: Option<usize>, max: Option<usize>) -> SerdeError {
    let value = val.clone().into_any().unbind();
    let message = match min {
        Some(min) if val.len() < min => Message::TooFewProperties { value, min },
        _ => Message::TooManyProperties {
            value,
            max: max.unwrap_or_default(),
        },
    };
    SchemaError::deferred(message).into()
}

/// A `Pattern` regex in the ECMA-262 dialect that JSON Schema `pattern` uses, so a value
/// passes here exactly when it passes a JS validator reading the generated schema.
#[derive(Debug)]
pub struct StrPattern {
    regex: regress::Regex,
    source: String,
}

impl StrPattern {
    pub fn new(source: String) -> PyResult<Self> {
        // `u`: code-point semantics and `\p{..}`, as JSON Schema validators compile it.
        match regress::Regex::with_flags(&source, "u") {
            Ok(regex) => Ok(Self { regex, source }),
            Err(err) => Err(PyValueError::new_err(format!(
                "Invalid Pattern {source:?}: {err}"
            ))),
        }
    }

    pub(crate) fn source(&self) -> &str {
        &self.source
    }
}

// Out of line: matching dwarfs the call overhead, and it keeps the inlined `check`
// small for the length-only constraints.
#[inline(never)]
fn check_pattern(val: &Bound<'_, PyString>, pattern: &Arc<StrPattern>) -> Result<(), SerdeError> {
    // A lone surrogate has no UTF-8 form and is matched as U+FFFD; a valid str is borrowed.
    if pattern.regex.find(&val.to_string_lossy()).is_none() {
        return Err(pattern_err(val, pattern));
    }
    Ok(())
}

#[cold]
#[inline(never)]
fn pattern_err(val: &Bound<'_, PyString>, pattern: &Arc<StrPattern>) -> SerdeError {
    SchemaError::deferred(Message::PatternMismatch {
        value: val.clone().unbind(),
        pattern: Arc::clone(pattern),
    })
    .into()
}

/// Takes the name as the encoder's `Py<PyString>`: an untagged union reaches this on
/// every non-matching member and throws the error away, so neither the message nor the
/// path segment is rendered here. The error sits at the property itself, so it carries
/// that segment from creation.
#[cold]
pub fn missing_required_property(property: &Bound<'_, PyString>) -> SerdeError {
    SchemaError {
        message: Message::MissingProperty {
            name: property.clone().unbind(),
        },
        path: ErrorPath::Key(property.clone().into_any().unbind()),
        cause: None,
    }
    .into()
}

/// Just the length comparison, no `PySequence` required — lets a caller without one
/// yet (e.g. building a tuple from a `Vec` during codec load) cheaply detect an arity
/// mismatch before paying to build the same error `check_sequence_size` would.
#[inline(always)]
pub fn sequence_size_ordering(seq_len: usize, size: usize) -> Ordering {
    seq_len.cmp(&size)
}

pub fn check_sequence_size(
    val: &Bound<'_, PySequence>,
    seq_len: usize,
    size: usize,
) -> Result<(), SerdeError> {
    match sequence_size_ordering(seq_len, size) {
        Ordering::Equal => Ok(()),
        _ => Err(sequence_size_err(val, seq_len, size)),
    }
}

/// The `Err` half of `check_sequence_size`'s message, factored out for a caller that
/// already knows (via `sequence_size_ordering`) the sizes differ — e.g. `TupleEncoder`'s
/// arity check, which used to reach this only via `check_sequence_size` + `unreachable!()`.
#[cold]
#[inline(never)]
pub fn sequence_size_err(val: &Bound<'_, PySequence>, seq_len: usize, size: usize) -> SerdeError {
    let value = val.clone().into_any().unbind();
    let message = if seq_len < size {
        Message::TooFewItems { value, min: size }
    } else {
        Message::TooManyItems { value, max: size }
    };
    SchemaError::deferred(message).into()
}

/// `keys`: the encoder's tag list as rendered by [`discriminator_keys_repr`].
#[cold]
#[inline(never)]
pub fn no_encoder_for_discriminator(key: impl Into<Box<str>>, keys: &Arc<str>) -> SerdeError {
    SchemaError::deferred(Message::UnknownDiscriminator {
        key: key.into(),
        keys: Arc::clone(keys),
    })
    .into()
}

/// [`no_encoder_for_discriminator`] for a tag that is still a Python object: its `str()`
/// runs only if the error is rendered.
#[cold]
#[inline(never)]
pub fn no_encoder_for_discriminator_obj(key: &Bound<'_, PyAny>, keys: &Arc<str>) -> SerdeError {
    SchemaError::deferred(Message::UnknownDiscriminatorObj {
        key: key.clone().unbind(),
        keys: Arc::clone(keys),
    })
    .into()
}

pub fn discriminator_keys_repr<D: std::fmt::Display>(discriminators: &[D]) -> Arc<str> {
    discriminators
        .iter()
        .map(|s| format!(r#""{s}""#))
        .collect::<Vec<_>>()
        .join(", ")
        .into()
}

// Deferred (see `Message`): a union probes members and discards most `Schema` errors unrendered.
pub fn invalid_type_err(type_: impl Into<Expected>, value: &Bound<'_, PyAny>) -> SerdeError {
    SchemaError::deferred(Message::NotOfType {
        value: value.clone().unbind(),
        expected: type_.into(),
    })
    .into()
}

macro_rules! invalid_type {
    ($type_: expr, $value: expr) => {
        return Err(crate::validator::validators::invalid_type_err(
            $type_, $value,
        ))
    };
}

pub fn invalid_type_dump_err(type_: impl Into<Expected>, value: &Bound<'_, PyAny>) -> SerdeError {
    SchemaError::deferred(Message::NotOfTypeDump {
        value: value.clone().unbind(),
        expected: type_.into(),
    })
    .into()
}

/// [`invalid_type_dump_err`] for a mismatch inferred from a Python exception: keeps
/// it as `cause`, so a genuine failure reaching Python is not swallowed.
pub fn invalid_type_dump_err_with_cause(
    type_: impl Into<Expected>,
    value: &Bound<'_, PyAny>,
    cause: PyErr,
) -> SerdeError {
    SchemaError::deferred_with_cause(
        Message::NotOfTypeDump {
            value: value.clone().unbind(),
            expected: type_.into(),
        },
        cause,
    )
    .into()
}

macro_rules! invalid_type_dump {
    ($type_: expr, $value: expr) => {
        return Err(crate::validator::validators::invalid_type_dump_err(
            $type_, $value,
        ))
    };
}

pub fn invalid_enum_item_err(items: &Arc<str>, value: &Bound<'_, PyAny>) -> SerdeError {
    SchemaError::deferred(Message::NotOneOf {
        value: value.clone().unbind(),
        items: Arc::clone(items),
    })
    .into()
}

macro_rules! invalid_enum_item {
    ($items: expr, $value: expr) => {
        return Err(crate::validator::validators::invalid_enum_item_err(
            $items, $value,
        ))
    };
}

pub fn str_as_bool(str: &str) -> Option<bool> {
    match str.as_bytes() {
        [b't' | b'T'] | b"true" | b"True" | b"TRUE" => Some(true),
        [b'f' | b'F'] | b"false" | b"False" | b"FALSE" => Some(false),
        _ => None,
    }
}

pub(crate) use check_bounds;
pub(crate) use invalid_enum_item;
pub(crate) use invalid_type;
pub(crate) use invalid_type_dump;
