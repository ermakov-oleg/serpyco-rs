use crate::python::NumberTypeInfo;
use crate::serde_error::{Expected, Message, SchemaError, SerdeError};
use crate::validator::InstancePath;

use pyo3::exceptions::{PyOverflowError, PyValueError};
use pyo3::prelude::{PyAnyMethods, PyDictMethods, PyListMethods};
use pyo3::types::{PyDict, PyInt, PyList, PySequence, PyString, PyStringMethods};
use pyo3::{Bound, FromPyObject, PyAny, PyErr, PyResult};
use std::cmp::Ordering;
use std::fmt::Display;
use std::sync::Arc;

pub fn check_lower_bound<T>(
    val: T,
    min: Option<T>,
    inclusive: bool,
    instance_path: &InstancePath,
) -> Result<(), SerdeError>
where
    T: PartialOrd + Display,
{
    if let Some(min) = min {
        let violates = if inclusive { val < min } else { val <= min };
        if violates {
            return Err(SchemaError::new(
                format!("{val} is less than the minimum of {min}"),
                instance_path,
            )
            .into());
        }
    }
    Ok(())
}

pub fn check_upper_bound<T>(
    val: T,
    max: Option<T>,
    inclusive: bool,
    instance_path: &InstancePath,
) -> Result<(), SerdeError>
where
    T: PartialOrd + Display,
{
    if let Some(max) = max {
        let violates = if inclusive { val > max } else { val >= max };
        if violates {
            return Err(SchemaError::new(
                format!("{val} is greater than the maximum of {max}"),
                instance_path,
            )
            .into());
        }
    }
    Ok(())
}

pub fn _check_bounds<T>(
    val: T,
    min: Option<T>,
    max: Option<T>,
    inclusive_min: bool,
    inclusive_max: bool,
    instance_path: &InstancePath,
) -> Result<(), SerdeError>
where
    T: PartialOrd + Display + Copy,
{
    if min.is_none() && max.is_none() {
        return Ok(());
    }
    check_lower_bound(val, min, inclusive_min, instance_path)?;
    check_upper_bound(val, max, inclusive_max, instance_path)?;
    Ok(())
}

macro_rules! check_bounds {
    ($val: expr, $type_info: expr, $path: expr) => {
        crate::validator::validators::_check_bounds(
            $val,
            $type_info.min,
            $type_info.max,
            $type_info.inclusive_min,
            $type_info.inclusive_max,
            $path,
        )
    };
}

