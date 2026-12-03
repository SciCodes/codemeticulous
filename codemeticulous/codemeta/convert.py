from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import date, datetime
from itertools import chain
from typing import Any, Literal, TypeVar

from pydantic import AnyUrl, BaseModel, JsonValue, TypeAdapter, ValidationError
from pydantic_codemeta import (
    ComputerLanguage,
    CreativeWork,
    Organization,
    Person,
    PropertyValue,
    Role,
    ScholarlyArticle,
    SoftwareSourceCode,
)
from pydantic_core import to_jsonable_python

from codemeticulous.codemeta.models import (
    CODEMETA_V3_CONTEXT,
    CODEMETA_V4_CONTEXT,
    CodeMetaV3,
    CodeMetaV4,
)
from codemeticulous.conversion import ConversionError, ConversionIssue, ConversionResult
from codemeticulous.identifiers import (
    doi_comparison_key,
    normalize_doi,
    orcid_url,
    ror_url,
)
from codemeticulous.licenses import parse_license_expression
from codemeticulous.models import (
    Agent,
    Affiliation,
    Contribution,
    Identifier,
    License,
    RelatedResource,
    SoftwareMetadata,
)

RELATIONS = {
    "citation": "cites",
    "softwareRequirements": "requires",
    "isPartOf": "is_part_of",
    "hasPart": "has_part",
    "sameAs": "same_as",
}
REVERSE_RELATIONS = {value: key for key, value in RELATIONS.items()}
UNSUPPORTED_SOURCE_FIELDS = (
    "applicationSubCategory",
    "targetProduct",
    "runtimePlatform",
    "softwareHelp",
    "softwareVersion",
    "storageRequirements",
    "supportingData",
    "maintainer",
    "contIntegration",
    "developmentStatus",
    "embargoDate",
    "embargoEndDate",
    "funding",
    "hasSourceCode",
    "isSourceCodeOf",
    "readme",
    "referencePublication",
    "review",
    "encoding",
    "funder",
    "sponsor",
    "provider",
    "producer",
    "copyrightHolder",
    "copyrightYear",
    "editor",
    "installUrl",
    "memoryRequirements",
    "operatingSystem",
    "permissions",
    "processorRequirements",
    "isAccessibleForFree",
    "relatedLink",
    "position",
    "buildInstructions",
    "softwareSuggestions",
)


def _items(value: Any) -> list[Any]:
    return [] if value is None else value if isinstance(value, list) else [value]


def _issue(path: str, message: str) -> ConversionIssue:
    return ConversionIssue(path=path, message=message)


def _field_value(model: BaseModel, jsonld_name: str) -> Any:
    """Read a model field by its external JSON-LD name."""
    for name, field in type(model).model_fields.items():
        if name == jsonld_name or field.alias == jsonld_name:
            return getattr(model, name)
    return None


def _identifier(value: Any) -> Identifier | None:
    if isinstance(value, PropertyValue):
        if value.value is None:
            return None
        identifier_value = str(value.value)
        if not value.property_id or value.property_id.lower() == "doi":
            doi = normalize_doi(identifier_value)
            if doi is not None:
                return Identifier(value=doi, scheme=value.property_id or "DOI")
        return Identifier(value=identifier_value, scheme=value.property_id)
    if isinstance(value, str):
        candidate = value.strip()
        normalized_doi = normalize_doi(candidate)
        if normalized_doi is not None:
            return Identifier(value=normalized_doi, scheme="DOI")
        return Identifier(value=value)
    return None


def _source_identifiers(
    value: Any, path: str, issues: list[ConversionIssue]
) -> list[Identifier]:
    result = []
    for index, item in enumerate(_items(value)):
        identifier = _identifier(item)
        if identifier is None:
            issues.append(_issue(f"{path}[{index}]", "omitted unsupported identifier"))
        else:
            result.append(identifier)
    return result


def _metadata_identifiers(
    data: CodeMetaV3 | CodeMetaV4, issues: list[ConversionIssue]
) -> list[Identifier]:
    identifiers = _source_identifiers(data.identifier, "identifier", issues)
    if not data.id:
        return identifiers

    node_id = _identifier(data.id) or Identifier(value=data.id)
    identifiers.insert(0, node_id)
    if node_id.scheme != "DOI":
        return identifiers

    primary_key = doi_comparison_key(node_id.value)
    for identifier in identifiers[1:]:
        if (identifier.scheme or "").lower() != "doi":
            continue
        doi = normalize_doi(identifier.value)
        if doi is None or doi_comparison_key(doi) == primary_key:
            continue
        issues.append(
            _issue(
                "@id",
                "@id and identifier contain distinct DOIs with an unclear relationship. "
                "@id takes precedence as the primary DOI",
            )
        )
        break
    return identifiers


