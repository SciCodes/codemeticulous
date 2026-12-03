from datetime import date

import pytest
from jsonschema.exceptions import ValidationError as SchemaValidationError
from pydantic import ValidationError

from codemeticulous import Cff, CodeMetaVersion, convert, serialize
from codemeticulous.cff import (
    DoiIdentifier,
    OtherIdentifier,
    SwhIdentifier,
    UrlIdentifier,
)
from codemeticulous.cff.convert import software_metadata_to_cff
from codemeticulous.cff.models import Reference
from codemeticulous.conversion import ConversionError
from codemeticulous.models import (
    Affiliation,
    Agent,
    Contribution,
    Identifier,
    License,
    RelatedResource,
    SoftwareMetadata,
)
from codemeticulous.validation import cff_validator, load_cff_document


@pytest.mark.parametrize(
    "month, expected",
    [("1", 1), ('"3"', 3), ("03", 3), ("3.0", 3), ("12", 12), ('"12"', 12)],
)
def test_reference_month_normalizes_supported_values(month: str, expected: int) -> None:
    document = load_cff_document(
        f"type: book\ntitle: Example\nauthors: [{{name: Group}}]\nmonth: {month}\n"
    )
    _validate_reference_against_cff_schema(document)
    reference = Reference.model_validate(document)

    assert type(reference.month) is int
    assert reference.month == expected
    assert reference.model_dump(mode="json")["month"] == expected


@pytest.mark.parametrize("month", [0, 13, "03", "13", "3.0", True, 3.5])
def test_reference_month_rejects_coercion_and_out_of_range_values(
    month: object,
) -> None:
    document = {
        "type": "book",
        "title": "Example",
        "authors": [{"name": "Group"}],
        "month": month,
    }
    with pytest.raises(SchemaValidationError) as error:
        _validate_reference_against_cff_schema(document)
    assert list(error.value.absolute_path) == ["references", 0, "month"]
    with pytest.raises(ValidationError, match="month"):
        Reference.model_validate(document)


def _validate_reference_against_cff_schema(reference: object) -> None:
    cff_validator().validate(
        {
            "cff-version": "1.2.0",
            "title": "Demo",
            "message": "Please cite this software.",
            "authors": [{"name": "Group"}],
            "references": [reference],
        }
    )


def person(name: str = "Ada Lovelace") -> Agent:
    return Agent(
        kind="person", name=name, given_names=["Ada"], family_names=["Lovelace"]
    )


@pytest.mark.parametrize(
    "identity",
    [
        {"@id": "https://orcid.org/0000-0002-6523-6079"},
        {
            "identifier": {
                "@type": "PropertyValue",
                "propertyID": "ORCID",
                "value": "0000-0002-6523-6079",
            }
        },
    ],
)
def test_cff_preserves_orcid_from_codemeta_author(identity):
    source = {
        "name": "Tool",
        "author": {
            "@type": "Person",
            "givenName": "Allen",
            "familyName": "Lee",
            **identity,
        },
    }
    result = convert("codemeta", "cff", source, source_version=CodeMetaVersion.V4_0)
    document = load_cff_document(serialize(result.value, Cff()))
    assert document["authors"][0]["orcid"] == "https://orcid.org/0000-0002-6523-6079"
    assert not any(
        issue.path.startswith("creators[0].identifiers") for issue in result.issues
    )


def test_public_identifier_names_preserve_generated_validation() -> None:
    assert DoiIdentifier(type="doi", value="10.1234/demo").type == "doi"
    assert (
        str(UrlIdentifier(type="url", value="https://example.com/id").value)
        == "https://example.com/id"
    )
    assert (
        SwhIdentifier(
            type="swh", value="swh:1:rev:0000000000000000000000000000000000000000"
        ).type
        == "swh"
    )
    assert OtherIdentifier(type="other", value="local-id").value == "local-id"

    with pytest.raises(ValidationError):
        DoiIdentifier(type="doi", value="not-a-doi")


def test_maps_neutral_fields_and_repository_precedence() -> None:
    result = software_metadata_to_cff(
        SoftwareMetadata(
            title="Demo",
            description="An example",
            creators=[person()],
            date_released=date(2024, 1, 2),
            version="1.0",
            revision="abc123",
            keywords=["example"],
            identifiers=[Identifier(value="10.1234/demo", scheme="doi")],
            repository="https://repo.example/item",
            repository_code="https://github.com/example/demo",
            repository_artifact="https://repo.example/download",
            url="https://example.com/demo",
            download_url="https://example.com/archive",
        )
    )
    cff = result.value
    assert cff.title == "Demo"
    assert cff.abstract == "An example"
    assert cff.authors[0].family_names == "Lovelace"
    assert cff.commit == "abc123"
    assert cff.doi == "10.1234/demo"
    assert cff.date_released == date(2024, 1, 2)
    assert str(cff.repository_code) == "https://github.com/example/demo"
    assert str(cff.url) == "https://example.com/demo"
    assert [issue.path for issue in result.issues] == ["download_url"]


