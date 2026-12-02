import importlib
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from codemeticulous import CodeMetaJsonV4, CodeMetaVersion, MetadataFormat, convert
from codemeticulous.cli import cli
from codemeticulous.codemeta import CodeMetaV3

CONTEXT_V3 = "https://w3id.org/codemeta/3.0"
CONTEXT_V4 = "https://w3id.org/codemeta/4.0"


def _reject_canonical_conversion(*args, **kwargs):
    pytest.fail("The direct upgrade reached SoftwareMetadata")


@pytest.mark.parametrize("source_options", [[], ["--source-version", "3.0"]])
def test_cli_upgrade_preserves_unchanged_source_properties(
    tmp_path: Path, source_options: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        importlib.import_module("codemeticulous.convert"),
        "_canonicalize",
        _reject_canonical_conversion,
    )
    source = {
        "@context": CONTEXT_V3,
        "@type": "SoftwareSourceCode",
        "@id": "https://example.org/record",
        "name": "Tool",
        "readme": "https://example.org/readme",
        "issueTracker": "https://example.org/issues",
        "continuousIntegration": [
            "https://example.org/ci",
            "https://example.org/checks",
        ],
        "programmingLanguage": {"name": "Python", "url": "https://www.python.org/"},
        "author": {"@type": "Person", "@id": "https://example.org/ada", "name": "Ada"},
        "dateCreated": "20240102",
        "description": None,
        "keywords": [],
        "fileFormat": "application/zip",
        "https://example.org/vocabulary/custom": {
            "fileFormat": "keep this",
            "value": [0, False, None],
        },
    }
    input_file = tmp_path / "codemeta.json"
    submitted = json.dumps(source)
    input_file.write_text(submitted, encoding="utf-8")
    output = tmp_path / "codemeta-4.json"
    runner = CliRunner()
    migrated = runner.invoke(
        cli,
        [
            "convert",
            *source_options,
            "--to",
            "codemeta",
            "--target-version",
            "4.0",
            "-o",
            str(output),
            str(input_file),
        ],
    )
    assert migrated.exit_code == 0, migrated.output
    expected = {
        **source,
        "@context": CONTEXT_V4,
        "encodingFormat": source["fileFormat"],
    }
    del expected["fileFormat"]
    assert json.loads(output.read_text(encoding="utf-8")) == expected
    assert input_file.read_text(encoding="utf-8") == submitted
    validated = runner.invoke(
        cli, ["validate", "--format", "codemeta", "--version", "4.0", str(output)]
    )
    assert validated.exit_code == 0, validated.output


@pytest.mark.parametrize("typed_input", [False, True])
def test_python_upgrade_uses_the_direct_path(
    typed_input: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        importlib.import_module("codemeticulous.convert"),
        "_canonicalize",
        _reject_canonical_conversion,
    )
    source = {
        "@context": CONTEXT_V3,
        "@id": "https://example.org/record",
        "name": "Tool",
        "readme": "https://example.org/readme",
        "fileFormat": "application/zip",
    }
    submitted = CodeMetaV3.model_validate(source) if typed_input else source
    result = convert(
        MetadataFormat.CODEMETA,
        CodeMetaJsonV4(),
        submitted,
        source_version=CodeMetaVersion.V3_0,
    )
    assert result.value.id == source["@id"]
    assert result.value.readme == source["readme"]
    assert result.value.encoding_format == source["fileFormat"]
    assert result.transformations[0].target_version == "4.0"
    assert result.transformations[0].source_data == source


def test_cli_migration_reports_context_changes_and_legacy_conflicts(
    tmp_path: Path,
) -> None:
    source = tmp_path / "codemeta.json"
    source.write_text(
        json.dumps(
            {
                "name": "Tool",
                "url": "https://example.org/tool",
                "fileFormat": ["application/zip"],
                "encodingFormat": "application/x-tar",
                "funding": "Example grant",
                "softwareSuggestions": "https://example.org/optional",
                "position": 1,
                "http://schema.org/position": True,
                "author": {
                    "@type": "Role",
                    "author": {"@type": "Person", "name": "Ada", "position": 1},
                    "startDate": "2024-01-01",
                },
                "hasPart": [
                    {
                        "@context": CONTEXT_V3,
                        "@type": "SoftwareSourceCode",
                        "fileFormat": "text/plain",
                        "name": "Scoped part",
                    },
                    {
                        "@type": "SoftwareSourceCode",
                        "fileFormat": "text/plain",
                        "name": "Part",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    result = CliRunner().invoke(
        cli, ["convert", "--to", "codemeta", "--target-version", "4.0", str(source)]
    )
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["@type"] == "SoftwareSourceCode"
    assert document["encodingFormat"] == "application/x-tar"
    assert document["http://schema.org/fileFormat"] == [{"@id": "application/zip"}]
    assert document["https://codemeta.github.io/terms/funding"] == "Example grant"
    assert document["https://codemeta.github.io/terms/softwareSuggestions"] == {
        "@id": "https://example.org/optional"
    }
    assert document["http://schema.org/position"] is True
    assert document["author"]["author"]["http://schema.org/position"] == 1
    scoped_part, part = document["hasPart"]
    assert scoped_part["@context"] == CONTEXT_V3
    assert scoped_part["fileFormat"] == "text/plain"
    assert part == {
        "@type": "SoftwareSourceCode",
        "encodingFormat": "text/plain",
        "name": "Part",
    }
    assert "fileFormat: kept the original value under legacy property" in result.stderr
    assert "position: omitted the original value because it conflicts" in result.stderr
    assert "url: kept the string value as text" in result.stderr
    assert "author.startDate: kept the string value" in result.stderr
    assert "hasPart[0]: kept the nested JSON-LD context" in result.stderr
    assert "hasPart[1].fileFormat: moved the value to encodingFormat" in result.stderr


def test_cli_migration_rejects_an_invalid_target_without_writing_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        importlib.import_module("codemeticulous.convert"),
        "_canonicalize",
        _reject_canonical_conversion,
    )
    source = tmp_path / "codemeta.json"
    source.write_text(
        json.dumps({"name": "Tool", "encodingFormat": {"not": "a media type"}}),
        encoding="utf-8",
    )
    output = tmp_path / "codemeta-4.json"
    result = CliRunner().invoke(
        cli,
        [
            "convert",
            "--to",
            "codemeta",
            "--target-version",
            "4.0",
            "-o",
            str(output),
            str(source),
        ],
    )
    assert result.exit_code == 1, result.output
    assert "Invalid migrated CodeMeta 4.0 document" in result.stderr
    assert not output.exists()
