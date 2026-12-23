//! Where the current thread's stack ends.
//!
//! Not the `stacker` crate: its assembly does not build for s390x with the manylinux toolchain.

thread_local! {
    // Cached: glibc reads /proc/self/maps to answer for the main thread.
    static LIMIT: Option<usize> = os_limit();
}

/// Lowest address of the current thread's stack; `None` if the platform does not tell.
#[inline]
pub fn limit() -> Option<usize> {
    LIMIT.with(|limit| *limit)
}

#[cfg(target_os = "macos")]
fn os_limit() -> Option<usize> {
    // SAFETY: both calls only read the attributes of the calling thread.
    unsafe {
        let thread = libc::pthread_self();
        let top = libc::pthread_get_stackaddr_np(thread) as usize;
        top.checked_sub(libc::pthread_get_stacksize_np(thread))
    }
}

#[cfg(all(target_os = "linux", target_env = "gnu"))]
fn os_limit() -> Option<usize> {
    let mut attr = std::mem::MaybeUninit::uninit();
    let mut lowest = std::ptr::null_mut();
    let mut size = 0;
    // SAFETY: `attr` is initialized once `pthread_getattr_np` returns 0, and destroyed once.
    unsafe {
        if libc::pthread_getattr_np(libc::pthread_self(), attr.as_mut_ptr()) != 0 {
            return None;
        }
        let status = libc::pthread_attr_getstack(attr.as_ptr(), &mut lowest, &mut size);
        libc::pthread_attr_destroy(attr.as_mut_ptr());
        (status == 0).then_some(lowest as usize)
    }
}

#[cfg(windows)]
fn os_limit() -> Option<usize> {
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetCurrentThreadStackLimits(low: *mut usize, high: *mut usize);
    }
    let (mut low, mut high) = (0, 0);
    // SAFETY: the call only writes the two limits.
    unsafe { GetCurrentThreadStackLimits(&mut low, &mut high) };
    Some(low)
}

// musl reports only the part of the main thread's stack mapped so far, a few dozen levels.
#[cfg(not(any(
    target_os = "macos",
    all(target_os = "linux", target_env = "gnu"),
    windows
)))]
fn os_limit() -> Option<usize> {
    None
}