def test_creators_are_mandatory() -> None:
    with pytest.raises(ConversionError, match="creators"):
        software_metadata_to_cff(SoftwareMetadata(title="No authors"))


def test_typed_license_and_identifiers() -> None:
    result = software_metadata_to_cff(
        SoftwareMetadata(
            title="Demo",
            creators=[person()],
            identifiers=[
                Identifier(value="10.1234/demo", scheme="doi"),
                Identifier(
                    value="swh:1:rev:0000000000000000000000000000000000000000",
                    scheme="swh",
                ),
                Identifier(value="https://example.com/id", scheme="url"),
            ],
            licenses=[License(identifier="MIT")],
        )
    )
    assert result.value.license.value == "MIT"
    assert [item.type for item in result.value.identifiers] == ["swh", "url"]


@pytest.mark.parametrize("resource_type", ["article", "ScholarlyArticle"])
def test_representable_relations_become_references(resource_type: str) -> None:
    result = software_metadata_to_cff(
        SoftwareMetadata(
            title="Demo",
            creators=[person()],
            relations=[
                RelatedResource(
                    relation="cites",
                    title="A paper",
                    resource_type=resource_type,
                    identifier=Identifier(value="10.1234/paper", scheme="doi"),
                    creators=[person("Grace Hopper")],
                )
            ],
        )
    )
    reference = result.value.references[0]
    assert reference.type.value == "article"
    assert reference.title == "A paper"
    assert reference.doi == "10.1234/paper"
    assert reference.authors[0].given_names == "Ada"


def test_unrepresentable_relation_has_exact_path() -> None:
    result = software_metadata_to_cff(
        SoftwareMetadata(
            title="Demo",
            creators=[person()],
            relations=[RelatedResource(relation="cites", title="Missing authors")],
        )
    )
    assert [(issue.path, issue.message) for issue in result.issues] == [
        ("relations[0].creators", "omitted reference because CFF requires authors")
    ]


def test_unsupported_top_level_values_have_fixed_order() -> None:
    metadata = SoftwareMetadata(
        title="Demo",
        creators=[person()],
        publisher=Agent(kind="organization", name="Publisher"),
        contributors=[Contribution(agent=person())],
        category="library",
        publication_year=2024,
        date_created=date(2020, 1, 1),
        date_modified=date(2024, 1, 1),
        programming_languages=["Python"],
        formats=["source"],
        sizes=["1 MB"],
        release_notes=["first release"],
    )
    assert [issue.path for issue in software_metadata_to_cff(metadata).issues] == [
        "publisher",
        "contributors",
        "category",
        "publication_year",
        "date_created",
        "date_modified",
        "programming_languages",
        "formats",
        "sizes",
        "release_notes",
    ]


def test_agent_and_license_losses_are_indexed() -> None:
    creator = Agent(
        kind="organization",
        name="Team",
        identifiers=[
            Identifier(value="https://orcid.org/0000-0002-1825-0097", scheme="orcid"),
            Identifier(value="x"),
        ],
        affiliations=[
            Affiliation(name="Institute", identifier=Identifier(value="ror:1"))
        ],
    )
    result = software_metadata_to_cff(
        SoftwareMetadata(
            title="Demo",
            creators=[creator],
            licenses=[
                License(name="custom"),
                License(identifier="MIT"),
                License(identifier="Apache-2.0"),
            ],
        )
    )
    assert [issue.path for issue in result.issues] == [
        "licenses",
        "creators[0].identifiers[1]",
        "creators[0].affiliations[0]",
        "creators[0].affiliations[0].identifier",
    ]


def test_relation_type_and_requires_semantics_are_reported() -> None:
    result = software_metadata_to_cff(
        SoftwareMetadata(
            title="Demo",
            creators=[person()],
            relations=[
                RelatedResource(
                    relation="requires",
                    resource_type="mystery",
                    title="Dependency",
                    creators=[person()],
                )
            ],
        )
    )
    assert [issue.path for issue in result.issues] == [
        "relations[0].resource_type",
        "relations[0].relation",
    ]
    assert result.value.references[0].type.value == "generic"


def test_nested_target_validation_is_conversion_error() -> None:
    with pytest.raises(ConversionError, match="CitationFileFormat"):
        software_metadata_to_cff(
            SoftwareMetadata(
                title="Demo",
                creators=[
                    Agent.model_construct(kind="person", name="A", email="not-an-email")
                ],
            )
        )
