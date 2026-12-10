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
use crate::validator::InstancePath;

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
}

impl Message {
    fn render(self, py: Python<'_>) -> String {
        match self {
            Message::Text(text) => text,
            Message::NotOfType { value, expected } => format!(
                r#"{} is not of type "{}""#,
                fmt_py(value.bind(py)),
                expected.render(py)
            ),
            Message::NotOfTypeDump { value, expected } => format!(
                r#""{}" is not of type "{}""#,
                value.bind(py),
                expected.render(py)
            ),
            Message::NotOneOf { value, items } => {
                format!("{} is not one of {}", fmt_py(value.bind(py)), items)
            }
            Message::MissingProperty { name } => {
                format!(r#""{}" is a required property"#, name.bind(py))
            }
            Message::MissingDictKey { name } => format!(
                "data dictionary is missing required parameter {}",
                name.bind(py)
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
    pub(crate) fn new(message: String, path: &InstancePath) -> Self {
        Self {
            message: Message::Text(message),
            path: ErrorPath::from_instance_path(path),
            cause: None,
        }
    }

    /// Build from an unrendered [`Message`] — the constructor used on paths a
    /// union probes, where the error is usually thrown away.
    pub(crate) fn deferred(message: Message, path: &InstancePath) -> Self {
        Self {
            message,
            path: ErrorPath::from_instance_path(path),
            cause: None,
        }
    }

    /// [`deferred`](Self::deferred) that also chains `cause`: a union discards it
    /// with the error, but anything reaching Python carries the original.
    pub(crate) fn deferred_with_cause(message: Message, path: &InstancePath, cause: PyErr) -> Self {
        Self {
            message,
            path: ErrorPath::from_instance_path(path),
            cause: Some(cause),
        }
    }

    pub(crate) fn with_cause(message: String, path: &InstancePath, cause: PyErr) -> Self {
        Self {
            message: Message::Text(message),
            path: ErrorPath::from_instance_path(path),
            cause: Some(cause),
        }
    }
}

const _: () = assert!(std::mem::size_of::<SerdeError>() <= 120);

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
    #[allow(dead_code)] // used by encoders in a later task
    #[cold]
    #[inline(never)]
    pub(crate) fn push_index(&mut self, index: usize) {
        if let SerdeError::Schema(s) = self {
            s.path.push(PathSeg::Index(index));
        }
    }

    /// Attach a key segment while unwinding (innermost first); no-op for `Py`.
    #[allow(dead_code)] // used by encoders in a later task
    #[cold]
    #[inline(never)]
    pub(crate) fn push_key(&mut self, key: &Bound<'_, PyAny>) {
        if let SerdeError::Schema(s) = self {
            s.path.push(PathSeg::Key(key.clone().unbind()));
        }
    }

    /// Single conversion point to a Python error — invoked at the FFI boundary.
    pub(crate) fn into_py_err(self) -> PyErr {
        match self {
            SerdeError::Py(err) => err,
            SerdeError::Schema(s) => Python::attach(|py| {
                let path = s.path.render(py);
                let nested = s.cause.as_ref().and_then(|cause| {
                    let nested = cause.value(py).cast::<SchemaValidationError>().ok()?;
                    nested.try_borrow().ok()?.rerooted_errors(py, &path)
                });
                let errors =
                    nested.unwrap_or_else(|| vec![ErrorItem::new(s.message.render(py), path)]);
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
    pub(crate) fn from_user_callback(err: PyErr, path: &InstancePath) -> Self {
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
            SerdeError::Schema(SchemaError::with_cause(message, path, err))
        })
    }
}

pub(crate) type SerdeResult<T> = Result<T, SerdeError>;
