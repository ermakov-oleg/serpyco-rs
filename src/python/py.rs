use std::os::raw::c_int;

use pyo3::exceptions::PyOverflowError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyString, PyTuple, PyType};
use pyo3::{ffi, PyErr, PyResult, Python};
use pyo3_ffi::Py_ssize_t;

use super::macros::ffi;

#[cold]
#[inline(never)]
fn err_size_overflow() -> PyErr {
    PyOverflowError::new_err("collection size exceeds Py_ssize_t::MAX")
}

#[cold]
#[inline(never)]
fn err_alloc_failed(py: Python) -> PyErr {
    PyErr::fetch(py)
}

#[inline(always)]
fn cast_size(size: usize) -> Result<Py_ssize_t, ()> {
    if size <= Py_ssize_t::MAX as usize {
        Ok(size as Py_ssize_t)
    } else {
        Err(())
    }
}

#[inline(always)]
pub(crate) fn create_py_list(py: Python, size: usize) -> PyResult<Bound<PyList>> {
    let size = cast_size(size).map_err(|_| err_size_overflow())?;
    let ptr = unsafe { ffi::PyList_New(size) };
    if ptr.is_null() {
        return Err(err_alloc_failed(py));
    }
    Ok(unsafe { Bound::from_owned_ptr(py, ptr).cast_into_unchecked() })
}

/// Item `index` of a caller's list, which item callbacks (or, free-threaded, other threads)
/// may resize mid-loop: a shrunk list is an error, never a read past its end (#345).
#[inline(always)]
pub(crate) fn py_list_get_item<'a>(
    list: &'a Bound<'a, PyList>,
    index: usize,
) -> PyResult<Bound<'a, PyAny>> {
    // `PyList_GetItemRef`: bounds-checked against the live size and safe against a
    // concurrent resize or item replacement.
    #[cfg(any(Py_LIMITED_API, PyPy, Py_GIL_DISABLED))]
    return list.get_item(index).map_err(|err| {
        if err.is_instance_of::<pyo3::exceptions::PyIndexError>(list.py()) {
            err_list_changed_size()
        } else {
            err
        }
    });
    // With the GIL, the size can only change in code we called between items, so checking
    // it before each borrowed read is enough.
    #[cfg(not(any(Py_LIMITED_API, PyPy, Py_GIL_DISABLED)))]
    {
        if index >= list.len() {
            return Err(err_list_changed_size());
        }
        // Safety: `index < list.len()`, checked just above with the GIL held.
        Ok(unsafe { list.get_item_unchecked(index) })
    }
}

#[cold]
#[inline(never)]
fn err_list_changed_size() -> PyErr {
    pyo3::exceptions::PyRuntimeError::new_err("list changed size during serialization")
}

#[inline]
pub(crate) fn py_list_set_item(list: &Bound<PyList>, index: usize, value: Bound<PyAny>) {
    // Safety: caller invariant — `index` always comes from `0..list.len()`,
    // and `list.len()` was validated via `size_to_py_ssize_t` at creation.
    debug_assert!(index <= Py_ssize_t::MAX as usize);
    let index = index as Py_ssize_t;
    #[cfg(not(Py_LIMITED_API))]
    ffi!(PyList_SET_ITEM(list.as_ptr(), index, value.into_ptr()));
    #[cfg(Py_LIMITED_API)]
    ffi!(PyList_SetItem(list.as_ptr(), index, value.into_ptr()));
}

// Private CPython API: the binding was removed from pyo3-ffi 0.28+, but the
// symbol is still exported by all supported CPython versions (incl. 3.15t).
// On Windows this needs the import library, which pyo3 0.29+ no longer links
// (raw-dylib) — build.rs restores it.
extern "C" {
    fn _PyDict_NewPresized(minused: Py_ssize_t) -> *mut ffi::PyObject;
}

