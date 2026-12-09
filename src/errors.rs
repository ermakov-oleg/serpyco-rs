//! Public Python exception types exposed by the extension.
//!
//! Defines the `pyclass` wrappers (`ValidationError`, `SchemaValidationError`,
//! `ErrorItem`) that are imported from Python. Construction of `PyErr` values
//! at the FFI boundary lives in `serde_error.rs`.

use pyo3::prelude::*;
use pyo3::pyclass::CompareOp;
use pyo3::types::PyList;
use pyo3::{exceptions, pyclass, pymethods, Py, PyErr, PyErrArguments, PyRef, PyTypeInfo};
use std::fmt::Debug;

#[pyclass(extends=exceptions::PyValueError, module="serpyco_rs", subclass)]
#[derive(Debug)]
pub(crate) struct ValidationError {
    #[pyo3(get)]
    pub(crate) message: String,
}

#[pymethods]
impl ValidationError {
    #[new]
    fn new(message: String) -> Self {
        ValidationError { message }
    }
    fn __str__(&self) -> String {
        self.message.clone()
    }
    fn __repr__(&self) -> String {
        format!("<ValidationError: '{}'>", self.message)
    }
}

#[pyclass(extends=exceptions::PyValueError, module="serpyco_rs")]
#[derive(Debug)]
pub(crate) struct DecodeError {
    #[pyo3(get)]
    message: String,
    /// Byte offset in the input where decoding failed.
    #[pyo3(get)]
    position: usize,
}

#[pymethods]
impl DecodeError {
    #[new]
    fn new(message: String, position: usize) -> Self {
        DecodeError { message, position }
    }
    fn __str__(&self) -> String {
        format!("{} (position {})", self.message, self.position)
    }
    fn __repr__(&self) -> String {
        format!("<DecodeError: '{}' at {}>", self.message, self.position)
    }
}

#[pyclass(extends=ValidationError, module="serpyco_rs")]
#[derive(Debug)]
pub(crate) struct SchemaValidationError {
    #[pyo3(get)]
    errors: Py<PyList>,
}

#[pymethods]
impl SchemaValidationError {
    #[new]
    pub(crate) fn new(message: String, errors: Py<PyList>) -> PyClassInitializer<Self> {
        PyClassInitializer::from(ValidationError::new(message))
            .add_subclass(SchemaValidationError { errors })
    }

    fn __str__(self_: PyRef<'_, Self>) -> String {
        let super_ = self_.as_ref(); // Get &ValidationError

        let mut result = String::new();
        result.push_str(&format!("{}:\n", super_.message));

        for error in self_.errors.bind(self_.py()).iter() {
            let message = match error.cast::<ErrorItem>() {
                Ok(cell) => cell.borrow().__str__(),
                Err(e) => format!("Error: {e}"),
            };
            result.push_str(&format!("- {message}\n"));
        }
        result
    }

    fn __repr__(self_: PyRef<'_, Self>) -> String {
        let super_ = self_.as_ref(); // Get &ValidationError

        let mut result = String::new();
        result.push_str("SchemaValidationError(\n");
        result.push_str(&format!("    message=\"{}\",\n", super_.message));
        result.push_str("    errors=[\n");
        for error in self_.errors.bind(self_.py()).iter() {
            let message = match error.cast::<ErrorItem>() {
                Ok(cell) => cell.borrow().__repr__(),
                Err(e) => format!("Error: {e}"),
            };
            result.push_str(&format!("        {message},\n"));
        }
        result.push_str("    ]\n)");
        result
    }
}

impl SchemaValidationError {
    /// `errors` re-rooted under `prefix`; `None` when empty so the caller keeps its own item.
    pub(crate) fn rerooted_errors(&self, py: Python<'_>, prefix: &str) -> Option<Vec<ErrorItem>> {
        let errors = self.errors.bind(py);
        if errors.is_empty() {
            return None;
        }
        let join = |inner: &str| match (prefix.is_empty(), inner.is_empty()) {
            (true, _) => inner.to_owned(),
            (_, true) => prefix.to_owned(),
            _ => format!("{prefix}/{inner}"),
        };
        let items =
            errors.iter().map(
                |item| match item.cast::<ErrorItem>().map(|i| i.try_borrow()) {
                    Ok(Ok(inner)) => {
                        ErrorItem::new(inner.message.clone(), join(&inner.instance_path))
                    }
                    _ => ErrorItem::new(item.to_string(), prefix.to_owned()),
                },
            );
        Some(items.collect())
    }
}

#[pyclass(module = "serpyco_rs")]
#[derive(Debug, Eq, Ord, PartialEq, PartialOrd)]
pub(crate) struct ErrorItem {
    #[pyo3(get, set)]
    message: String,
    #[pyo3(get)]
    instance_path: String,
}

#[pymethods]
impl ErrorItem {
    #[new]
    pub fn new(message: String, instance_path: String) -> Self {
        ErrorItem {
            message,
            instance_path,
        }
    }

    fn __str__(&self) -> String {
        format!("{} (instance_path='{}')", self.message, self.instance_path)
    }
    fn __repr__(&self) -> String {
        format!(
            "ErrorItem(message='{}', instance_path='{}')",
            self.message, self.instance_path
        )
    }
    fn __richcmp__(&self, other: &ErrorItem, op: CompareOp) -> bool {
        op.matches(self.cmp(other))
    }
}

pub(crate) trait ToPyErr {
    #[inline]
    fn new_err<A>(args: A) -> PyErr
    where
        A: PyErrArguments + Debug + 'static,
        Self: PyTypeInfo,
    {
        PyErr::new::<Self, A>(args)
    }
}

impl ToPyErr for ValidationError {}
impl ToPyErr for SchemaValidationError {}
impl ToPyErr for DecodeError {}