def _source_identifier(
    value: Any, path: str, issues: list[ConversionIssue]
) -> Identifier | None:
    values = _items(value)
    if len(values) > 1:
        for index in range(1, len(values)):
            issues.append(_issue(f"{path}[{index}]", "kept only the first identifier"))
    if not values:
        return None
    identifier = _identifier(values[0])
    if identifier is None:
        issues.append(_issue(f"{path}[0]", "omitted unsupported identifier"))
    return identifier


def _affiliation_identifier(
    affiliation: Organization, path: str, issues: list[ConversionIssue]
) -> Identifier | None:
    explicit = _source_identifier(affiliation.identifier, f"{path}.identifier", issues)
    if not affiliation.id:
        return explicit
    node_url = ror_url(affiliation.id, None)
    if node_url and explicit is None:
        return Identifier(scheme="ROR", value=node_url)
    if explicit and (
        (not node_url and affiliation.id == explicit.value)
        or (node_url and node_url == ror_url(explicit.value, explicit.scheme))
    ):
        return explicit
    issues.append(
        _issue(
            f"{path}.@id",
            (
                "omitted affiliation node ID in favor of the explicit identifier"
                if explicit
                else "omitted affiliation node ID without a recognized ROR identifier"
            ),
        )
    )
    return explicit


def _source_url(value: Any, path: str, issues: list[ConversionIssue]) -> str | None:
    values = _items(value)
    if not values:
        return None
    if len(values) > 1:
        for index in range(1, len(values)):
            issues.append(_issue(f"{path}[{index}]", "kept only the first URL"))
    return str(values[0])


def _year(value: Any) -> int | None:
    if isinstance(value, (date, datetime)):
        return value.year
    if isinstance(value, str):
        try:
            return date.fromisoformat(value).year
        except ValueError:
            if len(value) == 4 and value.isdigit():
                return int(value)
    return None


def _is_actor_reference(actor: Person | Organization) -> bool:
    return bool(actor.id) and actor.model_fields_set <= {"id", "type", "context"}


def _actor_index(values: list[Any]) -> dict[str, list[Person | Organization]]:
    actors: dict[str, list[Person | Organization]] = {}
    for item in values:
        if not isinstance(item, (Person, Organization)) or not item.id:
            continue
        if _is_actor_reference(item):
            continue
        candidates = actors.setdefault(item.id, [])
        if item not in candidates:
            candidates.append(item)
    return actors


def _role_actor(
    role: Role,
    actors_by_id: dict[str, list[Person | Organization]],
    path: str,
    issues: list[ConversionIssue],
) -> Person | Organization | str | None:
    # An explicit JSON-LD literal is a name even if a node has the same ID.
    link = (role.model_extra or {}).get("schema:author")
    if (
        role.author is None
        and isinstance(link, dict)
        and link.keys() == {"@value"}
        and isinstance(link["@value"], str)
    ):
        return link["@value"]
    try:
        actor = role.author_link
    except ValueError:
        issues.append(
            _issue(
                path,
                "left role unresolved because its author link is invalid or conflicting",
            )
        )
        return None
    if isinstance(actor, (Person, Organization)):
        return actor
    reference = actor if actor is not None else role.id

    candidates = actors_by_id.get(reference, []) if reference is not None else []
    if len(candidates) == 1:
        return candidates[0]
    if candidates:
        issues.append(
            _issue(path, "left role unresolved because its actor records conflict")
        )
    else:
        issues.append(
            _issue(path, "left role unresolved because it has no resolvable actor")
        )
    return None