#[inline(always)]
pub(crate) fn create_py_dict_known_size(py: Python, size: usize) -> PyResult<Bound<PyDict>> {
    let size = cast_size(size).map_err(|_| err_size_overflow())?;
    let ptr = unsafe { _PyDict_NewPresized(size) };
    if ptr.is_null() {
        return Err(err_alloc_failed(py));
    }
    Ok(unsafe { Bound::from_owned_ptr(py, ptr).cast_into_unchecked() })
}

#[inline]
pub(crate) fn py_dict_set_item(
    list: &Bound<PyDict>,
    key: *mut ffi::PyObject,
    value: Bound<PyAny>,
) -> PyResult<()> {
    // todo: Check performance
    let result = ffi!(PyDict_SetItem(list.as_ptr(), key, value.as_ptr()));
    error_on_minusone(result)
}

/// Set attribute by calling the object's type `tp_setattro` slot directly.
///
/// `PyObject_SetAttr` (which `Bound::setattr` ultimately calls) interns the
/// attribute name on every call via `PyUnicode_InternInPlace`. The attribute
/// names we store come from `Py<PyString>` allocated once at serializer
/// build-time and are already interned, so that work is pure overhead.
/// Calling `tp_setattro` directly skips the intern step.
#[inline]
pub(crate) fn set_attr_unchecked(
    obj: &Bound<PyAny>,
    name: *mut ffi::PyObject,
    value: Bound<PyAny>,
) -> PyResult<()> {
    let result = unsafe {
        let tp = ffi::Py_TYPE(obj.as_ptr());
        match (*tp).tp_setattro {
            Some(setattro) => setattro(obj.as_ptr(), name, value.as_ptr()),
            None => ffi::PyObject_SetAttr(obj.as_ptr(), name, value.as_ptr()),
        }
    };
    error_on_minusone(result)
}

/// Allocate an instance of `cls` via its `tp_alloc` slot, without calling
/// `__new__`/`__init__`.
///
/// Equivalent to the `object.__new__(cls)` call it replaces: for classes defined
/// in Python `object.__new__` reduces to `type->tp_alloc(type, 0)` plus call
/// machinery (argument tuple, `PyObject_Call`, excess-args checks that never fire
/// here), and `__init__`/`__post_init__` were never invoked on this path either.
/// A custom `tp_alloc` from a C-level metaclass is honored, matching what
/// `object.__new__` would do. `PyType_GenericAlloc` returns zero-initialized
/// memory and handles GC tracking itself.
///
/// Caller invariant: every dataclass field must be assigned via setattr before
/// the instance is handed to user code.
#[inline]
pub(crate) fn create_instance<'py>(cls: &Bound<'py, PyType>) -> PyResult<Bound<'py, PyAny>> {
    let tp = cls.as_type_ptr();
    let ptr = unsafe {
        let alloc = (*tp).tp_alloc.unwrap_or(ffi::PyType_GenericAlloc);
        alloc(tp, 0)
    };
    if ptr.is_null() {
        return Err(err_alloc_failed(cls.py()));
    }
    Ok(unsafe { Bound::from_owned_ptr(cls.py(), ptr) })
}

/// Set attribute via `PyObject_GenericSetAttr`, bypassing the type's `tp_setattro`.
///
/// Used for frozen dataclasses: their `__setattr__` raises `FrozenInstanceError`,
/// so fields must be written the way `object.__setattr__` would. Calling the C
/// function directly skips the bound-method call machinery (argument tuple,
/// wrapper descriptor) that `object.__setattr__(obj, name, value)` pays per field.
#[inline]
pub(crate) fn generic_set_attr(
    obj: &Bound<PyAny>,
    name: *mut ffi::PyObject,
    value: Bound<PyAny>,
) -> PyResult<()> {
    let result = unsafe { ffi::PyObject_GenericSetAttr(obj.as_ptr(), name, value.as_ptr()) };
    error_on_minusone(result)
}

#[inline(always)]
pub(crate) fn create_py_tuple(py: Python, size: usize) -> PyResult<Bound<PyTuple>> {
    let size = cast_size(size).map_err(|_| err_size_overflow())?;
    let ptr = unsafe { ffi::PyTuple_New(size) };
    if ptr.is_null() {
        return Err(err_alloc_failed(py));
    }
    Ok(unsafe { Bound::from_owned_ptr(py, ptr).cast_into_unchecked() })
}

