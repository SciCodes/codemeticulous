import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from codemeticulous.cli import cli

CODEFAIR_SCHEMA = Path(__file__).parent / "data/profiles/codefair/codemeta-schema.json"


def write_json(path: Path, document: object) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def run_profile(schema: Path, *files: Path, extra: tuple[str, ...] = ()):
    return CliRunner().invoke(
        cli,
        [
            "validate",
            "--format",
            "codemeta",
            "--schema",
            str(schema),
            "--report",
            "jsonl",
            *extra,
            *(str(path) for path in files),
        ],
    )


def test_codefair_profile_validates_a_mixed_batch(tmp_path: Path) -> None:
    common = {
        "@context": "https://w3id.org/codemeta/3.0",
        "name": "Tool",
        "description": "Software for data analysis",
    }
    canonical = write_json(
        tmp_path / "canonical.json",
        {**common, "author": [{"@type": "Person", "name": "Ada"}]},
    )
    invalid_date = write_json(
        tmp_path / "invalid-date.json",
        {
            **common,
            "author": [
                {
                    "type": "Role",
                    "roleName": "Maintainer",
                    "schema:author": "https://example.org/ada",
                    "startDate": "soon",
                }
            ],
        },
    )
    malformed = tmp_path / "malformed.json"
    malformed.write_text("{", encoding="utf-8")
    missing = tmp_path / "missing.json"
    valid = write_json(
        tmp_path / "valid.json",
        {
            **common,
            "author": [
                {
                    "type": "Person",
                    "givenName": "Ada",
                    "@id": "https://example.org/ada",
                }
            ],
        },
    )

    files = (canonical, invalid_date, malformed, missing, valid)
    result = run_profile(CODEFAIR_SCHEMA, *files)

    assert result.exit_code == 1
    assert result.stderr == ""
    records = [json.loads(line) for line in result.stdout.splitlines()]
    assert [record["file"] for record in records] == list(map(str, files))
    assert [record["result"] for record in records] == ["fail"] * 4 + ["pass"]
    assert all(record["profile"] == "Codemeta.json Schema" for record in records)
    (author_error,) = records[0]["findings"]
    assert author_error["check"] == "community-schema"
    assert author_error["pointer"] == "/author/0"
    assert author_error["keyword"] == "oneOf"
    assert any("'givenName'" in detail["message"] for detail in author_error["details"])
    (date_error,) = records[1]["findings"]
    assert any(
        detail["keyword"] == "format" and detail["pointer"] == "/author/0/startDate"
        for detail in date_error["details"]
    )
    assert records[2]["findings"][0]["check"] == "input"
    assert records[3]["findings"][0]["check"] == "input"
    assert records[4]["findings"] == []
    assert run_profile(CODEFAIR_SCHEMA, valid).exit_code == 0


def test_profile_checks_submitted_json_and_optionally_the_input_model(
    tmp_path: Path,
) -> None:
    schema = write_json(
        tmp_path / "profile.json",
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "required": ["@context"],
            "properties": {
                "@context": {"$ref": "#/$defs/context"},
                "community/~note": {"type": "string"},
            },
            "$defs": {"context": {"const": "https://w3id.org/codemeta/4.0"}},
        },
    )
    missing_context = write_json(tmp_path / "missing-context.json", {"name": "Tool"})
    v4 = write_json(
        tmp_path / "v4.json",
        {"@context": "https://w3id.org/codemeta/4.0", "name": "Tool"},
    )
    wrong_type = write_json(
        tmp_path / "wrong-type.json",
        {"@context": "https://w3id.org/codemeta/4.0", "community/~note": 5},
    )

    result = run_profile(schema, missing_context, wrong_type, v4)
    assert result.exit_code == 1
    missing, wrong, valid = map(json.loads, result.stdout.splitlines())
    assert missing["profile"] == "profile.json"
    assert missing["findings"][0]["pointer"] == ""
    assert missing["findings"][0]["keyword"] == "required"
    assert wrong["findings"][0]["pointer"] == "/community~1~0note"
    assert valid["result"] == "pass"

    combined = run_profile(schema, missing_context, v4, extra=("--check-input-model",))
    assert combined.exit_code == 1
    missing, version_mismatch = map(json.loads, combined.stdout.splitlines())
    assert [item["check"] for item in missing["findings"]] == ["community-schema"]
    assert [item["check"] for item in version_mismatch["findings"]] == ["input-model"]
    assert version_mismatch["findings"][0]["pointer"] == "/@context"

    explicit_v3 = run_profile(schema, v4, extra=("--version", "3.0"))
    assert explicit_v3.exit_code == 1, explicit_v3.output
    (finding,) = json.loads(explicit_v3.stdout)["findings"]
    assert finding["check"] == "input-model"
    assert finding["pointer"] == "/@context"

    explicit_v4 = run_profile(schema, v4, extra=("--version", "4.0"))
    assert explicit_v4.exit_code == 0, explicit_v4.output
    assert json.loads(explicit_v4.stdout)["result"] == "pass"


def test_boolean_schema_omits_the_missing_keyword_in_reports(tmp_path: Path) -> None:
    schema = write_json(tmp_path / "profile.json", False)
    document = write_json(tmp_path / "codemeta.json", {})
    result = run_profile(schema, document, extra=("--summary",))

    assert result.exit_code == 1
    file_report, summary = map(json.loads, result.stdout.splitlines())
    assert "keyword" not in file_report["findings"][0]
    assert summary["top_findings"] == [{"check": "community-schema", "files": 1}]


@pytest.mark.parametrize(
    "schema_document, message",
    [
        ({"type": 12}, "is not valid under any of the given schemas"),
        ({"$schema": "http://json-schema.org/draft-07/schema#"}, "Draft 2020-12"),
        ({"$ref": "https://example.org/schema.json"}, "must be internal"),
        ({"$ref": "#/$defs/missing"}, "$defs/missing"),
        ({"$ref": "#/default", "default": {"type": 12}}, "is not valid"),
    ],
)
def test_invalid_profile_is_a_configuration_error(
    tmp_path: Path, schema_document: object, message: str
) -> None:
    schema = write_json(tmp_path / "profile.json", schema_document)
    result = run_profile(schema, tmp_path / "unreadable.json")

    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.count("Invalid schema") == 1
    assert message in result.stderr
