use pyo3::prelude::PyAnyMethods;
use pyo3::types::{
    PyDate, PyDateAccess, PyDateTime, PyDelta, PyDeltaAccess, PyTime, PyTimeAccess, PyTzInfo,
    PyTzInfoAccess,
};
use pyo3::{Bound, PyErr, PyResult, Python};
use pyo3_ffi::PyTimeZone_FromOffset;
use speedate::{
    Date, DateTime, MicrosecondsPrecisionOverflowBehavior, ParseError, Time, TimeConfig,
};

use crate::errors::{ToPyErr, ValidationError};

const TIME_CONFIG: TimeConfig = TimeConfig {
    microseconds_precision_overflow_behavior: MicrosecondsPrecisionOverflowBehavior::Truncate,
    unix_timestamp_offset: None,
};

#[inline]
pub(crate) fn parse_datetime<'py>(
    py: Python<'py>,
    value: &str,
) -> PyResult<Bound<'py, PyDateTime>> {
    let datetime = DateTime::parse_bytes_rfc3339_with_config(value.as_ref(), &TIME_CONFIG)
        .map_err(InnerParseError::from)?;
    PyDateTime::new(
        py,
        datetime.date.year.into(),
        datetime.date.month,
        datetime.date.day,
        datetime.time.hour,
        datetime.time.minute,
        datetime.time.second,
        datetime.time.microsecond,
        time_as_tzinfo(py, &datetime.time)?.as_ref(),
    )
}

#[inline]
pub(crate) fn parse_time<'py>(py: Python<'py>, value: &str) -> PyResult<Bound<'py, PyTime>> {
    let time = Time::parse_bytes_with_config(value.as_ref(), &TIME_CONFIG)
        .map_err(InnerParseError::from)?;
    PyTime::new(
        py,
        time.hour,
        time.minute,
        time.second,
        time.microsecond,
        time_as_tzinfo(py, &time)?.as_ref(),
    )
}

#[inline]
pub(crate) fn parse_date<'py>(py: Python<'py>, value: &str) -> PyResult<Bound<'py, PyDate>> {
    // Not `parse_str`: it also reads whole-day unix timestamps like "86400".
    let date = Date::parse_str_rfc3339(value).map_err(InnerParseError::from)?;
    PyDate::new(py, date.year.into(), date.month, date.day)
}

#[inline]
fn time_as_tzinfo<'py>(py: Python<'py>, time: &Time) -> PyResult<Option<Bound<'py, PyTzInfo>>> {
    match time.tz_offset {
        // `Z` / `+00:00` is the overwhelmingly common case, and CPython's
        // `timezone.utc` singleton is exactly what `PyTimeZone_FromOffset` of a
        // zero delta would return — so take it straight from the datetime C API
        // instead of allocating a `timedelta` and interning a tzinfo per value.
        Some(0) => Ok(Some(PyTzInfo::utc(py)?.to_owned())),
        Some(offset) => {
            let delta = PyDelta::new(py, 0, offset, 0, true)?;

            let ptr = unsafe { PyTimeZone_FromOffset(delta.as_ptr()) };
            if ptr.is_null() {
                return Err(PyErr::fetch(py));
            }
            let tzinfo = unsafe { Bound::from_owned_ptr(py, ptr) };

            Ok(Some(tzinfo.cast_into()?))
        }
        None => Ok(None),
    }
}

struct InnerParseError(ParseError);

impl From<ParseError> for InnerParseError {
    fn from(other: ParseError) -> Self {
        Self(other)
    }
}

impl From<InnerParseError> for PyErr {
    fn from(e: InnerParseError) -> Self {
        ValidationError::new_err(format!("Fail parse datetime {:?}", e.0.to_string()))
    }
}

/// ISO 8601 text on the stack: going through speedate's `Display` cost a heap `String` per value.
pub(crate) struct IsoText {
    buf: [u8; Self::MAX_LEN],
    len: usize,
}

impl IsoText {
    const MAX_LEN: usize = "2024-01-01T00:00:00.000000+00:00:00".len();

