import json
from datetime import date

import pytest

from codemeticulous import (
    CodeMetaJson,
    CodeMetaJsonV4,
    CodeMetaVersion,
    DataCiteJson,
    MetadataFormat,
    SoftwareMetadataJson,
    convert,
    serialize,
    validate_collection,
)
from codemeticulous.codemeta.convert import (
    codemeta_to_software_metadata,
    software_metadata_to_codemeta,
)
from codemeticulous.codemeta.models import CodeMetaV3
from codemeticulous.models import (
    Agent,
    Affiliation,
    Contribution,
    Identifier,
    License,
    RelatedResource,
    SoftwareMetadata,
)


def test_doi_urls_are_typed_when_read_from_codemeta_identifiers() -> None:
    result = codemeta_to_software_metadata(
        CodeMetaV3.model_validate(
            {
                "@context": "https://w3id.org/codemeta/3.0",
                "@type": "SoftwareSourceCode",
                "@id": "https://doi.org/10.1234/example",
                "name": "Tool",
                "identifier": "doi:10.1234/alternate",
            }
        )
    )

    assert [(item.value, item.scheme) for item in result.value.identifiers] == [
        ("10.1234/example", "DOI"),
        ("10.1234/alternate", "DOI"),
    ]


def test_url_like_identifier_that_is_not_a_doi_survives_conversion() -> None:
    result = codemeta_to_software_metadata(
        CodeMetaV3(name="Tool", identifier="https://[")
    )

    assert result.value.identifiers == [Identifier(value="https://[")]


def test_codemeta_to_software_metadata_maps_semantic_values() -> None:
    source = CodeMetaV3.model_validate(
        {
            "@context": "https://w3id.org/codemeta/3.0",
            "@type": "SoftwareSourceCode",
            "@id": "https://example.org/tool",
            "name": "Tool",
            "description": "A useful tool",
            "author": {
                "@type": "Person",
                "@id": "https://orcid.org/0000-0000-0000-0001",
                "name": "Ada Lovelace",
                "givenName": "Ada",
                "familyName": "Lovelace",
                "email": "ada@example.org",
            },
            "contributor": {
                "@type": "Role",
                "roleName": "maintainer",
                "author": {"@type": "Organization", "name": "Example Lab"},
            },
            "publisher": {"@type": "Organization", "name": "Example Lab"},
            "identifier": {
                "@type": "PropertyValue",
                "propertyID": "doi",
                "value": "10.1234/tool",
            },
            "version": "1.2.3",
            "datePublished": "2024-06-01",
            "dateCreated": "2023-01-01",
            "dateModified": "2024-06-02",
            "keywords": ["research", "software"],
            "license": "https://spdx.org/licenses/MIT",
            "programmingLanguage": {"@type": "ComputerLanguage", "name": "Python"},
            "fileFormat": "application/zip",
            "fileSize": "10 MB",
            "codeRepository": "https://github.com/example/tool",
            "url": "https://example.org/tool",
            "citation": {
                "@type": "ScholarlyArticle",
                "name": "Tool paper",
                "@id": "10.1234/paper",
            },
            "futureField": "preserve as issue",
        }
    )

    result = codemeta_to_software_metadata(source)
    metadata = result.value

    assert metadata.title == "Tool"
    assert (
        metadata.creators[0].identifiers[0].value
        == "https://orcid.org/0000-0000-0000-0001"
    )
    assert metadata.contributors[0].roles == ["maintainer"]
    assert Identifier(value="10.1234/tool", scheme="doi") in metadata.identifiers
    assert metadata.date_released == date(2024, 6, 1)
    assert metadata.publication_year == 2024
    assert metadata.repository_code == "https://github.com/example/tool"
    assert metadata.programming_languages == ["Python"]
    assert metadata.licenses[0].url == "https://spdx.org/licenses/MIT"
    assert metadata.relations[0].relation == "cites"
    assert any(issue.path == "futureField" for issue in result.issues)


