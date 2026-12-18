use pyo3::prelude::*;

use crate::format::{Kind, Parser, Writer};
use crate::python::{FloatTypeInfo, IntegerTypeInfo};
use crate::serde_error::SerdeResult;
use crate::validator::Context;

use super::encoders::{
    BooleanEncoder, ContainerEncoder, Encoder, FloatEncoder, IntEncoder, MatchResult,
    StringEncoder, TEncoder,
};

/// A child encoder slot. The hot scalar leaves are variants so their dispatch is a static
/// match instead of an indirect call that PGO may or may not promote.
#[derive(Debug, Clone)]
pub(crate) enum Child {
    Bool,
    /// Int without min/max.
    Int,
    /// Float without min/max.
    Float,
    /// Str without constraints.
    Str,
    Dyn(Box<TEncoder>),
}

const _: () = assert!(std::mem::size_of::<Child>() <= 24);

pub(crate) const UNBOUNDED_INT: IntEncoder = IntEncoder {
    type_info: IntegerTypeInfo {
        min: None,
        max: None,
        inclusive_min: false,
        inclusive_max: false,
    },
};

pub(crate) const UNBOUNDED_FLOAT: FloatEncoder = FloatEncoder {
    type_info: FloatTypeInfo {
        min: None,
        max: None,
        inclusive_min: false,
        inclusive_max: false,
    },
};

/// Binds `$e` to the concrete encoder of each variant, so `$body` is monomorphized per leaf.
macro_rules! with_child {
    ($child:expr, $e:ident => $body:expr) => {
        match $child {
            $crate::serializer::child::Child::Bool => {
                let $e = &$crate::serializer::encoders::BooleanEncoder {};
                $body
            }
            $crate::serializer::child::Child::Int => {
                let $e = &$crate::serializer::child::UNBOUNDED_INT;
                $body
            }
            $crate::serializer::child::Child::Float => {
                let $e = &$crate::serializer::child::UNBOUNDED_FLOAT;
                $body
            }
            $crate::serializer::child::Child::Str => {
                let $e = &$crate::serializer::encoders::StringEncoder;
                $body
            }
            $crate::serializer::child::Child::Dyn(boxed) => {
                let $e: &$crate::serializer::encoders::TEncoder = &**boxed;
                $body
            }
        }
    };
}
pub(crate) use with_child;

impl Child {
    pub(crate) fn boxed<E: Encoder + Clone + Send + Sync + 'static>(e: E) -> Child {
        Child::Dyn(Box::new(e))
    }

    pub(crate) fn into_dyn(self) -> Box<TEncoder> {
        match self {
            Child::Bool => Box::new(BooleanEncoder {}),
            Child::Int => Box::new(UNBOUNDED_INT),
            Child::Float => Box::new(UNBOUNDED_FLOAT),
            Child::Str => Box::new(StringEncoder),
            Child::Dyn(b) => b,
        }
    }
}

impl Encoder for Child {
    #[inline(always)]
    fn dump<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        with_child!(self, e => e.dump(value, ctx))
    }

    #[inline(always)]
    fn load<'a>(&self, value: &Bound<'a, PyAny>, ctx: &Context) -> SerdeResult<Bound<'a, PyAny>> {
        with_child!(self, e => e.load(value, ctx))
    }

    #[inline(always)]
    fn dump_format(
        &self,
        value: &Bound<'_, PyAny>,
        writer: &mut Writer,
        ctx: &Context,
    ) -> SerdeResult<()> {
        with_child!(self, e => e.dump_format(value, writer, ctx))
    }

    #[inline(always)]
    fn load_format<'py>(
        &self,
        py: Python<'py>,
        parser: &mut Parser<'_>,
        ctx: &Context,
    ) -> SerdeResult<Bound<'py, PyAny>> {
        with_child!(self, e => e.load_format(py, parser, ctx))
    }

    fn accepts_kind(&self, kind: Kind) -> bool {
        with_child!(self, e => e.accepts_kind(kind))
    }

    #[inline(always)]
    fn dump_accepts(&self, value: &Bound<'_, PyAny>) -> bool {
        with_child!(self, e => e.dump_accepts(value))
    }

    #[inline]
    fn dump_matches(
        &self,
        value: &Bound<'_, PyAny>,
        ctx: &Context,
        entity_class: bool,
    ) -> MatchResult {
        with_child!(self, e => e.dump_matches(value, ctx, entity_class))
    }

    fn as_container_encoder(&self) -> Option<&dyn ContainerEncoder> {
        with_child!(self, e => e.as_container_encoder())
    }

    fn is_sequence(&self) -> bool {
        with_child!(self, e => e.is_sequence())
    }
}
