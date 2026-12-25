//! Passes libFuzzer inputs to `check` in `harness.py`: an exception there is a finding.
#![no_main]

use libfuzzer_sys::fuzz_target;
use pyo3::ffi::{PyImport_AppendInittab, PyObject};
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use serpyco_rs as _;

unsafe extern "C" {
    fn PyInit__serpyco_rs() -> *mut PyObject;
}

static CHECK: PyOnceLock<Py<PyAny>> = PyOnceLock::new();

fn or_abort<T>(py: Python<'_>, result: PyResult<T>) -> T {
    result.unwrap_or_else(|err| {
        err.print(py);
        std::process::abort()
    })
}

fn init(py: Python<'_>) -> PyResult<()> {
    let harness = py.import("harness")?;
    harness.call_method0("write_seeds")?;
    let _ = CHECK.set(py, harness.getattr("check")?.unbind());
    Ok(())
}

fuzz_target!(
    init: {
        let name = c"serpyco_rs._serpyco_rs";
        // SAFETY: called once, before the interpreter starts.
        unsafe { PyImport_AppendInittab(name.as_ptr(), Some(PyInit__serpyco_rs)) };
        Python::initialize();
        Python::attach(|py| or_abort(py, init(py)));
    },
    |data: &[u8]| {
        Python::attach(|py| {
            or_abort(py, CHECK.get(py).unwrap().call1(py, (data,)));
        });
    }
);
