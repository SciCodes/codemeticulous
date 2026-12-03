from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from codemeticulous.conversion import Transformation
from codemeticulous.models import SoftwareMetadata

CollectionStatus = Literal[
    "retrieved",
    "inferred",
    "ambiguous",
    "conflicting",
    "missing",
]
AcquisitionMethod = Literal["retrieved", "inferred"]

_FIELD_PATH = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(?:\[\d+\])*(?:\.[A-Za-z_][A-Za-z0-9_]*(?:\[\d+\])*)*$"
)
_SEGMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(.*)$")
_INDEX = re.compile(r"\[(\d+)\]")
_MISSING = object()


def _json_key(value: JsonValue) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class _CollectionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceReference(_CollectionModel):
    """A retrieved source made available to a metadata collector."""

    id: str = Field(min_length=1)
    uri: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    retrieved_at: datetime
    media_type: str | None = None
    object_version: str | None = None
    content_hash: str | None = None


class Evidence(_CollectionModel):
    """A normalized candidate value tied to a retrieved source."""

    source_id: str = Field(min_length=1)
    value: JsonValue
    acquisition: AcquisitionMethod
    selector: str | None = None
    raw_value: JsonValue | None = None
    reasoning: str | None = None

    @model_validator(mode="after")
    def require_inference_reasoning(self) -> Self:
        if self.acquisition == "inferred" and not (
            self.reasoning and self.reasoning.strip()
        ):
            raise ValueError("inferred evidence requires reasoning")
        return self


class FieldCollection(_CollectionModel):
    """Provenance and selection state for one canonical metadata field."""

    path: str = Field(min_length=1)
    status: CollectionStatus
    evidence: tuple[Evidence, ...] = ()
    selected_evidence: int | None = Field(
        default=None,
        description="Zero-based evidence index. Required when resolving a conflict, optional when values agree.",
    )
    authority_rule: str | None = None

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        if not _FIELD_PATH.fullmatch(self.path):
            raise ValueError(f"invalid canonical field path: {self.path}")

        if self.selected_evidence is not None and not (
            0 <= self.selected_evidence < len(self.evidence)
        ):
            raise ValueError("selected_evidence does not reference an evidence item")

        if self.status == "missing":
            if self.evidence or self.selected_evidence is not None:
                raise ValueError("missing fields cannot contain or select evidence")
            return self

        if not self.evidence:
            raise ValueError(f"{self.status} fields require evidence")

        if self.status == "ambiguous" and self.selected_evidence is not None:
            raise ValueError("ambiguous fields cannot select evidence")

        supporting = self.evidence
        if self.selected_evidence is not None:
            supporting = (self.evidence[self.selected_evidence],)
        if self.status in {"retrieved", "inferred"}:
            if not any(item.acquisition == self.status for item in supporting):
                raise ValueError(f"{self.status} fields require {self.status} evidence")

        if self.status == "conflicting":
            if self.selected_evidence is None:
                raise ValueError("conflicting fields require selected evidence")
            distinct_values = {_json_key(item.value) for item in self.evidence}
            if len(distinct_values) < 2:
                raise ValueError("conflicting fields require distinct candidate values")
            if not (self.authority_rule and self.authority_rule.strip()):
                raise ValueError("conflicting fields require an authority rule")

        if (
            self.path in {"license_relationship", "license_statement"}
            and self.status != "ambiguous"
        ):
            if self.status == "inferred" or not any(
                item.acquisition == "retrieved" for item in supporting
            ):
                raise ValueError(f"{self.path} requires an explicit source declaration")

        return self


