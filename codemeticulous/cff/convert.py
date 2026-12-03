"""Conversion from the neutral metadata model to Citation File Format."""

from __future__ import annotations

from datetime import date
import re
from typing import Any

from jsonschema.exceptions import ValidationError as SchemaValidationError
from pydantic import ValidationError

from codemeticulous.cff.schema import cff_validator
from codemeticulous.conversion import ConversionError, ConversionIssue, ConversionResult
from codemeticulous.identifiers import normalize_doi
from codemeticulous.licenses import parse_license_expression
from codemeticulous.models import (
    Agent,
    Identifier,
    License,
    RelatedResource,
    SoftwareMetadata,
)
from codemeticulous.cff.identifiers import (
    CffIdentifier,
    DoiIdentifier,
    OtherIdentifier,
    SwhIdentifier,
    UrlIdentifier,
)
from codemeticulous.cff.models import (
    CitationFileFormat,
    Entity,
    Person,
    Reference,
    ReferenceType,
    SpdxLicenseId,
)

_DOI = re.compile(
    r"^(?:https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}(?:\.\d+)?/[A-Za-z0-9:/_;\-.()\[\]\\]+)$"
)
_SWH = re.compile(r"^swh:1:(?:snp|rel|rev|dir|cnt):[0-9a-fA-F]{40}$")
_SPDX = {item.value for item in SpdxLicenseId}


def _issue(path: str, message: str) -> ConversionIssue:
    return ConversionIssue(path=path, message=message)


def _agent(agent: Agent, path: str, issues: list[ConversionIssue]) -> Person | Entity:
    kwargs: dict[str, Any] = {"name": agent.name}
    if agent.email:
        kwargs["email"] = agent.email
    if agent.url:
        kwargs["website"] = agent.url
    selected_orcid = False
    for index, identifier in enumerate(agent.identifiers):
        if (identifier.scheme or "").lower() == "orcid" and not selected_orcid:
            kwargs["orcid"] = identifier.value
            selected_orcid = True
        else:
            issues.append(
                _issue(
                    f"{path}.identifiers[{index}]",
                    "omitted agent identifier because CFF exports only the first ORCID",
                )
            )
    if agent.kind == "person":
        kwargs.pop("name")
        if agent.affiliations:
            kwargs["affiliation"] = agent.affiliations[0].name
            for index in range(1, len(agent.affiliations)):
                issues.append(
                    _issue(
                        f"{path}.affiliations[{index}]",
                        "omitted additional affiliation because CFF accepts one affiliation name per person",
                    )
                )
            for index, affiliation in enumerate(agent.affiliations):
                if affiliation.identifier:
                    issues.append(
                        _issue(
                            f"{path}.affiliations[{index}].identifier",
                            "omitted affiliation identifier because CFF accepts affiliation names only",
                        )
                    )
        if agent.given_names:
            kwargs["given_names"] = " ".join(agent.given_names)
        if agent.family_names:
            kwargs["family_names"] = " ".join(agent.family_names)
        if not agent.given_names and not agent.family_names:
            kwargs["given_names"] = agent.name
        return Person(**kwargs)
    if agent.kind == "organization":
        for index, affiliation in enumerate(agent.affiliations):
            issues.append(
                _issue(
                    f"{path}.affiliations[{index}]",
                    "omitted affiliation because CFF entities do not have an affiliation field",
                )
            )
            if affiliation.identifier:
                issues.append(
                    _issue(
                        f"{path}.affiliations[{index}].identifier",
                        "omitted affiliation identifier because CFF accepts affiliation names only",
                    )
                )
        return Entity(**kwargs)
    issues.append(_issue(path, "mapped unknown agent kind to a CFF entity"))
    for index, affiliation in enumerate(agent.affiliations):
        issues.append(
            _issue(
                f"{path}.affiliations[{index}]",
                "omitted affiliation because CFF entities do not have an affiliation field",
            )
        )
        if affiliation.identifier:
            issues.append(
                _issue(
                    f"{path}.affiliations[{index}].identifier",
                    "omitted affiliation identifier because CFF accepts affiliation names only",
                )
            )
    return Entity(**kwargs)


def _identifier(identifier: Identifier, path: str) -> CffIdentifier:
    scheme = (identifier.scheme or "").lower()
    value = identifier.value
    normalized_doi = normalize_doi(value)
    if scheme == "doi":
        match = _DOI.match(normalized_doi or "")
        if not match:
            raise ConversionError(f"{path}: invalid DOI")
        return DoiIdentifier(type="doi", value=match.group(1))
    if scheme in {"swh", "softwareheritage"}:
        return SwhIdentifier(type="swh", value=value)
    if scheme in {"url", "uri"}:
        return UrlIdentifier(type="url", value=value)
    if scheme == "other":
        return OtherIdentifier(type="other", value=value)
    match = _DOI.match(normalized_doi or "")
    if match:
        return DoiIdentifier(type="doi", value=match.group(1))
    if _SWH.match(value):
        return SwhIdentifier(type="swh", value=value)
    if value.startswith(("http://", "https://")):
        return UrlIdentifier(type="url", value=value)
    return OtherIdentifier(type="other", value=value)