def _agent(
    value: object,
    path: str,
    issues: list[ConversionIssue],
    *,
    linked_roles: bool = False,
) -> Agent | None:
    if isinstance(value, str):
        issues.append(
            _issue(path, "mapped untyped agent string to an agent with unknown kind")
        )
        return Agent(kind="unknown", name=value)
    if not isinstance(value, (Person, Organization)):
        issues.append(_issue(path, "omitted unsupported agent"))
        return None

    kind = "person" if isinstance(value, Person) else "organization"
    name = value.name or ""
    if not name:
        issues.append(_issue(f"{path}.name", "agent name is missing"))
    mapped_fields = {"id", "type", "name", "identifier", "email", "url", "affiliation"}
    if isinstance(value, Person):
        mapped_fields.update(("given_name", "family_name"))
    for field_name in sorted(value.model_fields_set - mapped_fields):
        field = type(value).model_fields.get(field_name)
        external_name = field.alias if field and field.alias else field_name
        issues.append(
            _issue(
                f"{path}.{external_name}",
                "omitted unmapped agent field from canonical agent",
            )
        )
    identifiers = _source_identifiers(value.identifier, f"{path}.identifier", issues)
    if value.id and not (
        linked_roles
        and any(orcid_url(i.value, i.scheme) == value.id for i in identifiers)
    ):
        identifiers.append(Identifier(value=value.id))
        issues.append(
            _issue(
                f"{path}.@id",
                "kept the node ID as an identifier without its JSON-LD node identity",
            )
        )

    affiliations = []
    for index, affiliation in enumerate(_items(getattr(value, "affiliation", None))):
        if isinstance(affiliation, Organization):
            affiliations.append(
                Affiliation(
                    name=affiliation.name or "",
                    identifier=_affiliation_identifier(
                        affiliation,
                        f"{path}.affiliation[{index}]",
                        issues,
                    ),
                )
            )
        elif isinstance(affiliation, str):
            affiliations.append(Affiliation(name=affiliation))
        else:
            issues.append(
                _issue(
                    f"{path}.affiliation[{index}]", "omitted unsupported affiliation"
                )
            )

    return Agent(
        kind=kind,
        name=name,
        given_names=[str(item) for item in _items(getattr(value, "given_name", None))],
        family_names=[
            str(item) for item in _items(getattr(value, "family_name", None))
        ],
        email=value.email,
        url=_source_url(value.url, f"{path}.url", issues),
        identifiers=identifiers,
        affiliations=affiliations,
    )


def _actor_values(
    value: Any,
    path: str,
    issues: list[ConversionIssue],
    include_role_agents: bool = False,
    document_actors: dict[str, list[Person | Organization]] | None = None,
) -> tuple[list[Agent], list[Contribution]]:
    values = _items(value)
    actors_by_id = (
        document_actors if document_actors is not None else _actor_index(values)
    )
    linked_contributions: dict[str, Contribution] = {}
    agents: dict[str, Agent] = {}
    contributions: list[Contribution] = []
    role_agents: set[str] = set()
    seen_by_identifier: dict[tuple[str, str], str] = {}
    for index, item in enumerate(values):
        item_path = f"{path}[{index}]"
        role = item if isinstance(item, Role) else None
        actor = item
        if role is not None:
            actor = _role_actor(role, actors_by_id, item_path, issues)
            if actor is None:
                continue
        actor_path = f"{item_path}.author" if role is not None else item_path
        agent = _agent(
            actor, actor_path, issues, linked_roles=document_actors is not None
        )
        if agent is None:
            continue
        # Distinct source actors can have the same canonical representation.
        source_actor = (
            actor.model_dump(
                mode="json", by_alias=True, exclude_unset=True, serialize_as_any=True
            )
            if isinstance(actor, BaseModel)
            else actor
        )
        key = json.dumps(source_actor, sort_keys=True)
        has_conflicting_identity = False
        for identity in agent.identifiers:
            identifier = ((identity.scheme or "").casefold(), identity.value)
            previous = seen_by_identifier.setdefault(identifier, key)
            if previous != key:
                has_conflicting_identity = True
        if has_conflicting_identity:
            issues.append(
                _issue(actor_path, "conflicting actor records share an identifier")
            )
        if role is not None:
            roles = [role.role_name] if role.role_name else []
            # Only group roles resolved to a unique node in the V4 document.
            linked_id = None
            if document_actors is not None and isinstance(
                actor, (Person, Organization)
            ):
                if actor.id and actors_by_id.get(actor.id) == [actor]:
                    linked_id = actor.id
            if linked_id is not None and linked_id in linked_contributions:
                linked_contributions[linked_id].roles.extend(roles)
            else:
                contribution = Contribution(agent=agent, roles=roles)
                contributions.append(contribution)
                if linked_id is not None:
                    linked_contributions[linked_id] = contribution
            role_agents.add(key)
        if role is None or include_role_agents:
            agents.setdefault(key, agent)

    if not include_role_agents:
        for key in role_agents:
            agents.pop(key, None)
    return list(agents.values()), contributions