@pytest.mark.parametrize(
    "node_id, explicit, expected, omitted",
    [
        (
            "https://ror.org/03efmqc40",
            None,
            Identifier(scheme="ROR", value="https://ror.org/03efmqc40"),
            False,
        ),
        (
            "https://ror.org/03efmqc40",
            "03efmqc40",
            Identifier(scheme="ROR", value="03efmqc40"),
            False,
        ),
        (
            "https://ror.org/03efmqc40",
            "02mhbdp94",
            Identifier(scheme="ROR", value="02mhbdp94"),
            True,
        ),
        ("https://ror.org/03efmqc41", None, None, True),
        ("https://elsewhere.example/03efmqc40", None, None, True),
    ],
)
def test_affiliation_node_identifier_preserved_or_reported(
    node_id, explicit, expected, omitted
):
    affiliation = {"@type": "Organization", "@id": node_id, "name": "ASU"}
    if explicit:
        affiliation["identifier"] = {
            "@type": "PropertyValue",
            "propertyID": "ROR",
            "value": explicit,
        }
    record = {
        "name": "Tool",
        "author": {"@type": "Person", "name": "Ada", "affiliation": affiliation},
    }
    result = convert(MetadataFormat.CODEMETA, SoftwareMetadataJson(), record)
    assert result.value.creators[0].affiliations[0].identifier == expected
    assert (
        any(issue.path == "author[0].affiliation[0].@id" for issue in result.issues)
        == omitted
    )


def test_untyped_author_string_is_explicitly_preserved() -> None:
    source = CodeMetaV3(name="Tool", author="Unknown author")

    result = codemeta_to_software_metadata(source)

    assert result.value.creators[0].kind == "unknown"
    assert result.value.creators[0].name == "Unknown author"
    assert (result.issues[0].path, result.issues[0].message) == (
        "author[0]",
        "mapped untyped agent string to an agent with unknown kind",
    )


def test_unknown_agent_kind_reverses_to_string_with_issue() -> None:
    result = software_metadata_to_codemeta(
        SoftwareMetadata(
            title="Tool",
            creators=[Agent(kind="unknown", name="Unknown author")],
        )
    )

    assert result.value.to_jsonld()["author"] == ["Unknown author"]
    assert (result.issues[0].path, result.issues[0].message) == (
        "creators[0]",
        "exported the agent name as text because its kind is unknown",
    )


def test_role_resolves_same_field_sibling_without_duplicate_creator() -> None:
    source = CodeMetaV3.model_validate(
        {
            "@type": "SoftwareSourceCode",
            "name": "Tool",
            "author": [
                {"@type": "Person", "@id": "person-1", "name": "Ada"},
                {
                    "@type": "Role",
                    "roleName": "maintainer",
                    "author": {"@id": "person-1"},
                },
            ],
        }
    )

    result = codemeta_to_software_metadata(source)

    assert [agent.name for agent in result.value.creators] == ["Ada"]
    assert result.value.contributors[0].agent.name == "Ada"
    assert result.value.contributors[0].roles == ["maintainer"]


def test_same_name_authors_survive_and_exact_duplicates_collapse() -> None:
    first = {"@type": "Person", "name": "Ada", "email": "first@example.org"}
    second = {**first, "email": "second@example.org"}
    source = CodeMetaV3.model_validate(
        {"name": "Tool", "author": [first, second, first]}
    )

    result = codemeta_to_software_metadata(source)

    assert [agent.email for agent in result.value.creators] == [
        "first@example.org",
        "second@example.org",
    ]


