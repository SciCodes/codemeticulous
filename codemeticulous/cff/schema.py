import json
from functools import cache
from importlib.resources import files

from jsonschema import Draft7Validator, FormatChecker
from referencing import Registry


@cache
def cff_validator() -> Draft7Validator:
    resource = files("codemeticulous.cff").joinpath("schemas", "1.2.0", "schema.json")
    return Draft7Validator(
        json.loads(resource.read_text(encoding="utf-8")),
        format_checker=FormatChecker(formats=("date", "uri")),
        registry=Registry(),
    )
