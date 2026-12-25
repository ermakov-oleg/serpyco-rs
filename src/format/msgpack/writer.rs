use smallvec::SmallVec;

use crate::format::Len;

const FIXARRAY: u8 = 0x90;
const ARRAY16: u8 = 0xdc;
const ARRAY32: u8 = 0xdd;
const FIXMAP: u8 = 0x80;
const MAP16: u8 = 0xde;
const MAP32: u8 = 0xdf;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum ContainerKind {
    Array,
    Map,
}

#[derive(Debug, Clone, Copy)]
struct Container {
    kind: ContainerKind,
    /// `Some(pos)` — a header reserved at `pos` to backpatch on close;
    /// `None` — an exact-length header was already written (`len` was known).
    backpatch: Option<usize>,
    /// Exact length for sized containers, bound for backpatched ones.
    declared: u32,
    items: u32,
}

/// Streaming MessagePack writer.
///
/// Container lengths are usually known up front (lists, dicts, entities without
/// omit_none), so `begin_map`/`begin_array` take `Len::Exact` and write the exact
/// minimal header. When the length depends on what actually gets written
/// (omit_none, TypedDict with missing optional keys), `Len::AtMost` reserves the
/// header form that fits the bound and backpatches the item count when closed.
#[derive(Debug)]
pub(crate) struct MsgpackWriter {
    buf: Vec<u8>,
    containers: SmallVec<[Container; 8]>,
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Checkpoint {
    buf_len: usize,
    containers_len: usize,
    /// Item count of the innermost open container at snapshot time, restored on
    /// rollback so the backpatched header stays correct regardless of whether
    /// `item_end` ran between checkpoint and rollback.
    top_items: u32,
}

pub(crate) fn encode_map_key(key: &str) -> Box<[u8]> {
    let mut buf = Vec::with_capacity(key.len() + 5);
    write_str_to(&mut buf, key);
    buf.into_boxed_slice()
}

impl MsgpackWriter {
    pub(crate) fn with_capacity(capacity: usize) -> Self {
        Self {
            buf: Vec::with_capacity(capacity),
            containers: SmallVec::new(),
        }
    }

    #[inline]
    pub(crate) fn as_bytes(&self) -> &[u8] {
        &self.buf
    }

    #[inline(always)]
    pub(crate) fn position(&self) -> usize {
        self.buf.len()
    }

    #[inline(always)]
    pub(crate) fn checkpoint(&self) -> Checkpoint {
        Checkpoint {
            buf_len: self.buf.len(),
            containers_len: self.containers.len(),
            top_items: self.containers.last().map_or(0, |c| c.items),
        }
    }

    #[inline(always)]
    pub(crate) fn rollback(&mut self, cp: Checkpoint) {
        self.buf.truncate(cp.buf_len);
        self.containers.truncate(cp.containers_len);
        if let Some(container) = self.containers.last_mut() {
            container.items = cp.top_items;
        }
    }

    #[inline(always)]
    pub(crate) fn tail_is_null(&self, from: usize) -> bool {
        self.buf[from..] == [0xc0]
    }

    #[inline]
    pub(crate) fn item_end(&mut self) {
        let container = self
            .containers
            .last_mut()
            .expect("item_end must be called inside a container");
        container.items = container
            .items
            .checked_add(1)
            .expect("MessagePack container cannot exceed u32::MAX items");
    }

    #[inline]
    pub(crate) fn write_null(&mut self) {
        self.buf.push(0xc0);
    }

    #[inline]
    pub(crate) fn write_bool(&mut self, value: bool) {
        self.buf.push(if value { 0xc3 } else { 0xc2 });
    }

    #[inline]
    pub(crate) fn write_i64(&mut self, value: i64) {
        if value >= 0 {
            write_u64_to(&mut self.buf, value as u64);
        } else if value >= -32 {
            self.buf.push(value as i8 as u8);
        } else if value >= i8::MIN as i64 {
            self.buf.extend_from_slice(&[0xd0, value as i8 as u8]);
        } else if value >= i16::MIN as i64 {
            self.buf.push(0xd1);
            self.buf.extend_from_slice(&(value as i16).to_be_bytes());
        } else if value >= i32::MIN as i64 {
            self.buf.push(0xd2);
            self.buf.extend_from_slice(&(value as i32).to_be_bytes());
        } else {
            self.buf.push(0xd3);
            self.buf.extend_from_slice(&value.to_be_bytes());
        }
    }

    #[inline]
    pub(crate) fn write_big_int(&mut self, value: &str) -> Result<(), &'static str> {
        match value.parse::<u64>() {
            Ok(value) => {
                write_u64_to(&mut self.buf, value);
                Ok(())
            }
            Err(_) => Err("integer is out of range for MessagePack"),
        }
    }