def _related(
    value: Any, relation: str, path: str, issues: list[ConversionIssue]
) -> RelatedResource:
    if isinstance(value, str):
        if relation == "requires":
            try:
                _URL.validate_python(value, strict=True)
            except ValidationError:
                return RelatedResource(relation=relation, title=value)
        return RelatedResource(relation=relation, url=value)
    if not isinstance(value, CreativeWork):
        raise ConversionError(f"Unsupported related resource at {path}")
    identifier = _source_identifier(value.identifier, f"{path}.identifier", issues)
    if value.id:
        if identifier is None:
            message = (
                "kept the node ID as an identifier without its JSON-LD node identity"
            )
        else:
            message = "kept the explicit identifier in preference to the node ID"
        issues.append(_issue(f"{path}.@id", message))
    return RelatedResource(
        relation=relation,
        identifier=identifier or _identifier(value.id),
        title=value.name,
        resource_type=value.type,
        url=_source_url(value.url, f"{path}.url", issues),
        creators=_actor_values(value.author, f"{path}.author", issues)[0],
    )


_URL = TypeAdapter(AnyUrl)
_PROGRAMMING_LANGUAGE = TypeAdapter(
    ComputerLanguage | str | list[ComputerLanguage | str]
)
_UNMAPPED_PROPERTIES = TypeAdapter(
    dict[str, JsonValue], config=SoftwareMetadata.model_config
)
_LICENSE_DOCUMENT_FIELDS = {
    "@context",
    "@type",
    "@id",
    "identifier",
    "name",
    "url",
    "description",
}


def _unmapped_license_fields(item: CreativeWork) -> list[str]:
    fields = item.model_dump(by_alias=True, exclude_unset=True, exclude_none=True)
    return sorted(fields.keys() - _LICENSE_DOCUMENT_FIELDS)


def _standalone_license_statement(item: object) -> str | None:
    if isinstance(item, str):
        return item
    if not isinstance(item, CreativeWork):
        return None
    if item.url or item.id or item.description or _unmapped_license_fields(item):
        return None

    identifiers = _items(item.identifier)
    if not identifiers:
        return item.name
    if len(identifiers) != 1 or item.name:
        return None

    identifier = identifiers[0]
    if isinstance(identifier, str):
        return identifier
    if isinstance(identifier, PropertyValue):
        scheme = (identifier.property_id or "").lower()
        if scheme in {"", "spdx"} and isinstance(identifier.value, str):
            return identifier.value
    return None


def _license_from_text(value: str, path: str, issues: list[ConversionIssue]) -> License:
    expression = parse_license_expression(value)
    if expression is not None:
        _, identifiers = expression
        if len(identifiers) == 1:
            return License(identifier=identifiers[0])
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9+.\-]*:\S+", value):
        try:
            _URL.validate_python(value)
        except ValidationError:
            issues.append(_issue(path, "invalid license URL retained as text"))
        else:
            return License(url=value)
    return License(name=value)


def _licenses(
    value: CreativeWork | str | list[CreativeWork | str] | None,
    issues: list[ConversionIssue],
) -> tuple[list[License], Literal["OR", "AND"] | None, str | None]:
    items = _items(value)
    # Only a standalone expression can describe the relationship for the full list.
    if len(items) == 1:
        statement = _standalone_license_statement(items[0])
        expression = parse_license_expression(statement)
        if expression is not None:
            relationship, identifiers = expression
            if len(identifiers) > 1:
                return (
                    [License(identifier=identifier) for identifier in identifiers],
                    relationship,
                    statement,
                )

    licenses = []
    for index, item in enumerate(items):
        path = f"license[{index}]"
        if isinstance(item, str):
            licenses.append(_license_from_text(item, path, issues))
        elif isinstance(item, CreativeWork):
            identifier = _source_identifier(
                item.identifier, f"{path}.identifier", issues
            )
            url = _source_url(item.url, f"{path}.url", issues)
            if url and item.id and url != item.id:
                issues.append(
                    _issue(
                        f"{path}.@id",
                        "kept the license URL in preference to the node ID",
                    )
                )
            if identifier is not None and identifier.scheme:
                issues.append(
                    _issue(
                        f"{path}.identifier",
                        "omitted the license identifier scheme",
                    )
                )
            for field in _unmapped_license_fields(item):
                issues.append(
                    _issue(
                        f"{path}.{field}", "omitted an unmapped license document field"
                    )
                )
            licenses.append(
                License(
                    identifier=identifier.value if identifier is not None else None,
                    name=item.name,
                    url=url or item.id,
                    description=item.description,
                )
            )
        else:
            issues.append(_issue(path, "omitted unsupported license value"))
    return licenses, None, None


