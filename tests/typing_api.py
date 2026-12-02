"""Type-check the public API with mypy's strict mode."""

from collections.abc import Mapping
from typing import assert_type

from pydantic import BaseModel

from codemeticulous import (
    Cff,
    CffVersion,
    CodeMetaJson,
    CodeMetaJsonV4,
    CodeMetaVersion,
    ConversionResult,
    DataCiteJson,
    DataCiteVersion,
    DataCiteXml,
    SoftwareMetadata,
    SoftwareMetadataJson,
    MetadataFormat,
    convert,
    serialize,
    validate_document,
    validate_file,
)
from codemeticulous.cff.models import CitationFileFormat
from codemeticulous.codemeta.models import CodeMetaV3, CodeMetaV4
from codemeticulous.datacite.models import DataCite


def check_api(data: Mapping[str, object], source_name: str, target_name: str) -> None:
    assert_type(
        convert(source_format=source_name, target=target_name, source_data=data),
        ConversionResult[BaseModel],
    )
    xml = DataCiteXml(DataCiteVersion.V4_6)
    result = convert(MetadataFormat.CODEMETA, xml, data)
    assert_type(result, ConversionResult[DataCite])
    assert_type(result.value.doi, str | None)
    document = assert_type(serialize(result.value, xml), str)
    validate_document(document, xml)
    validate_file("datacite.xml", xml)

    assert_type(convert(MetadataFormat.CODEMETA, Cff(), data).value, CitationFileFormat)
    assert_type(
        convert(MetadataFormat.CODEMETA, CodeMetaJson(), data).value, CodeMetaV3
    )
    assert_type(
        convert(
            MetadataFormat.CODEMETA,
            CodeMetaJsonV4(),
            data,
            source_version=CodeMetaVersion.V4_0,
        ).value,
        CodeMetaV4,
    )
    assert_type(convert(MetadataFormat.CODEMETA, DataCiteJson(), data).value, DataCite)
    assert_type(
        convert(
            MetadataFormat.SOFTWARE_METADATA,
            SoftwareMetadataJson(),
            SoftwareMetadata(title="Tool"),
        ).value,
        SoftwareMetadata,
    )

    DataCiteXml("4.6")  # type: ignore[arg-type]
    DataCiteXml(CffVersion.V1_2_0)  # type: ignore[arg-type]
    DataCiteXml()  # type: ignore[call-arg]
    convert("codemeta", xml, data)  # type: ignore[call-overload]
    convert(MetadataFormat.CODEMETA, "datacite.xml", data)  # type: ignore[call-overload]
    convert(MetadataFormat.CFF, xml, data)  # type: ignore[call-overload]
    convert(MetadataFormat.CODEMETA, xml, SoftwareMetadata(title="Tool"))  # type: ignore[call-overload]
    serialize(result.value, Cff())  # type: ignore[misc]
    validate_document(document, "datacite.xml")  # type: ignore[arg-type]
