/// The exact set JSON requires escaping: `"`, `\` and control chars.
#[inline(always)]
fn needs_escape(b: u8) -> bool {
    b < 0x20 || b == b'"' || b == b'\\'
}

const LANE: u64 = 0x0101_0101_0101_0101;
const HIGH: u64 = 0x8080_8080_8080_8080;

/// Per-byte SWAR predicate: high bit set in every lane holding a byte that needs
/// escaping. Bytes >= 0x80 (UTF-8 continuations) never match — `!word` clears
/// their lane — so multi-byte sequences pass through untouched.
///
/// SWAR rather than a SIMD crate: a `#[target_feature(avx2)]` escape cannot be
/// inlined into callers that lack the feature, so every string paid a call.
///
/// ONLY THE LOWEST SET LANE IS TRUSTWORTHY: a borrow out of lane k can spuriously
/// set lane k+1, and such a borrow happens exactly when lane k itself matches, so
/// false positives always sit *above* a true one. Hence the caller must take one
/// byte per word and recompute.
#[inline(always)]
fn escape_lanes(word: u64) -> u64 {
    let below_0x20 = word.wrapping_sub(0x20 * LANE) & !word;
    let quote = word ^ (0x22 * LANE);
    let quote = quote.wrapping_sub(LANE) & !quote;
    let backslash = word ^ (0x5C * LANE);
    let backslash = backslash.wrapping_sub(LANE) & !backslash;
    (below_0x20 | quote | backslash) & HIGH
}

/// Write one byte in its JSON-escaped form. Matches `json.dumps`/serde_json:
/// short forms for `\b\t\n\f\r`, lowercase `\u00XX` for the other controls.
#[cold]
#[inline(never)]
fn write_escaped_byte(buf: &mut Vec<u8>, b: u8) {
    match b {
        b'"' => buf.extend_from_slice(br#"\""#),
        b'\\' => buf.extend_from_slice(br"\\"),
        0x08 => buf.extend_from_slice(br"\b"),
        0x09 => buf.extend_from_slice(br"\t"),
        0x0A => buf.extend_from_slice(br"\n"),
        0x0C => buf.extend_from_slice(br"\f"),
        0x0D => buf.extend_from_slice(br"\r"),
        _ => {
            const HEX: &[u8; 16] = b"0123456789abcdef";
            buf.extend_from_slice(&[
                b'\\',
                b'u',
                b'0',
                b'0',
                HEX[(b >> 4) as usize],
                HEX[(b & 0x0F) as usize],
            ]);
        }
    }
}

/// Append `bytes` JSON-escaped (without the surrounding quotes), copying clean runs
/// in bulk and escaping byte by byte only where needed.
pub(super) fn escape_into(buf: &mut Vec<u8>, bytes: &[u8]) {
    let mut clean_from = 0;
    let mut i = 0;

    while i + 8 <= bytes.len() {
        let word = u64::from_le_bytes(bytes[i..i + 8].try_into().expect("8-byte chunk"));
        let lanes = escape_lanes(word);
        if lanes == 0 {
            i += 8;
            continue;
        }
        let at = i + (lanes.trailing_zeros() / 8) as usize;
        buf.extend_from_slice(&bytes[clean_from..at]);
        write_escaped_byte(buf, bytes[at]);
        i = at + 1;
        clean_from = i;
    }

    while i < bytes.len() {
        let b = bytes[i];
        if needs_escape(b) {
            buf.extend_from_slice(&bytes[clean_from..i]);
            write_escaped_byte(buf, b);
            clean_from = i + 1;
        }
        i += 1;
    }
    buf.extend_from_slice(&bytes[clean_from..]);
}

/// Up to 7 bytes as a little-endian word, padded with spaces, which never match
/// [`escape_lanes`].
#[inline(always)]
fn load_short(bytes: &[u8]) -> u64 {
    let len = bytes.len();
    debug_assert!(len < 8);
    let word = if len >= 4 {
        let head = u32::from_le_bytes(bytes[..4].try_into().expect("4 bytes"));
        let tail = u32::from_le_bytes(bytes[len - 4..].try_into().expect("4 bytes"));
        u64::from(head) | u64::from(tail) << ((len - 4) * 8)
    } else if len > 0 {
        let mid = len / 2;
        u64::from(bytes[0])
            | u64::from(bytes[mid]) << (mid * 8)
            | u64::from(bytes[len - 1]) << ((len - 1) * 8)
    } else {
        0
    };
    word | (0x20 * LANE) << (len * 8)
}

/// Append `s` as a JSON string, quotes included. Each word is stored while it is checked, so
/// clean text is read once and needs no `memcpy` call.
#[inline]
pub(super) fn write_quoted(buf: &mut Vec<u8>, s: &str) {
    let bytes = s.as_bytes();
    let len = bytes.len();
    // The quotes, plus a whole word for a string shorter than one.
    buf.reserve(len + 2 + 8);
    let start = buf.len() + 1;
    let mut clean = 0;
    // Safety: every write ends within `start + max(len, 8)`, inside the reserved space;
    // every read ends within `bytes`; `set_len` covers only bytes written before it.
    unsafe {
        let src = bytes.as_ptr();
        let dst = buf.as_mut_ptr().add(start);
        *dst.sub(1) = b'"';
        let copy_word = |at: usize| {
            let word = src.add(at).cast::<u64>().read_unaligned();
            dst.add(at).cast::<u64>().write_unaligned(word);
            escape_lanes(word)
        };
        let dirty = if len < 8 {
            let word = load_short(bytes);
            dst.cast::<u64>().write_unaligned(word.to_le());
            escape_lanes(word)
        } else {
            // The last word overlaps the one before it, so there is no byte-wise tail.
            let last = len - 8;
            loop {
                let dirty = copy_word(clean);
                if dirty != 0 || clean == last {
                    break dirty;
                }
                clean = last.min(clean + 8);
            }
        };
        if dirty == 0 {
            *dst.add(len) = b'"';
            buf.set_len(start + len + 1);
            return;
        }
        buf.set_len(start + clean);
    }
    escape_into(buf, &bytes[clean..]);
    buf.push(b'"');
}
