from __future__ import annotations

from datetime import date, datetime
from typing import Any

from jsonschema.exceptions import ValidationError as SchemaValidationError
from pydantic import AnyUrl, TypeAdapter, ValidationError

from codemeticulous.conversion import ConversionError, ConversionIssue, ConversionResult
from codemeticulous.datacite.models import (
    AffiliationItem,
    Contributor,
    ContributorType,
    Creator,
    DataCite,
    DateModel,
    DateType,
    Description,
    DescriptionType,
    NameIdentifier,
    Publisher,
    RelatedIdentifier,
    RelatedIdentifierType,
    RelationType,
    RightsListItem,
    Subject,
    Title,
    Types,
    NameType,
    ResourceTypeGeneral,
)
from codemeticulous.datacite.schemas import datacite_json_validator
from codemeticulous.identifiers import (
    doi_comparison_key,
    normalize_doi,
    orcid_url,
    ror_url,
)
from codemeticulous.models import (
    Agent,
    Contribution,
    Identifier,
    Identifier,
    License,
    RelatedResource,
    SoftwareMetadata,
)

_URL_ADAPTER = TypeAdapter(AnyUrl)


def _issue(path: str, message: str) -> ConversionIssue:
    return ConversionIssue(path=path, message=message)


def _concrete_year(value: date | str | None) -> int | None:
    if isinstance(value, datetime):
        return value.year
    if isinstance(value, date):
        return value.year
    if isinstance(value, str):
        try:
            return date.fromisoformat(value).year
        except ValueError:
            return None
    return None


def _normalize_doi(value: str, path: str) -> str:
    candidate = normalize_doi(value)
    if candidate is None:
        raise ConversionError(f"Invalid DOI at {path}")
    return candidate


def _date(value: date | str | None, date_type: DateType) -> DateModel | None:
    if value is None:
        return None
    return DateModel(date=value, dateType=date_type)


def _agent_name_parts(
    agent: Agent, path: str, issues: list[ConversionIssue]
) -> dict[str, Any]:
    name = agent.name
    if not name.strip() and agent.kind == "person":
        family = " ".join(agent.family_names).strip()
        given = " ".join(agent.given_names).strip()
        name = ", ".join(part for part in (family, given) if part)
    if not name.strip():
        raise ConversionError(f"DataCite requires a display name at {path}.name")
    kwargs: dict[str, Any] = {
        "name": name,
        "givenName": agent.given_names[0] if agent.given_names else None,
        "familyName": agent.family_names[0] if agent.family_names else None,
    }
    for field, values in (
        ("given_names", agent.given_names),
        ("family_names", agent.family_names),
    ):
        for index in range(1, len(values)):
            issues.append(
                _issue(f"{path}.{field}[{index}]", "kept only the first name value")
            )
    if agent.kind == "person":
        kwargs["nameType"] = NameType.Personal
    elif agent.kind == "organization":
        kwargs["nameType"] = NameType.Organizational
    else:
        issues.append(
            _issue(
                f"{path}.kind",
                "omitted DataCite name type because the agent kind is unknown",
            )
        )
    return kwargs


def _registry_identifier(identifier: Identifier) -> Identifier:
    for scheme, normalize in (("ORCID", orcid_url), ("ROR", ror_url)):
        if url := normalize(identifier.value, identifier.scheme):
            return Identifier(value=url, scheme=scheme)
    return identifier


def _name_identifiers(
    agent: Agent, path: str, issues: list[ConversionIssue]
) -> list[NameIdentifier] | None:
    result = []
    for index, identifier in enumerate(agent.identifiers):
        identifier = _registry_identifier(identifier)
        if not identifier.scheme:
            issues.append(
                _issue(
                    f"{path}.identifiers[{index}].scheme",
                    "omitted identifier because DataCite requires a scheme",
                )
            )
            continue
        item = NameIdentifier(
            nameIdentifier=identifier.value, nameIdentifierScheme=identifier.scheme
        )
        if item not in result:
            result.append(item)
    return result or None


