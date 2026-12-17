"""Offline term checks for compact software records, using tagged CodeMeta contexts."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from codemeticulous.codemeta.models import (
    CODEMETA_V2_CONTEXT,
    CODEMETA_V2_TAGGED_CONTEXT,
)
from codemeticulous.validation import Finding

VERSIONS = ("2.0", "3.0", "3.1", "4.0")
CONTEXTS = {f"https://w3id.org/codemeta/{v}": v for v in VERSIONS}
CONTEXTS.update(dict.fromkeys((CODEMETA_V2_CONTEXT, CODEMETA_V2_TAGGED_CONTEXT), "2.0"))
SCHEMA = "https://schema.org/"


@cache
def _context(version: str) -> dict[str, Any]:
    path = Path(__file__).with_name("contexts") / f"{version}.json"
    return dict(json.loads(path.read_bytes())["@context"])


def _namespace(value: object) -> str | None:
    if isinstance(value, dict):
        if value.get("@prefix") is not True:
            return None
        value = value.get("@id")
    return value if isinstance(value, str) else None


def _iri(key: str, context: dict[str, Any]) -> str:
    definition = context.get(key, key)
    if isinstance(definition, dict):
        definition = definition.get("@id", key)
    if not isinstance(definition, str):
        return key
    prefix, sep, suffix = definition.partition(":")
    namespace = _namespace(context.get(prefix))
    if sep and isinstance(namespace, str):
        definition = namespace + suffix
    elif not sep and not definition.startswith("@"):
        definition = str(context.get("@vocab", "")) + definition
    return definition.replace("http://schema.org/", SCHEMA, 1)


@cache
def _terms(version: str) -> set[str]:
    ctx = _context(version)
    return {_iri(k, ctx) for k in ctx}


def term_findings(
    data: object, fallback: str = "3.0"
) -> tuple[str, str, list[Finding]]:
    """Return effective version, selection reason and source-addressed findings."""
    if fallback not in VERSIONS:
        raise ValueError(f"Unsupported fallback version {fallback}")
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON-LD software record object")
    raw = data.get("@context")
    parts = raw if isinstance(raw, list) else [raw]
    declared = [CONTEXTS[p] for p in parts if isinstance(p, str) and p in CONTEXTS]
    version = declared[-1] if declared else fallback
    findings: list[Finding] = []

    def warn(pointer: str, code: str, message: str) -> None:
        findings.append(
            dict(
                check="codemeta-terms",
                pointer=pointer,
                keyword=code,
                message=message,
                severity="warning",
            )
        )

    def walk(value: object, path: str, inherited: dict[str, Any]) -> None:
        if isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{path}/{index}", inherited)
        if not isinstance(value, dict):
            return
        ctx = inherited.copy()
        if "@context" in value:
            local = value["@context"]
            for part in local if isinstance(local, list) else [local]:
                if isinstance(part, dict):
                    ctx.update(part)
                    if (
                        "codemeta" in part
                        and _namespace(part["codemeta"])
                        != _context(version)["codemeta"]
                    ):
                        warn(
                            path + "/@context",
                            "prefix-binding",
                            f"Expected codemeta prefix {_context(version)['codemeta']}",
                        )
                elif isinstance(part, str) and part in CONTEXTS:
                    ctx.update(_context(CONTEXTS[part]))
                elif isinstance(part, str) and part.rstrip("/") in (
                    "http://schema.org",
                    "https://schema.org",
                ):
                    ctx["@vocab"] = SCHEMA
                else:
                    warn(
                        path + "/@context",
                        "unsupported-context",
                        "Cannot evaluate terms under this context offline.",
                    )
                    return
        for key, child in value.items():
            if key == "@context":
                continue
            pointer = path + "/" + key.replace("~", "~0").replace("/", "~1")
            iri = _iri(key, ctx)
            if not key.startswith("@") and iri not in _terms(version):
                other = [
                    v
                    for v in VERSIONS
                    if v != version
                    and (iri in _terms(v) or (iri == key and key in _context(v)))
                ]
                prefix, sep, _ = key.partition(":")
                if other:
                    warn(
                        pointer,
                        "other-version",
                        f"{iri} occurs in CodeMeta {', '.join(other)}, outside {version}.",
                    )
                elif sep and prefix in ctx and prefix not in ("schema", "codemeta"):
                    warn(
                        pointer,
                        "extension-term",
                        f"{key} uses the declared {prefix} namespace.",
                    )
                else:
                    warn(
                        pointer,
                        "outside-context",
                        f"{iri} is outside the bundled CodeMeta {version} context.",
                    )
            walk(child, pointer, ctx)

    walk(data, "", {} if raw is not None else _context(version))
    return version, "declared" if declared else "fallback", findings
