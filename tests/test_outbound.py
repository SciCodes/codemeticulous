from datetime import date

import pytest
from pydantic import ValidationError

from codemeticulous.cff import (
    DoiIdentifier,
    OtherIdentifier,
    SwhIdentifier,
    UrlIdentifier,
)
from codemeticulous.cff.convert import software_metadata_to_cff
from codemeticulous.conversion import ConversionError
from codemeticulous.datacite.convert import software_metadata_to_datacite
from codemeticulous.datacite.models import (
    ContributorType,
    DateType,
    RelationType,
    ResourceTypeGeneral,
)
from codemeticulous.datacite.xml import to_datacite_xml
from codemeticulous.formats import DataCiteVersion
from codemeticulous.models import (
    Affiliation,
    Agent,
    Contribution,
    Identifier,
    License,
    RelatedResource,
    SoftwareMetadata,
)


def person(name: str = "Ada Lovelace") -> Agent:
    return Agent(
        kind="person", name=name, given_names=["Ada"], family_names=["Lovelace"]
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
    assert cff.doi == "10.1234/demo"
    assert cff.date_released == date(2024, 1, 2)
    assert cff.commit == "abc123"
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


def test_representable_relations_become_references() -> None:
    result = software_metadata_to_cff(
        SoftwareMetadata(
            title="Demo",
            creators=[person()],
            relations=[
                RelatedResource(
                    relation="cites",
                    title="A paper",
                    resource_type="ScholarlyArticle",
                    identifier=Identifier(value="10.1234/paper", scheme="doi"),
                    creators=[person("Grace Hopper")],
                )
            ],
        )
    )
    reference = result.value.references[0]
    assert reference.title == "A paper"
    assert reference.type.value == "article"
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
        ("relations[0].creators", "CFF references require authors")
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
            Identifier(value="https://orcid.org/1", scheme="orcid"),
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
        "licenses[0]",
        "licenses[2]",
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


def test_canonical_agent_rejects_non_plain_email() -> None:
    with pytest.raises(ValidationError, match="plain email address"):
        Agent(
            kind="person",
            name="A",
            email="[person@example.org](mailto:person@example.org)",
        )


def test_software_metadata_maps_to_datacite_semantically() -> None:
    value = SoftwareMetadata(
        title="Research Tool",
        description="A useful tool",
        creators=[
            Agent(
                kind="person",
                name="Ada Lovelace",
                given_names=["Ada"],
                family_names=["Lovelace"],
                identifiers=[Identifier(value="0000-0001", scheme="ORCID")],
            )
        ],
        contributors=[
            Contribution(
                agent=Agent(kind="organization", name="Example Lab"),
                roles=[" Scientist "],
            )
        ],
        publisher=Agent(
            kind="organization",
            name="Example Press",
            identifiers=[Identifier(value="ror-1", scheme="ROR")],
        ),
        identifiers=[
            Identifier(value="10.1234/tool", scheme="doi"),
            Identifier(value="tool-1", scheme="internal"),
        ],
        publication_year=2024,
        date_created=date(2023, 1, 1),
        category="Research software",
        keywords=["research"],
        licenses=[License(name="MIT", url="https://spdx.org/licenses/MIT")],
        programming_languages=["Python"],
        formats=["application/zip"],
        sizes=["10 MB"],
        relations=[
            RelatedResource(
                relation="cites",
                identifier=Identifier(value="10.1234/paper", scheme="DOI"),
            )
        ],
    )

    result = software_metadata_to_datacite(value)
    target = result.value

    assert target.titles[0].title == "Research Tool"
    assert target.types.resourceTypeGeneral is ResourceTypeGeneral.Software
    assert target.publicationYear == "2024"
    assert target.creators[0].nameIdentifiers[0].nameIdentifierScheme == "ORCID"
    assert target.contributors[0].contributorType is ContributorType.Researcher
    assert target.publisher.publisherIdentifierScheme == "ROR"
    assert target.dates[0].dateType is DateType.Created
    assert target.rightsList[0].rights == "MIT"
    assert target.relatedIdentifiers[0].relationType is RelationType.Cites
    assert target.alternateIdentifiers[0].alternateIdentifier == "tool-1"


@pytest.mark.parametrize(
    ("has_alternate", "alternate_scheme"),
    [(False, None), (True, "URL"), (True, None)],
)
def test_datacite_keeps_the_landing_page_url_and_maps_it_to_xml(
    has_alternate: bool, alternate_scheme: str | None
) -> None:
    url = "https://example.org/tool"
    identifiers = [Identifier(value="10.1234/tool", scheme="doi")]
    if has_alternate:
        identifiers.append(Identifier(value=url, scheme=alternate_scheme))
    result = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            creators=[person()],
            publisher=Agent(kind="organization", name="Press"),
            publication_year=2024,
            identifiers=identifiers,
            url=url,
        )
    )

    assert str(result.value.url) == url
    assert bool(result.value.alternateIdentifiers) is has_alternate
    original_model = result.value.model_dump()
    document = to_datacite_xml(result.value, DataCiteVersion.V4_6)
    assert (
        document.count(
            f'<alternateIdentifier alternateIdentifierType="URL">{url}</alternateIdentifier>'
        )
        == 1
    )
    assert document.count(f"{url}</alternateIdentifier>") == 1
    assert result.value.model_dump() == original_model