def _spdx_id(item: License) -> str | None:
    label = _spdx_value(item.identifier or item.name)
    if item.url is None:
        return label
    linked = _spdx_value(item.url)
    if (item.identifier or label) and label != linked:
        return None
    return linked


def _spdx_value(candidate: str | None) -> str | None:
    if not candidate:
        return None
    for prefix in ("https://spdx.org/licenses/", "http://spdx.org/licenses/"):
        if candidate.startswith(prefix):
            candidate = candidate.removeprefix(prefix).removesuffix(".html")
            break
    return candidate if candidate in _SPDX else None


def _licenses(
    metadata: SoftwareMetadata, issues: list[ConversionIssue]
) -> tuple[str | list[str] | None, str | None]:
    def omit(reason: str, path: str = "licenses") -> tuple[None, None]:
        issues.append(
            _issue(
                path,
                f"omitted CFF license fields because of {reason}. Consult the source's written licensing terms",
            )
        )
        return None, None

    licenses = metadata.licenses
    for index, item in enumerate(licenses):
        known_ids = {
            identifier
            for value in (item.identifier, item.name, item.url)
            if (identifier := _spdx_value(value)) is not None
        }
        if len(known_ids) > 1:
            return omit("conflicting SPDX identifiers", f"licenses[{index}]")
    identifiers = [_spdx_id(item) for item in licenses]
    if len(licenses) == 1:
        item = licenses[0]
        if (
            item.url
            and _spdx_value(item.identifier or item.name)
            and identifiers[0] is None
        ):
            if metadata.license_statement:
                return omit(
                    "an unverified SPDX identifier for the license URL",
                    "licenses[0]",
                )
            issues.append(
                _issue(
                    "licenses[0]",
                    "kept the license URL and omitted the unverified SPDX identifier",
                )
            )
            return None, item.url
    alternatives = list(
        dict.fromkeys(
            identifier for identifier in identifiers if identifier is not None
        )
    )
    relationship = metadata.license_relationship
    statement = parse_license_expression(metadata.license_statement)
    if statement:
        operator, declared_ids = statement
        if operator is None and len(declared_ids) > 1:
            return omit(
                "a combination of AND and OR in the licensing terms",
                "license_statement",
            )
        recorded_ids = {
            identifier or item.identifier
            for item, identifier in zip(licenses, identifiers)
        }
        if set(declared_ids) != recorded_ids or relationship not in (None, operator):
            return omit(
                "a disagreement between the license statement and the canonical licenses",
                "license_statement",
            )
        relationship = operator

    written_terms = (metadata.license_statement and not statement) or any(
        item.description for item in licenses
    )
    if len(licenses) > 1:
        if len(alternatives) == 1 and None not in identifiers and not written_terms:
            return alternatives[0], None
        if relationship is None:
            return omit("unclear terms about the relationship between the licenses")
        if relationship == "AND":
            return omit("terms that require AND while CFF license lists mean OR")
        if None in identifiers:
            return omit("at least one alternative with no CFF 1.2.0 SPDX identifier")
        if written_terms:
            issues.append(
                _issue(
                    "licenses",
                    "exported the SPDX alternatives without the source's written licensing terms",
                )
            )
        return alternatives, None

    if written_terms:
        if licenses and not alternatives and licenses[0].url:
            return None, licenses[0].url
        return omit("written terms that require the complete license statement")
    if alternatives:
        return alternatives[0], None
    if licenses:
        if licenses[0].url:
            return None, licenses[0].url
        issues.append(
            _issue(
                "licenses[0]",
                "omitted license because CFF requires a supported SPDX identifier or a license URL",
            )
        )
    return None, None