def codemeta_to_software_metadata(
    data: CodeMetaV3 | CodeMetaV4,
    *,
    source_properties: Mapping[str, object] | None = None,
) -> ConversionResult[SoftwareMetadata]:
    issues: list[ConversionIssue] = []
    if data.id:
        issues.append(
            _issue(
                "@id",
                "kept the node ID as an identifier without its JSON-LD node identity",
            )
        )
    v4 = isinstance(data, CodeMetaV4)
    document_actors = (
        _actor_index(_items(data.author) + _items(data.contributor)) if v4 else None
    )
    creators, creator_contributions = _actor_values(
        data.author,
        "author",
        issues,
        include_role_agents=True,
        document_actors=document_actors,
    )
    contributor_agents, contributor_contributions = _actor_values(
        data.contributor, "contributor", issues, document_actors=document_actors
    )
    relations = []
    for field, relation in RELATIONS.items():
        for index, item in enumerate(_items(_field_value(data, field))):
            path = f"{field}[{index}]"
            if v4 and field == "citation" and isinstance(item, str):
                try:
                    _URL.validate_python(item)
                except ValidationError:
                    if (doi := normalize_doi(item)) is not None:
                        relations.append(
                            RelatedResource(
                                relation=relation,
                                identifier=Identifier(value=doi, scheme="DOI"),
                            )
                        )
                    else:
                        issues.append(
                            _issue(
                                path,
                                "omitted free-text citation with no canonical mapping",
                            )
                        )
                    continue
            relations.append(_related(item, relation, path, issues))

    category = data.application_category
    if isinstance(category, list):
        if len(category) > 1:
            issues.extend(
                _issue(f"applicationCategory[{i}]", "kept only the first category")
                for i in range(1, len(category))
            )
        category = category[0] if category else None

    publisher = None
    if data.publisher:
        publisher_values = _items(data.publisher)
        publisher = _agent(publisher_values[0], "publisher[0]", issues)
        if len(publisher_values) > 1:
            issues.extend(
                _issue(f"publisher[{i}]", "kept only the first publisher")
                for i in range(1, len(publisher_values))
            )

    licenses, relationship, statement = _licenses(data.license, issues)
    formats = data.encoding_format if isinstance(data, CodeMetaV4) else data.file_format
    languages = _items(data.programming_language)
    for index, language in enumerate(languages):
        if isinstance(language, ComputerLanguage) and (
            language.name is None or language.model_fields_set - {"type", "name"}
        ):
            issues.append(
                _issue(
                    f"programmingLanguage[{index}]",
                    "retained structured language details in unmapped_properties",
                )
            )

    metadata = SoftwareMetadata(
        title=data.name,
        description=data.description,
        creators=creators,
        contributors=creator_contributions
        + contributor_contributions
        + [Contribution(agent=a) for a in contributor_agents],
        publisher=publisher,
        version=str(data.version) if data.version is not None else None,
        category=category,
        date_released=data.date_published,
        date_created=data.date_created,
        date_modified=data.date_modified,
        publication_year=_year(data.date_published),
        url=_source_url(data.url, "url", issues),
        repository_code=data.code_repository,
        download_url=_source_url(data.download_url, "downloadUrl", issues),
        issue_tracker=data.issue_tracker,
        continuous_integration=data.continuous_integration,
        identifiers=_metadata_identifiers(data, issues),
        keywords=[str(item) for item in _items(data.keywords)],
        licenses=licenses,
        license_relationship=relationship,
        license_statement=statement,
        programming_languages=_language_names(data.programming_language),
        formats=[str(item) for item in _items(formats)],
        sizes=[str(item) for item in _items(data.file_size)],
        release_notes=[str(item) for item in _items(data.release_notes)],
        relations=relations,
    )
    unsupported_fields = UNSUPPORTED_SOURCE_FIELDS
    if v4:
        unsupported_fields += ("fileFormat",)
    for field in unsupported_fields:
        if _field_value(data, field) is not None:
            issues.append(
                _issue(field, "retained CodeMeta field in unmapped_properties")
            )
    for field in sorted(data.model_extra or {}):
        if data.model_extra[field] is not None:
            issues.append(
                _issue(field, "retained unknown CodeMeta field in unmapped_properties")
            )
    originals = (
        to_jsonable_python(dict(source_properties), by_alias=True)
        if source_properties is not None
        else data.model_dump(
            mode="json", by_alias=True, exclude_unset=True, serialize_as_any=True
        )
    )
    represented = to_jsonable_python(_codemeta_base_properties(metadata, v4=v4))
    metadata.unmapped_properties = _UNMAPPED_PROPERTIES.validate_python(
        {
            name: value
            for name, value in originals.items()
            if value in (None, [], {})
            or name not in represented
            or value != represented[name]
        }
    )
    return ConversionResult(value=metadata, issues=tuple(issues))


