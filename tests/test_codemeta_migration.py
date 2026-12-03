import importlib
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from codemeticulous import (
    CodeMetaJsonV4,
    CodeMetaVersion,
    MetadataFormat,
    convert,
    serialize,
    validate_document,
)
from codemeticulous.cli import cli
from codemeticulous.codemeta import CodeMetaV3
from codemeticulous.codemeta.migrate import migrate_codemeta_to_v4
from codemeticulous.codemeta.models import (
    CODEMETA_V2_CONTEXT,
    CODEMETA_V2_TAGGED_CONTEXT,
)

CONTEXT_V3 = "https://w3id.org/codemeta/3.0"
CONTEXT_V4 = "https://w3id.org/codemeta/4.0"
FIXTURES = Path(__file__).parent / "data" / "codemeta"


def _reject_canonical_conversion(*args, **kwargs):
    pytest.fail("The direct upgrade reached SoftwareMetadata")


@pytest.mark.parametrize(
    ("version", "context"),
    [(CodeMetaVersion.V2_0, CODEMETA_V2_CONTEXT), (CodeMetaVersion.V3_0, CONTEXT_V3)],
)
def test_migration_reports_tagged_context_changes(
    version: CodeMetaVersion, context: str
) -> None:
    source = {
        "@context": context,
        "@type": "SoftwareSourceCode",
        "name": "Tool",
        "installUrl": "https://example.org/install",
        "review": "https://example.org/review",
        "developmentStatus": "active",
        "contributor": [{"@type": "Person", "name": name} for name in ("Zoe", "Ada")],
        "maintainer": {"@type": "Person", "name": "Ada"},
        "funding": "Grant A",
        "softwareSuggestions": "https://example.org/optional",
    }
    result = migrate_codemeta_to_v4(source, version)
    migrated = result.value.to_jsonld()
    expected = {**source, "@context": CONTEXT_V4}
    legacy = "https://codemeta.github.io/terms/"
    expected[legacy + "funding"] = expected.pop("funding")
    expected[legacy + "softwareSuggestions"] = {
        "@id": expected.pop("softwareSuggestions")
    }
    assert migrated == expected

    notices = {issue.path: issue.message for issue in result.issues}
    assert "installUrl" not in notices
    if version is CodeMetaVersion.V2_0:
        assert "undefined in the 2.0 context" in notices["review"]
        assert "string values as links" in notices["review"]
    else:
        assert "review" not in notices
    assert "no longer interprets it as a link" in notices["developmentStatus"]
    assert "ordered JSON-LD list" in notices["contributor"]
    assert "from the CodeMeta vocabulary to schema.org" in notices["maintainer"]
    for term in ("funding", "softwareSuggestions"):
        assert (
            notices[term]
            == f"kept the original value under legacy property '{legacy}{term}'"
        )
    assert result.transformations[0].issues == result.issues
    assert result.transformations[0].source_data == source