    #[inline]
    pub(crate) fn write_f64(&mut self, value: f64) -> Result<(), &'static str> {
        self.buf.push(0xcb);
        self.buf.extend_from_slice(&value.to_be_bytes());
        Ok(())
    }

    #[inline]
    pub(crate) fn write_str(&mut self, value: &str) {
        write_str_to(&mut self.buf, value);
    }

    #[inline]
    pub(crate) fn write_bytes(&mut self, value: &[u8]) {
        write_len_prefixed(
            &mut self.buf,
            value,
            0xc4,
            0xc5,
            0xc6,
            "MessagePack binary value is too large",
        );
    }

    #[inline]
    pub(crate) fn begin_map(&mut self, len: Len) {
        self.begin_container(ContainerKind::Map, len);
    }

    #[inline]
    pub(crate) fn map_key(&mut self, key: &str) {
        self.write_str(key);
    }

    /// For output already rendered as MessagePack, see [`crate::format::Encoded`].
    #[inline(always)]
    pub(crate) fn buf_mut(&mut self) -> &mut Vec<u8> {
        &mut self.buf
    }

    #[inline]
    pub(crate) fn end_map(&mut self) {
        self.end_container(ContainerKind::Map);
    }

    #[inline]
    pub(crate) fn begin_array(&mut self, len: Len) {
        self.begin_container(ContainerKind::Array, len);
    }

    #[inline]
    pub(crate) fn end_array(&mut self) {
        self.end_container(ContainerKind::Array);
    }

    #[inline]
    fn begin_container(&mut self, kind: ContainerKind, len: Len) {
        let n: u32 = match len {
            Len::Exact(n) => n
                .try_into()
                .expect("MessagePack container cannot exceed u32::MAX items"),
            // Only a bound: omissions may still leave the count in range; `end_container` checks it.
            Len::AtMost(n) => n.try_into().unwrap_or(u32::MAX),
        };
        let header_pos = self.buf.len();
        match kind {
            ContainerKind::Map => write_map_header(&mut self.buf, n),
            ContainerKind::Array => write_array_header(&mut self.buf, n),
        }
        // A header for the bound fits any count up to it; the count is patched in on close.
        let backpatch = matches!(len, Len::AtMost(_)).then_some(header_pos);
        self.containers.push(Container {
            kind,
            backpatch,
            declared: n,
            items: 0,
        });
    }

    #[inline]
    fn end_container(&mut self, expected: ContainerKind) {
        let container = self
            .containers
            .pop()
            .expect("container end without matching begin");
        debug_assert_eq!(container.kind, expected);
        match container.backpatch {
            Some(pos) => {
                let items = container.items;
                assert!(
                    items <= container.declared,
                    "container wrote more items than its bound"
                );
                match self.buf[pos] {
                    MAP16 | ARRAY16 => {
                        self.buf[pos + 1..pos + 3].copy_from_slice(&(items as u16).to_be_bytes())
                    }
                    MAP32 | ARRAY32 => {
                        self.buf[pos + 1..pos + 5].copy_from_slice(&items.to_be_bytes())
                    }
                    fixed => self.buf[pos] = fixed & 0xf0 | items as u8,
                }
            }
            None => debug_assert_eq!(
                container.items, container.declared,
                "sized container wrote a different number of items than declared"
            ),
        }
    }
}

#[inline]
fn write_map_header(buf: &mut Vec<u8>, len: u32) {
    if len <= 0x0f {
        buf.push(FIXMAP | len as u8);
    } else if len <= u16::MAX as u32 {
        buf.push(MAP16);
        buf.extend_from_slice(&(len as u16).to_be_bytes());
    } else {
        buf.push(MAP32);
        buf.extend_from_slice(&len.to_be_bytes());
    }
}

#[inline]
fn write_array_header(buf: &mut Vec<u8>, len: u32) {
    if len <= 0x0f {
        buf.push(FIXARRAY | len as u8);
    } else if len <= u16::MAX as u32 {
        buf.push(ARRAY16);
        buf.extend_from_slice(&(len as u16).to_be_bytes());
    } else {
        buf.push(ARRAY32);
        buf.extend_from_slice(&len.to_be_bytes());
    }
}

#[inline]
fn write_u64_to(buf: &mut Vec<u8>, value: u64) {
    if value <= 0x7f {
        buf.push(value as u8);
    } else if value <= u8::MAX as u64 {
        buf.extend_from_slice(&[0xcc, value as u8]);
    } else if value <= u16::MAX as u64 {
        buf.push(0xcd);
        buf.extend_from_slice(&(value as u16).to_be_bytes());
    } else if value <= u32::MAX as u64 {
        buf.push(0xce);
        buf.extend_from_slice(&(value as u32).to_be_bytes());
    } else {
        buf.push(0xcf);
        buf.extend_from_slice(&value.to_be_bytes());
    }
}

#[inline]
fn write_str_to(buf: &mut Vec<u8>, value: &str) {
    let bytes = value.as_bytes();
    let len = bytes.len();
    if len <= 31 {
        buf.push(0xa0 | len as u8);
        buf.extend_from_slice(bytes);
    } else {
        write_len_prefixed(
            buf,
            bytes,
            0xd9,
            0xda,
            0xdb,
            "MessagePack string is too large",
        );
    }
}

#[inline]
fn write_len_prefixed(
    buf: &mut Vec<u8>,
    value: &[u8],
    marker8: u8,
    marker16: u8,
    marker32: u8,
    too_large: &'static str,
) {
    let len = value.len();
    if len <= u8::MAX as usize {
        buf.extend_from_slice(&[marker8, len as u8]);
    } else if len <= u16::MAX as usize {
        buf.push(marker16);
        buf.extend_from_slice(&(len as u16).to_be_bytes());
    } else {
        let len: u32 = len.try_into().expect(too_large);
        buf.push(marker32);
        buf.extend_from_slice(&len.to_be_bytes());
    }
    buf.extend_from_slice(value);
}
