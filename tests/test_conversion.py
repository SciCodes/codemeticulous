import json
from importlib.resources import files
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from pydantic_codemeta import CodeMeta, CodeMetaV3, CodeMetaV4, Organization

from codemeticulous import convert as public_convert
from codemeticulous import (
    Cff,
    CodeMetaJson,
    CodeMetaJsonV4,
    CodeMetaVersion,
    DataCiteJson,
    DataCiteVersion,
    DataCiteXml,
    SoftwareMetadataJson,
    MetadataFormat,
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


@pytest.mark.parametrize(
    ("source_licenses", "relationship", "expected_license", "warning"),
    [
        ("MIT OR Apache-2.0", "OR", ["MIT", "Apache-2.0"], None),
        (
            [
                "https://spdx.org/licenses/MIT",
                "https://spdx.org/licenses/Apache-2.0.html",
            ],
            None,
            None,
            "unclear terms about the relationship between the licenses",
        ),
        ("MIT AND Apache-2.0", "AND", None, "terms that require AND"),
        (
            "(MIT OR Apache-2.0) AND BSD-3-Clause",
            None,
            None,
            "combination of AND and OR",
        ),
        ("MIT OR LicenseRef-Custom", "OR", None, "no CFF 1.2.0 SPDX identifier"),
    ],
)
def test_cff_preserves_only_explicit_license_alternatives(
    source_licenses, relationship, expected_license, warning
) -> None:
    source = {**CODEMETA, "license": source_licenses}
    canonical = convert(MetadataFormat.CODEMETA, SoftwareMetadataJson(), source).value
    assert canonical.license_relationship == relationship
    if isinstance(source_licenses, str):
        assert canonical.license_statement == source_licenses
        assert [item.identifier for item in canonical.licenses] == [
            token
            for token in source_licenses.replace("(", "").replace(")", "").split()
            if token not in {"AND", "OR"}
        ]
    else:
        assert [item.url for item in canonical.licenses] == source_licenses

    result = convert(MetadataFormat.CODEMETA, Cff(), source)
    document = serialize(result.value, Cff())
    validate_document(document, Cff())
    cff = yaml.safe_load(document)
    assert cff.get("license") == expected_license
    assert "license-url" not in cff
    messages = [
        issue.message for issue in result.issues if issue.path.startswith("license")
    ]
    if warning:
        assert any(warning in message for message in messages)
    else:
        assert messages == []


@pytest.mark.parametrize(
    ("source_license", "expected_relationship"),
    [
        ({"identifier": "MIT OR Apache-2.0"}, "OR"),
        ({"identifier": ["MIT OR Apache-2.0", "BSD-3-Clause"]}, None),
        ({"identifier": "MIT OR Apache-2.0", "description": "Examples only."}, None),
        ({"identifier": "MIT OR Apache-2.0", "version": "1.0"}, None),
        (
            {
                "identifier": {
                    "@type": "PropertyValue",
                    "propertyID": "local-catalog",
                    "value": "MIT OR Apache-2.0",
                }
            },
            None,
        ),
    ],
)
def test_only_standalone_license_document_declares_alternatives(
    source_license, expected_relationship
) -> None:
    source = {**CODEMETA, "license": {"@type": "CreativeWork", **source_license}}
    canonical = convert(MetadataFormat.CODEMETA, SoftwareMetadataJson(), source).value
    assert canonical.license_relationship == expected_relationship
    if expected_relationship == "OR":
        assert canonical.license_statement == "MIT OR Apache-2.0"
        assert [item.identifier for item in canonical.licenses] == ["MIT", "Apache-2.0"]
    else:
        assert canonical.license_statement is None
        assert [item.identifier for item in canonical.licenses] == ["MIT OR Apache-2.0"]

    result = convert(MetadataFormat.CODEMETA, Cff(), source)
    if expected_relationship == "OR":
        assert yaml.safe_load(serialize(result.value, Cff()))["license"] == [
            "MIT",
            "Apache-2.0",
        ]
    else:
        assert result.value.license is None


@pytest.mark.parametrize("relationship", [None, "OR"])
def test_collected_license_terms_require_an_explicit_choice(relationship) -> None:
    metadata = {
        "title": "Tool",
        "creators": [{"kind": "organization", "name": "Lab"}],
        "licenses": [
            {"identifier": "MIT"},
            {"url": "https://spdx.org/licenses/Apache-2.0.html"},
        ],
        "license_statement": "See the component-specific terms in LICENSE.",
    }
    if relationship:
        metadata["license_relationship"] = relationship
        metadata["license_statement"] = (
            "You may choose either license for the whole project."
        )
    collection = {
        "metadata": metadata,
        "sources": [
            {
                "id": "notice",
                "uri": "https://example.org/LICENSE",
                "kind": "license",
                "retrieved_at": "2026-01-01T00:00:00Z",
            }
        ],
        "fields": [
            {
                "path": key,
                "status": "retrieved",
                "evidence": [
                    {"source_id": "notice", "acquisition": "retrieved", "value": value}
                ],
            }
            for key, value in metadata.items()
        ],
    }
    canonical = convert(
        MetadataFormat.COLLECTED_SOFTWARE_METADATA, SoftwareMetadataJson(), collection
    ).value
    assert canonical.license_statement == metadata["license_statement"]
    assert len(canonical.licenses) == 2
    result = convert(MetadataFormat.COLLECTED_SOFTWARE_METADATA, Cff(), collection)
    cff = yaml.safe_load(serialize(result.value, Cff()))
    if relationship:
        assert cff["license"] == ["MIT", "Apache-2.0"]
    else:
        assert "license" not in cff and "license-url" not in cff
        assert any(
            "written licensing terms" in issue.message for issue in result.issues
        )


def test_license_document_retains_written_component_terms() -> None:
    license_doc = {
        "@type": "CreativeWork",
        "url": "https://example.org/LICENSE",
        "description": "The engine and examples have different terms; see each directory.",
    }
    source = {**CODEMETA, "license": [license_doc, "https://spdx.org/licenses/MIT"]}
    canonical = convert(MetadataFormat.CODEMETA, SoftwareMetadataJson(), source).value
    assert canonical.licenses[0].description == license_doc["description"]
    assert canonical.licenses[0].url == license_doc["url"]
    assert canonical.licenses[1].url == source["license"][1]
    assert canonical.license_relationship is None
    result = convert(MetadataFormat.SOFTWARE_METADATA, Cff(), canonical)
    assert result.value.license is None
    assert result.value.license_url is None
    assert any("written licensing terms" in issue.message for issue in result.issues)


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
        MetadataFormat.CODEMETA,
        CodeMetaJson(),
        CODEMETA,
    )

    document = serialize(result.value, CodeMetaJson())
    validate_document(document, CodeMetaJson())

    assert json.loads(document)["@context"] == "https://w3id.org/codemeta/3.0"