def _reference(
    resource: RelatedResource, path: str, issues: list[ConversionIssue]
) -> Reference | None:
    if resource.relation not in {"cites", "requires"}:
        issues.append(
            _issue(
                path,
                f"omitted relation {resource.relation!r} because CFF conversion does not support it",
            )
        )
        return None
    if not resource.title:
        issues.append(
            _issue(f"{path}.title", "omitted reference because CFF requires a title")
        )
        return None
    if not resource.creators:
        issues.append(
            _issue(f"{path}.creators", "omitted reference because CFF requires authors")
        )
        return None
    reference_type = ReferenceType.from_canonical(resource.resource_type or "")
    if reference_type is None:
        reference_type = ReferenceType.generic
        if resource.resource_type:
            issues.append(
                _issue(
                    f"{path}.resource_type",
                    "mapped unsupported resource type to a generic CFF reference",
                )
            )
    if resource.relation == "requires":
        issues.append(
            _issue(
                f"{path}.relation",
                "exported dependency as a CFF reference without its dependency relation",
            )
        )
    kwargs: dict[str, Any] = {
        "title": resource.title,
        "type": reference_type,
        "authors": [
            _agent(agent, f"{path}.creators[{i}]", issues)
            for i, agent in enumerate(resource.creators)
        ],
    }
    if resource.url:
        kwargs["url"] = resource.url
    if resource.identifier:
        mapped = _identifier(resource.identifier, f"{path}.identifier")
        if mapped.type == "doi":
            kwargs["doi"] = mapped.value
        elif mapped.type == "url":
            kwargs["url"] = mapped.value
        else:
            issues.append(
                _issue(
                    f"{path}.identifier",
                    "omitted identifier because CFF references do not support its type",
                )
            )
    return Reference(**kwargs)


def _convert(value: SoftwareMetadata) -> ConversionResult[CitationFileFormat]:
    """Convert neutral software metadata to CFF, retaining deterministic issues."""
    if not value.creators:
        raise ConversionError("creators: CFF requires at least one author")

    issues: list[ConversionIssue] = []
    unsupported = (
        ("publisher", value.publisher),
        ("contributors", value.contributors),
        ("category", value.category),
        ("publication_year", value.publication_year),
        ("date_created", value.date_created),
        ("date_modified", value.date_modified),
        ("programming_languages", value.programming_languages),
        ("formats", value.formats),
        ("sizes", value.sizes),
        ("release_notes", value.release_notes),
        ("issue_tracker", value.issue_tracker),
        ("continuous_integration", value.continuous_integration),
        ("unmapped_properties", value.unmapped_properties),
    )
    for path, item in unsupported:
        if item:
            issues.append(
                _issue(path, "omitted field because CFF conversion does not support it")
            )
    identifiers: list[CffIdentifier] = []
    doi: str | None = None
    for index, item in enumerate(value.identifiers):
        mapped = _identifier(item, f"identifiers[{index}]")
        if mapped.type == "doi" and doi is None:
            doi = mapped.value
        else:
            if mapped.type == "doi":
                issues.append(
                    _issue(
                        f"identifiers[{index}]",
                        "kept additional DOI in the CFF identifiers list",
                    )
                )
            identifiers.append(mapped)

    license_, license_url = _licenses(value, issues)
    url = value.url or value.download_url
    if value.url and value.download_url:
        issues.append(
            _issue(
                "download_url",
                "omitted download URL because the landing-page URL takes precedence in CFF",
            )
        )
    elif value.download_url:
        issues.append(
            _issue(
                "download_url",
                "used the download URL as the CFF url without identifying it as a download",
            )
        )

    references: list[Reference] = []
    for index, relation in enumerate(value.relations):
        reference = _reference(relation, f"relations[{index}]", issues)
        if reference is not None:
            references.append(reference)

    date_released: date | None = value.date_released  # type: ignore[assignment]
    if isinstance(value.date_released, str):
        try:
            date_released = date.fromisoformat(value.date_released)
        except ValueError as exc:
            raise ConversionError(
                "date_released: value is not a valid ISO date"
            ) from exc

    payload: dict[str, Any] = {
        "cff_version": "1.2.0",
        "message": "If you use this software, please cite it using the metadata from this file.",
        "title": value.title,
        "type": "software",
        "abstract": value.description,
        "authors": [
            _agent(agent, f"creators[{i}]", issues)
            for i, agent in enumerate(value.creators)
        ],
        "commit": value.revision,
        "date_released": date_released,
        "doi": doi,
        "identifiers": identifiers or None,
        "version": value.version,
        "keywords": value.keywords or None,
        "license": license_,
        "license_url": license_url,
        "repository": value.repository,
        "repository_code": value.repository_code,
        "repository_artifact": value.repository_artifact,
        "url": url,
        "references": references or None,
    }
    result = CitationFileFormat(**payload)
    try:
        cff_validator().validate(
            result.model_dump(mode="json", by_alias=True, exclude_none=True)
        )
    except SchemaValidationError as exc:
        raise ConversionError(
            f"Invalid CFF output at {exc.json_path}: {exc.message}"
        ) from exc
    return ConversionResult(value=result, issues=tuple(issues))


def software_metadata_to_cff(
    value: SoftwareMetadata,
) -> ConversionResult[CitationFileFormat]:
    try:
        return _convert(value)
    except ConversionError:
        raise
    except ValidationError as exc:
        raise ConversionError(f"Unable to construct CitationFileFormat: {exc}") from exc


__all__ = ["software_metadata_to_cff"]
