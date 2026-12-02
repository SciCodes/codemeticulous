from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class _ConversionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ConversionIssue(_ConversionModel):
    path: str
    message: str


class Transformation(_ConversionModel):
    """Reported changes or losses at one conversion boundary."""

    source_format: str = Field(min_length=1)
    target_format: str = Field(min_length=1)
    target_version: str = Field(min_length=1)
    issues: tuple[ConversionIssue, ...] = Field(min_length=1)
    source_data: JsonValue = None


T = TypeVar("T")


class ConversionResult(_ConversionModel, Generic[T]):
    value: T
    issues: tuple[ConversionIssue, ...] = ()
    transformations: tuple[Transformation, ...] = ()


class ConversionError(ValueError):
    """Raised when a conversion cannot produce canonical metadata."""


__all__ = ["ConversionError", "ConversionIssue", "ConversionResult", "Transformation"]