@pytest.mark.parametrize("target", [CodeMetaJson(), CodeMetaJsonV4()])
def test_codemeta_serialization_preserves_extension_nulls(target) -> None:
    model = target.model.model_validate(
        {
            "name": "Example",
            "ex:nullable": None,
            "author": {"@type": "Person", "name": "Example Author", "ex:nullable": None},
        }
    )
    payload = json.loads(serialize(model, target))
    assert payload == model.to_jsonld()
    assert payload["ex:nullable"] is None
    assert payload["author"]["ex:nullable"] is None


def test_convert_accepts_upstream_codemeta_v3_model() -> None:
    source = CodeMetaV3.from_jsonld({**CODEMETA, "fileFormat": "application/zip"})

    assert convert(MetadataFormat.CODEMETA, Cff(), source).value.title == source.name
    upgraded = convert(MetadataFormat.CODEMETA, CodeMetaJsonV4(), source)
    assert upgraded.value.encoding_format == "application/zip"

    with pytest.raises(ConversionError, match="conflicts with the model's 3.0 context"):
        convert(
            MetadataFormat.CODEMETA, Cff(), source, source_version=CodeMetaVersion.V4_0
        )
    with pytest.raises(ConversionError, match="Invalid codemeta source"):
        convert(MetadataFormat.CODEMETA, Cff(), CodeMetaV3())


def test_convert_rejects_an_unsupported_upstream_context() -> None:
    source = CodeMeta.from_jsonld(
        {"name": "Tool", "@context": {"ex": "https://example.org/"}}
    )
    with pytest.raises(ConversionError, match="requires a 3.0 or 4.0 context"):
        convert(MetadataFormat.CODEMETA, SoftwareMetadataJson(), source)


def test_upstream_organization_keeps_its_model_type() -> None:
    source = CodeMetaV3(name="Tool", author=Organization(name="The Lab"))
    canonical = convert(MetadataFormat.CODEMETA, SoftwareMetadataJson(), source)
    assert canonical.value.creators[0].kind == "organization"
    upgraded = convert(MetadataFormat.CODEMETA, CodeMetaJsonV4(), source)
    assert upgraded.value.to_jsonld()["author"]["@type"] == "Organization"