def test_same_name_authors_distinguished_only_by_unmapped_fields():
    first = {"@type": "Person", "name": "J Lee", "jobTitle": "Chief Scientist"}
    second = {**first, "jobTitle": "Student"}
    source = {"name": "Tool", "author": [first, second, first]}
    target = CodeMetaJson()

    result = convert(MetadataFormat.CODEMETA, target, source)

    authors = json.loads(serialize(result.value, target))["author"]
    assert authors == [{"@type": "Person", "name": "J Lee"}] * 2
    assert {issue.path for issue in result.issues} >= {
        "author[0].jobTitle",
        "author[1].jobTitle",
    }
    assert result.transformations[0].source_data == source


@pytest.mark.parametrize("version", [CodeMetaVersion.V3_0, CodeMetaVersion.V4_0])
@pytest.mark.parametrize("link", ["p1", {"@id": "p1"}])
def test_role_links_to_author_by_prefixed_reference(version, link):
    role = {
        "@type": "Role",
        "@id": "role1",
        "roleName": "Developer",
        "schema:author": link,
    }
    person = {"@type": "Person", "@id": "p1", "name": "Scott Foster"}
    source = {"name": "Tool", "author": [role, person]}

    target = SoftwareMetadataJson()
    result = convert(MetadataFormat.CODEMETA, target, source, source_version=version)
    contributions = json.loads(serialize(result.value, target))["contributors"]

    assert [(c["agent"]["name"], c["roles"]) for c in contributions] == [
        ("Scott Foster", ["Developer"])
    ]
    assert not any("unresolved" in issue.message for issue in result.issues)


@pytest.mark.parametrize("link", [[], {"@id": "p2"}])
def test_invalid_or_conflicting_prefixed_author_does_not_assign_role(link):
    person = {"@type": "Person", "@id": "p1", "name": "Scott"}
    role = {
        "@type": "Role",
        "@id": "p1",
        "author": "p1",
        "schema:author": link,
        "roleName": "Developer",
    }
    result = convert(
        "codemeta", "software-metadata", {"name": "Tool", "author": [person, role]}
    )

    assert result.value.contributors == []
    assert any("invalid or conflicting" in issue.message for issue in result.issues)


@pytest.mark.parametrize("author_key", ["author", "schema:author"])
def test_conflicting_actor_records_keep_role_unresolved(author_key) -> None:
    people = [
        {"@type": "Person", "@id": "p1", "name": "Ada"},
        {"@type": "Person", "@id": "p1", "name": "Grace"},
    ]
    role = {"@type": "Role", "roleName": "maintainer", author_key: {"@id": "p1"}}
    source = {"name": "Tool", "author": [*people, role]}

    result = convert("codemeta", "software-metadata", source)

    assert [agent.name for agent in result.value.creators] == ["Ada", "Grace"]
    assert result.value.contributors == []
    assert (result.issues[-2].path, result.issues[-2].message) == (
        "author[1]",
        "conflicting actor records share an identifier",
    )
    assert (result.issues[-1].path, result.issues[-1].message) == (
        "author[2]",
        "left role unresolved because its actor records conflict",
    )
    assert result.transformations[0].source_data == source


def test_inline_role_actor_keeps_details_that_differ_from_the_sibling() -> None:
    contributor = {
        "@type": "Person",
        "@id": "p1",
        "name": "Ada",
        "email": "first@example.org",
    }
    role = {
        "@type": "Role",
        "roleName": "maintainer",
        "author": {**contributor, "email": "second@example.org"},
    }
    source = CodeMetaV3.model_validate(
        {"name": "Tool", "contributor": [contributor, role]}
    )

    result = codemeta_to_software_metadata(source)

    assert [(item.agent.email, item.roles) for item in result.value.contributors] == [
        ("second@example.org", ["maintainer"]),
        ("first@example.org", []),
    ]
    assert result.issues[-1].path == "contributor[1].author"
    assert result.issues[-1].message == "conflicting actor records share an identifier"


