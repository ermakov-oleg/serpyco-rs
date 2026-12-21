//! Internal error type used throughout the serializer/validator.
//!
//! `SerdeError` distinguishes two cases that matter at the FFI boundary:
//!   - `Schema`: a validation/serialization failure. These are recoverable
//!     inside `Union` (the union tries the next variant) and ultimately
//!     surface as `SchemaValidationError` on the Python side.
//!   - `Py`: a raw `PyErr` that must propagate as-is — used for
//!     `BaseException`-only types like `KeyboardInterrupt`/`SystemExit`
//!     so they cannot be silently swallowed by a union branch.
//!
//! `from_user_callback` is the single place that decides which case a
//! Python exception raised from user code falls into.

use std::sync::Arc;

use pyo3::exceptions::{PyException, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyString, PyType};

use crate::error_path::{ErrorPath, PathSeg};
use crate::errors::{ErrorItem, SchemaValidationError, ValidationError};
use crate::python::fmt_py;
use crate::validator::validators::StrPattern;

#[derive(Debug)]
pub(crate) enum SerdeError {
    Schema(SchemaError),
    Py(PyErr),
}

/// What a value was expected to be, kept unrendered until the message is built.
#[derive(Debug)]
pub(crate) enum Expected {
    Static(&'static str),
    Shared(Arc<str>),
    Cls(Py<PyType>),
}

impl From<&'static str> for Expected {
    fn from(v: &'static str) -> Self {
        Expected::Static(v)
    }
}

impl From<Arc<str>> for Expected {
    fn from(v: Arc<str>) -> Self {
        Expected::Shared(v)
    }
}

impl From<Py<PyType>> for Expected {
    fn from(v: Py<PyType>) -> Self {
        Expected::Cls(v)
    }
}

impl Expected {
    fn render(&self, py: Python<'_>) -> String {
        match self {
            Expected::Static(s) => (*s).to_string(),
            Expected::Shared(s) => s.to_string(),
            Expected::Cls(cls) => match cls.bind(py).name() {
                Ok(name) => name.to_string(),
                Err(_) => "<unknown>".to_string(),
            },
        }
    }
}

/// A bound or the value checked against it, captured without formatting.
#[derive(Debug)]
pub(crate) enum Num {
    I64(i64),
    F64(f64),
    /// A Python `int` outside the bound type, rendered via `str()`.
    Int(Py<PyAny>),
}

impl From<i64> for Num {
    fn from(v: i64) -> Self {
        Num::I64(v)
    }
}

impl From<f64> for Num {
    fn from(v: f64) -> Self {
        Num::F64(v)
    }
}

impl Num {
    fn render(&self, py: Python<'_>) -> String {
        match self {
            Num::I64(v) => v.to_string(),
            Num::F64(v) => v.to_string(),
            Num::Int(v) => v.bind(py).to_string(),
        }
    }
}

/// Deferred error text: a union discards every message but the one from the member
/// it finally accepts, and rendering costs a Python `str()` call — so parts are
/// captured here and formatted only if the error reaches the FFI boundary.
#[derive(Debug)]
pub(crate) enum Message {
    Text(String),
    /// Load-side mismatch; the value renders via `fmt_py` (quoted only if a str).
    NotOfType {
        value: Py<PyAny>,
        expected: Expected,
    },
    /// Dump-side mismatch; the value is always quoted (matches the old format).
    NotOfTypeDump {
        value: Py<PyAny>,
        expected: Expected,
    },
    NotOneOf {
        value: Py<PyAny>,
        items: Arc<str>,
    },
    /// Load-side absent field. The name is already a `Py<PyString>` on the
    /// encoder, so capturing it is a refcount bump instead of a `format!`.
    MissingProperty {
        name: Py<PyString>,
    },
    /// Dump-side absent `TypedDict` key — the untagged-union probe that hits
    /// this on every non-matching member, hence the same deferral.
    MissingDictKey {
        name: Py<PyString>,
    },
    BelowMin {
        value: Num,
        min: Num,
    },
    AboveMax {
        value: Num,
        max: Num,
    },
    StrTooShort {
        value: Py<PyString>,
        min: usize,
    },
    StrTooLong {
        value: Py<PyString>,
        max: usize,
    },
    /// List length and fixed-tuple arity share this text.
    TooFewItems {
        value: Py<PyAny>,
        min: usize,
    },
    TooManyItems {
        value: Py<PyAny>,
        max: usize,
    },
    TooFewProperties {
        value: Py<PyAny>,
        min: usize,
    },
    TooManyProperties {
        value: Py<PyAny>,
        max: usize,
    },
    PatternMismatch {
        value: Py<PyString>,
        pattern: Arc<StrPattern>,
    },
    /// `keys` is the encoder's pre-rendered list of known tags.
    UnknownDiscriminator {
        key: Box<str>,
        keys: Arc<str>,
    },
    UnknownDiscriminatorObj {
        key: Py<PyAny>,
        keys: Arc<str>,
    },
    /// Codec-path mismatch: `raw` is the value's wire text, decoded lossily on render.
    WireNotOfType {
        raw: Box<[u8]>,
        expected: &'static str,
    },
    /// [`Message::WireNotOfType`] for a runtime-built expectation (a union's repr).
    WireNotOfTypeShared {
        raw: Box<[u8]>,
        expected: Arc<str>,
    },
    WireNotOneOf {
        raw: Box<[u8]>,
        items: Arc<str>,
    },
}