def test_invalid_software_url_reports_datacite_loss() -> None:
    result = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            creators=[person()],
            publisher=Agent(kind="organization", name="Press"),
            publication_year=2024,
            identifiers=[Identifier(value="10.1234/tool", scheme="doi")],
            url="not a URL",
        )
    )

    assert result.value.url is None
    assert [(issue.path, issue.message) for issue in result.issues] == [
        ("url", "URL is not a valid DataCite landing-page URL")
    ]


@pytest.mark.parametrize(
    "value, message",
    [
        (
            SoftwareMetadata(
                title="Tool", publisher=Agent(kind="organization", name="Press")
            ),
            "DataCite requires at least one creator",
        ),
        (
            SoftwareMetadata(title="Tool", creators=[Agent(kind="person", name="Ada")]),
            "DataCite requires a publisher",
        ),
        (
            SoftwareMetadata(
                title="Tool",
                creators=[Agent(kind="person", name="Ada")],
                publisher=Agent(kind="organization", name="Press"),
            ),
            "DataCite requires a concrete publication year",
        ),
    ],
)
def test_datacite_required_values_raise_conversion_error(
    value: SoftwareMetadata, message: str
) -> None:
    with pytest.raises(ConversionError, match=message):
        software_metadata_to_datacite(value)


def test_publication_year_precedes_date_and_dates_can_derive_year() -> None:
    explicit = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            creators=[Agent(kind="person", name="Ada")],
            publisher=Agent(kind="organization", name="Press"),
            publication_year=2020,
            date_released=date(2024, 1, 1),
        )
    )
    derived = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            creators=[Agent(kind="person", name="Ada")],
            publisher=Agent(kind="organization", name="Press"),
            date_released=date(2024, 1, 1),
        )
    )

    assert explicit.value.publicationYear == "2020"
    assert derived.value.publicationYear == "2024"


def test_created_or_modified_dates_do_not_derive_publication_year() -> None:
    with pytest.raises(ConversionError, match="concrete publication year"):
        software_metadata_to_datacite(
            SoftwareMetadata(
                title="Tool",
                creators=[Agent(kind="person", name="Ada")],
                publisher=Agent(kind="organization", name="Press"),
                date_created=date(2024, 1, 1),
            )
        )


def test_revision_loss_is_reported_for_datacite() -> None:
    result = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            revision="abc123",
            creators=[Agent(kind="person", name="Ada")],
            publisher=Agent(kind="organization", name="Press"),
            publication_year=2024,
        )
    )

    assert [(issue.path, issue.message) for issue in result.issues] == [
        ("revision", "source revision is unsupported by DataCite")
    ]


def test_doi_resolvers_normalize_and_invalid_doi_is_indexed() -> None:
    normalized = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            creators=[Agent(kind="person", name="Ada")],
            publisher=Agent(kind="organization", name="Press"),
            publication_year=2024,
            identifiers=[
                Identifier(value="https://doi.org/10.1234/tool/release", scheme="DOI")
            ],
        )
    )
    assert normalized.value.doi == "10.1234/tool/release"
    assert normalized.value.prefix == "10.1234"
    assert normalized.value.suffix == "tool/release"

    with pytest.raises(ConversionError, match=r"identifiers\[0\]"):
        software_metadata_to_datacite(
            SoftwareMetadata(
                title="Tool",
                creators=[Agent(kind="person", name="Ada")],
                publisher=Agent(kind="organization", name="Press"),
                publication_year=2024,
                identifiers=[Identifier(value="not-a-doi", scheme="doi")],
            )
        )

    with pytest.raises(ConversionError, match=r"identifiers\[1\]"):
        software_metadata_to_datacite(
            SoftwareMetadata(
                title="Tool",
                creators=[Agent(kind="person", name="Ada")],
                publisher=Agent(kind="organization", name="Press"),
                publication_year=2024,
                identifiers=[
                    Identifier(value="10.1234/valid", scheme="doi"),
                    Identifier(value="10.invalid", scheme="doi"),
                ],
            )
        )


