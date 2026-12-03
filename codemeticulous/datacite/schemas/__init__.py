"""Versioned metadata schemas distributed with codemeticulous."""

import json
from functools import cache
from importlib.resources import files

from jsonschema import Draft201909Validator, FormatChecker
from referencing import Registry


@cache
def datacite_json_validator() -> Draft201909Validator:
    resource = files("codemeticulous.datacite.schemas").joinpath("4.6", "schema.json")
    return Draft201909Validator(
        json.loads(resource.read_text(encoding="utf-8")),
        format_checker=FormatChecker(formats=("uri",)),
        registry=Registry(),
    )