@pytest.mark.parametrize("model", [CodeMeta, CodeMetaV4])
def test_convert_infers_v4_from_upstream_model_context(model) -> None:
    source = model.from_jsonld(
        {
            **CODEMETA,
            "@context": "https://w3id.org/codemeta/4.0",
            "encodingFormat": "application/zip",
        }
    )
    result = convert(MetadataFormat.CODEMETA, SoftwareMetadataJson(), source)
    assert result.value.formats == ["application/zip"]


def test_codemeta_doi_prefix_converts_to_valid_cff() -> None:
    source = {
        "@context": "https://w3id.org/codemeta/3.0",
        "@type": "SoftwareSourceCode",
        "name": "Example Tool",
        "author": {"@type": "Person", "name": "Ada Lovelace"},
        "identifier": "doi:10.1234/alternate",
    }

    result = convert(MetadataFormat.CODEMETA, Cff(), source)
    document = serialize(result.value, Cff())
    validate_document(document, Cff())

    assert result.value.doi == "10.1234/alternate"


def test_bare_spdx_license_survives_codemeta_conversion() -> None:
    source = {**CODEMETA, "license": "MIT"}
    canonical = convert(MetadataFormat.CODEMETA, SoftwareMetadataJson(), source).value
    assert canonical.licenses[0].identifier == "MIT"
    assert canonical.licenses[0].url is None

    result = convert(MetadataFormat.CODEMETA, DataCiteJson(), source)
    assert result.value.rightsList[0].rightsIdentifier == "MIT"


@pytest.mark.parametrize("source_version", [CodeMetaVersion.V3_0, CodeMetaVersion.V4_0])
def test_canonical_metadata_retains_development_links_and_unmapped_source_values(
    source_version: CodeMetaVersion,
) -> None:
    language = {
        "@type": "ComputerLanguage",
        "name": "Python",
        "url": "https://www.python.org/",
    }
    source = {
        **CODEMETA,
        "@context": f"https://w3id.org/codemeta/{source_version.value}",
        "issueTracker": "https://example.org/issues",
        "continuousIntegration": [
            "https://example.org/ci",
            "https://example.org/checks",
        ],
        "programmingLanguage": [language, {"@id": "https://example.org/language"}],
        "readme": "https://example.org/readme",
        "vendor:custom.property": {"raw": [False, 0, None, {}]},
        "url": ["https://example.org/tool", "https://example.org/alternate"],
        "additionalNull": None,
    }
    canonical = convert(
        MetadataFormat.CODEMETA,
        SoftwareMetadataJson(),
        source,
        source_version=source_version,
    ).value
    persisted = SoftwareMetadata.model_validate_json(canonical.model_dump_json())

    assert persisted.issue_tracker == source["issueTracker"]
    assert persisted.continuous_integration == source["continuousIntegration"]
    assert persisted.programming_languages == ["Python"]
    for key in (
        "programmingLanguage",
        "readme",
        "vendor:custom.property",
        "url",
        "additionalNull",
    ):
        assert persisted.unmapped_properties[key] == source[key]
    assert "issueTracker" not in persisted.unmapped_properties
    assert "continuousIntegration" not in persisted.unmapped_properties

    for target in (CodeMetaJson(), CodeMetaJsonV4()):
        output = convert(MetadataFormat.SOFTWARE_METADATA, target, persisted).value
        payload = output.to_jsonld()
        assert payload["issueTracker"] == source["issueTracker"]
        assert payload["continuousIntegration"] == source["continuousIntegration"]
        assert payload["programmingLanguage"][0] == language
        assert (
            payload["programmingLanguage"][1]["@id"] == "https://example.org/language"
        )

    persisted.programming_languages = ["Julia"]
    edited = convert(MetadataFormat.SOFTWARE_METADATA, CodeMetaJsonV4(), persisted)
    assert edited.value.to_jsonld()["programmingLanguage"] == ["Julia"]
    assert any(
        issue.path == "programmingLanguage"
        and "canonical language names changed" in issue.message
        for issue in edited.issues
    )


def test_codemeta_adapter_rejects_non_finite_retained_values() -> None:
    with pytest.raises(ValidationError, match="finite number"):
        codemeta_to_software_metadata(
            RegisteredCodeMetaV3(name="Tool"),
            source_properties={"vendor:extra": [float("nan")]},
        )


def test_transformation_records_preserve_inbound_and_outbound_inputs() -> None:
    source = {
        **CODEMETA,
        "futureField": {"raw": ["unmapped", None]},
        "downloadUrl": "https://example.org/archive",
    }
    result = convert("codemeta", "cff", source)
    inbound, outbound = result.transformations
    assert inbound.source_format == "codemeta.json"
    assert inbound.target_format == "software-metadata"
    assert inbound.source_data == source
    assert any(issue.path == "futureField" for issue in inbound.issues)
    assert outbound.target_format == "cff"
    assert outbound.target_version == "1.2.0"
    assert outbound.source_data["download_url"] == source["downloadUrl"]
    assert any(issue.path == "download_url" for issue in outbound.issues)
    assert result.issues == inbound.issues + outbound.issues


