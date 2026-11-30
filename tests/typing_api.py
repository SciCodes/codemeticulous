"""Type-check the public API with mypy's strict mode."""

from collections.abc import Mapping
from typing import assert_type

from codemeticulous import (
    Cff,
    CffVersion,
    CodeMetaJson,
    ConversionResult,
    DataCiteJson,
    DataCiteVersion,
    DataCiteXml,
    SoftwareMetadata,
    SoftwareMetadataJson,
    SourceFormat,
    convert,
    serialize,
    validate_document,
    validate_file,
)
from codemeticulous.cff.models import CitationFileFormat
from codemeticulous.codemeta.models import CodeMetaV3
from codemeticulous.datacite.models import DataCite


def check_api(data: Mapping[str, object]) -> None:
    xml = DataCiteXml(DataCiteVersion.V4_6)
    result = convert(SourceFormat.CODEMETA, xml, data)
    assert_type(result, ConversionResult[DataCite])
    assert_type(result.value.doi, str | None)
    document = assert_type(serialize(result.value, xml), str)
    validate_document(document, xml)
    validate_file("datacite.xml", xml)

    assert_type(convert(SourceFormat.CODEMETA, Cff(), data).value, CitationFileFormat)
    assert_type(convert(SourceFormat.CODEMETA, CodeMetaJson(), data).value, CodeMetaV3)
    assert_type(convert(SourceFormat.CODEMETA, DataCiteJson(), data).value, DataCite)
    assert_type(
        convert(
            SourceFormat.SOFTWARE_METADATA,
            SoftwareMetadataJson(),
            SoftwareMetadata(title="Tool"),
        ).value,
        SoftwareMetadata,
    )

    DataCiteXml("4.6")  # type: ignore[arg-type]
    DataCiteXml(CffVersion.V1_2_0)  # type: ignore[arg-type]
    DataCiteXml()  # type: ignore[call-arg]
    convert("codemeta", xml, data)  # type: ignore[call-overload]
    convert(SourceFormat.CODEMETA, "datacite.xml", data)  # type: ignore[call-overload]
    convert(SourceFormat.CODEMETA, xml, SoftwareMetadata(title="Tool"))  # type: ignore[call-overload]
    serialize(result.value, Cff())  # type: ignore[misc]
    validate_document(document, "datacite.xml")  # type: ignore[arg-type]