def _affiliations(
    agent: Agent, path: str, issues: list[ConversionIssue]
) -> list[AffiliationItem] | None:
    result = []
    for index, affiliation in enumerate(agent.affiliations):
        kwargs: dict[str, Any] = {"name": affiliation.name}
        if affiliation.identifier:
            identifier = _registry_identifier(affiliation.identifier)
            kwargs["affiliationIdentifier"] = identifier.value
            if identifier.scheme:
                kwargs["affiliationIdentifierScheme"] = identifier.scheme
            else:
                issues.append(
                    _issue(
                        f"{path}.affiliations[{index}].identifier",
                        "omitted affiliation identifier because DataCite requires a scheme",
                    )
                )
                kwargs.pop("affiliationIdentifier")
        result.append(AffiliationItem(**kwargs))
    return result or None


def _person_fields(
    agent: Agent, path: str, issues: list[ConversionIssue]
) -> dict[str, Any]:
    fields = _agent_name_parts(agent, path, issues)
    if agent.email:
        issues.append(
            _issue(
                f"{path}.email",
                "omitted email because DataCite conversion does not support it",
            )
        )
    if agent.url:
        issues.append(
            _issue(
                f"{path}.url",
                "omitted agent URL because DataCite conversion does not support it",
            )
        )
    fields["nameIdentifiers"] = _name_identifiers(agent, path, issues)
    fields["affiliation"] = _affiliations(agent, path, issues)
    return fields


def _creator(agent: Agent, path: str, issues: list[ConversionIssue]) -> Creator:
    return Creator(**_person_fields(agent, path, issues))


def _contributor_type(
    roles: list[str], path: str, issues: list[ConversionIssue]
) -> ContributorType:
    if not roles:
        return ContributorType.Other
    result = ContributorType.from_role(roles[0])
    if result is None:
        issues.append(
            _issue(
                f"{path}.roles[0]",
                "mapped unsupported contributor role to DataCite Other",
            )
        )
        result = ContributorType.Other
    for index in range(1, len(roles)):
        issues.append(
            _issue(
                f"{path}.roles[{index}]",
                "omitted additional role because DataCite accepts one contributor type",
            )
        )
    return result


def _contributor(
    contribution: Contribution, path: str, issues: list[ConversionIssue]
) -> Contributor:
    fields = _person_fields(contribution.agent, f"{path}.agent", issues)
    fields["contributorType"] = _contributor_type(contribution.roles, path, issues)
    return Contributor(**fields)


def _publisher(agent: Agent, path: str, issues: list[ConversionIssue]) -> Publisher:
    fields: dict[str, Any] = {"name": agent.name}
    for field in ("given_names", "family_names", "email", "url"):
        if getattr(agent, field):
            issues.append(
                _issue(
                    f"{path}.{field}",
                    "omitted publisher field because DataCite conversion does not support it",
                )
            )
    if agent.identifiers:
        first = _registry_identifier(agent.identifiers[0])
        fields["publisherIdentifier"] = first.value
        fields["publisherIdentifierScheme"] = first.scheme
        for index in range(1, len(agent.identifiers)):
            issues.append(
                _issue(
                    f"{path}.identifiers[{index}]",
                    "kept only the first publisher identifier",
                )
            )
    for index in range(len(agent.affiliations)):
        issues.append(
            _issue(
                f"{path}.affiliations[{index}]",
                "omitted publisher affiliation because DataCite conversion does not support it",
            )
        )
    return Publisher(**fields)


def _identifier_type(
    identifier: Identifier, path: str, issues: list[ConversionIssue]
) -> RelatedIdentifierType | None:
    if not identifier.scheme:
        issues.append(
            _issue(
                f"{path}.scheme",
                "omitted relation because DataCite requires a related identifier scheme",
            )
        )
        return None
    identifier_type = RelatedIdentifierType.from_scheme(identifier.scheme)
    if identifier_type is None:
        issues.append(
            _issue(
                f"{path}.scheme",
                "omitted relation because DataCite does not support the related identifier scheme",
            )
        )
    return identifier_type


