from datetime import date

import pytest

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
        ("url", "omitted invalid DataCite landing-page URL")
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
        (
            "revision",
            "omitted source revision because DataCite conversion does not support it",
        )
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
        ("licenses[0]", "omitted empty license"),
        ("identifiers[1]", "kept additional DOI as a DataCite alternate identifier"),
        (
            "download_url",
            "omitted download URL because DataCite conversion does not support it",
        ),
    ]


@pytest.mark.parametrize(
    "orcid_id, ror_id",
    [
        (
            Identifier(value="0000-0002-1825-0097", scheme="orcid"),
            Identifier(value="03efmqc40", scheme="ror"),
        ),
        (
            Identifier(value="https://orcid.org/0000-0002-1825-0097"),
            Identifier(value="https://ror.org/03efmqc40"),
        ),
    ],
)
def test_datacite_normalizes_registry_identifiers(orcid_id, ror_id):
    agent = person()
    agent.identifiers = [orcid_id]
    agent.affiliations = [Affiliation(name="ASU", identifier=ror_id)]
    metadata = SoftwareMetadata(
        title="Tool",
        creators=[agent],
        publisher=Agent(kind="organization", name="Press"),
        publication_year=2026,
    )
    creator = software_metadata_to_datacite(metadata).value.creators[0]
    assert (
        creator.nameIdentifiers[0].nameIdentifier,
        creator.nameIdentifiers[0].nameIdentifierScheme,
    ) == ("https://orcid.org/0000-0002-1825-0097", "ORCID")
    affiliation = creator.affiliation[0]
    assert (
        affiliation.affiliationIdentifier,
        affiliation.affiliationIdentifierScheme,
    ) == ("https://ror.org/03efmqc40", "ROR")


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
        "omitted related resource field because DataCite conversion does not support it",
    )
    assert (result.issues[1].path, result.issues[1].message) == (
        "relations[0].resource_type",
        "omitted related resource field because DataCite conversion does not support it",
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
        (
            "relations[0].title",
            "omitted related resource field because DataCite conversion does not support it",
        ),
        (
            "relations[0].resource_type",
            "omitted related resource field because DataCite conversion does not support it",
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
        ("creators[0].given_names[1]", "kept only the first name value"),
        (
            "creators[0].kind",
            "omitted DataCite name type because the agent kind is unknown",
        ),
        (
            "contributors[0].roles[0]",
            "mapped unsupported contributor role to DataCite Other",
        ),
        (
            "relations[0]",
            "omitted relation because DataCite conversion does not support it",
        ),
    ]