#[inline]
pub(crate) fn py_tuple_set_item(list: &Bound<PyTuple>, index: usize, value: Bound<PyAny>) {
    // Safety: caller invariant — `index` always comes from `0..tuple.len()`,
    // and `tuple.len()` was validated via `size_to_py_ssize_t` at creation.
    debug_assert!(index <= Py_ssize_t::MAX as usize);
    let index = index as Py_ssize_t;
    ffi!(PyTuple_SetItem(list.as_ptr(), index, value.into_ptr()));
}

#[inline]
pub(crate) fn error_on_minusone(result: c_int) -> PyResult<()> {
    if result != -1 {
        Ok(())
    } else {
        Err(Python::attach(PyErr::fetch))
    }
}

/// Build a `str` from bytes already known to be pure ASCII, skipping CPython's
/// maxchar re-scan inside `PyUnicode_FromStringAndSize`: allocate the compact
/// ASCII representation directly and memcpy the payload.
///
/// # Safety
/// `bytes` must be ASCII-only (every byte < 0x80).
#[inline(always)]
pub(crate) unsafe fn pystring_ascii_new<'py>(
    py: Python<'py>,
    bytes: &[u8],
) -> PyResult<Bound<'py, PyString>> {
    let obj = ffi::PyUnicode_New(bytes.len() as Py_ssize_t, 127);
    if obj.is_null() {
        return Err(err_alloc_failed(py));
    }
    debug_assert!(bytes.is_ascii());
    std::ptr::copy_nonoverlapping(bytes.as_ptr(), ffi::PyUnicode_1BYTE_DATA(obj), bytes.len());
    Ok(Bound::from_owned_ptr(py, obj).cast_into_unchecked())
}

/// `PyString::new` for non-ASCII text, sized exactly up front: CPython's decoder widens and
/// resizes its buffer per string. ASCII text should take `pystring_ascii_new`.
#[inline]
pub(crate) fn pystring_utf8_new<'py>(py: Python<'py>, s: &str) -> PyResult<Bound<'py, PyString>> {
    let bytes = s.as_bytes();
    // A str must use its narrowest kind and flag ASCII (CPython compares kinds before data);
    // the widest lead byte gives both: < 0x80 is ASCII, < 0xC4 tops out at U+00FF, < 0xF0 at U+FFFF.
    let max_byte = bytes.iter().fold(0u8, |m, &b| m.max(b));
    let Ok(size) = cast_size(count_chars(bytes)) else {
        return Err(err_size_overflow());
    };
    unsafe {
        if max_byte < 0xC4 {
            let obj = pyunicode_new(py, size, if max_byte < 0x80 { 0x7F } else { 0xFF })?;
            write_ucs1(bytes, ffi::PyUnicode_1BYTE_DATA(obj));
            Ok(Bound::from_owned_ptr(py, obj).cast_into_unchecked())
        } else if max_byte < 0xF0 {
            let obj = pyunicode_new(py, size, 0xFFFF)?;
            write_ucs2(bytes, ffi::PyUnicode_2BYTE_DATA(obj));
            Ok(Bound::from_owned_ptr(py, obj).cast_into_unchecked())
        } else {
            let obj = pyunicode_new(py, size, 0x10FFFF)?;
            write_ucs4(s, ffi::PyUnicode_4BYTE_DATA(obj));
            Ok(Bound::from_owned_ptr(py, obj).cast_into_unchecked())
        }
    }
}

#[inline(always)]
unsafe fn pyunicode_new(
    py: Python<'_>,
    size: Py_ssize_t,
    max_char: ffi::Py_UCS4,
) -> PyResult<*mut ffi::PyObject> {
    let obj = ffi::PyUnicode_New(size, max_char);
    if obj.is_null() {
        return Err(err_alloc_failed(py));
    }
    Ok(obj)
}