@pytest.mark.parametrize(
    "version_options",
    [(), ("--source-version", "3.0", "--target-version", "4.0")],
)
def test_cli_upgrade_preserves_unchanged_source_properties(
    tmp_path: Path, version_options: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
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
            *version_options,
            "--to",
            "codemeta",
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


@pytest.mark.parametrize(
    ("filename", "legacy_properties"),
    [
        ("artificial-anasazi.json", {}),
        ("chime.json", {}),
        (
            "codemetar.json",
            {
                "softwareSuggestions": "https://codemeta.github.io/terms/softwareSuggestions"
            },
        ),
    ],
)
def test_cli_upgrades_real_codemeta_v3_records(
    tmp_path: Path, filename: str, legacy_properties: dict[str, str]
) -> None:
    source = tmp_path / "codemeta.json"
    source.write_bytes((FIXTURES / "valid" / filename).read_bytes())
    expected = json.loads(source.read_text(encoding="utf-8"))
    assert expected["@context"] == CONTEXT_V3
    expected["@context"] = CONTEXT_V4
    for original, legacy in legacy_properties.items():
        expected[legacy] = expected.pop(original)

    runner = CliRunner()
    upgraded = runner.invoke(cli, ["convert", "--to", "codemeta", str(source)])
    assert upgraded.exit_code == 0, upgraded.output
    assert json.loads(upgraded.stdout) == expected
    for original in legacy_properties:
        assert (
            f"{original}: kept the original value under legacy property"
            in upgraded.stderr
        )

    source.write_text(upgraded.stdout, encoding="utf-8")
    validated = runner.invoke(cli, ["validate", "--version", "4.0", str(source)])
    assert validated.exit_code == 0, validated.output


@pytest.mark.parametrize(
    "filename", ["awkward-array.json", "inveniordm-github-archiver.json"]
)
def test_cli_upgrades_real_codemeta_v2_records(
    tmp_path: Path, filename: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        importlib.import_module("codemeticulous.convert"),
        "_canonicalize",
        _reject_canonical_conversion,
    )
    source = tmp_path / "codemeta.json"
    source.write_bytes((FIXTURES / "legacy" / filename).read_bytes())
    original = source.read_bytes()
    output = tmp_path / "4.0" / "codemeta.json"
    output.parent.mkdir()
    runner = CliRunner()

    validated = runner.invoke(cli, ["validate", str(source)])
    assert validated.exit_code == 1, validated.output
    assert f"/@context: Input should be '{CONTEXT_V3}'" in validated.stderr

    v2 = runner.invoke(cli, ["validate", "--version", "2.0", str(source)])
    assert v2.exit_code == 0, v2.output
    upgraded = runner.invoke(
        cli,
        [
            "convert",
            "--source-version",
            "2.0",
            "--to",
            "codemeta",
            "--output",
            str(output),
            str(source),
        ],
    )
    assert upgraded.exit_code == 0, upgraded.output
    assert source.read_bytes() == original

    expected = json.loads(original)
    expected["@context"] = CONTEXT_V4
    if filename == "awkward-array.json":
        expected["@type"] = "SoftwareSourceCode"
        for identifier in expected["identifier"]:
            identifier["@type"] = "PropertyValue"
        expected["http://schema.org/creator"] = expected.pop("creator")
        assert (
            "mapped archive DOI or SWHID identifier types to PropertyValue"
            in upgraded.stderr
        )
        assert (
            "creator: kept the original value under legacy property" in upgraded.stderr
        )
    else:
        assert "releaseNotes: kept the string value as text" in upgraded.stderr
    assert json.loads(output.read_text(encoding="utf-8")) == expected
    v4 = runner.invoke(cli, ["validate", "--version", "4.0", str(output)])
    assert v4.exit_code == 0, v4.output
    result = convert(
        MetadataFormat.CODEMETA,
        CodeMetaJsonV4(),
        json.loads(original),
        source_version=CodeMetaVersion.V2_0,
    )
    assert result.value.name == expected["name"]
    assert result.transformations[0].source_data == json.loads(original)


@pytest.mark.parametrize(
    ("version", "context"),
    [(CodeMetaVersion.V2_0, CODEMETA_V2_CONTEXT), (CodeMetaVersion.V3_0, CONTEXT_V3)],
)
def test_cli_and_api_emit_the_same_migrated_document(tmp_path, version, context):
    source = {
        "@context": context,
        "@type": "SoftwareSourceCode",
        "name": "Tool",
        "author": {"@id": "https://example.org/collective"},
        "dateCreated": "20240102",
        "description": None,
        "fileFormat": "application/zip",
        "extension": {"value": None},
    }
    path = tmp_path / "codemeta.json"
    path.write_text(json.dumps(source), encoding="utf-8")
    cli_result = CliRunner().invoke(
        cli,
        ["convert", "--source-version", version.value, "--to", "codemeta", str(path)],
    )
    assert cli_result.exit_code == 0, cli_result.output
    target = CodeMetaJsonV4()
    result = convert(MetadataFormat.CODEMETA, target, source, source_version=version)
    artifact = serialize(result.value, target)
    validate_document(artifact, target)
    expected = {**source, "@context": CONTEXT_V4}
    expected["encodingFormat"] = expected.pop("fileFormat")
    assert json.loads(artifact) == json.loads(cli_result.stdout) == expected

    result.value.name = "Edited"
    result.value.date_created = "2025-03-04"
    assert json.loads(serialize(result.value, target)) == {
        **expected,
        "name": "Edited",
        "dateCreated": "2025-03-04",
    }


def test_v2_upgrade_accepts_input_model_field_names() -> None:
    source = {
        "@context": CODEMETA_V2_CONTEXT,
        "name": "Tool",
        "cont_integration": "https://example.org/ci",
        "embargo_date": "2025-01-01",
    }
    result = migrate_codemeta_to_v4(source, CodeMetaVersion.V2_0)
    migrated = result.value.to_jsonld()
    assert migrated["continuousIntegration"] == source["cont_integration"]
    assert migrated["embargoEndDate"] == source["embargo_date"]
    assert "cont_integration" not in migrated
    assert "embargo_date" not in migrated


def test_v2_upgrade_reports_term_renames_and_conflicts(tmp_path: Path) -> None:
    source = tmp_path / "codemeta.json"
    source.write_text(
        json.dumps(
            {
                "@context": CODEMETA_V2_TAGGED_CONTEXT,
                "name": "Tool",
                "contIntegration": "https://example.org/old-ci",
                "continuousIntegration": "https://example.org/current-ci",
                "embargoDate": "2025-01-01",
                "fileFormat": "application/zip",
            }
        ),
        encoding="utf-8",
    )
    runner = CliRunner()
    args = ["convert", "--source-version", "2.0", "--to"]
    upgraded = runner.invoke(cli, [*args, "codemeta", str(source)])
    assert upgraded.exit_code == 0, upgraded.output
    migrated = json.loads(upgraded.stdout)
    assert migrated["embargoEndDate"] == "2025-01-01"
    assert migrated["continuousIntegration"] == "https://example.org/current-ci"
    assert migrated["https://codemeta.github.io/terms/contIntegration"] == {
        "@id": "https://example.org/old-ci"
    }
    assert migrated["encodingFormat"] == "application/zip"
    assert (
        "contIntegration: kept the original value under legacy property"
        in upgraded.stderr
    )
    assert "embargoDate: moved the value to embargoEndDate" in upgraded.stderr

    other_target = runner.invoke(cli, [*args, "cff", str(source)])
    assert other_target.exit_code == 1, other_target.output
    assert "CodeMeta 2.0 input is supported for upgrades to 4.0" in other_target.stderr


@pytest.mark.parametrize(
    ("version", "context", "old", "new", "iri", "original", "replacement", "encoded"),
    [
        (
            CodeMetaVersion.V2_0,
            CODEMETA_V2_CONTEXT,
            "contIntegration",
            "continuousIntegration",
            "https://codemeta.github.io/terms/contIntegration",
            "https://example.org/old-ci",
            "https://example.org/new-ci",
            {"@id": "https://example.org/old-ci"},
        ),
        (
            CodeMetaVersion.V2_0,
            CODEMETA_V2_CONTEXT,
            "embargoDate",
            "embargoEndDate",
            "https://codemeta.github.io/terms/embargoDate",
            "2025-01-01",
            "2025-06-01",
            {"@value": "2025-01-01", "@type": "http://schema.org/Date"},
        ),
        (
            CodeMetaVersion.V3_0,
            CONTEXT_V3,
            "fileFormat",
            "encodingFormat",
            "http://schema.org/fileFormat",
            "application/zip",
            "application/x-tar",
            {"@id": "application/zip"},
        ),
    ],
)
@pytest.mark.parametrize("legacy_key", ["available", "same value", "different value"])
def test_rename_conflicts_keep_existing_values_and_report_loss(
    version: CodeMetaVersion,
    context: str,
    old: str,
    new: str,
    iri: str,
    original: str,
    replacement: str,
    encoded: dict[str, str],
    legacy_key: str,
) -> None:
    source: dict[str, object] = {
        "@context": context,
        "name": "Tool",
        old: original,
        new: replacement,
    }
    occupied = {"@id": "https://example.org/already-present"}
    if legacy_key == "same value":
        source[iri] = encoded
    elif legacy_key == "different value":
        source[iri] = occupied
    submitted = source.copy()

    result = migrate_codemeta_to_v4(source, version)
    migrated = result.value.to_jsonld()

    assert source == submitted
    assert old not in migrated
    assert migrated[new] == replacement
    assert migrated[iri] == (occupied if legacy_key == "different value" else encoded)
    (issue,) = result.issues
    assert issue.path == old
    if legacy_key == "different value":
        assert (
            issue.message
            == f"omitted the original value because it conflicts with {iri!r}"
        )
    else:
        assert issue.message == f"kept the original value under legacy property {iri!r}"
    assert result.transformations[0].source_data == submitted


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
                "@context": CONTEXT_V3,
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
