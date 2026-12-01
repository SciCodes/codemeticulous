from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import ClassVar, Generic, TypeVar

import yaml
from pydantic import BaseModel

from codemeticulous.cff.convert import software_metadata_to_cff
from codemeticulous.cff.models import CitationFileFormat
from codemeticulous.codemeta.convert import software_metadata_to_codemeta
from codemeticulous.codemeta.models import CodeMetaV3
from codemeticulous.conversion import ConversionResult
from codemeticulous.datacite.convert import software_metadata_to_datacite
from codemeticulous.datacite.models import DataCite
from codemeticulous.datacite.xml import to_datacite_xml
from codemeticulous.formats import (
    CffVersion,
    CodeMetaVersion,
    DataCiteVersion,
    SoftwareMetadataVersion,
)
from codemeticulous.models import SoftwareMetadata

ModelT = TypeVar("ModelT", bound=BaseModel)


class Target(ABC, Generic[ModelT]):
    """A metadata model and its serialized representation."""

    name: ClassVar[str]
    model: type[ModelT]
    version: Enum

    @abstractmethod
    def _convert(self, value: SoftwareMetadata) -> ConversionResult[ModelT]:
        raise NotImplementedError

    def _serialize(self, value: ModelT) -> str:
        return value.model_dump_json(by_alias=True, exclude_none=True, indent=2)


@dataclass(frozen=True)
class SoftwareMetadataJson(Target[SoftwareMetadata]):
    name = "software-metadata"
    model = SoftwareMetadata
    version = SoftwareMetadataVersion.V1

    def _convert(self, value: SoftwareMetadata) -> ConversionResult[SoftwareMetadata]:
        return ConversionResult(value=value)


@dataclass(frozen=True)
class CodeMetaJson(Target[CodeMetaV3]):
    name = "codemeta.json"
    model = CodeMetaV3
    version = CodeMetaVersion.V3_0

    def _convert(self, value: SoftwareMetadata) -> ConversionResult[CodeMetaV3]:
        return software_metadata_to_codemeta(value)


@dataclass(frozen=True)
class Cff(Target[CitationFileFormat]):
    name = "cff"
    model = CitationFileFormat
    version = CffVersion.V1_2_0

    def _convert(self, value: SoftwareMetadata) -> ConversionResult[CitationFileFormat]:
        return software_metadata_to_cff(value)

    def _serialize(self, value: CitationFileFormat) -> str:
        return yaml.safe_dump(
            value.model_dump(by_alias=True, exclude_none=True, mode="json"),
            sort_keys=False,
        )


class _DataCiteTarget(Target[DataCite]):
    model = DataCite

    def _convert(self, value: SoftwareMetadata) -> ConversionResult[DataCite]:
        return software_metadata_to_datacite(value)


@dataclass(frozen=True)
class DataCiteJson(_DataCiteTarget):
    name = "datacite.json"
    version = DataCiteVersion.V4_6


@dataclass(frozen=True)
class DataCiteXml(_DataCiteTarget):
    name = "datacite.xml"
    version: DataCiteVersion

    def __post_init__(self) -> None:
        if not isinstance(self.version, DataCiteVersion):
            raise TypeError("DataCiteXml version must be a DataCiteVersion")

    def _serialize(self, value: DataCite) -> str:
        return to_datacite_xml(value, self.version)
