import json
from importlib.resources import files
from pathlib import Path

import pytest
from pydantic_codemeta import CodeMetaV3

from codemeticulous import convert as public_convert
from codemeticulous import (
    Cff,
    CodeMetaJson,
    DataCiteJson,
    DataCiteVersion,
    DataCiteXml,
    SoftwareMetadataJson,
    SourceFormat,
    serialize,
    validate_document,
    validate_file,
)
from codemeticulous.cff import software_metadata_to_cff
from codemeticulous.cff.models import CitationFileFormat
from codemeticulous.codemeta import (
    CodeMetaV3 as RegisteredCodeMetaV3,
    codemeta_to_software_metadata,
    software_metadata_to_codemeta,
)
from codemeticulous.convert import convert
from codemeticulous.conversion import ConversionError
from codemeticulous.datacite import software_metadata_to_datacite
from codemeticulous.datacite.models import (
    DataCite,
    RelatedIdentifier,
    RelatedIdentifierType,
    RelationType,
)
from codemeticulous.datacite.xml import DATACITE_NAMESPACE, _schema_path
from codemeticulous.models import Agent, Identifier, SoftwareMetadata
from codemeticulous.standards import STANDARDS

CODEMETA = {
    "@context": "https://w3id.org/codemeta/3.0",
    "@type": "SoftwareSourceCode",
    "@id": "https://doi.org/10.1234/example",
    "identifier": "https://doi.org/10.1234/example",
    "name": "Example Tool",
    "author": {
        "@type": "Person",
        "givenName": "Ada",
        "familyName": "Lovelace",
        "name": "Ada Lovelace",
    },
    "publisher": {"@type": "Organization", "name": "Example Archive"},
    "datePublished": "2024-01-02",
    "description": "A reproducible example.",
    "keywords": ["research software"],
    "license": "https://spdx.org/licenses/MIT",
}


def test_serialize_checks_the_software_metadata_model() -> None:
    with pytest.raises(ConversionError, match="requires SoftwareMetadata"):
        serialize(RegisteredCodeMetaV3(name="Tool"), SoftwareMetadataJson())


def test_standard_registry_uses_implemented_adapters() -> None:
    assert STANDARDS["codemeta"]["model"] is RegisteredCodeMetaV3
    assert STANDARDS["codemeta"]["to_canonical"] is codemeta_to_software_metadata
    assert STANDARDS["codemeta"]["from_canonical"] is software_metadata_to_codemeta

    assert STANDARDS["cff"]["model"] is CitationFileFormat
    assert STANDARDS["cff"]["from_canonical"] is software_metadata_to_cff
    assert "to_canonical" not in STANDARDS["cff"]

    assert STANDARDS["datacite"]["model"] is DataCite
    assert STANDARDS["datacite"]["from_canonical"] is software_metadata_to_datacite
    assert "to_canonical" not in STANDARDS["datacite"]


def test_codemeta_json_serializes_and_validates_explicit_version() -> None:
    result = convert(
        SourceFormat.CODEMETA,
        CodeMetaJson(),
        CODEMETA,
    )

    document = serialize(result.value, CodeMetaJson())
    validate_document(document, CodeMetaJson())

    assert json.loads(document)["@context"] == "https://w3id.org/codemeta/3.0"


def test_codemeta_doi_prefix_converts_to_valid_cff() -> None:
    source = {
        "@context": "https://w3id.org/codemeta/3.0",
        "@type": "SoftwareSourceCode",
        "name": "Example Tool",
        "author": {"@type": "Person", "name": "Ada Lovelace"},
        "identifier": "doi:10.1234/alternate",
    }

    result = convert(SourceFormat.CODEMETA, Cff(), source)
    document = serialize(result.value, Cff())
    validate_document(document, Cff())

    assert result.value.doi == "10.1234/alternate"


def test_datacite_json_target_serializes_and_validates_json(tmp_path: Path) -> None:
    target = DataCiteJson()
    result = convert(SourceFormat.CODEMETA, target, CODEMETA)
    path = tmp_path / "datacite.json"
    path.write_text(serialize(result.value, target), encoding="utf-8")

    assert json.loads(path.read_text(encoding="utf-8"))["doi"] == "10.1234/example"
    validate_file(path, target)


@pytest.mark.parametrize(
    ("identifier", "warns"),
    [
        (
            {"@type": "PropertyValue", "propertyID": "doi", "value": "10.1234/other"},
            True,
        ),
        ("doi:10.1234/EXAMPLE", False),
        ("local-catalog-id", False),
    ],
)
def test_warns_about_distinct_codemeta_dois(
    identifier: str | dict[str, str], warns: bool
) -> None:
    result = convert(
        SourceFormat.CODEMETA,
        DataCiteXml(DataCiteVersion.V4_6),
        {**CODEMETA, "identifier": identifier},
    )

    assert result.value.doi == "10.1234/example"
    has_warning = any(
        issue.path == "@id" and "contain distinct DOIs" in issue.message
        for issue in result.issues
    )
    assert has_warning is warns