def _related(
    resource: RelatedResource, index: int, issues: list[ConversionIssue]
) -> RelatedIdentifier | None:
    path = f"relations[{index}]"
    identifier = resource.identifier
    url_identifier = identifier is None and resource.url is not None
    if identifier is None and resource.url is not None:
        identifier = Identifier(value=resource.url, scheme="URL")
    if not identifier:
        issues.append(
            _issue(
                f"{path}.identifier",
                "omitted relation because DataCite requires a related identifier",
            )
        )
        return None
    identifier_type = _identifier_type(identifier, f"{path}.identifier", issues)
    if identifier_type is None:
        return None
    relation = RelationType.from_canonical(resource.relation)
    if relation is None:
        issues.append(
            _issue(
                path, "omitted relation because DataCite conversion does not support it"
            )
        )
        return None
    if resource.title:
        issues.append(
            _issue(
                f"{path}.title",
                "omitted related resource field because DataCite conversion does not support it",
            )
        )
    if resource.resource_type:
        issues.append(
            _issue(
                f"{path}.resource_type",
                "omitted related resource field because DataCite conversion does not support it",
            )
        )
    if resource.url and not url_identifier:
        issues.append(
            _issue(
                f"{path}.url",
                "omitted related resource field because DataCite conversion does not support it",
            )
        )
    for creator_index in range(len(resource.creators)):
        issues.append(
            _issue(
                f"{path}.creators[{creator_index}]",
                "omitted related resource creator because DataCite conversion does not support it",
            )
        )
    return RelatedIdentifier(
        relatedIdentifier=identifier.value,
        relatedIdentifierType=identifier_type,
        relationType=relation,
    )