impl Message {
    /// With `hide_input`, "value" stands in for the input (#310); bounds, patterns and names stay.
    fn render(self, py: Python<'_>, hide_input: bool) -> String {
        let input = |show: &dyn Fn() -> String| {
            if hide_input {
                "value".to_owned()
            } else {
                show()
            }
        };
        match self {
            Message::Text(text) => text,
            Message::NotOfType { value, expected } => format!(
                r#"{} is not of type "{}""#,
                input(&|| fmt_py(value.bind(py)).to_string()),
                expected.render(py)
            ),
            Message::NotOfTypeDump { value, expected } => format!(
                r#"{} is not of type "{}""#,
                input(&|| format!(r#""{}""#, value.bind(py))),
                expected.render(py)
            ),
            Message::NotOneOf { value, items } => format!(
                "{} is not one of {}",
                input(&|| fmt_py(value.bind(py)).to_string()),
                items
            ),
            Message::MissingProperty { name } => {
                format!(r#""{}" is a required property"#, name.bind(py))
            }
            Message::MissingDictKey { name } => format!(
                "data dictionary is missing required parameter {}",
                name.bind(py)
            ),
            Message::BelowMin { value, min } => format!(
                "{} is less than the minimum of {}",
                input(&|| value.render(py)),
                min.render(py)
            ),
            Message::AboveMax { value, max } => format!(
                "{} is greater than the maximum of {}",
                input(&|| value.render(py)),
                max.render(py)
            ),
            Message::StrTooShort { value, min } => format!(
                "{} is shorter than {min} characters",
                input(&|| format!(r#""{}""#, value.bind(py)))
            ),
            Message::StrTooLong { value, max } => format!(
                "{} is longer than {max} characters",
                input(&|| format!(r#""{}""#, value.bind(py)))
            ),
            Message::TooFewItems { value, min } => format!(
                "{} has less than {min} items",
                input(&|| value.bind(py).to_string())
            ),
            Message::TooManyItems { value, max } => format!(
                "{} has more than {max} items",
                input(&|| value.bind(py).to_string())
            ),
            Message::TooFewProperties { value, min } => format!(
                "{} has less than {min} properties",
                input(&|| value.bind(py).to_string())
            ),
            Message::TooManyProperties { value, max } => format!(
                "{} has more than {max} properties",
                input(&|| value.bind(py).to_string())
            ),
            Message::PatternMismatch { value, pattern } => format!(
                r#"{} does not match "{}""#,
                input(&|| format!(r#""{}""#, value.bind(py))),
                pattern.source()
            ),
            Message::UnknownDiscriminator { key, keys } => format!(
                "{} is not one of [{keys}] discriminator values",
                input(&|| format!(r#""{key}""#))
            ),
            Message::UnknownDiscriminatorObj { key, keys } => format!(
                "{} is not one of [{keys}] discriminator values",
                input(&|| format!(r#""{}""#, key.bind(py)))
            ),
            Message::WireNotOfType { raw, expected } => format!(
                r#"{} is not of type "{expected}""#,
                input(&|| String::from_utf8_lossy(&raw).into_owned())
            ),
            Message::WireNotOfTypeShared { raw, expected } => format!(
                r#"{} is not of type "{expected}""#,
                input(&|| String::from_utf8_lossy(&raw).into_owned())
            ),
            Message::WireNotOneOf { raw, items } => format!(
                "{} is not one of {items}",
                input(&|| String::from_utf8_lossy(&raw).into_owned())
            ),
        }
    }
}

#[derive(Debug)]
pub(crate) struct SchemaError {
    pub(crate) message: Message,
    pub(crate) path: ErrorPath,
    pub(crate) cause: Option<PyErr>,
}

impl SchemaError {
    /// How close a failed untagged-union member came to matching (#309): a real fault (a wrong
    /// type, a bound) beats a missing field or a tag mismatch, which only say "not this member";
    /// among equals, a deeper path is closer.
    pub(crate) fn closeness(&self) -> (bool, usize) {
        let weak = matches!(
            self.message,
            Message::MissingProperty { .. }
                | Message::NotOneOf { .. }
                | Message::WireNotOneOf { .. }
                | Message::UnknownDiscriminator { .. }
                | Message::UnknownDiscriminatorObj { .. }
        );
        (!weak, self.path.depth())
    }

    /// Build from an unrendered [`Message`] — the constructor used on paths a
    /// union probes, where the error is usually thrown away.
    pub(crate) fn deferred(message: Message) -> Self {
        Self {
            message,
            path: ErrorPath::Empty,
            cause: None,
        }
    }

    /// [`deferred`](Self::deferred) that also chains `cause`: a union discards it
    /// with the error, but anything reaching Python carries the original.
    pub(crate) fn deferred_with_cause(message: Message, cause: PyErr) -> Self {
        Self {
            message,
            path: ErrorPath::Empty,
            cause: Some(cause),
        }
    }

    pub(crate) fn with_cause(message: String, cause: PyErr) -> Self {
        Self {
            message: Message::Text(message),
            path: ErrorPath::Empty,
            cause: Some(cause),
        }
    }
}

// Master layout: 40-byte Message + 16-byte path + cause; `PyErr` size varies with the Python version.
const _: () =
    assert!(std::mem::size_of::<SerdeError>() <= 56 + std::mem::size_of::<Option<PyErr>>());
const _: () = assert!(std::mem::size_of::<Message>() <= 40);

impl From<PyErr> for SerdeError {
    #[inline]
    fn from(err: PyErr) -> Self {
        SerdeError::Py(err)
    }
}

impl From<SchemaError> for SerdeError {
    #[inline]
    fn from(err: SchemaError) -> Self {
        SerdeError::Schema(err)
    }
}

impl SerdeError {
    /// Attach an index segment while unwinding (innermost first); no-op for `Py`.
    #[cold]
    #[inline(never)]
    pub(crate) fn push_index(&mut self, index: usize) {
        if let SerdeError::Schema(s) = self {
            s.path.push(PathSeg::Index(index));
        }
    }

    /// Attach a key segment while unwinding (innermost first); no-op for `Py`.
    #[cold]
    #[inline(never)]
    pub(crate) fn push_key(&mut self, key: &Bound<'_, PyAny>) {
        if let SerdeError::Schema(s) = self {
            s.path.push(PathSeg::Key(key.clone().unbind()));
        }
    }

    /// Single conversion point to a Python error — invoked at the FFI boundary.
    pub(crate) fn into_py_err(self, hide_input: bool) -> PyErr {
        match self {
            SerdeError::Py(err) => err,
            SerdeError::Schema(s) => Python::attach(|py| {
                let path = s.path.render(py);
                let nested = s.cause.as_ref().and_then(|cause| {
                    let nested = cause.value(py).cast::<SchemaValidationError>().ok()?;
                    nested.try_borrow().ok()?.rerooted_errors(py, &path)
                });
                let errors = nested.unwrap_or_else(|| {
                    vec![ErrorItem::new(s.message.render(py, hide_input), path)]
                });
                let py_err = PyErr::from_type(
                    PyType::new::<SchemaValidationError>(py),
                    ("Schema validation failed".to_string(), errors),
                );
                if let Some(cause) = s.cause {
                    py_err.set_cause(py, Some(cause));
                }
                py_err
            }),
        }
    }

    /// Wraps a PyErr raised from a user callback.
    /// Regular `Exception` subclasses become `Schema` with `cause` (discarded inside Union).
    /// `BaseException`-only types (`KeyboardInterrupt`, `SystemExit`) go to `Py` and propagate.
    /// A `ValueError` (the library's `ValidationError` included) keeps its text; other
    /// exceptions get an `"ExcType: "` prefix. A `SchemaValidationError` cause has its items
    /// re-rooted in [`Self::into_py_err`].
    pub(crate) fn from_user_callback(err: PyErr) -> Self {
        Python::attach(|py| {
            if !err.is_instance_of::<PyException>(py) {
                return SerdeError::Py(err);
            }
            let value = err.value(py);
            // `SchemaValidationError.__str__` renders all its items; its `message` is the summary.
            let message = match value.cast::<ValidationError>() {
                Ok(v) => v
                    .try_borrow()
                    .map(|v| v.message.clone())
                    .unwrap_or_else(|_| err.to_string()),
                // Render once: a fallback via `err.to_string()` would call `__str__` again.
                Err(_) if err.is_instance_of::<PyValueError>(py) => value
                    .str()
                    .ok()
                    .map(|s| s.to_string_lossy().into_owned())
                    .filter(|m| !m.is_empty())
                    .unwrap_or_else(|| {
                        value
                            .get_type()
                            .qualname()
                            .map_or_else(|_| "ValueError".to_owned(), |n| n.to_string())
                    }),
                Err(_) => err.to_string(),
            };
            SerdeError::Schema(SchemaError::with_cause(message, err))
        })
    }
}

pub(crate) type SerdeResult<T> = Result<T, SerdeError>;

/// Attaches a path segment to the error of a container's child, while unwinding; the `Ok` path
/// is untouched. `value.load(..).at_index(i)?`
pub(crate) trait AtPath {
    fn at_index(self, index: usize) -> Self;
    fn at_key(self, key: &Bound<'_, PyAny>) -> Self;
}

impl<T> AtPath for SerdeResult<T> {
    #[inline(always)]
    fn at_index(self, index: usize) -> Self {
        self.map_err(|mut e| {
            e.push_index(index);
            e
        })
    }

    #[inline(always)]
    fn at_key(self, key: &Bound<'_, PyAny>) -> Self {
        self.map_err(|mut e| {
            e.push_key(key);
            e
        })
    }
}
