from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import Field, JsonValue
from pydantic_codemeta import (
    CodeMeta as ProviderCodeMeta,
    CodeMetaV3 as ProviderCodeMetaV3,
    Organization,
    Person,
    Role,
)

CODEMETA_V4_CONTEXT = "https://w3id.org/codemeta/4.0"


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


__all__ = ["Actor", "ActorList", "ActorListOrSingle", "CodeMetaV3", "CodeMetaV4"]
