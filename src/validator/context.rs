use std::cell::{Cell, RefCell};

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
    /// (union, value) pairs whose untagged member pick is being dumped (#332).
    picking: RefCell<Vec<(usize, usize)>>,
}

impl Context {
    pub fn new(try_cast_from_string: bool, max_depth: usize) -> Self {
        Context {
            try_cast_from_string,
            depth: Cell::new(0),
            max_depth,
            picking: RefCell::new(Vec::new()),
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

    #[inline]
    pub fn depth(&self) -> usize {
        self.depth.get()
    }

    #[inline]
    pub fn max_depth(&self) -> usize {
        self.max_depth
    }

    /// Marks `union` as dumping `value`. Met again inside that dump, the value contains itself:
    /// a deep pick may then prove a member by a fallback at the back edge and go round forever.
    pub fn enter_pick(&self, union: usize, value: usize) -> SerdeResult<PickGuard<'_>> {
        let mut picking = self.picking.borrow_mut();
        if picking.contains(&(union, value)) {
            return Err(SerdeError::Py(PyRecursionError::new_err(
                "the value contains itself, so an untagged union cannot pick a member for it",
            )));
        }
        picking.push((union, value));
        Ok(PickGuard { ctx: self })
    }
}

pub struct PickGuard<'a> {
    ctx: &'a Context,
}

impl Drop for PickGuard<'_> {
    fn drop(&mut self) {
        self.ctx.picking.borrow_mut().pop();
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