    #[inline(always)]
    fn new() -> Self {
        Self {
            buf: [0; Self::MAX_LEN],
            len: 0,
        }
    }

    #[inline(always)]
    fn byte(&mut self, b: u8) {
        self.buf[self.len] = b;
        self.len += 1;
    }

    /// `v` in exactly `N` decimal digits.
    #[inline(always)]
    fn digits<const N: usize>(&mut self, mut v: u32) {
        let out = &mut self.buf[self.len..self.len + N];
        for slot in out.iter_mut().rev() {
            *slot = b'0' + (v % 10) as u8;
            v /= 10;
        }
        self.len += N;
    }

    #[inline(always)]
    fn date(&mut self, value: &impl PyDateAccess) {
        self.digits::<4>(value.get_year() as u32);
        self.byte(b'-');
        self.digits::<2>(value.get_month().into());
        self.byte(b'-');
        self.digits::<2>(value.get_day().into());
    }

    #[inline(always)]
    fn time(&mut self, value: &impl PyTimeAccess, tz_offset: Option<i32>) {
        self.digits::<2>(value.get_hour().into());
        self.byte(b':');
        self.digits::<2>(value.get_minute().into());
        self.byte(b':');
        self.digits::<2>(value.get_second().into());
        let microsecond = value.get_microsecond();
        if microsecond != 0 {
            self.byte(b'.');
            self.digits::<6>(microsecond);
        }
        match tz_offset {
            None => {}
            Some(0) => self.byte(b'Z'),
            Some(offset) => self.offset(offset),
        }
    }

    fn offset(&mut self, offset: i32) {
        self.byte(if offset < 0 { b'-' } else { b'+' });
        let offset = offset.unsigned_abs();
        self.digits::<2>(offset / 3600);
        self.byte(b':');
        self.digits::<2>(offset / 60 % 60);
        let seconds = offset % 60;
        if seconds != 0 {
            self.byte(b':');
            self.digits::<2>(seconds);
        }
    }
}

impl std::ops::Deref for IsoText {
    type Target = str;

    #[inline(always)]
    fn deref(&self) -> &str {
        // SAFETY: only ASCII is ever written.
        unsafe { std::str::from_utf8_unchecked(&self.buf[..self.len]) }
    }
}

#[inline]
pub(crate) fn dump_datetime(
    value: &Bound<PyDateTime>,
    naive_datetime_to_utc: bool,
) -> PyResult<IsoText> {
    let tz_offset = to_tz_offset(value, Some(value))?.or(naive_datetime_to_utc.then_some(0));
    let mut text = IsoText::new();
    text.date(value);
    text.byte(b'T');
    text.time(value, tz_offset);
    Ok(text)
}

#[inline]
pub(crate) fn dump_time(value: &Bound<PyTime>) -> PyResult<IsoText> {
    let tz_offset = to_tz_offset(value, None)?;
    let mut text = IsoText::new();
    text.time(value, tz_offset);
    Ok(text)
}

#[inline]
pub(crate) fn dump_date(value: &Bound<PyDate>) -> IsoText {
    let mut text = IsoText::new();
    text.date(value);
    text
}

fn to_tz_offset(
    value: &dyn PyTzInfoAccess,
    datetime: Option<&Bound<PyDateTime>>,
) -> PyResult<Option<i32>> {
    let tzinfo = value.get_tzinfo();
    if tzinfo.is_none() {
        return Ok(None);
    }
    let tzinfo = tzinfo.unwrap();
    // `timezone.utc.utcoffset(...)` is always zero, so recognizing the singleton
    // by identity saves a Python-level call on the dominant case.
    if tzinfo.is(PyTzInfo::utc(tzinfo.py())?) {
        return Ok(Some(0));
    }
    let offset = tzinfo.call_method1("utcoffset", (datetime,))?;
    if offset.is_none() {
        return Ok(None);
    }
    let offset = offset.cast::<PyDelta>()?;
    Ok(Some(offset.get_days() * 86400 + offset.get_seconds()))
}