def test_contributor_role_replaces_concrete_sibling_contribution() -> None:
    source = CodeMetaV3.model_validate(
        {
            "@type": "SoftwareSourceCode",
            "name": "Tool",
            "contributor": [
                {"@type": "Person", "@id": "p1", "name": "Ada"},
                {"@type": "Role", "@id": "p1", "roleName": "maintainer"},
            ],
        }
    )

    result = codemeta_to_software_metadata(source)

    assert len(result.value.contributors) == 1
    assert result.value.contributors[0].agent.name == "Ada"
    assert result.value.contributors[0].roles == ["maintainer"]


def test_unknown_role_is_skipped_with_a_deterministic_issue() -> None:
    source = CodeMetaV3(
        name="Tool",
        author={"@type": "Role", "roleName": "maintainer"},
    )

    result = codemeta_to_software_metadata(source)

    assert result.value.creators == []
    assert (result.issues[0].path, result.issues[0].message) == (
        "author[0]",
        "left role unresolved because it has no resolvable actor",
    )


def test_nested_role_only_author_is_creator_and_contribution() -> None:
    source = CodeMetaV3(
        name="Tool",
        author={
            "@type": "Role",
            "roleName": "maintainer",
            "author": {"@type": "Person", "name": "Ada"},
        },
    )

    result = codemeta_to_software_metadata(source)

    assert [agent.name for agent in result.value.creators] == ["Ada"]
    assert result.value.contributors[0].roles == ["maintainer"]


def test_loss_issues_are_indexed_and_ordered() -> None:
    result = codemeta_to_software_metadata(
        CodeMetaV3(
            name="Tool",
            author="Unknown author",
            url=["https://example.org/tool", "https://example.org/other"],
            downloadUrl=[
                "https://example.org/download",
                "https://example.org/other-download",
            ],
            futureField=True,
        )
    )

    assert [(issue.path, issue.message) for issue in result.issues] == [
        ("author[0]", "mapped untyped agent string to an agent with unknown kind"),
        ("url[1]", "kept only the first URL"),
        ("downloadUrl[1]", "kept only the first URL"),
        ("futureField", "retained unknown CodeMeta field in unmapped_properties"),
    ]


def test_nested_identifiers_select_first_and_report_rest() -> None:
    source = CodeMetaV3.model_validate(
        {
            "@type": "SoftwareSourceCode",
            "name": "Tool",
            "author": {
                "@type": "Person",
                "name": "Ada",
                "affiliation": {
                    "@type": "Organization",
                    "name": "Lab",
                    "identifier": [
                        {"@type": "PropertyValue", "value": "lab-1"},
                        {"@type": "PropertyValue", "value": "lab-2"},
                    ],
                },
            },
            "citation": {
                "@type": "CreativeWork",
                "name": "Paper",
                "identifier": [
                    {"@type": "PropertyValue", "value": "paper-1"},
                    {"@type": "PropertyValue", "value": "paper-2"},
                ],
            },
            "license": {
                "@type": "CreativeWork",
                "identifier": [
                    {"@type": "PropertyValue", "value": "license-1"},
                    {"@type": "PropertyValue", "value": "license-2"},
                ],
            },
        }
    )

    result = codemeta_to_software_metadata(source)
    pairs = [(issue.path, issue.message) for issue in result.issues]

    assert result.value.creators[0].affiliations[0].identifier.value == "lab-1"
    assert result.value.relations[0].identifier.value == "paper-1"
    assert result.value.licenses[0].identifier == "license-1"
    assert pairs == [
        (
            "author[0].affiliation[0].identifier[1]",
            "kept only the first identifier",
        ),
        ("citation[0].identifier[1]", "kept only the first identifier"),
        ("license[0].identifier[1]", "kept only the first identifier"),
    ]


