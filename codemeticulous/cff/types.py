from typing import Annotated, Literal, TypeAlias, get_args

from pydantic import BeforeValidator, Field

_MonthText: TypeAlias = Literal[
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12"
]
_MonthNumber: TypeAlias = Annotated[int, Field(strict=True, ge=1, le=12)]


def _normalize_month(value: object) -> object:
    if isinstance(value, str) and value in get_args(_MonthText):
        return int(value)
    # Draft 7 counts integer-valued numbers such as 3.0 as integers.
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


PublicationMonth: TypeAlias = Annotated[
    _MonthNumber,
    BeforeValidator(_normalize_month, json_schema_input_type=_MonthNumber | _MonthText),
]
