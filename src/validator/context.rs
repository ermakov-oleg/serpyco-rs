use std::cell::Cell;

use pyo3::exceptions::PyRecursionError;

use crate::serde_error::{SerdeError, SerdeResult};

#[derive(Debug)]
pub struct Context {
    pub try_cast_from_string: bool,
    /// Depth of the currently active encoder recursion. Updated via
    /// `enter_depth` / `DepthGuard::drop`. Prevents stack overflow on cyclic
    /// or pathologically deep inputs by surfacing `PyRecursionError` once the
    /// counter crosses `max_depth`.
    depth: Cell<usize>,
    max_depth: usize,
    /// Set while an untagged union dumps with members that all take the value's outer type: a
    /// pass-through dump then refuses a value of another type, so the union can pick by inner
    /// types (#332). See `enter_strict_dump`.
    strict_dump: Cell<StrictDump>,
    /// Refusals by a strict dump check so far, to tell them from other schema errors.
    strict_refusals: Cell<u32>,
}

impl Context {
    pub fn new(try_cast_from_string: bool, max_depth: usize) -> Self {
        Context {
            try_cast_from_string,
            depth: Cell::new(0),
            max_depth,
            strict_dump: Cell::new(StrictDump::Off),
            strict_refusals: Cell::new(0),
        }
    }

    /// Increment the recursion counter and return a RAII guard that decrements
    /// it on drop. Returns an error when `max_depth` is exceeded. The guard
    /// must be bound to a local (e.g. `let _guard = ctx.enter_depth()?;`) so
    /// that its lifetime spans the recursive call.
    #[inline]
    pub fn enter_depth(&self) -> SerdeResult<DepthGuard<'_>> {
        let next = self.depth.get() + 1;
        if next > self.max_depth {
            return Err(SerdeError::Py(PyRecursionError::new_err(format!(
                "maximum recursion depth exceeded ({}); likely a cyclic graph or excessively deep structure",
                self.max_depth
            ))));
        }
        self.depth.set(next);
        Ok(DepthGuard { ctx: self })
    }
}

impl Context {
    /// Pass-through scalar dumps check the value's type.
    #[inline(always)]
    pub fn strict_dump(&self) -> bool {
        self.strict_dump.get() != StrictDump::Off
    }

    /// Entity dumps check the value's class too, instead of reading any object's attributes.
    #[inline(always)]
    pub fn strict_entity_dump(&self) -> bool {
        self.strict_dump.get() == StrictDump::Full
    }

    #[inline(always)]
    pub fn strict_refusals(&self) -> u32 {
        self.strict_refusals.get()
    }

    #[inline(always)]
    pub fn set_strict_refusals(&self, count: u32) {
        self.strict_refusals.set(count);
    }

    #[inline]
    pub fn count_strict_refusal(&self) {
        self.strict_refusals
            .set(self.strict_refusals.get().wrapping_add(1));
    }

    /// Set the strict dump level until the guard drops, which restores the previous one.
    #[inline]
    pub fn enter_strict_dump(&self, level: StrictDump) -> StrictDumpGuard<'_> {
        let previous = self.strict_dump.replace(level);
        StrictDumpGuard {
            ctx: self,
            previous,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StrictDump {
    Off,
    /// Scalars only: a union's retry, which still takes a duck-typed entity as the codec does.
    Scalars,
    Full,
}

pub struct StrictDumpGuard<'a> {
    ctx: &'a Context,
    previous: StrictDump,
}

impl Drop for StrictDumpGuard<'_> {
    #[inline]
    fn drop(&mut self) {
        self.ctx.strict_dump.set(self.previous);
    }
}

pub struct DepthGuard<'a> {
    ctx: &'a Context,
}

impl Drop for DepthGuard<'_> {
    #[inline]
    fn drop(&mut self) {
        self.ctx.depth.set(self.ctx.depth.get() - 1);
    }
}
