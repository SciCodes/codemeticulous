from __future__ import annotations

import re
from typing import Literal

from packaging.licenses import InvalidLicenseExpression, canonicalize_license_expression


def parse_license_expression(
    statement: str | None,
) -> tuple[Literal["OR", "AND"] | None, list[str]] | None:
    """Keep SPDX exceptions attached to their licenses and flag mixed operators."""
    if not statement:
        return None
    try:
        expression = canonicalize_license_expression(statement)
    except InvalidLicenseExpression:
        return None
    terms = expression.replace("(", "").replace(")", "")
    operators = set(terms.split()) & {"AND", "OR"}
    licenses = re.split(r" (?:AND|OR) ", terms)
    if operators == {"OR"}:
        return "OR", licenses
    if operators == {"AND"}:
        return "AND", licenses
    return None, licenses