class CollectedSoftwareMetadata(_CollectionModel):
    """Canonical software metadata together with auditable field evidence."""

    metadata: SoftwareMetadata
    sources: tuple[SourceReference, ...] = Field(min_length=1)
    fields: tuple[FieldCollection, ...] = Field(min_length=1)
    requested_identifier: str | None = None
    transformations: tuple[Transformation, ...] = ()

    def with_transformations(self, *records: Transformation) -> Self:
        """Append new conversion records while retaining the collection and evidence."""
        combined = list(self.transformations)
        for record in records:
            if record not in combined:
                combined.append(record)
        return self.model_copy(update={"transformations": tuple(combined)})

    @model_validator(mode="after")
    def validate_provenance(self) -> Self:
        """Check provenance against canonical values and require evidence for each leaf.

        FIXME: Check missing and ambiguous paths against the SoftwareMetadata
        schema. A typo currently passes the same check as an absent optional field.

        FIXME: Index supported paths and look up each leaf and its ancestors
        at field and list-index boundaries. Scanning every supported path for
        each leaf can take quadratic time on individually evidenced fields.
        """
        source_ids = [source.id for source in self.sources]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("source IDs must be unique")

        field_paths = [field.path for field in self.fields]
        if len(field_paths) != len(set(field_paths)):
            raise ValueError("canonical field paths must be unique")

        known_sources = set(source_ids)
        populated_metadata = self.metadata.model_dump(
            mode="json", exclude_none=True, exclude_defaults=True
        )
        complete_metadata = self.metadata.model_dump(mode="json")

        supported_paths: list[str] = []
        for field in self.fields:
            unknown_sources = {
                item.source_id
                for item in field.evidence
                if item.source_id not in known_sources
            }
            if unknown_sources:
                names = ", ".join(sorted(unknown_sources))
                raise ValueError(
                    f"field {field.path} references unknown sources: {names}"
                )

            canonical_value = _resolve_path(populated_metadata, field.path)
            if field.status == "missing":
                if canonical_value not in (_MISSING, None, "", [], {}):
                    raise ValueError(
                        f"missing field {field.path} is populated in SoftwareMetadata"
                    )
                continue

            if field.status == "ambiguous":
                if canonical_value not in (_MISSING, None, "", [], {}):
                    raise ValueError(
                        f"unselected field {field.path} is populated in SoftwareMetadata"
                    )
                continue

            if canonical_value is _MISSING:
                raise ValueError(
                    f"selected field {field.path} does not exist in SoftwareMetadata"
                )
            complete_value = _resolve_path(complete_metadata, field.path)
            matches = [
                _matches_evidence(item.value, canonical_value, complete_value)
                for item in field.evidence
            ]
            if (
                field.selected_evidence is not None
                and not matches[field.selected_evidence]
            ):
                raise ValueError(
                    f"selected evidence for {field.path} does not match SoftwareMetadata"
                )
            if field.status == "conflicting" and all(matches):
                raise ValueError(
                    f"conflicting fields require distinct candidate values: {field.path}"
                )
            if field.status != "conflicting" and not all(matches):
                raise ValueError(
                    f"evidence for {field.path} does not match SoftwareMetadata; "
                    "resolving a disagreement requires conflicting status"
                )
            supported_paths.append(field.path)

        uncovered = sorted(
            path
            for path in _leaf_paths(populated_metadata)
            if not any(_path_covers(supported, path) for supported in supported_paths)
        )
        if uncovered:
            raise ValueError(
                "populated SoftwareMetadata fields lack supporting evidence: "
                + ", ".join(uncovered)
            )
        return self


def validate_collection(
    value: CollectedSoftwareMetadata | Mapping[str, Any],
) -> CollectedSoftwareMetadata:
    """Validate provider output against the structured collection contract."""

    if isinstance(value, CollectedSoftwareMetadata):
        return CollectedSoftwareMetadata.model_validate(value.model_dump(mode="json"))
    return CollectedSoftwareMetadata.model_validate(dict(value))


def collection_json_schema() -> dict[str, Any]:
    """Return the provider-neutral JSON schema for structured collection."""

    return CollectedSoftwareMetadata.model_json_schema()


def _resolve_path(value: Any, path: str) -> Any:
    current = value
    for segment in path.split("."):
        match = _SEGMENT.fullmatch(segment)
        if match is None or not isinstance(current, Mapping):
            return _MISSING
        name, indexes = match.groups()
        if name not in current:
            return _MISSING
        current = current[name]
        position = 0
        for index_match in _INDEX.finditer(indexes):
            if index_match.start() != position:
                return _MISSING
            index = int(index_match.group(1))
            if not isinstance(current, list) or index >= len(current):
                return _MISSING
            current = current[index]
            position = index_match.end()
        if position != len(indexes):
            return _MISSING
    return current


def _matches_evidence(
    evidence: JsonValue, populated: JsonValue, complete: JsonValue
) -> bool:
    """Compare JSON values while allowing explicit copies of canonical defaults."""
    if (
        isinstance(evidence, dict)
        and isinstance(populated, dict)
        and isinstance(complete, dict)
    ):
        if not populated.keys() <= evidence.keys() <= complete.keys():
            return False
        return all(
            _matches_evidence(value, populated.get(key, complete[key]), complete[key])
            for key, value in evidence.items()
        )
    if (
        isinstance(evidence, list)
        and isinstance(populated, list)
        and isinstance(complete, list)
    ):
        return len(evidence) == len(populated) == len(complete) and all(
            _matches_evidence(value, populated_item, complete_item)
            for value, populated_item, complete_item in zip(
                evidence, populated, complete
            )
        )
    return _json_key(evidence) == _json_key(populated)


def _leaf_paths(value: Any, prefix: str = "") -> set[str]:
    # Raw source keys can contain punctuation reserved by canonical field paths.
    if prefix == "unmapped_properties":
        return {prefix}
    if isinstance(value, Mapping):
        paths: set[str] = set()
        for key, item in value.items():
            child = f"{prefix}.{key}" if prefix else str(key)
            paths.update(_leaf_paths(item, child))
        return paths or ({prefix} if prefix else set())
    if isinstance(value, list):
        paths = set()
        for index, item in enumerate(value):
            paths.update(_leaf_paths(item, f"{prefix}[{index}]"))
        return paths or ({prefix} if prefix else set())
    return {prefix} if prefix else set()


def _path_covers(parent: str, child: str) -> bool:
    return (
        child == parent
        or child.startswith(parent + ".")
        or child.startswith(parent + "[")
    )


__all__ = [
    "AcquisitionMethod",
    "CollectedSoftwareMetadata",
    "CollectionStatus",
    "Evidence",
    "FieldCollection",
    "SourceReference",
    "collection_json_schema",
    "validate_collection",
]
