use std::cell::Cell;

use pyo3::exceptions::PyRecursionError;

use crate::serde_error::{SerdeError, SerdeResult};
use crate::stack;

#[derive(Debug)]
pub struct Context {
    pub try_cast_from_string: bool,
    /// Depth of the currently active encoder recursion. Updated via
    /// `enter_depth` / `DepthGuard::drop`. Prevents stack overflow on cyclic
    /// or pathologically deep inputs by surfacing `PyRecursionError` once the
    /// counter crosses `max_depth`.
    depth: Cell<usize>,
    max_depth: usize,
    /// Lowest stack address a recursive call may start from: `max_depth` counts levels, whose
    /// frames vary by schema and build, so on a small thread stack it alone comes too late.
    stack_floor: usize,
}

/// Stack left for whatever runs between two depth checks. Not scaled to the stack left: a
/// serializer called back from Python near the end would keep too little of the little left.
const STACK_RESERVE: usize = 64 * 1024;

#[inline(always)]
fn stack_position() -> usize {
    let marker = 0u8;
    std::hint::black_box(&raw const marker).addr()
}

fn stack_floor() -> usize {
    match stack::limit() {
        // Below the limit is a stack that is not the thread's own, e.g. a coroutine's.
        Some(limit) if limit <= stack_position() => limit + STACK_RESERVE,
        _ => 0,
    }
}

impl Context {
    pub fn new(try_cast_from_string: bool, max_depth: usize) -> Self {
        Context {
            try_cast_from_string,
            depth: Cell::new(0),
            max_depth,
            stack_floor: stack_floor(),
        }
    }

    /// Increment the recursion counter and return a RAII guard that decrements
    /// it on drop. Returns an error when `max_depth` is exceeded. The guard
    /// must be bound to a local (e.g. `let _guard = ctx.enter_depth()?;`) so
    /// that its lifetime spans the recursive call.
    #[inline]
    pub fn enter_depth(&self) -> SerdeResult<DepthGuard<'_>> {
        let next = self.depth.get() + 1;
        if next > self.max_depth || stack_position() < self.stack_floor {
            return Err(self.too_deep(next));
        }
        self.depth.set(next);
        Ok(DepthGuard { ctx: self })
    }

    #[cold]
    #[inline(never)]
    fn too_deep(&self, depth: usize) -> SerdeError {
        SerdeError::Py(PyRecursionError::new_err(if depth > self.max_depth {
            format!(
                "maximum recursion depth exceeded ({}); likely a cyclic graph or excessively deep structure",
                self.max_depth
            )
        } else {
            format!(
                "thread stack exhausted at recursion depth {depth}; use a larger thread stack or a less nested structure"
            )
        }))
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
