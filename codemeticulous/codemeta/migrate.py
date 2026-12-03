"""Migrate a compact CodeMeta document without normalizing its metadata."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from copy import deepcopy

from pydantic import JsonValue, PrivateAttr, ValidationError
from pydantic_core import to_jsonable_python

from codemeticulous.codemeta.models import (
    CODEMETA_V4_CONTEXT,
    SOFTWARE_SOURCE_CODE_IRIS,
    CodeMetaV2,
    CodeMetaV3,
    CodeMetaV4,
    normalize_v2_identifier,
)
from codemeticulous.conversion import (
    ConversionError,
    ConversionIssue,
    ConversionResult,
    Transformation,
)
from codemeticulous.formats import CodeMetaVersion, MetadataFormat

_LEGACY_SCHEMA = "http://schema.org/"
_LEGACY_CODEMETA_TERMS = "https://codemeta.github.io/terms/"


_Report = Callable[[str, str], None]
_NodeUpgrade = Callable[[dict[str, JsonValue], _Report], None]


# These fields can contain JSON-LD nodes. Leave custom extension values opaque.
_NODE_PROPERTIES = frozenset(
    {
        "@graph",
        "@included",
        "@list",
        "@reverse",
        "@set",
        "address",
        "affiliation",
        "author",
        "citation",
        "contributor",
        "copyrightHolder",
        "editor",
        "encoding",
        "funder",
        "hasPart",
        "hasSourceCode",
        "identifier",
        "isPartOf",
        "isSourceCodeOf",
        "license",
        "maintainer",
        "producer",
        "programmingLanguage",
        "provider",
        "publisher",
        "referencePublication",
        "review",
        "softwareHelp",
        "softwareRequirements",
        "softwareSuggestions",
        "sponsor",
        "supportingData",
        "targetProduct",
    }
)
_LINK_TO_TEXT = "kept the string value as text under the 4.0 context, which no longer interprets it as a link"
_SHARED_STRING_CONTEXT_CHANGES = {
    **dict.fromkeys(
        (
            "applicationCategory",
            "applicationSubCategory",
            "codeRepository",
            "developmentStatus",
            "identifier",
            "memoryRequirements",
            "softwareRequirements",
            "storageRequirements",
            "url",
        ),
        _LINK_TO_TEXT,
    ),
    "isPartOf": "kept the string value, which the 4.0 context interprets as a link",
    "startDate": "kept the string value, which the 4.0 context types as a date",
    "endDate": "kept the string value, which the 4.0 context types as a date",
}
_SHARED_PROPERTY_CONTEXT_CHANGES = {
    "contributor": "kept the supplied contributor order, which the 4.0 context represents as an ordered JSON-LD list",
    "maintainer": "kept the value under maintainer, which moved from the CodeMeta vocabulary to schema.org in 4.0",
}


def _report(issues: list[ConversionIssue], path: str, message: str) -> None:
    issues.append(ConversionIssue(path=path, message=message))


def _has_string(value: JsonValue) -> bool:
    return isinstance(value, str) or (
        isinstance(value, list) and any(isinstance(item, str) for item in value)
    )


def _explicit_links(value: JsonValue) -> JsonValue:
    # Fully qualified legacy keys do not inherit the old context's @id coercion.
    if isinstance(value, str):
        return {"@id": value}
    if isinstance(value, list):
        return [_explicit_links(item) for item in value]
    return value


def _explicit_date(value: JsonValue) -> JsonValue:
    if isinstance(value, str):
        return {"@value": value, "@type": _LEGACY_SCHEMA + "Date"}
    return value


def _same_json_value(left: JsonValue, right: JsonValue) -> bool:
    # Python equality considers both booleans and numbers equal to 0 or 1.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _keep_legacy(
    node: dict[str, JsonValue],
    source: str,
    iri: str,
    report: _Report,
    encode: Callable[[JsonValue], JsonValue] | None = None,
) -> None:
    if source not in node:
        return
    value = node.pop(source)
    if encode is not None:
        value = encode(value)
    if iri in node and not _same_json_value(node[iri], value):
        report(source, f"omitted the original value because it conflicts with {iri!r}")
        return
    node[iri] = value
    report(source, f"kept the original value under legacy property {iri!r}")


def _rename(
    node: dict[str, JsonValue],
    source: str,
    target: str,
    report: _Report,
    *,
    legacy_iri: str,
    encode_legacy: Callable[[JsonValue], JsonValue],
    string_notice: str | None = None,
) -> None:
    if source not in node:
        return
    if target in node and not _same_json_value(node[target], node[source]):
        _keep_legacy(node, source, legacy_iri, report, encode_legacy)
        return
    value = node.pop(source)
    node[target] = value
    if string_notice is None:
        report(source, f"moved the value to {target}")
    elif _has_string(value):
        report(source, string_notice)


def _upgrade_v3_node_to_v4(node: dict[str, JsonValue], report: _Report) -> None:
    _rename(
        node,
        "fileFormat",
        "encodingFormat",
        report,
        legacy_iri=_LEGACY_SCHEMA + "fileFormat",
        encode_legacy=_explicit_links,
        string_notice="moved the value to encodingFormat, which reads strings as text in the 4.0 context",
    )
    _keep_legacy(node, "encoding", _LEGACY_SCHEMA + "encoding", report)
    _keep_legacy(node, "position", _LEGACY_SCHEMA + "position", report)
    _keep_legacy(
        node,
        "softwareSuggestions",
        _LEGACY_CODEMETA_TERMS + "softwareSuggestions",
        report,
        _explicit_links,
    )
    _keep_legacy(node, "funding", _LEGACY_CODEMETA_TERMS + "funding", report)


def _upgrade_v2_node_to_v4(node: dict[str, JsonValue], report: _Report) -> None:
    if node.get("review") is not None:
        report(
            "review",
            "review was undefined in the 2.0 context; the 4.0 context maps it to schema.org/review and interprets string values as links",
        )
    type_key = "@type" if "@type" in node else "type"
    node_type = node.get(type_key)
    if isinstance(node_type, str) and node_type in SOFTWARE_SOURCE_CODE_IRIS:
        node[type_key] = "SoftwareSourceCode"
        report(type_key, "compacted the software source code type")

    if "identifier" in node:
        normalized = normalize_v2_identifier(node["identifier"])
        if normalized != node["identifier"]:
            node["identifier"] = normalized
            report(
                "identifier",
                "mapped archive DOI or SWHID identifier types to PropertyValue and kept their values and property IDs",
            )
    if _has_string(node.get("releaseNotes")):
        report("releaseNotes", _LINK_TO_TEXT)
    _keep_legacy(node, "creator", _LEGACY_SCHEMA + "creator", report)
    _rename(
        node,
        "contIntegration",
        "continuousIntegration",
        report,
        legacy_iri=_LEGACY_CODEMETA_TERMS + "contIntegration",
        encode_legacy=_explicit_links,
    )
    _rename(
        node,
        "embargoDate",
        "embargoEndDate",
        report,
        legacy_iri=_LEGACY_CODEMETA_TERMS + "embargoDate",
        encode_legacy=_explicit_date,
    )
    _upgrade_v3_node_to_v4(node, report)


def _migrate_value(
    value: JsonValue,
    path: str,
    issues: list[ConversionIssue],
    upgrade: _NodeUpgrade,
    node_properties: frozenset[str],
) -> JsonValue:
    if isinstance(value, list):
        return [
            _migrate_value(item, f"{path}[{index}]", issues, upgrade, node_properties)
            for index, item in enumerate(value)
        ]
    if isinstance(value, dict):
        if "@context" in value:
            _report(
                issues, path, "kept the nested JSON-LD context and its values unchanged"
            )
        elif "@value" not in value:
            return _migrate_node(value, path, issues, upgrade, node_properties)
    return value


def _migrate_node(
    document: dict[str, JsonValue],
    path: str,
    issues: list[ConversionIssue],
    upgrade: _NodeUpgrade,
    node_properties: frozenset[str],
) -> dict[str, JsonValue]:
    node = document.copy()
    prefix = f"{path}." if path else ""
    for key, value in document.items():
        property_path = f"{prefix}{key}"
        if key in node_properties:
            node[key] = _migrate_value(
                value, property_path, issues, upgrade, node_properties
            )
        if (notice := _SHARED_STRING_CONTEXT_CHANGES.get(key)) and _has_string(value):
            _report(issues, property_path, notice)
        elif value is not None and (
            notice := _SHARED_PROPERTY_CONTEXT_CHANGES.get(key)
        ):
            _report(issues, property_path, notice)

    def report(key: str, message: str) -> None:
        _report(issues, f"{prefix}{key}", message)

    upgrade(node, report)
    return node


class _MigratedCodeMetaV4(CodeMetaV4):
    """Keep submitted spellings for validated fields until the caller edits them."""

    _original_fields: dict[str, tuple[str, JsonValue, JsonValue]] = PrivateAttr(
        default_factory=dict
    )

    def remember_original_fields(self, document: dict[str, JsonValue]) -> None:
        parsed = self.to_jsonld()
        for name, original in document.items():
            field = type(self).model_fields.get(name)
            alias = field.alias if field and field.alias else name
            normalized = parsed[alias]
            if alias != name or not _same_json_value(normalized, original):
                self._original_fields[alias] = (name, normalized, original)

    def to_jsonld(self) -> dict[str, JsonValue]:
        # Inferred nested types are model defaults, not submitted assertions.
        document: dict[str, JsonValue] = self.model_dump(
            mode="json", by_alias=True, exclude_unset=True, serialize_as_any=True
        )
        for alias, (name, normalized, original) in self._original_fields.items():
            if alias in document and _same_json_value(document[alias], normalized):
                del document[alias]
                document[name] = deepcopy(original)
        return document


def migrate_codemeta_to_v4(
    source: Mapping[str, object],
    source_version: CodeMetaVersion,
) -> ConversionResult[CodeMetaV4]:
    """Validate both versions and preserve submitted JSON values where possible."""
    if source_version is CodeMetaVersion.V2_0:
        source_model: type[CodeMetaV2] | type[CodeMetaV3] = CodeMetaV2
        upgrade = _upgrade_v2_node_to_v4
        node_properties = _NODE_PROPERTIES | {"creator"}
    elif source_version is CodeMetaVersion.V3_0:
        source_model = CodeMetaV3
        upgrade = _upgrade_v3_node_to_v4
        node_properties = _NODE_PROPERTIES
    else:
        raise KeyError((source_version, CodeMetaVersion.V4_0))
    submitted = dict(source)
    try:
        source_model.model_validate(submitted)
    except ValidationError as exc:
        raise ConversionError(
            f"Invalid CodeMeta {source_version.value} source: {exc}"
        ) from exc

    # Retain submitted values and shape instead of serializing the validation model.
    source_document: dict[str, JsonValue] = to_jsonable_python(submitted, by_alias=True)
    document = source_document.copy()
    for name, field in source_model.model_fields.items():
        alias = field.alias
        if alias and name != alias and name not in {"id", "type"} and name in document:
            document[alias] = document.pop(name)
    if "encoding_format" in document and "encodingFormat" not in document:
        document["encodingFormat"] = document.pop("encoding_format")
    document["@context"] = CODEMETA_V4_CONTEXT
    if "@type" not in document and "type" not in document:
        document["@type"] = "SoftwareSourceCode"
    issues: list[ConversionIssue] = []
    migrated = _migrate_node(document, "", issues, upgrade, node_properties)
    try:
        value = _MigratedCodeMetaV4.model_validate(migrated)
        value.remember_original_fields(migrated)
    except ValidationError as exc:
        raise ConversionError(f"Invalid migrated CodeMeta 4.0 document: {exc}") from exc
    changes = tuple(issues)
    transformations: tuple[Transformation, ...] = ()
    if changes:
        transformations = (
            Transformation(
                source_format=MetadataFormat.CODEMETA.value,
                target_format=MetadataFormat.CODEMETA.value,
                target_version=CodeMetaVersion.V4_0.value,
                issues=changes,
                source_data=source_document,
            ),
        )
    return ConversionResult(value=value, issues=changes, transformations=transformations)