def test_software_metadata_to_codemeta_reconstructs_jsonld_types() -> None:
    creator = Agent(
        kind="person",
        name="Ada Lovelace",
        affiliations=[Affiliation(name="Analytical Engine Lab")],
        identifiers=[Identifier(value="10.1234/ada", scheme="doi")],
    )
    metadata = SoftwareMetadata(
        title="Tool",
        creators=[creator],
        contributors=[Contribution(agent=creator, roles=["maintainer"])],
        identifiers=[Identifier(value="10.1234/tool", scheme="doi")],
        licenses=[License(name="MIT", url="https://spdx.org/licenses/MIT")],
        relations=[
            RelatedResource(
                relation="cites",
                title="Tool paper",
                identifier=Identifier(value="10.1234/paper", scheme="doi"),
            )
        ],
    )

    result = software_metadata_to_codemeta(metadata)
    payload = result.value.to_jsonld()

    assert payload["@context"] == "https://w3id.org/codemeta/3.0"
    assert payload["@type"] == "SoftwareSourceCode"
    assert "@id" not in payload
    assert payload["name"] == "Tool"
    assert payload["author"][0]["@type"] == "Person"
    assert payload["author"][0]["affiliation"]["@type"] == "Organization"
    assert payload["author"][0]["identifier"][0]["@type"] == "PropertyValue"
    assert payload["contributor"][0]["@type"] == "Role"
    assert payload["identifier"][0]["@type"] == "PropertyValue"
    assert payload["license"][0]["@type"] == "CreativeWork"
    assert payload["citation"]["@type"] == "CreativeWork"


def test_codemeta_round_trip_preserves_multiple_person_affiliations() -> None:
    source = CodeMetaV3(
        name="Tool",
        author={
            "@type": "Person",
            "name": "Ada",
            "affiliation": [
                {"@type": "Organization", "name": "First lab"},
                {
                    "@type": "Organization",
                    "name": "Second lab",
                    "identifier": {"@type": "PropertyValue", "value": "lab-2"},
                },
            ],
        },
    )
    result = software_metadata_to_codemeta(codemeta_to_software_metadata(source).value)

    assert result.issues == ()
    assert result.value.to_jsonld()["author"][0]["affiliation"] == (
        source.to_jsonld()["author"]["affiliation"]
    )


@pytest.mark.parametrize(
    "version, target",
    [(CodeMetaVersion.V3_0, CodeMetaJson()), (CodeMetaVersion.V4_0, CodeMetaJsonV4())],
)
def test_requirement_text_and_urls_survive_only_where_representable(version, target):
    text = "Python >=3.11"
    url = "https://example.org/dependency"
    source = {
        "name": "Tool",
        "softwareRequirements": [text, url],
        "author": {"@type": "Person", "name": "Ada"},
        "publisher": {"@type": "Organization", "name": "Lab"},
        "datePublished": "2026-12-03",
    }
    canonical = convert("codemeta", "software-metadata", source, source_version=version)
    assert canonical.value.relations == [
        RelatedResource(relation="requires", title=text),
        RelatedResource(relation="requires", url=url),
    ]
    restored = convert(MetadataFormat.SOFTWARE_METADATA, target, canonical.value)
    assert json.loads(serialize(restored.value, target))["softwareRequirements"] == [
        text,
        url,
    ]
    assert not restored.issues

    exported = convert(
        MetadataFormat.CODEMETA, DataCiteJson(), source, source_version=version
    )
    assert json.loads(serialize(exported.value, DataCiteJson()))[
        "relatedIdentifiers"
    ] == [
        {
            "relationType": "Requires",
            "relatedIdentifier": url,
            "relatedIdentifierType": "URL",
        }
    ]
    assert [
        (i.path, i.message) for i in exported.issues if i.path.startswith("relations")
    ] == [
        (
            "relations[0].identifier",
            "omitted relation because DataCite requires a related identifier",
        )
    ]


