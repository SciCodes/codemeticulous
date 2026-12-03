from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel

from codemeticulous.cff.convert import software_metadata_to_cff
from codemeticulous.cff.models import CitationFileFormat
from codemeticulous.codemeta.convert import (
    software_metadata_to_codemeta,
    software_metadata_to_codemeta_v4,
)
from codemeticulous.codemeta.models import CodeMetaV3, CodeMetaV4
from codemeticulous.conversion import ConversionResult
from codemeticulous.datacite.convert import (
    build_datacite_model,
    software_metadata_to_datacite,
)
from codemeticulous.datacite.models import DataCite
from codemeticulous.datacite.xml import to_datacite_xml
from codemeticulous.formats import (
    CffVersion,
    CodeMetaVersion,
    DataCiteVersion,
    MetadataFormat,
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
    name = MetadataFormat.SOFTWARE_METADATA.value
    model = SoftwareMetadata
    version = SoftwareMetadataVersion.V1

    def _convert(self, value: SoftwareMetadata) -> ConversionResult[SoftwareMetadata]:
        return ConversionResult(value=value)


@dataclass(frozen=True)
class CodeMetaJson(Target[CodeMetaV3]):
    name = MetadataFormat.CODEMETA.value
    model = CodeMetaV3
    version = CodeMetaVersion.V3_0

    def _convert(self, value: SoftwareMetadata) -> ConversionResult[CodeMetaV3]:
        return software_metadata_to_codemeta(value)

    def _serialize(self, value: CodeMetaV3) -> str:
        return json.dumps(value.to_jsonld(), ensure_ascii=False, indent=2)


@dataclass(frozen=True)
class CodeMetaJsonV4(Target[CodeMetaV4]):
    name = MetadataFormat.CODEMETA.value
    model = CodeMetaV4
    version = CodeMetaVersion.V4_0

    def _convert(self, value: SoftwareMetadata) -> ConversionResult[CodeMetaV4]:
        return software_metadata_to_codemeta_v4(value)

    def _serialize(self, value: CodeMetaV4) -> str:
        return json.dumps(value.to_jsonld(), ensure_ascii=False, indent=2)


@dataclass(frozen=True)
class Cff(Target[CitationFileFormat]):
    name = MetadataFormat.CFF.value
    model = CitationFileFormat
    version = CffVersion.V1_2_0

    def _convert(self, value: SoftwareMetadata) -> ConversionResult[CitationFileFormat]:
        return software_metadata_to_cff(value)

    def _serialize(self, value: CitationFileFormat) -> str:
        return value.yaml()


class _DataCiteTarget(Target[DataCite]):
    model = DataCite


@dataclass(frozen=True)
class DataCiteJson(_DataCiteTarget):
    name = MetadataFormat.DATACITE_JSON.value
    version = DataCiteVersion.V4_6

    def _convert(self, value: SoftwareMetadata) -> ConversionResult[DataCite]:
        return software_metadata_to_datacite(value)


@dataclass(frozen=True)
class DataCiteXml(_DataCiteTarget):
    name = MetadataFormat.DATACITE_XML.value
    version: DataCiteVersion

    def __post_init__(self) -> None:
        if not isinstance(self.version, DataCiteVersion):
            raise TypeError("DataCiteXml version must be a DataCiteVersion")

    def _convert(self, value: SoftwareMetadata) -> ConversionResult[DataCite]:
        return build_datacite_model(value)

    def _serialize(self, value: DataCite) -> str:
        return to_datacite_xml(value, self.version)


MODEL_TARGETS: dict[MetadataFormat, Target[Any]] = {
    MetadataFormat.SOFTWARE_METADATA: SoftwareMetadataJson(),
    MetadataFormat.CODEMETA: CodeMetaJson(),
    MetadataFormat.CFF: Cff(),
    MetadataFormat.DATACITE_JSON: DataCiteJson(),
}
TARGETS_BY_VERSION: dict[MetadataFormat, dict[str, Target[Any]]] = {
    fmt: {target.version.value: target} for fmt, target in MODEL_TARGETS.items()
}
TARGETS_BY_VERSION[MetadataFormat.CODEMETA].update(
    {CodeMetaVersion.V4_0.value: CodeMetaJsonV4()}
)
TARGETS_BY_VERSION[MetadataFormat.DATACITE_XML] = {
    version.value: DataCiteXml(version) for version in DataCiteVersion
}
TARGET_FORMATS = {name: fmt for fmt in TARGETS_BY_VERSION for name in fmt.names}
