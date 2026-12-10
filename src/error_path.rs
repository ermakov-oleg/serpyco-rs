//! Error path kept as unformatted segments and rendered only at the FFI boundary.
//!
//! Segments are attached innermost-first while an error unwinds, so the stored order
//! is the reverse of the rendered one.

use pyo3::prelude::*;
use thin_vec::ThinVec;

#[derive(Debug)]
pub(crate) enum PathSeg {
    Index(usize),
    Key(Py<PyAny>),
}

/// `Empty`, `Index` and `Key` need no allocation; `ThinVec` keeps `Many` at one pointer.
#[derive(Debug, Default)]
pub(crate) enum ErrorPath {
    #[default]
    Empty,
    Index(usize),
    Key(Py<PyAny>),
    /// Innermost segment first.
    Many(ThinVec<PathSeg>),
    /// Renders empty and ignores attaches; see `invalid_dict_load_err`.
    Detached,
}

const _: () = assert!(std::mem::size_of::<ErrorPath>() <= 16);

impl ErrorPath {
    pub(crate) fn push(&mut self, seg: PathSeg) {
        match std::mem::take(self) {
            ErrorPath::Detached => *self = ErrorPath::Detached,
            ErrorPath::Empty => {
                *self = match seg {
                    PathSeg::Index(i) => ErrorPath::Index(i),
                    PathSeg::Key(k) => ErrorPath::Key(k),
                }
            }
            first @ (ErrorPath::Index(_) | ErrorPath::Key(_)) => {
                let first = match first {
                    ErrorPath::Index(i) => PathSeg::Index(i),
                    ErrorPath::Key(k) => PathSeg::Key(k),
                    _ => unreachable!(),
                };
                let mut segs = ThinVec::with_capacity(4);
                segs.push(first);
                segs.push(seg);
                *self = ErrorPath::Many(segs);
            }
            ErrorPath::Many(mut segs) => {
                segs.push(seg);
                *self = ErrorPath::Many(segs);
            }
        }
    }

    #[allow(dead_code)] // consumed by the depth limit in a later task
    pub(crate) fn depth(&self) -> usize {
        match self {
            ErrorPath::Empty | ErrorPath::Detached => 0,
            ErrorPath::Index(_) | ErrorPath::Key(_) => 1,
            ErrorPath::Many(segs) => segs.len(),
        }
    }

    pub(crate) fn render(&self, py: Python<'_>) -> String {
        fn seg(py: Python<'_>, out: &mut String, seg: &PathSeg) {
            match seg {
                PathSeg::Index(i) => out.push_str(&i.to_string()),
                PathSeg::Key(k) => out.push_str(&k.bind(py).to_string()),
            }
        }
        let mut out = String::new();
        match self {
            ErrorPath::Empty | ErrorPath::Detached => {}
            ErrorPath::Index(i) => seg(py, &mut out, &PathSeg::Index(*i)),
            ErrorPath::Key(k) => out.push_str(&k.bind(py).to_string()),
            ErrorPath::Many(segs) => {
                for (n, s) in segs.iter().rev().enumerate() {
                    if n > 0 {
                        out.push('/');
                    }
                    seg(py, &mut out, s);
                }
            }
        }
        out
    }
}