def test_relations_use_neutral_names_and_preserve_resource_types() -> None:
    url_payload = software_metadata_to_codemeta(
        SoftwareMetadata(
            title="Tool",
            relations=[
                RelatedResource(relation="cites", url="https://example.org/paper")
            ],
        )
    ).value.to_jsonld()
    assert url_payload["citation"] == "https://example.org/paper"

    metadata = SoftwareMetadata(
        title="Tool",
        relations=[
            RelatedResource(
                relation="cites", resource_type="WebApplication", title="Web app"
            ),
            RelatedResource(
                relation="requires", resource_type="SoftwareSourceCode", title="Source"
            ),
            RelatedResource(relation="has_part", resource_type="Dataset", title="Data"),
            RelatedResource(
                relation="is_part_of", resource_type="ScholarlyArticle", title="Paper"
            ),
        ],
    )

    payload = software_metadata_to_codemeta(metadata).value.to_jsonld()

    assert payload["citation"]["@type"] == "WebApplication"
    assert payload["softwareRequirements"]["@type"] == "SoftwareSourceCode"
    assert payload["hasPart"]["@type"] == "Dataset"
    assert payload["isPartOf"]["@type"] == "ScholarlyArticle"


def test_related_type_loss_is_recorded_in_provenance() -> None:
    relations = [
        {
            "relation": "requires",
            "resource_type": "Dataset",
            "title": "Input data",
            "url": "https://example.org/data",
        },
        {"relation": "requires", "resource_type": "Dataset", "title": "Offline data"},
        {
            "relation": "same_as",
            "resource_type": "WebApplication",
            "url": "https://example.org/tool",
        },
        {"relation": "cites", "title": "Untyped reference"},
    ]
    metadata = {"title": "Tool", "relations": relations}
    collection = validate_collection(
        {
            "metadata": metadata,
            "sources": [
                {
                    "id": "source",
                    "uri": "https://example.org/source",
                    "kind": "metadata",
                    "retrieved_at": "2026-12-01T00:00:00Z",
                }
            ],
            "fields": [
                {
                    "path": path,
                    "status": "retrieved",
                    "evidence": [
                        {
                            "source_id": "source",
                            "acquisition": "retrieved",
                            "value": value,
                        }
                    ],
                }
                for path, value in metadata.items()
            ],
        }
    )
    result = convert("collected-software-metadata", "codemeta", collection)

    payload = result.value.to_jsonld()
    assert payload["softwareRequirements"] == "https://example.org/data"
    assert payload["sameAs"] == "https://example.org/tool"
    assert payload["citation"]["@type"] == "CreativeWork"
    updated = collection.with_transformations(*result.transformations)
    assert updated.metadata == collection.metadata
    assert updated.fields[1].evidence[0].value == relations
    (record,) = updated.transformations
    assert [issue.path for issue in record.issues] == [
        f"relations[{index}].resource_type" for index in range(len(relations))
    ]
    assert "kept only the URL" in record.issues[0].message
    assert "omitted relation" in record.issues[1].message


def test_year_only_is_not_fabricated_and_conflicts_are_reported() -> None:
    year_only = software_metadata_to_codemeta(
        SoftwareMetadata(title="Tool", publication_year=2024)
    )
    assert "datePublished" not in year_only.value.to_jsonld()
    assert (year_only.issues[0].path, year_only.issues[0].message) == (
        "publication_year",
        "omitted standalone publication year because CodeMeta uses a publication date",
    )

    conflict = software_metadata_to_codemeta(
        SoftwareMetadata(
            title="Tool", publication_year=2023, date_released="2024-01-01"
        )
    )
    assert conflict.issues[0].path == "publication_year"


@pytest.mark.parametrize("target", [CodeMetaJson(), CodeMetaJsonV4()])
def test_export_serializes_each_contributor_role_in_order(target):
    agent = Agent(kind="person", name="Scott Foster")
    metadata = SoftwareMetadata(
        title="Tool",
        contributors=[Contribution(agent=agent, roles=["Developer", "Documentation"])],
    )
    result = convert(MetadataFormat.SOFTWARE_METADATA, target, metadata)
    contributors = json.loads(serialize(result.value, target))["contributor"]
    assert [
        (item["@type"], item["roleName"], item["author"]["name"])
        for item in contributors
    ] == [
        ("Role", "Developer", "Scott Foster"),
        ("Role", "Documentation", "Scott Foster"),
    ]
    assert not result.issues


