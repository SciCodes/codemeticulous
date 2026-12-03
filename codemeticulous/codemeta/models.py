from __future__ import annotations

from datetime import date
from typing import Literal, TypeAlias

from pydantic import Field, JsonValue, field_validator
from pydantic_codemeta import (
    CodeMeta as ProviderCodeMeta,
    CodeMetaV3 as ProviderCodeMetaV3,
    Organization,
    Person,
    Role,
)

CODEMETA_V2_CONTEXT = "https://doi.org/10.5063/schema/codemeta-2.0"
CODEMETA_V2_TAGGED_CONTEXT = (
    "https://raw.githubusercontent.com/codemeta/codemeta/2.0/codemeta.jsonld"
)
CODEMETA_V4_CONTEXT = "https://w3id.org/codemeta/4.0"
SOFTWARE_SOURCE_CODE_IRIS = {
    "http://schema.org/SoftwareSourceCode",
    "https://schema.org/SoftwareSourceCode",
}


def normalize_v2_identifier(value: JsonValue) -> JsonValue:
    """Accept DOI and SWHID objects found in CodeMeta 2.0 archive exports."""
    if isinstance(value, list):
        return [normalize_v2_identifier(item) for item in value]
    if isinstance(value, dict):
        type_key = "@type" if "@type" in value else "type"
        label = value.get(type_key)
        if label in ("doi", "swhid"):
            converted = {**value, type_key: "PropertyValue"}
            if "propertyID" not in value and "property_id" not in value:
                converted["propertyID"] = label
            return converted
    return value


class CodeMetaV2(ProviderCodeMeta):
    """Open input binding for compact CodeMeta 2.0 software source records."""

    context: Literal[CODEMETA_V2_CONTEXT, CODEMETA_V2_TAGGED_CONTEXT] = Field(
        ..., alias="@context"
    )
    name: str = Field(...)
    cont_integration: str | list[str] | None = Field(None, alias="contIntegration")
    embargo_date: date | str | None = Field(None, alias="embargoDate")

    @field_validator("type", mode="before")
    @classmethod
    def compact_type(cls, value: JsonValue) -> JsonValue:
        if isinstance(value, str) and value in SOFTWARE_SOURCE_CODE_IRIS:
            return "SoftwareSourceCode"
        return value

    @field_validator("identifier", mode="before")
    @classmethod
    def normalize_identifier(cls, value: JsonValue) -> JsonValue:
        return normalize_v2_identifier(value)


class CodeMetaV3(ProviderCodeMetaV3):
    """CodeMeta v3 model requiring the schema's name property."""

    name: str = Field(...)


class CodeMetaV4(ProviderCodeMeta):
    """Open CodeMeta 4.0 binding for a software source code record."""

    context: Literal[CODEMETA_V4_CONTEXT] = Field(CODEMETA_V4_CONTEXT, alias="@context")
    name: str = Field(...)
    encoding_format: str | list[str] | None = Field(None, alias="encodingFormat")
    funding: str | dict[str, JsonValue] | list[str | dict[str, JsonValue]] | None = None


Actor: TypeAlias = Role | Person | Organization
ActorList: TypeAlias = list[Actor]
ActorListOrSingle: TypeAlias = Actor | ActorList


__all__ = [
    "Actor",
    "ActorList",
    "ActorListOrSingle",
    "CodeMetaV2",
    "CodeMetaV3",
    "CodeMetaV4",
]