def _language_names(
    value: ComputerLanguage | str | list[ComputerLanguage | str] | None,
) -> list[str]:
    names = [item if isinstance(item, str) else item.name for item in _items(value)]
    return [name for name in names if name is not None]


def _provider_agent(
    agent: Agent, path: str, issues: list[ConversionIssue]
) -> Person | Organization | str:
    if agent.kind == "unknown":
        issues.append(
            _issue(path, "exported the agent name as text because its kind is unknown")
        )
        return agent.name
    target = Person if agent.kind == "person" else Organization
    kwargs: dict[str, Any] = {"name": agent.name}
    if agent.email:
        kwargs["email"] = agent.email
    if agent.url:
        kwargs["url"] = agent.url
    if agent.given_names:
        kwargs["given_name"] = (
            agent.given_names if len(agent.given_names) > 1 else agent.given_names[0]
        )
    if agent.family_names:
        kwargs["family_name"] = (
            agent.family_names if len(agent.family_names) > 1 else agent.family_names[0]
        )
    if agent.identifiers:
        kwargs["identifier"] = [
            (
                PropertyValue(property_id=item.scheme, value=item.value)
                if item.scheme
                else item.value
            )
            for item in agent.identifiers
        ]
    if target is Person and agent.affiliations:
        affiliations = [
            Organization(
                name=affiliation.name,
                identifier=(
                    PropertyValue(
                        property_id=affiliation.identifier.scheme,
                        value=affiliation.identifier.value,
                    )
                    if affiliation.identifier
                    else None
                ),
            )
            for affiliation in agent.affiliations
        ]
        kwargs["affiliation"] = (
            affiliations[0] if len(affiliations) == 1 else affiliations
        )
    elif agent.affiliations:
        issues.extend(
            _issue(
                f"{path}.affiliations[{index}]",
                "omitted affiliation because CodeMeta conversion supports affiliations for people only",
            )
            for index, _ in enumerate(agent.affiliations)
        )
    return target(**kwargs)


def _provider_related(
    resource: RelatedResource, field: str, path: str, issues: list[ConversionIssue]
) -> CreativeWork | str | None:
    resource_type = resource.resource_type
    if not (resource.identifier or resource_type or resource.creators):
        if resource.url and not resource.title:
            return resource.url
        if field == "softwareRequirements" and resource.title and not resource.url:
            return resource.title

    accepts_type = field != "softwareRequirements" or resource_type in (
        None,
        "SoftwareSourceCode",
    )
    if field == "sameAs" or not accepts_type:
        detail = (
            f"resource type {resource_type!r}" if resource_type else "resource details"
        )
        action = "kept only the URL" if resource.url else "omitted relation"
        issues.append(
            _issue(
                f"{path}.resource_type" if resource_type else path,
                f"{action} because CodeMeta {field} does not support {detail}",
            )
        )
        return resource.url or None

    kwargs: dict[str, Any] = {"name": resource.title}
    if resource.url:
        kwargs["url"] = resource.url
    if resource.identifier:
        kwargs["identifier"] = PropertyValue(
            property_id=resource.identifier.scheme,
            value=resource.identifier.value,
        )
    if resource.creators:
        kwargs["author"] = [
            _provider_agent(agent, f"{path}.creators[{i}]", issues)
            for i, agent in enumerate(resource.creators)
        ]
    if resource_type is None:
        resource_type = (
            "SoftwareSourceCode" if field == "softwareRequirements" else "CreativeWork"
        )
        issues.append(
            _issue(
                f"{path}.resource_type",
                f"CodeMeta object emitted with default type {resource_type}",
            )
        )
    if field == "softwareRequirements":
        return SoftwareSourceCode(**kwargs)
    if field == "citation" and resource_type == "ScholarlyArticle":
        return ScholarlyArticle(**kwargs)
    return CreativeWork(type=resource_type, **kwargs)