/// Bounds check for a Python `int` whose value may not fit the bound type `T`
/// (i64 for int fields, f64 for float/decimal fields).
#[inline(always)]
pub fn check_int_bounds<T>(
    val: &Bound<'_, PyInt>,
    type_info: &NumberTypeInfo<T>,
    instance_path: &InstancePath,
) -> Result<(), SerdeError>
where
    T: PartialOrd + Display + Copy + for<'a, 'py> FromPyObject<'a, 'py>,
{
    if type_info.min.is_none() && type_info.max.is_none() {
        return Ok(());
    }
    match val.extract::<T>() {
        Ok(v) => check_bounds!(v, type_info, instance_path),
        Err(e) => int_overflow_bounds(val, e.into(), type_info, instance_path),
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
    instance_path: &InstancePath,
) -> Result<(), SerdeError>
where
    T: Display + Copy,
{
    if !err.is_instance_of::<PyOverflowError>(val.py()) {
        return Err(err.into());
    }
    let negative = val.lt(0)?;
    match (negative, type_info.min, type_info.max) {
        (false, _, Some(max)) => Err(SchemaError::new(
            format!("{val} is greater than the maximum of {max}"),
            instance_path,
        )
        .into()),
        (true, Some(min), _) => Err(SchemaError::new(
            format!("{val} is less than the minimum of {min}"),
            instance_path,
        )
        .into()),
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
    pub fn check(
        &self,
        value: &Bound<'_, PyAny>,
        instance_path: &InstancePath,
    ) -> Result<(), SerdeError> {
        match self {
            Constraint::StrLength { min, max } => {
                if let Ok(val) = value.cast::<PyString>() {
                    if out_of_bounds(val.len()?, *min, *max) {
                        return Err(str_length_err(val, *min, *max, instance_path));
                    }
                }
            }
            Constraint::ListLength { min, max } => {
                if let Ok(val) = value.cast::<PyList>() {
                    if out_of_bounds(val.len(), *min, *max) {
                        return Err(list_length_err(val, *min, *max, instance_path));
                    }
                }
            }
            Constraint::DictLength { min, max } => {
                if let Ok(val) = value.cast::<PyDict>() {
                    if out_of_bounds(val.len(), *min, *max) {
                        return Err(dict_length_err(val, *min, *max, instance_path));
                    }
                }
            }
            Constraint::Pattern(pattern) => {
                if let Ok(val) = value.cast::<PyString>() {
                    check_pattern(val, pattern, instance_path)?;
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
fn str_length_err(
    val: &Bound<'_, PyString>,
    min: Option<usize>,
    max: Option<usize>,
    instance_path: &InstancePath,
) -> SerdeError {
    let message = match min {
        Some(min) if val.len().is_ok_and(|len| len < min) => {
            format!(r#""{val}" is shorter than {min} characters"#)
        }
        _ => format!(
            r#""{val}" is longer than {} characters"#,
            max.unwrap_or_default()
        ),
    };
    SchemaError::new(message, instance_path).into()
}

#[cold]
#[inline(never)]
fn list_length_err(
    val: &Bound<'_, PyList>,
    min: Option<usize>,
    max: Option<usize>,
    instance_path: &InstancePath,
) -> SerdeError {
    let message = match min {
        Some(min) if val.len() < min => format!(r#"{val} has less than {min} items"#),
        _ => format!(r#"{val} has more than {} items"#, max.unwrap_or_default()),
    };
    SchemaError::new(message, instance_path).into()
}

#[cold]
#[inline(never)]
fn dict_length_err(
    val: &Bound<'_, PyDict>,
    min: Option<usize>,
    max: Option<usize>,
    instance_path: &InstancePath,
) -> SerdeError {
    let message = match min {
        Some(min) if val.len() < min => format!(r#"{val} has less than {min} properties"#),
        _ => format!(
            r#"{val} has more than {} properties"#,
            max.unwrap_or_default()
        ),
    };
    SchemaError::new(message, instance_path).into()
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
}

// Out of line: matching dwarfs the call overhead, and it keeps the inlined `check`
// small for the length-only constraints.
#[inline(never)]
fn check_pattern(
    val: &Bound<'_, PyString>,
    pattern: &StrPattern,
    instance_path: &InstancePath,
) -> Result<(), SerdeError> {
    // A lone surrogate has no UTF-8 form and is matched as U+FFFD; a valid str is borrowed.
    if pattern.regex.find(&val.to_string_lossy()).is_none() {
        return Err(pattern_err(val, pattern, instance_path));
    }
    Ok(())
}

#[cold]
#[inline(never)]
fn pattern_err(
    val: &Bound<'_, PyString>,
    pattern: &StrPattern,
    instance_path: &InstancePath,
) -> SerdeError {
    SchemaError::new(
        format!(r#""{val}" does not match "{}""#, pattern.source),
        instance_path,
    )
    .into()
}

/// Takes the name as the encoder's `Py<PyString>`: an untagged union reaches this on
/// every non-matching member and throws the error away, so neither the message nor the
/// path chunk is materialized here.
#[cold]
pub fn missing_required_property(
    property: &Bound<'_, PyString>,
    instance_path: &InstancePath,
) -> SerdeError {
    let instance_path = instance_path.push(property.as_any());
    SchemaError::deferred(
        Message::MissingProperty {
            name: property.clone().unbind(),
        },
        &instance_path,
    )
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
    instance_path: Option<&InstancePath>,
) -> Result<(), SerdeError> {
    match sequence_size_ordering(seq_len, size) {
        Ordering::Equal => Ok(()),
        _ => Err(sequence_size_err(val, seq_len, size, instance_path)),
    }
}

/// The `Err` half of `check_sequence_size`'s message, factored out for a caller that
/// already knows (via `sequence_size_ordering`) the sizes differ — e.g. `TupleEncoder`'s
/// arity check, which used to reach this only via `check_sequence_size` + `unreachable!()`.
#[cold]
pub fn sequence_size_err(
    val: &Bound<'_, PySequence>,
    seq_len: usize,
    size: usize,
    instance_path: Option<&InstancePath>,
) -> SerdeError {
    let path = instance_path.cloned().unwrap_or_else(InstancePath::new);
    if seq_len < size {
        SchemaError::new(format!(r#"{val} has less than {size} items"#), &path).into()
    } else {
        SchemaError::new(format!(r#"{val} has more than {size} items"#), &path).into()
    }
}

pub fn no_encoder_for_discriminator<K, D>(
    key: &K,
    discriminators: &[D],
    instance_path: &InstancePath,
) -> SerdeError
where
    K: Display,
    D: Display,
{
    let items = discriminators
        .iter()
        .map(|s| format!(r#""{s}""#))
        .collect::<Vec<_>>()
        .join(", ");
    SchemaError::new(
        format!(r#""{key}" is not one of [{items}] discriminator values"#),
        instance_path,
    )
    .into()
}

// Deferred (see `Message`): a union probes members and discards most `Schema` errors unrendered.
pub fn invalid_type_err(
    type_: impl Into<Expected>,
    value: &Bound<'_, PyAny>,
    instance_path: &InstancePath,
) -> SerdeError {
    SchemaError::deferred(
        Message::NotOfType {
            value: value.clone().unbind(),
            expected: type_.into(),
        },
        instance_path,
    )
    .into()
}

macro_rules! invalid_type {
    ($type_: expr, $value: expr, $path: expr) => {
        return Err(crate::validator::validators::invalid_type_err(
            $type_, $value, $path,
        ))
    };
}

pub fn invalid_type_dump_err(type_: impl Into<Expected>, value: &Bound<'_, PyAny>) -> SerdeError {
    SchemaError::deferred(
        Message::NotOfTypeDump {
            value: value.clone().unbind(),
            expected: type_.into(),
        },
        &InstancePath::new(),
    )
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
        &InstancePath::new(),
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

pub fn invalid_enum_item_err(
    items: &Arc<str>,
    value: &Bound<'_, PyAny>,
    instance_path: &InstancePath,
) -> SerdeError {
    SchemaError::deferred(
        Message::NotOneOf {
            value: value.clone().unbind(),
            items: Arc::clone(items),
        },
        instance_path,
    )
    .into()
}

macro_rules! invalid_enum_item {
    ($items: expr, $value: expr, $path: expr) => {
        return Err(crate::validator::validators::invalid_enum_item_err(
            $items, $value, $path,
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
