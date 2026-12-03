from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Never, NotRequired, TypedDict

import yaml
from jsonschema import (
    Draft7Validator,
    Draft201909Validator,
    Draft202012Validator,
    FormatChecker,
)
from jsonschema.exceptions import SchemaError, ValidationError as SchemaValidationError
from pydantic import BaseModel, ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012, Schema

from codemeticulous.datacite.xml import validate_datacite_xml
from codemeticulous.targets import Cff, DataCiteJson, DataCiteXml, ModelT, Target

if TYPE_CHECKING:
    from referencing._core import Resolver


DIALECT = "https://json-schema.org/draft/2020-12/schema"
PROFILE_FORMATS = ("date", "email", "ipv4", "ipv6", "regex", "uuid")


class Finding(TypedDict):
    check: str
    pointer: str
    message: str
    keyword: NotRequired[str]
    details: NotRequired[list[Finding]]


def _reject_json_constant(value: str) -> Never:
    raise ValueError(f"{value} is not a valid JSON constant")


def load_json(path: Path, *, allow_yaml: bool = False) -> object:
    document = path.read_text(encoding="utf-8-sig")
    try:
        return json.loads(document, parse_constant=_reject_json_constant)
    except json.JSONDecodeError:
        if not allow_yaml:
            raise
    return yaml.safe_load(document)


def _check_references(
    resource: Resource[Schema], resolver: Resolver[Schema], seen: set[int]
) -> None:
    schema = resource.contents
    if isinstance(schema, bool) or id(schema) in seen:
        return
    seen.add(id(schema))
    if schema.get("$schema", DIALECT) not in (DIALECT, f"{DIALECT}#"):
        raise ValueError("expected JSON Schema Draft 2020-12")
    for keyword in ("$ref", "$dynamicRef"):
        if keyword in schema:
            reference = schema[keyword]
            if reference and not reference.startswith("#"):
                raise ValueError(f"{keyword} must be internal: {reference!r}")
            resolved = resolver.lookup(reference)
            if not isinstance(resolved.contents, (dict, bool)):
                raise ValueError(f"{keyword} does not point to a schema: {reference!r}")
            if id(resolved.contents) not in seen:
                Draft202012Validator.check_schema(resolved.contents)
                _check_references(
                    DRAFT202012.create_resource(resolved.contents),
                    resolved.resolver,
                    seen,
                )
    for child in resource.subresources():
        _check_references(child, resolver.in_subresource(child), seen)


def load_profile(path: Path) -> tuple[str, Draft202012Validator]:
    schema = load_json(path)
    if not isinstance(schema, (dict, bool)):
        raise SchemaError("A JSON Schema must be an object or a boolean")
    Draft202012Validator.check_schema(schema)
    registry = Registry()
    resource = DRAFT202012.create_resource(schema)
    _check_references(resource, registry.resolver_with_root(resource), set())
    title = schema.get("title") if isinstance(schema, dict) else None
    return title or path.name, Draft202012Validator(
        schema,
        registry=registry,
        format_checker=FormatChecker(formats=PROFILE_FORMATS),
    )


def _pointer(path: Iterable[str | int]) -> str:
    return "".join(
        "/" + str(part).replace("~", "~0").replace("/", "~1") for part in path
    )


def schema_finding(
    error: SchemaValidationError, check: str = "community-schema"
) -> Finding:
    finding: Finding = {
        "check": check,
        "pointer": _pointer(error.absolute_path),
        "message": error.message,
    }
    if isinstance(error.validator, str):
        finding["keyword"] = error.validator
    if error.context:
        finding["details"] = [schema_finding(child, check) for child in error.context]
    return finding


def _submitted_path(data: object, location: tuple[str | int, ...]) -> list[str | int]:
    """Resolve the part of a model error location present in the input."""
    path: list[str | int] = []
    for part in location:
        if isinstance(data, dict) and part in data:
            data = data[part]
        elif isinstance(data, list) and isinstance(part, int) and 0 <= part < len(data):
            data = data[part]
        else:
            break
        path.append(part)
    return path


def model_findings(model: type[BaseModel], data: object) -> list[Finding]:
    try:
        model.model_validate(data)
    except ValidationError as exc:
        findings: list[Finding] = []
        for error in exc.errors(include_url=False, include_input=False):
            location = error["loc"]
            message = error["msg"]
            if error["type"] == "missing" and location:
                message = f"Missing required field {location[-1]!r}"
            findings.append(
                {
                    "check": "input-model",
                    "pointer": _pointer(_submitted_path(data, location)),
                    "keyword": error["type"],
                    "message": message,
                }
            )
        return findings
    return []


class _CffLoader(yaml.SafeLoader):
    """Keep YAML timestamps as strings for the CFF JSON Schema."""


_CffLoader.add_constructor(
    "tag:yaml.org,2002:timestamp",
    yaml.SafeLoader.yaml_constructors["tag:yaml.org,2002:str"],
)


def load_cff_document(document: str | bytes | Mapping[str, object]) -> object:
    if isinstance(document, Mapping):
        # Mappings from safe_load may already contain Python dates, even in references.
        document = yaml.safe_dump(dict(document))
    return yaml.load(document, Loader=_CffLoader)


@cache
def cff_validator() -> Draft7Validator:
    resource = files("codemeticulous.cff").joinpath("schemas", "1.2.0", "schema.json")
    return Draft7Validator(
        json.loads(resource.read_text(encoding="utf-8")),
        format_checker=FormatChecker(formats=("date", "uri")),
        registry=Registry(),
    )


@cache
def datacite_json_validator() -> Draft201909Validator:
    resource = files("codemeticulous.datacite.schemas").joinpath("4.6", "schema.json")
    return Draft201909Validator(
        json.loads(resource.read_text(encoding="utf-8")),
        format_checker=FormatChecker(formats=("uri",)),
        registry=Registry(),
    )


def validate_document(
    document: str | bytes | Mapping[str, object], target: Target[ModelT]
) -> None:
    if not isinstance(target, Target):
        raise ValueError("target must be a Target")
    if isinstance(target, DataCiteXml):
        if isinstance(document, Mapping):
            raise ValueError("DataCite validation expects an XML document")
        validate_datacite_xml(document, target.version)
        return

    try:
        if isinstance(target, Cff):
            cff_validator().validate(load_cff_document(document))
            return
        if isinstance(document, Mapping):
            data = dict(document)
        else:
            data = json.loads(document, parse_constant=_reject_json_constant)
        if isinstance(target, DataCiteJson):
            datacite_json_validator().validate(data)
        else:
            target.model.model_validate(data)
    except SchemaValidationError as exc:
        path = _pointer(exc.absolute_path) or "(root)"
        raise ValueError(
            f"Invalid {target.name} {target.version.value} document at {path}: {exc.message}"
        ) from exc
    except (
        json.JSONDecodeError,
        yaml.YAMLError,
        ValidationError,
        TypeError,
        RecursionError,
    ) as exc:
        raise ValueError(
            f"Invalid {target.name} {target.version.value} document: {exc}"
        ) from exc


def validate_file(path: str | Path, target: Target[ModelT]) -> None:
    try:
        document = Path(path).read_bytes()
    except OSError as exc:
        raise ValueError(f"Failed to load file: {path}. {exc}") from exc
    validate_document(document, target)