def software_metadata_to_codemeta(
    data: SoftwareMetadata,
) -> ConversionResult[CodeMetaV3]:
    return _software_metadata_to_codemeta(data, CodeMetaV3)


def software_metadata_to_codemeta_v4(
    data: SoftwareMetadata,
) -> ConversionResult[CodeMetaV4]:
    return _software_metadata_to_codemeta(data, CodeMetaV4)


_CodeMetaModel = TypeVar("_CodeMetaModel", CodeMetaV3, CodeMetaV4)


def _codemeta_base_properties(data: SoftwareMetadata, *, v4: bool) -> dict[str, Any]:
    format_field = "encodingFormat" if v4 else "fileFormat"
    return {
        "name": data.title,
        "description": data.description,
        "version": data.version,
        "applicationCategory": data.category,
        "datePublished": data.date_released,
        "dateCreated": data.date_created,
        "dateModified": data.date_modified,
        "url": data.url,
        "codeRepository": data.repository_code,
        "downloadUrl": data.download_url,
        "issueTracker": data.issue_tracker,
        "continuousIntegration": data.continuous_integration,
        "keywords": data.keywords,
        "programmingLanguage": data.programming_languages,
        format_field: data.formats,
        "fileSize": data.sizes[0] if data.sizes else None,
        "releaseNotes": data.release_notes,
    }


def _role_person_ids(data: SoftwareMetadata) -> dict[int, str]:
    """Index the canonical agent instances that can safely share a role link."""
    owners: dict[str, Agent] = {}
    conflicts: set[str] = set()
    candidates: dict[int, str] = {}
    role_ids: set[str] = set()
    for agent, has_roles in chain(
        ((creator, False) for creator in data.creators),
        ((c.agent, bool(c.roles)) for c in data.contributors),
    ):
        ids = {url for i in agent.identifiers if (url := orcid_url(i.value, i.scheme))}
        if len(ids) != 1 or agent.kind != "person":
            conflicts.update(ids)
            continue
        url = ids.pop()
        # Compare all remaining details after accounting for ORCID spelling.
        other_ids = [
            i for i in agent.identifiers if orcid_url(i.value, i.scheme) != url
        ]
        owner = agent.model_copy(update={"identifiers": other_ids})
        if owners.setdefault(url, owner) != owner:
            conflicts.add(url)
        candidates[id(agent)] = url
        if has_roles:
            role_ids.add(url)
    eligible = role_ids - conflicts
    return {key: url for key, url in candidates.items() if url in eligible}