@pytest.mark.parametrize(
    "target, version",
    [(CodeMetaJson(), CodeMetaVersion.V3_0), (CodeMetaJsonV4(), CodeMetaVersion.V4_0)],
)
def test_unknown_contributor_role_round_trip(target, version):
    metadata = SoftwareMetadata(
        title="Tool",
        contributors=[
            Contribution(agent=Agent(kind="unknown", name="Ada"), roles=["Testing"])
        ],
    )
    result = convert(MetadataFormat.SOFTWARE_METADATA, target, metadata)
    doc = json.loads(serialize(result.value, target))
    # A name can also be another contributor's relative node ID.
    doc["contributor"].append(
        {"@type": "Person", "@id": "Ada", "name": "Different person"}
    )
    restored = convert(
        MetadataFormat.CODEMETA, SoftwareMetadataJson(), doc, source_version=version
    )
    assert restored.value.contributors[0] == metadata.contributors[0]
    assert restored.value.contributors[1].agent.name == "Different person"


@pytest.mark.parametrize("conflict", [None, "email", "identifiers"])
def test_v4_role_identity_compares_orcid_spellings_only(conflict):
    url = "https://orcid.org/0000-0002-1825-0097"
    first = Agent(
        kind="person",
        name="A Lee",
        identifiers=[Identifier(scheme="ORCID", value=url.rsplit("/", 1)[1])],
    )
    second = first.model_copy(deep=True)
    second.identifiers = [Identifier(value=url)]
    if conflict == "email":
        second.email = "second@example.org"
    if conflict == "identifiers":
        second.identifiers.append(Identifier(scheme="local", value="2"))
    contributions = [
        Contribution(agent=first, roles=["Coding"]),
        Contribution(agent=second, roles=["Testing"]),
    ]
    metadata = SoftwareMetadata(title="Tool", contributors=contributions)
    result = convert(MetadataFormat.SOFTWARE_METADATA, CodeMetaJsonV4(), metadata)
    doc = json.loads(serialize(result.value, CodeMetaJsonV4()))
    restored = convert(
        MetadataFormat.CODEMETA,
        SoftwareMetadataJson(),
        doc,
        source_version=CodeMetaVersion.V4_0,
    )
    if conflict:
        assert all("schema:author" not in role for role in doc["contributor"])
        assert restored.value.contributors == contributions
    else:
        person, coding, testing = doc["contributor"]
        assert person["@id"] == url
        assert coding["schema:author"] == testing["schema:author"] == {"@id": url}
        assert restored.value.contributors == [
            Contribution(agent=first, roles=["Coding", "Testing"])
        ]


@pytest.mark.parametrize("also_creator", [False, True])
def test_v4_orcid_role_links_round_trip(also_creator):
    orcid = "0000-0002-1825-0097"
    url = f"https://orcid.org/{orcid}"
    ada = Agent(
        kind="person",
        name="A Lee",
        identifiers=[Identifier(scheme="ORCID", value=orcid)],
    )
    other = Agent(
        kind="person",
        name="A Lee",
        identifiers=[Identifier(value="https://orcid.org/0000-0002-1694-233X")],
    )
    metadata = SoftwareMetadata(
        title="Tool",
        creators=[ada] if also_creator else [],
        contributors=[
            Contribution(agent=ada, roles=["Developer"]),
            Contribution(agent=other, roles=["Testing"]),
            Contribution(agent=ada, roles=["Documentation"]),
        ],
    )
    target = CodeMetaJsonV4()
    result = convert(MetadataFormat.SOFTWARE_METADATA, target, metadata)
    doc = json.loads(serialize(result.value, target))
    actors = doc.get("author", []) + doc["contributor"]
    assert [(a["@id"], a["name"]) for a in actors if a["@type"] == "Person"] == [
        (url, "A Lee"),
        (other.identifiers[0].value, "A Lee"),
    ]
    assert [a for a in actors if a["@type"] == "Role"] == [
        {"@type": "Role", "roleName": role, "schema:author": {"@id": actor_id}}
        for role, actor_id in [
            ("Developer", url),
            ("Testing", other.identifiers[0].value),
            ("Documentation", url),
        ]
    ]
    restored = convert(
        MetadataFormat.CODEMETA,
        SoftwareMetadataJson(),
        doc,
        source_version=CodeMetaVersion.V4_0,
    )
    assert restored.value.creators == metadata.creators
    assert restored.value.contributors == [
        Contribution(agent=ada, roles=["Developer", "Documentation"]),
        Contribution(agent=other, roles=["Testing"]),
    ]
    assert not result.issues
    assert not restored.issues