@pytest.mark.parametrize(
    ("node_id", "identifier", "primary_doi"),
    [
        ("https://doi.org/10.1234/example", "doi:10.1234/EXAMPLE", "10.1234/example"),
        ("https://doi.org/10.1000/res%23test", "10.1000/res#test", "10.1000/res#test"),
        (
            "https://doi.org/10.1000/res%2523+test?ignore=%23#fragment",
            "10.1000/res%23+test",
            "10.1000/res%23+test",
        ),
    ],
)
def test_datacite_omits_an_alternate_matching_the_primary_doi(
    node_id: str, identifier: str, primary_doi: str
) -> None:
    target = DataCiteXml(DataCiteVersion.V4_6)
    result = convert(
        SourceFormat.CODEMETA,
        target,
        {**CODEMETA, "@id": node_id, "identifier": identifier},
    )

    assert result.value.doi == primary_doi
    assert result.value.alternateIdentifiers is None
    assert not any(
        "distinct DOIs" in issue.message or "additional DOI demoted" in issue.message
        for issue in result.issues
    )
    document = serialize(result.value, target)
    assert f'<identifier identifierType="DOI">{primary_doi}</identifier>' in document
    assert "<alternateIdentifiers>" not in document


@pytest.mark.parametrize("version", list(DataCiteVersion))
def test_datacite_xml_serializes_and_validates_against_xsd(
    version: DataCiteVersion,
) -> None:
    target = DataCiteXml(version)
    result = convert(SourceFormat.CODEMETA, target, CODEMETA)

    document = serialize(result.value, target)
    validate_document(document, target)

    assert f"kernel-{version.value}/metadata.xsd" in document
    assert '<identifier identifierType="DOI">10.1234/example</identifier>' in document
    assert 'resourceTypeGeneral="Software"' in document


@pytest.mark.parametrize("version", list(DataCiteVersion))
def test_datacite_xsd_uses_packaged_schema_resource(version: DataCiteVersion) -> None:
    expected = Path(
        str(
            files("codemeticulous.datacite.schemas").joinpath(
                version.value, "metadata.xsd"
            )
        )
    )

    assert _schema_path(version) == expected
    assert expected.is_file()


def test_datacite_versions_produce_distinct_documents() -> None:
    result_45 = convert(
        SourceFormat.CODEMETA, DataCiteXml(DataCiteVersion.V4_5), CODEMETA
    )
    result_46 = convert(
        SourceFormat.CODEMETA, DataCiteXml(DataCiteVersion.V4_6), CODEMETA
    )

    xml_45 = serialize(result_45.value, DataCiteXml(DataCiteVersion.V4_5))
    xml_46 = serialize(result_46.value, DataCiteXml(DataCiteVersion.V4_6))

    assert xml_45 != xml_46
    with pytest.raises(ValueError, match="does not declare requested"):
        validate_document(xml_45, DataCiteXml(DataCiteVersion.V4_6))


def test_datacite_schema_location_pairs_namespace_with_requested_version() -> None:
    schema_45 = "https://schema.datacite.org/meta/kernel-4.5/metadata.xsd"
    schema_46 = "https://schema.datacite.org/meta/kernel-4.6/metadata.xsd"
    result = convert(SourceFormat.CODEMETA, DataCiteXml(DataCiteVersion.V4_5), CODEMETA)
    document = serialize(result.value, DataCiteXml(DataCiteVersion.V4_5))
    document = document.replace(
        f'{DATACITE_NAMESPACE} {schema_45}"',
        f'{DATACITE_NAMESPACE} {schema_45} urn:other {schema_46}"',
    )

    validate_document(document, DataCiteXml(DataCiteVersion.V4_5))
    with pytest.raises(
        ValueError, match=r"does not declare requested DataCite version 4\.6"
    ):
        validate_document(document, DataCiteXml(DataCiteVersion.V4_6))

    incomplete = document.replace(f'{schema_46}"', '"')
    with pytest.raises(ValueError, match="must contain namespace and URL pairs"):
        validate_document(incomplete, DataCiteXml(DataCiteVersion.V4_5))


def test_datacite_46_specific_values_are_rejected_by_45() -> None:
    result = convert(SourceFormat.CODEMETA, DataCiteXml(DataCiteVersion.V4_6), CODEMETA)
    record = result.value.model_copy(
        update={
            "relatedIdentifiers": [
                RelatedIdentifier(
                    relatedIdentifier="31253.11.sciencedb.13238",
                    relatedIdentifierType=RelatedIdentifierType.CSTR,
                    relationType=RelationType.IsTranslationOf,
                )
            ]
        }
    )

    xml_46 = serialize(record, DataCiteXml(DataCiteVersion.V4_6))
    validate_document(xml_46, DataCiteXml(DataCiteVersion.V4_6))
    with pytest.raises(ConversionError, match="Invalid DataCite 4.5 XML"):
        serialize(record, DataCiteXml(DataCiteVersion.V4_5))