def _software_metadata_to_codemeta(
    data: SoftwareMetadata, model: type[_CodeMetaModel]
) -> ConversionResult[_CodeMetaModel]:
    issues: list[ConversionIssue] = []
    v4 = model is CodeMetaV4
    payload = {
        "@context": CODEMETA_V4_CONTEXT if v4 else CODEMETA_V3_CONTEXT,
        "@type": "SoftwareSourceCode",
        **_codemeta_base_properties(data, v4=v4),
    }
    original_languages = data.unmapped_properties.get("programmingLanguage")
    if original_languages is not None:
        try:
            parsed_languages = _PROGRAMMING_LANGUAGE.validate_python(original_languages)
        except ValidationError:
            issues.append(
                _issue(
                    "programmingLanguage",
                    "omitted retained language details incompatible with CodeMeta",
                )
            )
        else:
            if _language_names(parsed_languages) == data.programming_languages:
                payload["programmingLanguage"] = original_languages
            else:
                issues.append(
                    _issue(
                        "programmingLanguage",
                        "kept original language details in unmapped_properties because the canonical language names changed",
                    )
                )
    if data.publication_year:
        if data.date_released and _year(data.date_released) != data.publication_year:
            issues.append(
                _issue(
                    "publication_year",
                    "used the release date despite its disagreement with the publication year",
                )
            )
        elif not data.date_released:
            issues.append(
                _issue(
                    "publication_year",
                    "omitted standalone publication year because CodeMeta uses a publication date",
                )
            )
    for index in range(1, len(data.sizes)):
        issues.append(
            _issue(
                f"sizes[{index}]",
                "kept only the first file size because CodeMeta fileSize accepts one value",
            )
        )
    if data.repository:
        issues.append(
            _issue(
                "repository",
                "omitted repository because CodeMeta conversion has no generic repository field",
            )
        )
    if data.revision:
        issues.append(
            _issue(
                "revision",
                "omitted source revision because CodeMeta conversion has no revision field",
            )
        )
    if data.repository_artifact:
        issues.append(
            _issue(
                "repository_artifact",
                "omitted repository artifact because CodeMeta conversion has no artifact repository field",
            )
        )

    person_ids = _role_person_ids(data) if v4 else {}
    defined: set[str] = set()
    authors = []
    for i, creator in enumerate(data.creators):
        agent = _provider_agent(creator, f"creators[{i}]", issues)
        person_id = person_ids.get(id(creator))
        if person_id and isinstance(agent, Person):
            if person_id in defined:
                continue
            agent.id = person_id
            defined.add(person_id)
        authors.append(agent)
    payload["author"] = authors or None
    payload["contributor"] = []
    for i, contribution in enumerate(data.contributors):
        agent = _provider_agent(contribution.agent, f"contributors[{i}].agent", issues)
        person_id = person_ids.get(id(contribution.agent))
        if person_id and isinstance(agent, Person):
            if person_id not in defined:
                agent.id = person_id
                payload["contributor"].append(agent)
                defined.add(person_id)
            payload["contributor"].extend(
                Role.model_validate(
                    {"roleName": role, "schema:author": {"@id": person_id}}
                )
                for role in contribution.roles
            )
            continue
        if contribution.roles:
            payload["contributor"].extend(
                (
                    Role.model_validate(
                        {"roleName": role, "schema:author": {"@value": agent}}
                    )
                    if isinstance(agent, str)
                    else Role(author=agent, role_name=role)
                )
                for role in contribution.roles
            )
        else:
            payload["contributor"].append(agent)
    payload["contributor"] = payload["contributor"] or None
    if data.publisher:
        payload["publisher"] = _provider_agent(data.publisher, "publisher", issues)
    payload["identifier"] = [
        (
            PropertyValue(property_id=item.scheme, value=item.value)
            if item.scheme
            else item.value
        )
        for item in data.identifiers
    ] or None
    payload["license"] = [
        CreativeWork(
            name=item.name,
            identifier=item.identifier,
            url=item.url,
            description=item.description,
        )
        for item in data.licenses
    ] or None
    if data.license_relationship or data.license_statement:
        issues.append(
            _issue(
                "licenses",
                "omitted overall licensing terms because the CodeMeta license mapping has no field for them",
            )
        )

    relation_values: dict[str, list[CreativeWork | str]] = {}
    for relation_index, resource in enumerate(data.relations):
        field = REVERSE_RELATIONS.get(resource.relation)
        path = f"relations[{relation_index}]"
        if field is None:
            issues.append(
                _issue(path, f"omitted unsupported relation {resource.relation!r}")
            )
            continue
        mapped = _provider_related(resource, field, path, issues)
        if mapped is not None:
            relation_values.setdefault(field, []).append(mapped)

    for field, values in relation_values.items():
        payload[field] = values[0] if len(values) == 1 else values

    unmapped = (
        data.unmapped_properties.keys()
        - payload.keys()
        - RELATIONS.keys()
        - {"@id", "fileFormat", "encodingFormat"}
    )
    for name in sorted(unmapped):
        if data.unmapped_properties[name] is not None:
            issues.append(
                _issue(name, "omitted CodeMeta field retained in unmapped_properties")
            )

    if not data.sizes:
        payload.pop("fileSize", None)
    payload = {key: value for key, value in payload.items() if value is not None}
    try:
        result = model.model_validate(payload)
    except ValidationError as exc:
        raise ConversionError(f"Unable to construct {model.__name__}: {exc}") from exc
    return ConversionResult(value=result, issues=tuple(issues))


__all__ = ["codemeta_to_software_metadata", "software_metadata_to_codemeta"]