@pytest.mark.parametrize(
    "identifiers",
    [
        [],
        [Identifier(scheme="ORCID", value="0000-0002-1825-0098")],
        [Identifier(scheme="other", value="0000-0002-1825-0097")],
        [
            Identifier(scheme="ORCID", value="0000-0002-1825-0097"),
            Identifier(scheme="ORCID", value="0000-0002-1694-233X"),
        ],
        [Identifier(scheme="ORCID", value="0000-0002-1825-0097")],
    ],
)
def test_v4_same_name_contributors_without_unambiguous_identity_stay_separate(
    identifiers,
):
    contributors = [
        Contribution(
            agent=Agent(
                kind="person", name="A Lee", email=email, identifiers=identifiers
            ),
            roles=[role],
        )
        for email, role in [
            ("first@example.org", "Developer"),
            ("second@example.org", "Testing"),
        ]
    ]
    metadata = SoftwareMetadata(title="Tool", contributors=contributors)
    target = CodeMetaJsonV4()
    doc = json.loads(
        serialize(
            convert(MetadataFormat.SOFTWARE_METADATA, target, metadata).value, target
        )
    )
    assert [r["author"]["email"] for r in doc["contributor"]] == [
        c.agent.email for c in contributors
    ]
    restored = convert(
        MetadataFormat.CODEMETA,
        SoftwareMetadataJson(),
        doc,
        source_version=CodeMetaVersion.V4_0,
    )
    assert restored.value.contributors == contributors


@pytest.mark.parametrize("target", [CodeMetaJson(), CodeMetaJsonV4()])
def test_invalid_orcid_never_becomes_a_role_link(target):
    agent = Agent(
        kind="person",
        name="A Lee",
        identifiers=[Identifier(scheme="ORCID", value="0000-0002-1825-0098")],
    )
    metadata = SoftwareMetadata(
        title="Tool", contributors=[Contribution(agent=agent, roles=["Testing"])]
    )
    doc = json.loads(
        serialize(
            convert(MetadataFormat.SOFTWARE_METADATA, target, metadata).value, target
        )
    )
    assert doc["contributor"][0]["author"]["name"] == "A Lee"
    assert "@id" not in doc["contributor"][0]["author"]


def test_revision_loss_is_reported_for_codemeta() -> None:
    result = software_metadata_to_codemeta(
        SoftwareMetadata(title="Tool", revision="abc123")
    )

    assert [(issue.path, issue.message) for issue in result.issues] == [
        (
            "revision",
            "omitted source revision because CodeMeta conversion has no revision field",
        )
    ]


def test_unsupported_relation_is_reported_per_element() -> None:
    result = software_metadata_to_codemeta(
        SoftwareMetadata(
            title="Tool",
            relations=[
                RelatedResource(
                    relation="unknown_relation", url="https://example.org/x"
                )
            ],
        )
    )

    assert (result.issues[0].path, result.issues[0].message) == (
        "relations[0]",
        "omitted unsupported relation 'unknown_relation'",
    )