/// Every byte except a continuation byte (0x80..=0xBF, i.e. < -0x40 as i8) starts a char.
#[inline(always)]
fn count_chars(bytes: &[u8]) -> usize {
    // `filter().count()` widens each byte to a `usize` lane: ~4 Ir/byte on x86, which made long
    // Cyrillic slower than CPython's decoder (#319). A `u8` sum per 128-byte block stays in byte lanes.
    bytes
        .chunks(128)
        .map(|block| {
            block
                .iter()
                .fold(0u8, |n, &b| n + u8::from((b as i8) >= -0x40)) as usize
        })
        .sum()
}

/// Decode valid UTF-8 whose chars are all below U+0100 (1- and 2-byte sequences).
/// `data` must hold `count_chars(bytes)` units.
#[inline(always)]
unsafe fn write_ucs1(bytes: &[u8], data: *mut u8) {
    let (mut i, mut o) = (0, 0);
    while let Some(&b0) = bytes.get(i) {
        if b0 < 0x80 {
            *data.add(o) = b0;
            i += 1;
        } else {
            *data.add(o) = (b0 << 6) | (*bytes.get_unchecked(i + 1) & 0x3F);
            i += 2;
        }
        o += 1;
    }
}

/// Decode valid UTF-8 whose chars are all below U+10000 (1- to 3-byte sequences).
/// `data` must hold `count_chars(bytes)` units.
#[inline(always)]
unsafe fn write_ucs2(bytes: &[u8], data: *mut u16) {
    let (mut i, mut o) = (0, 0);
    while let Some(&b0) = bytes.get(i) {
        let b0 = u16::from(b0);
        *data.add(o) = if b0 < 0x80 {
            i += 1;
            b0
        } else if b0 < 0xE0 {
            i += 2;
            ((b0 & 0x1F) << 6) | (u16::from(*bytes.get_unchecked(i - 1)) & 0x3F)
        } else {
            i += 3;
            (b0 << 12)
                | ((u16::from(*bytes.get_unchecked(i - 2)) & 0x3F) << 6)
                | (u16::from(*bytes.get_unchecked(i - 1)) & 0x3F)
        };
        o += 1;
    }
}

/// `data` must hold `s.chars().count()` units.
#[inline(always)]
unsafe fn write_ucs4(s: &str, data: *mut u32) {
    for (i, c) in s.chars().enumerate() {
        data.add(i).write(c as u32);
    }
}

/// `PyString::new` with an ASCII fast path: one cheap vectorized `is_ascii`
/// scan, then the direct compact-ASCII constructor; non-ASCII goes through
/// `pystring_utf8_new`. Use on hot paths that materialize parsed strings.
#[inline(always)]
pub(crate) fn create_py_string<'py>(py: Python<'py>, s: &str) -> PyResult<Bound<'py, PyString>> {
    let bytes = s.as_bytes();
    if bytes.is_ascii() {
        unsafe { pystring_ascii_new(py, bytes) }
    } else {
        pystring_utf8_new(py, s)
    }
}

/// `PyString::to_str` that reads ASCII text in place, without the C call. PyO3 does not expose
/// the string's state bits on 3.14+, and free-threaded 3.13 may change them concurrently, so
/// there every string takes the call.
#[inline(always)]
pub(crate) fn py_str_as_str<'a>(s: &'a Bound<'_, PyString>) -> PyResult<&'a str> {
    #[cfg(not(any(Py_3_14, Py_GIL_DISABLED, Py_LIMITED_API, PyPy, GraalPy)))]
    // Safety: a compact ASCII `str` keeps `length` immutable ASCII bytes inline.
    unsafe {
        let ptr = s.as_ptr();
        if ffi::PyUnicode_IS_COMPACT_ASCII(ptr) != 0 {
            let data = ffi::PyUnicode_1BYTE_DATA(ptr);
            let len = ffi::PyUnicode_GET_LENGTH(ptr) as usize;
            return Ok(std::str::from_utf8_unchecked(std::slice::from_raw_parts(
                data, len,
            )));
        }
    }
    s.to_str()
}