def test_datacite_xml_requires_a_typed_version() -> None:
    with pytest.raises(TypeError, match="must be a DataCiteVersion"):
        DataCiteXml("4.6")


def test_datacite_xml_refuses_to_fabricate_missing_identifier() -> None:
    source = dict(CODEMETA)
    source.pop("@id")
    source.pop("identifier")
    result = convert(SourceFormat.CODEMETA, DataCiteXml(DataCiteVersion.V4_6), source)

    with pytest.raises(ConversionError, match="requires a DOI identifier"):
        serialize(result.value, DataCiteXml(DataCiteVersion.V4_6))


def test_top_level_convert_is_callable() -> None:
    assert public_convert is convert


def test_convert_returns_software_metadata_with_issues() -> None:
    result = convert(
        SourceFormat.CODEMETA,
        SoftwareMetadataJson(),
        {"@type": "SoftwareSourceCode", "name": "Tool", "author": "Unknown author"},
    )

    assert result.value.title == "Tool"
    assert result.issues[0].path == "author[0]"


def test_convert_accepts_canonical_software_metadata_input() -> None:
    source = SoftwareMetadata(
        title="Tool",
        creators=[Agent(kind="person", name="Ada")],
        publisher=Agent(kind="organization", name="Archive"),
        publication_year=2026,
        identifiers=[Identifier(value="10.1234/tool", scheme="DOI")],
    )

    result = convert(
        SourceFormat.SOFTWARE_METADATA,
        DataCiteXml(DataCiteVersion.V4_6),
        source,
    )

    assert isinstance(result.value, DataCite)
    assert result.value.doi == "10.1234/tool"


def test_convert_accepts_and_validates_structured_collection_input() -> None:
    result = convert(
        SourceFormat.COLLECTED_SOFTWARE_METADATA,
        SoftwareMetadataJson(),
        {
            "requested_identifier": "https://example.org/tool",
            "metadata": {"title": "Tool"},
            "sources": [
                {
                    "id": "landing-page",
                    "uri": "https://example.org/tool",
                    "kind": "project-page",
                    "retrieved_at": "2026-10-19T00:00:00Z",
                }
            ],
            "fields": [
                {
                    "path": "title",
                    "status": "retrieved",
                    "evidence": [
                        {
                            "source_id": "landing-page",
                            "value": "Tool",
                            "acquisition": "retrieved",
                        }
                    ],
                    "selected_evidence": 0,
                }
            ],
        },
    )

    assert result.value.title == "Tool"


def test_convert_rejects_collection_with_unprovenanced_metadata() -> None:
    with pytest.raises(ConversionError, match="lack selected provenance"):
        convert(
            SourceFormat.COLLECTED_SOFTWARE_METADATA,
            SoftwareMetadataJson(),
            {
                "metadata": {"title": "Tool", "version": "1.0"},
                "sources": [
                    {
                        "id": "landing-page",
                        "uri": "https://example.org/tool",
                        "kind": "project-page",
                        "retrieved_at": "2026-10-19T00:00:00Z",
                    }
                ],
                "fields": [
                    {
                        "path": "title",
                        "status": "retrieved",
                        "evidence": [
                            {
                                "source_id": "landing-page",
                                "value": "Tool",
                                "acquisition": "retrieved",
                            }
                        ],
                        "selected_evidence": 0,
                    }
                ],
            },
        )


def test_convert_aggregates_input_and_output_issues() -> None:
    result = convert(
        SourceFormat.CODEMETA,
        DataCiteJson(),
        {
            "@type": "SoftwareSourceCode",
            "name": "Tool",
            "author": "Unknown author",
            "publisher": {"@type": "Organization", "name": "Press"},
            "datePublished": "2024-01-01",
            "downloadUrl": "https://example.org/download",
        },
    )

    assert result.value.publicationYear == "2024"
    assert [issue.path for issue in result.issues] == [
        "author[0]",
        "download_url",
        "creators[0].kind",
    ]


def test_convert_rejects_unsupported_directions() -> None:
    with pytest.raises(ConversionError):
        convert("datacite", SoftwareMetadataJson(), {})
    with pytest.raises(ConversionError):
        convert(SourceFormat.CODEMETA, "unknown", {})


@pytest.mark.parametrize(
    ("target", "expected_type"),
    [
        (SoftwareMetadataJson(), SoftwareMetadata),
        (CodeMetaJson(), CodeMetaV3),
        (Cff(), CitationFileFormat),
        (DataCiteJson(), DataCite),
        (DataCiteXml(DataCiteVersion.V4_5), DataCite),
    ],
)
def test_convert_supports_each_target(target, expected_type: type) -> None:
    result = convert(
        SourceFormat.CODEMETA,
        target,
        {
            "@type": "SoftwareSourceCode",
            "name": "Tool",
            "author": {"@type": "Person", "name": "Ada"},
            "publisher": {"@type": "Organization", "name": "Press"},
            "datePublished": "2024-01-01",
        },
    )

    assert isinstance(result.value, expected_type)