def _software_metadata_to_datacite(
    value: SoftwareMetadata,
) -> ConversionResult[DataCite]:
    issues: list[ConversionIssue] = []
    if not value.creators:
        raise ConversionError("DataCite requires at least one creator")
    if value.publisher is None:
        raise ConversionError("DataCite requires a publisher")
    publication_year = value.publication_year
    if publication_year is None:
        publication_year = _concrete_year(value.date_released)
    if publication_year is None:
        raise ConversionError("DataCite requires a concrete publication year")

    for path in ("issue_tracker", "continuous_integration", "unmapped_properties"):
        if getattr(value, path):
            issues.append(
                _issue(
                    path,
                    "omitted field because DataCite conversion does not support it",
                )
            )

    descriptions = []
    if value.description:
        descriptions.append(
            Description(
                description=value.description, descriptionType=DescriptionType.Abstract
            )
        )
    descriptions.extend(
        Description(description=note, descriptionType=DescriptionType.TechnicalInfo)
        for note in value.release_notes
    )
    rights = []
    if value.license_relationship or value.license_statement:
        issues.append(
            _issue(
                "licenses",
                "omitted overall licensing terms because the DataCite rights mapping has no field for them",
            )
        )
    for index, item in enumerate(value.licenses):
        if (
            not item.identifier
            and not item.name
            and not item.url
            and not item.description
        ):
            issues.append(_issue(f"licenses[{index}]", "omitted empty license"))
            continue
        rights.append(
            RightsListItem(
                rights=": ".join(filter(None, (item.name, item.description))) or None,
                rightsUri=item.url,
                rightsIdentifier=item.identifier,
            )
        )
    identifiers = list(value.identifiers)
    for index, identifier in enumerate(identifiers):
        if (identifier.scheme or "").lower() == "doi":
            identifiers[index] = Identifier(
                value=_normalize_doi(identifier.value, f"identifiers[{index}]"),
                scheme=identifier.scheme,
            )
    doi_index = next(
        (
            index
            for index, item in enumerate(identifiers)
            if (item.scheme or "").lower() == "doi"
        ),
        None,
    )
    doi = identifiers[doi_index].value if doi_index is not None else None
    primary_doi_key = doi_comparison_key(doi) if doi is not None else None
    doi_prefix, doi_suffix = doi.split("/", 1) if doi is not None else (None, None)
    alternate_identifiers = []
    for index, identifier in enumerate(identifiers):
        if index == doi_index:
            continue
        if (identifier.scheme or "").lower() == "doi":
            if doi_comparison_key(identifier.value) == primary_doi_key:
                continue
            issues.append(
                _issue(
                    f"identifiers[{index}]",
                    "kept additional DOI as a DataCite alternate identifier",
                )
            )
        alternate_identifiers.append(
            {
                "alternateIdentifier": identifier.value,
                "alternateIdentifierType": identifier.scheme or "Other",
            }
        )
    landing_page = None
    if value.url:
        try:
            landing_page = _URL_ADAPTER.validate_python(value.url)
        except ValidationError:
            issues.append(_issue("url", "omitted invalid DataCite landing-page URL"))

    dates = [
        item
        for item in (
            _date(value.date_released, DateType.Available),
            _date(value.date_created, DateType.Created),
            _date(value.date_modified, DateType.Updated),
        )
        if item is not None
    ]
    if value.repository:
        issues.append(
            _issue(
                "repository",
                "omitted repository because DataCite conversion does not support it",
            )
        )
    if value.revision:
        issues.append(
            _issue(
                "revision",
                "omitted source revision because DataCite conversion does not support it",
            )
        )
    if value.repository_code:
        issues.append(
            _issue(
                "repository_code",
                "omitted code repository because DataCite conversion does not support it",
            )
        )
    if value.repository_artifact:
        issues.append(
            _issue(
                "repository_artifact",
                "omitted artifact repository because DataCite conversion does not support it",
            )
        )
    if value.download_url:
        issues.append(
            _issue(
                "download_url",
                "omitted download URL because DataCite conversion does not support it",
            )
        )
    if value.programming_languages:
        issues.append(
            _issue(
                "programming_languages",
                "listed programming languages as DataCite formats without distinguishing them",
            )
        )

    creators = [
        _creator(agent, f"creators[{index}]", issues)
        for index, agent in enumerate(value.creators)
    ]
    contributors = [
        _contributor(item, f"contributors[{index}]", issues)
        for index, item in enumerate(value.contributors)
    ]
    related = [
        item
        for index, resource in enumerate(value.relations)
        if (item := _related(resource, index, issues)) is not None
    ]

    payload: dict[str, Any] = {
        "doi": doi,
        "prefix": doi_prefix,
        "suffix": doi_suffix,
        "url": landing_page,
        "types": Types(
            resourceType=value.category,
            resourceTypeGeneral=ResourceTypeGeneral.Software,
        ),
        "creators": creators,
        "titles": [Title(title=value.title)],
        "publisher": _publisher(value.publisher, "publisher", issues),
        "publicationYear": str(publication_year),
        "subjects": [Subject(subject=item) for item in value.keywords] or None,
        "contributors": contributors or None,
        "dates": dates or None,
        "alternateIdentifiers": alternate_identifiers or None,
        "relatedIdentifiers": related or None,
        "sizes": value.sizes or None,
        "formats": [*value.programming_languages, *value.formats] or None,
        "version": value.version,
        "rightsList": rights or None,
        "descriptions": descriptions or None,
    }
    try:
        result = DataCite.model_validate(payload)
    except ValidationError as exc:
        raise ConversionError(f"Unable to construct DataCite: {exc}") from exc
    return ConversionResult(value=result, issues=tuple(issues))


def build_datacite_model(
    value: SoftwareMetadata,
) -> ConversionResult[DataCite]:
    """Convert canonical software metadata to a validated DataCite record."""

    try:
        return _software_metadata_to_datacite(value)
    except ConversionError:
        raise
    except ValidationError as exc:
        raise ConversionError(f"Unable to construct DataCite: {exc}") from exc


def software_metadata_to_datacite(
    value: SoftwareMetadata,
) -> ConversionResult[DataCite]:
    """Convert and validate the JSON artifact against the DataCite 4.6 schema."""
    result = build_datacite_model(value)
    document = result.value.model_dump(mode="json", by_alias=True, exclude_none=True)
    try:
        datacite_json_validator().validate(document)
    except SchemaValidationError as exc:
        raise ConversionError(
            f"Invalid DataCite JSON at {exc.json_path}: {exc.message}"
        ) from exc
    return result


__all__ = ["software_metadata_to_datacite"]
