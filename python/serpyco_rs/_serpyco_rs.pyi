from typing import Any, Generic, TypeVar

from ._type_info import BaseType as _BaseType

_T = TypeVar('_T')

class ValidationError(Exception):
    message: str

class DecodeError(ValueError):
    message: str
    position: int

class ErrorItem:
    message: str
    instance_path: str

    def __init__(self, message: str, instance_path: str) -> None: ...

class SchemaValidationError(ValidationError):
    errors: list[ErrorItem]

class Serializer(Generic[_T]):
    def __init__(
        self, py_class: _BaseType, naive_datetime_to_utc: bool, max_recursion_depth: int, hide_input_in_errors: bool
    ) -> None: ...
    def dump(self, value: _T) -> Any: ...
    def load(self, data: Any) -> _T: ...
    def dump_bytes(self, value: Any, format: int) -> bytes: ...
    def load_bytes(self, data: Any, format: int) -> _T: ...
    def load_query_params(self, data: Any) -> _T: ...