def test_cff_retains_custom_license_url_without_asserting_the_label() -> None:
    license_doc = {
        "@type": "CreativeWork",
        "name": "MIT",
        "url": "https://example.org/custom-terms",
    }
    target = Cff()
    result = convert(
        MetadataFormat.CODEMETA, target, {**CODEMETA, "license": license_doc}
    )

    assert result.value.license is None
    assert str(result.value.license_url) == license_doc["url"]
    record = result.transformations[-1]
    assert record.target_format == "cff"
    assert record.source_data["licenses"] == [
        {"name": "MIT", "url": license_doc["url"]}
    ]
    assert any(issue.path == "licenses[0]" for issue in record.issues)


def test_invalid_license_url_is_retained_with_source_diagnostic() -> None:
    result = convert("codemeta", "cff", {**CODEMETA, "license": "https://"})
    inbound = result.transformations[0]
    assert inbound.source_data["license"] == "https://"
    assert any(issue.path == "license[0]" for issue in inbound.issues)
    assert result.value.license is None
    assert result.value.license_url is None


def test_conflicting_license_identifiers_are_preserved_in_transformation() -> None:
    license_doc = {
        "@type": "CreativeWork",
        "identifier": "MIT",
        "url": "https://spdx.org/licenses/Apache-2.0",
    }
    result = convert(
        MetadataFormat.CODEMETA, Cff(), {**CODEMETA, "license": license_doc}
    )

    assert result.value.license is None
    assert result.value.license_url is None
    record = result.transformations[-1]
    assert record.source_data["licenses"] == [
        {"identifier": "MIT", "url": license_doc["url"]}
    ]
    assert any(
        "conflicting SPDX identifiers" in issue.message for issue in record.issues
    )


@pytest.mark.parametrize("statement, expected", [("MIT", "MIT"), ("ISC", None)])
def test_single_spdx_statement_must_agree_with_license(statement, expected) -> None:
    source = convert(MetadataFormat.CODEMETA, SoftwareMetadataJson(), CODEMETA).value
    source.license_statement = statement
    result = convert(MetadataFormat.SOFTWARE_METADATA, Cff(), source)
    assert json.loads(result.value.model_dump_json()).get("license") == expected
    assert any(i.path == "license_statement" for i in result.issues) == (
        expected is None
    )


def test_datacite_json_target_serializes_and_validates_json(tmp_path: Path) -> None:
    target = DataCiteJson()
    result = convert(MetadataFormat.CODEMETA, target, CODEMETA)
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
        ({"@type": "PropertyValue", "value": "https://doi.org/10.1234/other"}, True),
        ("doi:10.1234/EXAMPLE", False),
        ("local-catalog-id", False),
    ],
)
def test_warns_about_distinct_codemeta_dois(
    identifier: str | dict[str, str], warns: bool
) -> None:
    source = {**CODEMETA, "identifier": identifier}
    result = convert(
        MetadataFormat.CODEMETA,
        DataCiteXml(DataCiteVersion.V4_6),
        source,
    )

    assert result.value.doi == "10.1234/example"
    has_warning = any(
        issue.path == "@id" and "contain distinct DOIs" in issue.message
        for issue in result.issues
    )
    assert has_warning is warns
    if warns:
        assert [
            item.alternateIdentifier for item in result.value.alternateIdentifiers
        ] == ["10.1234/other"]
        inbound = result.transformations[0]
        assert inbound.source_data == source
        assert any(
            issue.path == "@id" and "@id takes precedence" in issue.message
            for issue in inbound.issues
        )

        cff = convert(MetadataFormat.CODEMETA, Cff(), source).value
        assert cff.doi == "10.1234/example"
        assert [item.value for item in cff.identifiers] == ["10.1234/other"]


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
        MetadataFormat.CODEMETA,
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
    result = convert(MetadataFormat.CODEMETA, target, CODEMETA)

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
        MetadataFormat.CODEMETA, DataCiteXml(DataCiteVersion.V4_5), CODEMETA
    )
    result_46 = convert(
        MetadataFormat.CODEMETA, DataCiteXml(DataCiteVersion.V4_6), CODEMETA
    )

    xml_45 = serialize(result_45.value, DataCiteXml(DataCiteVersion.V4_5))
    xml_46 = serialize(result_46.value, DataCiteXml(DataCiteVersion.V4_6))

    assert xml_45 != xml_46
    with pytest.raises(ValueError, match="does not declare requested"):
        validate_document(xml_45, DataCiteXml(DataCiteVersion.V4_6))


