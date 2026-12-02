"""Migrate a compact CodeMeta document without normalizing its metadata."""

from __future__ import annotations

import json
from collections.abc import Mapping

from pydantic import JsonValue, ValidationError
from pydantic_core import to_jsonable_python

from codemeticulous.codemeta.models import CODEMETA_V4_CONTEXT, CodeMetaV3, CodeMetaV4
from codemeticulous.conversion import (
    ConversionError,
    ConversionIssue,
    ConversionResult,
    Transformation,
)
from codemeticulous.formats import CodeMetaVersion, MetadataFormat

_SCHEMA_V3 = "http://schema.org/"
_CODEMETA_V3_TERMS = "https://codemeta.github.io/terms/"

# These fields can contain JSON-LD nodes. Leave custom extension values opaque.
_NODE_PROPERTIES = {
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
_ROOT_ALIASES = {
    name: field.alias
    for name, field in CodeMetaV3.model_fields.items()
    if field.alias and name != field.alias and name not in {"id", "type"}
}
_LEGACY_PROPERTIES = {
    "encoding": _SCHEMA_V3 + "encoding",
    "position": _SCHEMA_V3 + "position",
    "softwareSuggestions": _CODEMETA_V3_TERMS + "softwareSuggestions",
    "funding": _CODEMETA_V3_TERMS + "funding",
}
_STRING_CONTEXT_CHANGES = {
    **dict.fromkeys(
        (
            "applicationCategory",
            "applicationSubCategory",
            "codeRepository",
            "identifier",
            "installUrl",
            "memoryRequirements",
            "review",
            "softwareRequirements",
            "storageRequirements",
            "url",
        ),
        "kept the string value as text under the 4.0 context, which no longer interprets it as a link",
    ),
    "isPartOf": "kept the string value, which the 4.0 context interprets as a link",
    "startDate": "kept the string value, which the 4.0 context types as a date",
    "endDate": "kept the string value, which the 4.0 context types as a date",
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


def _same_json_value(left: JsonValue, right: JsonValue) -> bool:
    # Python equality considers both booleans and numbers equal to 0 or 1.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _keep_legacy(
    node: dict[str, JsonValue],
    key: str,
    value: JsonValue,
    path: str,
    issues: list[ConversionIssue],
) -> None:
    if key not in node or _same_json_value(node[key], value):
        node[key] = value
        _report(issues, path, f"kept the original value under legacy property {key!r}")
    else:
        _report(
            issues,
            path,
            f"omitted the original value because it conflicts with {key!r}",
        )


def _migrate_value(
    value: JsonValue, path: str, issues: list[ConversionIssue]
) -> JsonValue:
    if isinstance(value, list):
        return [
            _migrate_value(item, f"{path}[{index}]", issues)
            for index, item in enumerate(value)
        ]
    if isinstance(value, dict):
        if "@context" in value:
            _report(
                issues, path, "kept the nested JSON-LD context and its values unchanged"
            )
        elif "@value" not in value:
            return _migrate_node(value, path, issues)
    return value


def _migrate_node(
    document: dict[str, JsonValue], path: str, issues: list[ConversionIssue]
) -> dict[str, JsonValue]:
    node = document.copy()
    prefix = f"{path}." if path else ""
    for key, value in document.items():
        property_path = f"{prefix}{key}"
        if key in _NODE_PROPERTIES:
            node[key] = _migrate_value(value, property_path, issues)
        if (context_change := _STRING_CONTEXT_CHANGES.get(key)) and _has_string(value):
            _report(issues, property_path, context_change)

    if "fileFormat" in node:
        value = node.pop("fileFormat")
        if "encodingFormat" not in node or _same_json_value(
            node["encodingFormat"], value
        ):
            node["encodingFormat"] = value
            if _has_string(value):
                _report(
                    issues,
                    f"{prefix}fileFormat",
                    "moved the value to encodingFormat, which reads strings as text in the 4.0 context",
                )
        else:
            _keep_legacy(
                node,
                _SCHEMA_V3 + "fileFormat",
                _explicit_links(value),
                f"{prefix}fileFormat",
                issues,
            )
    for name, legacy_key in _LEGACY_PROPERTIES.items():
        if name in node:
            value = node.pop(name)
            if name == "softwareSuggestions":
                value = _explicit_links(value)
            _keep_legacy(node, legacy_key, value, f"{prefix}{name}", issues)
    return node


def migrate_codemeta_v3_to_v4(
    source: Mapping[str, object],
) -> tuple[ConversionResult[CodeMetaV4], dict[str, JsonValue]]:
    """Validate both versions and preserve submitted JSON values where possible."""
    submitted = dict(source)
    try:
        CodeMetaV3.model_validate(submitted)
    except ValidationError as exc:
        raise ConversionError(f"Invalid CodeMeta 3.0 source: {exc}") from exc

    # Retain submitted values and shape instead of serializing the validation model.
    source_document: dict[str, JsonValue] = to_jsonable_python(submitted, by_alias=True)
    document = source_document.copy()
    for name, alias in _ROOT_ALIASES.items():
        if name in document:
            document[alias] = document.pop(name)
    if "encoding_format" in document and "encodingFormat" not in document:
        document["encodingFormat"] = document.pop("encoding_format")
    document["@context"] = CODEMETA_V4_CONTEXT
    if "@type" not in document and "type" not in document:
        document["@type"] = "SoftwareSourceCode"
    issues: list[ConversionIssue] = []
    migrated = _migrate_node(document, "", issues)
    try:
        value = CodeMetaV4.model_validate(migrated)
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
    return (
        ConversionResult(value=value, issues=changes, transformations=transformations),
        migrated,
    )