def test_additional_doi_download_and_empty_license_report_loss() -> None:
    result = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            creators=[Agent(kind="person", name="Ada")],
            publisher=Agent(kind="organization", name="Press"),
            publication_year=2024,
            identifiers=[
                Identifier(value="10.1234/one", scheme="doi"),
                Identifier(value="10.1234/two", scheme="doi"),
            ],
            download_url="https://example.org/download",
            licenses=[License()],
        )
    )

    assert result.value.rightsList is None
    assert [(issue.path, issue.message) for issue in result.issues] == [
        ("licenses[0]", "empty license is not representable"),
        ("identifiers[1]", "additional DOI demoted to an alternate identifier"),
        ("download_url", "download URL is unsupported by DataCite"),
    ]


def test_affiliation_without_scheme_is_omitted_with_issue() -> None:
    result = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            creators=[
                Agent(
                    kind="person",
                    name="Ada",
                    affiliations=[
                        # DataCite cannot represent this identifier without a scheme.
                        Affiliation(name="Lab", identifier=Identifier(value="lab-id"))
                    ],
                )
            ],
            publisher=Agent(kind="organization", name="Press"),
            publication_year=2024,
        )
    )

    assert result.value.creators[0].affiliation[0].affiliationIdentifier is None
    assert result.issues[0].path == "creators[0].affiliations[0].identifier"


def test_related_resource_schemes_are_case_insensitive_and_types_are_reported() -> None:
    result = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            creators=[Agent(kind="person", name="Ada")],
            publisher=Agent(kind="organization", name="Press"),
            publication_year=2024,
            relations=[
                RelatedResource(
                    relation="same_as",
                    identifier=Identifier(value="10.1234/paper", scheme="doi"),
                    title="Paper",
                    resource_type="dAtAsEt",
                )
            ],
        )
    )

    assert result.value.relatedIdentifiers[0].relatedIdentifierType.value == "DOI"
    assert result.value.relatedIdentifiers[0].relationType is RelationType.IsIdenticalTo
    assert (result.issues[0].path, result.issues[0].message) == (
        "relations[0].title",
        "related resource field is unsupported by DataCite",
    )
    assert (result.issues[1].path, result.issues[1].message) == (
        "relations[0].resource_type",
        "related resource field is unsupported by DataCite",
    )


def test_unknown_related_resource_type_reports_indexed_loss() -> None:
    result = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            creators=[Agent(kind="person", name="Ada")],
            publisher=Agent(kind="organization", name="Press"),
            publication_year=2024,
            relations=[
                RelatedResource(
                    relation="cites",
                    identifier=Identifier(value="10.1234/paper", scheme="doi"),
                    title="Paper",
                    resource_type="UnknownType",
                )
            ],
        )
    )

    assert [(issue.path, issue.message) for issue in result.issues] == [
        ("relations[0].title", "related resource field is unsupported by DataCite"),
        (
            "relations[0].resource_type",
            "related resource field is unsupported by DataCite",
        ),
    ]


def test_nested_validation_errors_become_conversion_errors() -> None:
    malformed = SoftwareMetadata.model_construct(
        title="Tool",
        creators=[Agent(kind="person", name="Ada")],
        publisher=Agent(kind="organization", name="Press"),
        publication_year=2024,
        sizes=[None],
    )

    with pytest.raises(ConversionError, match="Unable to construct DataCite"):
        software_metadata_to_datacite(malformed)


def test_loss_issues_have_exact_paths() -> None:
    result = software_metadata_to_datacite(
        SoftwareMetadata(
            title="Tool",
            creators=[Agent(kind="unknown", name="Unknown", given_names=["A", "B"])],
            publisher=Agent(kind="organization", name="Press"),
            publication_year=2024,
            contributors=[
                Contribution(
                    agent=Agent(kind="person", name="Other"),
                    roles=["not-a-datacite-role"],
                )
            ],
            relations=[
                RelatedResource(
                    relation="unsupported",
                    identifier=Identifier(value="x", scheme="DOI"),
                )
            ],
        )
    )

    assert [(issue.path, issue.message) for issue in result.issues] == [
        ("creators[0].given_names[1]", "additional name values are unsupported"),
        ("creators[0].kind", "unknown agent kind has no DataCite name type"),
        (
            "contributors[0].roles[0]",
            "role is not representable as a DataCite contributor type",
        ),
        ("relations[0]", "relation is unsupported by DataCite"),
    ]