def test_datacite_schema_location_pairs_namespace_with_requested_version() -> None:
    schema_45 = "https://schema.datacite.org/meta/kernel-4.5/metadata.xsd"
    schema_46 = "https://schema.datacite.org/meta/kernel-4.6/metadata.xsd"
    result = convert(
        MetadataFormat.CODEMETA, DataCiteXml(DataCiteVersion.V4_5), CODEMETA
    )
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
    result = convert(
        MetadataFormat.CODEMETA, DataCiteXml(DataCiteVersion.V4_6), CODEMETA
    )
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
    result = convert(MetadataFormat.CODEMETA, DataCiteXml(DataCiteVersion.V4_6), source)

    with pytest.raises(ConversionError, match="requires a DOI identifier"):
        serialize(result.value, DataCiteXml(DataCiteVersion.V4_6))


def test_top_level_convert_is_callable() -> None:
    assert public_convert is convert


@pytest.mark.parametrize(
    ("name", "target"),
    [
        ("software-metadata", SoftwareMetadataJson()),
        ("codemeta", CodeMetaJson()),
        ("codemeta.json", CodeMetaJson()),
        ("cff", Cff()),
        ("datacite", DataCiteJson()),
        ("datacite.json", DataCiteJson()),
    ],
)
def test_convert_with_format_names_matches_typed_result(name, target) -> None:
    expected = convert(MetadataFormat.CODEMETA, target, CODEMETA)
    assert public_convert("codemeta", name, CODEMETA) == expected
    assert (
        public_convert(source_format="codemeta.json", target=name, source_data=CODEMETA)
        == expected
    )


@pytest.mark.parametrize(
    ("source", "target", "error"),
    [
        ("unknown", "cff", "Unsupported source format"),
        ("cff", "codemeta", "Unsupported source format"),
        (MetadataFormat.DATACITE_JSON, Cff(), "Unsupported source format"),
        ("codemeta", "unknown", "Unsupported target format"),
        ("codemeta", "collected-software-metadata", "Unsupported target format"),
        ("codemeta", "datacite.xml", "requires a versioned DataCiteXml"),
        ("codemeta", Cff(), "Pass two format names"),
        (MetadataFormat.CODEMETA, "cff", "Pass two format names"),
    ],
)
def test_convert_checks_formats_before_invalid_source_data(
    source, target, error
) -> None:
    with pytest.raises(ConversionError, match=error):
        convert(source, target, {})


def test_convert_with_names_checks_source_model_and_provenance() -> None:
    canonical = SoftwareMetadata(title="Tool")
    assert convert("software-metadata", "codemeta", canonical).value.name == "Tool"
    with pytest.raises(ConversionError, match="codemeta source data must be"):
        convert("codemeta", "cff", canonical)
    with pytest.raises(ConversionError, match="Invalid codemeta source"):
        convert(
            "codemeta",
            "cff",
            {
                "name": "Tool",
                "author": {"@type": "Person", "name": "Ada", "email": "invalid"},
            },
        )
    with pytest.raises(
        ConversionError, match="Invalid collected-software-metadata source"
    ):
        convert("collected-software-metadata", "cff", {"metadata": {"title": "Tool"}})


def test_convert_returns_software_metadata_with_issues() -> None:
    result = convert(
        MetadataFormat.CODEMETA,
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
        MetadataFormat.SOFTWARE_METADATA,
        DataCiteXml(DataCiteVersion.V4_6),
        source,
    )

    assert isinstance(result.value, DataCite)
    assert result.value.doi == "10.1234/tool"


def test_convert_accepts_and_validates_structured_collection_input() -> None:
    result = convert(
        MetadataFormat.COLLECTED_SOFTWARE_METADATA,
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
    with pytest.raises(ConversionError, match="lack supporting evidence"):
        convert(
            MetadataFormat.COLLECTED_SOFTWARE_METADATA,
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
        MetadataFormat.CODEMETA,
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
        "unmapped_properties",
        "download_url",
        "creators[0].kind",
    ]


def test_convert_rejects_unsupported_directions() -> None:
    with pytest.raises(ConversionError):
        convert("datacite", SoftwareMetadataJson(), {})
    with pytest.raises(ConversionError):
        convert(MetadataFormat.CODEMETA, "unknown", {})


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
        MetadataFormat.CODEMETA,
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
