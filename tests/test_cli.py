import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

import codemeticulous.skills as skills
from codemeticulous import (
    Cff,
    ConversionError,
    CodeMetaVersion,
    DataCiteJson,
    MetadataFormat,
    convert,
    serialize,
    validate_collection,
    validate_document,
    validate_file,
)
from codemeticulous.cli import cli
from codemeticulous.datacite.xml import DATACITE_NAMESPACE, XSI_NAMESPACE


def test_cli_convert_prints_document_and_loss_diagnostics() -> None:
    runner = CliRunner()
    with runner.isolated_filesystem():
        with open("input.json", "w", encoding="utf-8") as file:
            json.dump(
                {"@type": "SoftwareSourceCode", "name": "Tool", "author": "Unknown"},
                file,
            )

        result = runner.invoke(
            cli,
            [
                "convert",
                "--from",
                "codemeta",
                "--to",
                "software-metadata",
                "--version",
                "1",
                "input.json",
            ],
        )

    assert result.exit_code == 0
    assert json.loads(result.stdout)["title"] == "Tool"
    assert "author[0]:" in result.stderr
    assert "author[0]:" not in result.stdout


def test_cff_conversion_rejects_schema_invalid_output(tmp_path: Path) -> None:
    record = {
        "name": "Tool",
        "author": {"@type": "Person", "name": "Ada"},
        "keywords": ["hydrology", "hydrology"],
    }
    with pytest.raises(ConversionError, match=r"keywords.*non-unique"):
        convert(MetadataFormat.CODEMETA, Cff(), record)
    source = tmp_path / "codemeta.json"
    source.write_text(json.dumps(record), encoding="utf-8")
    destination = tmp_path / "CITATION.cff"
    result = CliRunner().invoke(
        cli, ["convert", "--to", "cff", "-o", str(destination), str(source)]
    )
    assert result.exit_code == 1
    assert "keywords" in result.stderr
    assert not destination.exists()


def test_default_and_versioned_cff_preserve_date_like_text(tmp_path: Path) -> None:
    source = tmp_path / "codemeta.json"
    source.write_text(
        json.dumps(
            {
                "name": "20240101",
                "version": "20240101",
                "datePublished": "2024-01-02",
                "author": {"@type": "Person", "name": "Ada"},
            }
        ),
        encoding="utf-8",
    )
    args = ["convert", "--to", "cff", str(source)]
    runner = CliRunner()
    default = runner.invoke(cli, args)
    explicit = runner.invoke(cli, [*args, "--version", "1.2.0"])
    assert default.exit_code == explicit.exit_code == 0
    assert default.stdout == explicit.stdout
    artifact = yaml.safe_load(default.stdout)
    assert artifact["title"] == artifact["version"] == "20240101"
    assert artifact["date-released"] == "2024-01-02"
    validate_document(default.stdout, Cff())


def test_cli_codemeta_aliases_share_the_same_default(tmp_path: Path) -> None:
    source = tmp_path / "input.json"
    source.write_text('{"name":"Tool","@type":"SoftwareSourceCode"}', encoding="utf-8")
    runner = CliRunner()
    default = runner.invoke(
        cli, ["convert", "-f", "codemeta", "-t", "codemeta", str(source)]
    )
    assert default.exit_code == 0, default.output
    assert json.loads(default.stdout)["@context"] == "https://w3id.org/codemeta/4.0"
    for source_name, target_name in (
        ("codemeta", "codemeta.json"),
        ("codemeta.json", "codemeta"),
        ("codemeta.json", "codemeta.json"),
    ):
        args = ["convert", "--from", source_name, "--to", target_name, str(source)]
        unversioned = runner.invoke(cli, args)
        assert unversioned.exit_code == 0, unversioned.output
        assert unversioned.stdout == default.stdout
        versioned = runner.invoke(cli, [*args, "--target-version", "3.0"])
        assert versioned.exit_code == 0, versioned.output
        payload = json.loads(versioned.stdout)
        assert payload["name"] == "Tool"
        assert payload["@context"] == "https://w3id.org/codemeta/3.0"


@pytest.mark.parametrize(
    (
        "options",
        "source_data",
        "source_format",
        "source_version",
        "target_format",
        "target_version",
    ),
    [
        (
            ["--to", "codemeta"],
            {"name": "Tool"},
            "codemeta.json",
            "3.0",
            "codemeta.json",
            "4.0",
        ),
        (
            [
                "--from",
                "software-metadata",
                "--allow-unprovenanced",
                "--to",
                "software-metadata",
                "--version",
                "1",
            ],
            {"title": "Tool"},
            "software-metadata",
            "1",
            "software-metadata",
            "1",
        ),
    ],
)
def test_direct_report_records_lossless_conversion(
    tmp_path,
    options,
    source_data,
    source_format,
    source_version,
    target_format,
    target_version,
):
    source = tmp_path / "codemeta.json"
    source.write_text(json.dumps(source_data))
    report = tmp_path / "conversion-report.json"
    result = CliRunner().invoke(
        cli, ["convert", *options, "--conversion-report", str(report), str(source)]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)
    assert json.loads(report.read_text()) == {
        "source_format": source_format,
        "source_version": source_version,
        "target_format": target_format,
        "target_version": target_version,
        "transformations": [],
    }


def test_direct_report_preserves_lossy_steps(tmp_path):
    source = tmp_path / "codemeta.json"
    data = {
        "@context": "https://w3id.org/codemeta/4.0",
        "name": "Tool",
        "author": {"@type": "Person", "name": "Ada"},
        "issueTracker": "https://example.org/issues",
        "readme": "https://example.org/readme",
    }
    source.write_text(json.dumps(data))
    report = tmp_path / "report.json"
    output = tmp_path / "CITATION.cff"
    args = [
        "convert",
        "--source-version",
        "4.0",
        "--to",
        "cff",
        "--conversion-report",
        str(report),
        "--output",
        str(output),
        str(source),
    ]
    runner = CliRunner()
    converted = runner.invoke(cli, args)
    assert converted.exit_code == 0, converted.output
    payload = json.loads(report.read_text())
    assert (
        payload["source_version"],
        payload["target_format"],
        payload["target_version"],
    ) == ("4.0", "cff", "1.2.0")
    imported, exported = payload["transformations"]
    assert imported["source_data"] == data
    assert exported["source_data"]["issue_tracker"] == data["issueTracker"]
    assert any(issue["path"] == "issue_tracker" for issue in exported["issues"])
    assert runner.invoke(cli, ["validate", str(output)]).exit_code == 0
    report.write_text("existing report")
    assert runner.invoke(cli, args).exit_code == 1
    assert report.read_text() == "existing report"


def test_direct_report_rolls_back_on_failed_export(tmp_path):
    source = tmp_path / "codemeta.json"
    source.write_text('{"name":"Tool"}')
    report = tmp_path / "report.json"
    args = [
        "convert",
        "--to",
        "codemeta",
        "--conversion-report",
        str(report),
        str(source),
    ]
    runner = CliRunner()
    assert runner.invoke(cli, [*args, "--output", str(report)]).exit_code == 2
    assert (
        runner.invoke(
            cli, [*args, "--output", str(tmp_path / "missing" / "out.json")]
        ).exit_code
        == 1
    )
    assert not report.exists()
    collected = runner.invoke(cli, [*args, "--from", "collected-software-metadata"])
    assert collected.exit_code == 2
    assert "--provenance-output" in collected.stderr


def test_cli_converts_and_validates_conventional_citation_paths(tmp_path: Path) -> None:
    source = tmp_path / "codemeta.json"
    output = tmp_path / "CITATION.cff"
    source.write_text(
        '{"name":"Tool","author":{"@type":"Person","name":"Ada"}}',
        encoding="utf-8",
    )
    runner = CliRunner()
    missing_target = runner.invoke(
        cli, ["convert", "--output", str(output), str(source)]
    )
    assert missing_target.exit_code == 2
    assert "--to" in missing_target.stderr
    assert not output.exists()

    converted = runner.invoke(
        cli, ["convert", "--to", "cff", "--output", str(output), str(source)]
    )
    assert converted.exit_code == 0, converted.output
    assert yaml.safe_load(output.read_text(encoding="utf-8"))["title"] == "Tool"
    validated = runner.invoke(cli, ["validate", str(output)])
    assert validated.exit_code == 0, validated.output


@pytest.mark.parametrize(
    "args, override",
    [(["validate"], "--format"), (["convert", "--to", "codemeta"], "--from")],
)
@pytest.mark.parametrize("filename", ["metadata", "CODEMETA.JSON", "datacite.xml"])
def test_cli_explicit_format_overrides_the_input_filename(
    tmp_path: Path, args: list[str], override: str, filename: str
) -> None:
    source = tmp_path / filename
    source.write_text('{"name":"Tool"}', encoding="utf-8")
    runner = CliRunner()
    inferred = runner.invoke(cli, [*args, str(source)])
    assert inferred.exit_code == 2, inferred.output
    if filename != "datacite.xml":
        assert f"Specify {override}" in inferred.stderr
    elif override == "--from":
        assert "datacite.xml is supported for validation only" in inferred.stderr
    else:
        assert "--version is required for datacite.xml" in inferred.stderr

    selected = runner.invoke(cli, [*args, override, "codemeta", str(source)])
    assert selected.exit_code == 0, selected.output


def test_cli_explicit_format_still_accepts_legacy_yaml(tmp_path: Path) -> None:
    source = tmp_path / "metadata.yaml"
    source.write_text("name: Tool\n", encoding="utf-8")
    runner = CliRunner()
    validated = runner.invoke(cli, ["validate", "--format", "codemeta", str(source)])
    assert validated.exit_code == 0, validated.output
    converted = runner.invoke(
        cli, ["convert", "--from", "codemeta", "--to", "codemeta", str(source)]
    )
    assert converted.exit_code == 0, converted.output
    assert json.loads(converted.stdout)["name"] == "Tool"


def test_cli_infers_one_format_per_validation_invocation(tmp_path: Path) -> None:
    source = tmp_path / "codemeta.json"
    source.write_text('{"name":"Tool"}', encoding="utf-8")
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    other = other_dir / "codemeta.json"
    other.write_text('{"name":"Other tool"}', encoding="utf-8")
    runner = CliRunner()
    args = ["validate", str(source), str(other)]
    same_format = runner.invoke(cli, args)
    assert same_format.exit_code == 0, same_format.output

    mixed_formats = runner.invoke(cli, [*args, str(tmp_path / "CITATION.cff")])
    assert mixed_formats.exit_code == 2, mixed_formats.output
    assert "different inferred formats" in mixed_formats.stderr
    assert mixed_formats.stdout == ""


def test_cli_selects_codemeta_source_and_target_versions_independently(
    tmp_path: Path,
) -> None:
    source = tmp_path / "codemeta.json"
    source.write_text(
        json.dumps(
            {
                "@context": "https://w3id.org/codemeta/4.0",
                "name": "Tool",
                "encodingFormat": ["application/zip", "text/plain"],
                "funding": {"@type": "Grant", "name": "Example grant"},
                "citation": [
                    "Ada Lee. A paper about tools. 2024.",
                    "https://doi.org/10.1234/linked",
                    "10.1234/bare",
                ],
            }
        ),
        encoding="utf-8",
    )
    runner = CliRunner()
    args = ["convert", "--to", "codemeta", str(source)]
    default_source = runner.invoke(cli, args)
    assert default_source.exit_code == 1, default_source.output
    assert "https://w3id.org/codemeta/3.0" in default_source.stderr

    v4_options = [*args, "--source-version", "4.0"]
    default_target = runner.invoke(cli, v4_options)
    explicit_v4 = runner.invoke(cli, [*v4_options, "--target-version", "4.0"])
    assert default_target.exit_code == explicit_v4.exit_code == 0
    assert default_target.stdout == explicit_v4.stdout
    assert (
        json.loads(default_target.stdout)["@context"] == "https://w3id.org/codemeta/4.0"
    )

    converted = runner.invoke(cli, [*v4_options, "--target-version", "3.0"])
    assert converted.exit_code == 0, converted.output
    assert "funding: omitted CodeMeta field" in converted.stderr
    assert "citation[0]: omitted free-text citation" in converted.stderr
    v3 = json.loads(converted.stdout)
    assert v3["@context"] == "https://w3id.org/codemeta/3.0"
    assert v3["fileFormat"] == ["application/zip", "text/plain"]
    assert "encodingFormat" not in v3
    link, identified_work = v3["citation"]
    assert link == "https://doi.org/10.1234/linked"
    assert identified_work["identifier"]["value"] == "10.1234/bare"

    source.write_text(converted.stdout, encoding="utf-8")
    upgraded = runner.invoke(cli, [*args, "--target-version", "4.0"])
    assert upgraded.exit_code == 0, upgraded.output
    v4 = json.loads(upgraded.stdout)
    assert v4["@context"] == "https://w3id.org/codemeta/4.0"
    assert v4["encodingFormat"] == v3["fileFormat"]
    assert "fileFormat" not in v4


@pytest.mark.parametrize(
    "command, format_name, version_args, expected",
    [
        ("convert", "codemeta.json", ["--version", "2.0"], "3.0, 4.0"),
        ("validate", "codemeta.json", ["--version", "5.0"], "2.0, 3.0, 4.0"),
        ("convert", "datacite.json", ["--version", "4.7"], "4.6"),
        ("validate", "datacite.json", ["--version", "4.7"], "4.6"),
        ("convert", "datacite.xml", [], "4.5, 4.6, 4.7"),
        ("validate", "datacite.xml", [], "4.5, 4.6, 4.7"),
    ],
)
def test_cli_reports_version_usage_errors(
    tmp_path: Path,
    command: str,
    format_name: str,
    version_args: list[str],
    expected: str,
) -> None:
    source = tmp_path / "input.json"
    source.write_text("{}", encoding="utf-8")
    options = ["--from", "codemeta", "--to"] if command == "convert" else ["--format"]
    result = CliRunner().invoke(
        cli, [command, *options, format_name, *version_args, str(source)]
    )

    assert result.exit_code == 2, result.output
    assert result.stdout == ""
    assert f"Supported: {expected}." in result.stderr
    if not version_args:
        option = "--target-version" if command == "convert" else "--version"
        assert f"{option} is required for {format_name}" in result.stderr


def test_cli_explicit_stdout_matches_the_convert_default(tmp_path: Path) -> None:
    source = tmp_path / "input.json"
    source.write_text('{"name":"Tool"}', encoding="utf-8")
    runner = CliRunner()
    args = ["convert", "-f", "codemeta", "-t", "codemeta.json", str(source)]
    default = runner.invoke(cli, args)
    explicit = runner.invoke(cli, [*args, "--output", "-"])
    assert default.exit_code == explicit.exit_code == 0
    assert explicit.stdout == default.stdout


def test_cli_requires_schema_for_an_additional_input_model_check(
    tmp_path: Path,
) -> None:
    source = tmp_path / "input.json"
    source.write_text('{"name":"Tool"}', encoding="utf-8")
    result = CliRunner().invoke(
        cli, ["validate", "-f", "codemeta", "--check-input-model", str(source)]
    )
    assert result.exit_code == 2, result.output
    assert "--check-input-model requires --schema." in result.stderr


def test_cli_requires_explicit_opt_out_for_unprovenanced_input() -> None:
    runner = CliRunner()
    with runner.isolated_filesystem():
        with open("input.json", "w", encoding="utf-8") as file:
            json.dump({"title": "Tool"}, file)

        result = runner.invoke(
            cli,
            [
                "convert",
                "--from",
                "software-metadata",
                "--to",
                "software-metadata",
                "--version",
                "1",
                "input.json",
            ],
        )

    assert result.exit_code == 2
    assert "requires --allow-unprovenanced" in result.stderr


def test_cli_accepts_canonical_software_metadata_input() -> None:
    runner = CliRunner()
    with runner.isolated_filesystem():
        with open("input.json", "w", encoding="utf-8") as file:
            json.dump({"title": "Tool"}, file)

        result = runner.invoke(
            cli,
            [
                "convert",
                "--from",
                "software-metadata",
                "--to",
                "software-metadata",
                "--version",
                "1",
                "--allow-unprovenanced",
                "input.json",
            ],
        )

    assert result.exit_code == 0
    assert json.loads(result.stdout)["title"] == "Tool"


@pytest.fixture
def provenance_file(tmp_path: Path) -> Path:
    collection = {
        "metadata": {"title": "Tool"},
        "sources": [
            {
                "id": "page",
                "uri": "https://example.org/tool",
                "kind": "project-page",
                "retrieved_at": "2026-10-19T00:00:00Z",
            }
        ],
        "fields": [
            {
                "path": "title",
                "status": "retrieved",
                "evidence": [
                    {
                        "source_id": "page",
                        "value": "Tool",
                        "acquisition": "retrieved",
                    }
                ],
                "selected_evidence": 0,
            }
        ],
    }
    path = tmp_path / "provenance.json"
    path.write_text(json.dumps(collection), encoding="utf-8-sig")
    return path


@pytest.mark.parametrize("destination", ["stdout", "dash", "new", "existing"])
def test_cli_converts_provenance_to_separate_output(
    provenance_file: Path, destination: str
) -> None:
    original = provenance_file.read_bytes()
    output = provenance_file.with_name("metadata.json")
    if destination == "existing":
        output.write_bytes(b"old contents" * 1000)
    args = ["convert", "-f", "collected-software-metadata", "-t", "software-metadata"]
    args.extend(["--version", "1", str(provenance_file)])
    if destination != "stdout":
        args.extend(["-o", "-" if destination == "dash" else str(output)])

    result = CliRunner().invoke(cli, args)

    assert result.exit_code == 0, result.output
    document = output.read_text(encoding="utf-8") if output.exists() else result.stdout
    assert json.loads(document)["title"] == "Tool"
    assert provenance_file.read_bytes() == original


@pytest.mark.parametrize("alias", ["same", "symlink", "hardlink"])
def test_cli_refuses_to_overwrite_provenance(provenance_file: Path, alias: str) -> None:
    original = provenance_file.read_bytes()
    output = provenance_file.with_name("metadata.json")
    if alias == "same":
        output = provenance_file
    elif alias == "symlink":
        output.symlink_to(provenance_file)
    else:
        output.hardlink_to(provenance_file)

    result = CliRunner().invoke(
        cli,
        [
            "convert",
            "-f",
            "collected-software-metadata",
            "-t",
            "codemeta.json",
            "--version",
            "3.0",
            "-o",
            str(output),
            str(provenance_file),
        ],
    )

    assert result.exit_code != 0
    assert "--output refers to the provenance input" in result.stderr
    assert provenance_file.read_bytes() == original


def test_cli_writes_conversion_losses_to_new_provenance(provenance_file: Path) -> None:
    data = json.loads(provenance_file.read_text(encoding="utf-8-sig"))
    data["metadata"]["sizes"] = ["1 MB", "2 MB"]
    data["fields"].append(
        {
            "path": "sizes",
            "status": "retrieved",
            "evidence": [
                {
                    "source_id": "page",
                    "value": ["1 MB", "2 MB"],
                    "acquisition": "retrieved",
                }
            ],
        }
    )
    data["fields"].append(
        {
            "path": "description",
            "status": "ambiguous",
            "evidence": [
                {"source_id": "page", "value": None, "acquisition": "retrieved"}
            ],
        }
    )
    provenance_file.write_text(json.dumps(data), encoding="utf-8")
    original = provenance_file.read_bytes()
    updated = provenance_file.with_name("updated-provenance.json")
    args = [
        "convert",
        "-f",
        "collected-software-metadata",
        "-t",
        "codemeta.json",
        "--version",
        "3.0",
        "--provenance-output",
        str(updated),
        str(provenance_file),
    ]
    runner = CliRunner()

    result = runner.invoke(cli, args)

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["fileSize"] == "1 MB"
    assert "sizes[1]" in result.stderr
    assert provenance_file.read_bytes() == original
    saved = validate_collection(json.loads(updated.read_text(encoding="utf-8")))
    assert saved.metadata.sizes == ["1 MB", "2 MB"]
    assert saved.fields[-2].evidence[0].value == ["1 MB", "2 MB"]
    assert saved.fields[-1].evidence[0].value is None
    (record,) = saved.transformations
    assert (record.source_format, record.target_format, record.target_version) == (
        "software-metadata",
        "codemeta.json",
        "3.0",
    )
    assert [issue.path for issue in record.issues] == ["sizes[1]"]
    assert saved.with_transformations(record) == saved
    saved_bytes = updated.read_bytes()
    assert runner.invoke(cli, args).exit_code != 0
    assert updated.read_bytes() == saved_bytes


def test_failed_export_removes_new_sidecar_and_can_be_retried(
    provenance_file: Path,
) -> None:
    original = provenance_file.read_bytes()
    sidecar = provenance_file.with_name("updated-provenance.json")
    artifact = provenance_file.parent / "missing" / "codemeta.json"
    args = [
        "convert",
        "--from",
        "collected-software-metadata",
        "--to",
        "codemeta",
        "--target-version",
        "3.0",
        "--provenance-output",
        str(sidecar),
        "--output",
        str(artifact),
        str(provenance_file),
    ]
    runner = CliRunner()
    failed = runner.invoke(cli, args)
    assert failed.exit_code == 1, failed.output
    assert str(artifact) in failed.stderr
    assert not sidecar.exists()

    artifact.parent.mkdir()
    retried = runner.invoke(cli, args)
    assert retried.exit_code == 0, retried.output
    assert json.loads(artifact.read_text(encoding="utf-8"))["name"] == "Tool"
    assert validate_collection(json.loads(sidecar.read_text(encoding="utf-8")))
    assert provenance_file.read_bytes() == original


def test_failed_export_keeps_a_replacement_sidecar(
    provenance_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sidecar = provenance_file.with_name("updated-provenance.json")

    def replace_sidecar_and_fail(*args):
        sidecar.unlink()
        sidecar.write_text("replacement", encoding="utf-8")
        raise OSError("artifact write failed")

    monkeypatch.setattr(
        "codemeticulous.cli._write_checked_output", replace_sidecar_and_fail
    )
    result = CliRunner().invoke(
        cli,
        [
            "convert",
            "--from",
            "collected-software-metadata",
            "--to",
            "codemeta",
            "--target-version",
            "3.0",
            "--provenance-output",
            str(sidecar),
            "--output",
            str(provenance_file.with_name("codemeta.json")),
            str(provenance_file),
        ],
    )
    assert result.exit_code == 1, result.output
    assert "artifact write failed" in result.stderr
    assert sidecar.read_text(encoding="utf-8") == "replacement"


def test_cli_validate_is_independent_of_conversion_targets() -> None:
    runner = CliRunner()
    with runner.isolated_filesystem():
        with open("input.json", "w", encoding="utf-8") as file:
            json.dump({"@type": "SoftwareSourceCode", "name": "Tool"}, file)

        result = runner.invoke(
            cli,
            [
                "validate",
                "--format",
                "codemeta",
                "--version",
                "3.0",
                "input.json",
            ],
        )

    assert result.exit_code == 0
    assert "is valid codemeta 3.0 metadata" in result.stdout


def test_cff_validation_rejects_duplicate_keywords(tmp_path: Path) -> None:
    document = """cff-version: 1.2.0
message: Please cite this software.
title: RiverFlow
authors:
  - name: RiverFlow Team
date-released: 2026-01-01
keywords: [hydrology, hydrology]
"""
    path = tmp_path / "CITATION.cff"
    path.write_text(document, encoding="utf-8")
    args = [
        "validate",
        "--format",
        "cff",
        "--version",
        "1.2.0",
        "--report",
        "jsonl",
        str(path),
    ]
    runner = CliRunner()

    result = runner.invoke(cli, args)

    assert result.exit_code == 1
    (finding,) = json.loads(result.stdout)["findings"]
    assert (finding["check"], finding["pointer"], finding["keyword"]) == (
        "cff-schema",
        "/keywords",
        "uniqueItems",
    )
    with pytest.raises(ValueError, match=r"/keywords: .*non-unique"):
        validate_file(path, Cff())

    corrected = document.replace("[hydrology, hydrology]", "[hydrology]")
    path.write_text(corrected, encoding="utf-8")
    assert runner.invoke(cli, args).exit_code == 0
    validate_file(path, Cff())
    validate_document(yaml.safe_load(corrected), Cff())


def test_cli_convert_failure_is_nonzero() -> None:
    runner = CliRunner()
    with runner.isolated_filesystem():
        with open("input.json", "w", encoding="utf-8") as file:
            json.dump({"@type": "SoftwareSourceCode"}, file)

        result = runner.invoke(
            cli,
            [
                "convert",
                "--from",
                "codemeta",
                "--to",
                "software-metadata",
                "--version",
                "1",
                "input.json",
            ],
        )

    assert result.exit_code != 0
    assert "Error during conversion" in result.stderr


def test_cli_reports_conversion_issues_before_serialization_failure() -> None:
    runner = CliRunner()
    with runner.isolated_filesystem():
        with open("input.json", "w", encoding="utf-8") as file:
            json.dump(
                {
                    "@type": "SoftwareSourceCode",
                    "name": "Tool",
                    "author": {"@type": "Person", "name": "Ada Lovelace"},
                    "publisher": {"@type": "Organization", "name": "Archive"},
                    "datePublished": "2024-01-01",
                    "downloadUrl": "https://example.org/download",
                },
                file,
            )

        result = runner.invoke(
            cli,
            [
                "convert",
                "--from",
                "codemeta",
                "--to",
                "datacite.xml",
                "--version",
                "4.6",
                "input.json",
            ],
        )

    assert result.exit_code != 0
    assert (
        "download_url: omitted download URL because DataCite conversion does not support it"
        in result.stderr
    )
    assert "DataCite XML requires a DOI identifier" in result.stderr


def test_cli_validates_codemeta_fixtures_by_version() -> None:
    fixtures = Path(__file__).parent / "data"
    runner = CliRunner()
    args = ["validate", "--format", "codemeta"]
    v3 = runner.invoke(
        cli,
        [
            *args,
            str(fixtures / "codemeta/valid/chime.json"),
            str(fixtures / "codemeta/valid/codemetar.json"),
        ],
    )
    assert v3.exit_code == 0, v3.output

    v4_args = [*args, "--version", "4.0"]
    v4_fixtures = fixtures / "codemeta-4.0"
    valid = runner.invoke(cli, [*v4_args, str(v4_fixtures / "valid/minimal.json")])
    assert valid.exit_code == 0, valid.output
    invalid = runner.invoke(cli, [*v4_args, str(v4_fixtures / "invalid/noname.json")])
    assert invalid.exit_code == 1, invalid.output
    assert "Failed to validate" in invalid.stderr
    assert "Missing required field 'name'" in invalid.stderr


def test_cli_round_trips_versioned_datacite_xml(tmp_path: Path) -> None:
    source = tmp_path / "codemeta.json"
    output = tmp_path / "datacite.xml"
    source.write_text(
        json.dumps(
            {
                "@context": "https://w3id.org/codemeta/4.0",
                "name": "Tool",
                "identifier": "https://doi.org/10.1234/tool",
                "author": {"@type": "Person", "name": "Ada"},
                "publisher": {"@type": "Organization", "name": "Press"},
                "datePublished": "2024-01-01",
            }
        ),
        encoding="utf-8",
    )
    runner = CliRunner()
    for version in ("4.5", "4.6", "4.7"):
        converted = runner.invoke(
            cli,
            [
                "convert",
                "--source-version",
                "4.0",
                "-t",
                "datacite.xml",
                "--version",
                version,
                "-o",
                str(output),
                str(source),
            ],
        )
        assert converted.exit_code == 0, converted.output
        validated = runner.invoke(
            cli,
            [
                "validate",
                "--version",
                version,
                "--report",
                "jsonl",
                str(output),
            ],
        )
        assert validated.exit_code == 0, validated.output
        assert json.loads(validated.stdout)["result"] == "pass"


@pytest.mark.parametrize("version", ["4.5", "4.6", "4.7"])
def test_cli_validates_datacite_47_resource_type_by_version(
    tmp_path: Path, version: str
) -> None:
    document = tmp_path / "poster.xml"
    schema_url = f"https://schema.datacite.org/meta/kernel-{version}/metadata.xsd"
    document.write_text(
        f'<resource xmlns="{DATACITE_NAMESPACE}" xmlns:xsi="{XSI_NAMESPACE}" '
        f'xsi:schemaLocation="{DATACITE_NAMESPACE} {schema_url}">'
        '<identifier identifierType="DOI">10.1234/poster</identifier>'
        "<creators><creator><creatorName>Ada</creatorName></creator></creators>"
        "<titles><title>Research poster</title></titles>"
        "<publisher>Press</publisher>"
        "<publicationYear>2024</publicationYear>"
        '<resourceType resourceTypeGeneral="Poster">Poster</resourceType>'
        "</resource>",
        encoding="utf-8",
    )
    result = CliRunner().invoke(
        cli,
        ["validate", "--format", "datacite.xml", "--version", version, str(document)],
    )

    if version == "4.7":
        assert result.exit_code == 0, result.output
    else:
        assert result.exit_code == 1, result.output
        assert "resourceTypeGeneral" in result.stderr
        assert "Poster" in result.stderr


def test_release_record_datacite_creator_names_and_affiliations():
    path = Path(__file__).resolve().parents[1] / "codemeta.json"
    target = DataCiteJson()
    record = json.loads(path.read_text())
    result = convert(
        MetadataFormat.CODEMETA, target, record, source_version=CodeMetaVersion.V4_0
    )
    cli_result = CliRunner().invoke(
        cli, ["convert", "--to", "datacite.json", "--source-version", "4.0", str(path)]
    )
    assert cli_result.exit_code == 0, cli_result.stderr
    for document in (serialize(result.value, target), cli_result.stdout):
        creators = json.loads(document)["creators"]
        assert [creator["name"] for creator in creators] == [
            "Foster, Scott",
            "Tran, Kelly",
            "Lee, Allen",
        ]
        for creator in creators:
            assert creator["affiliation"] == [
                {
                    "name": "Arizona State University",
                    "affiliationIdentifier": "https://ror.org/03efmqc40",
                    "affiliationIdentifierScheme": "ROR",
                }
            ]


def test_datacite_export_rejects_duplicate_keywords_before_writing(tmp_path):
    source = json.loads(
        (Path(__file__).resolve().parents[1] / "codemeta.json").read_text()
    )
    source["keywords"].append(source["keywords"][0])
    with pytest.raises(ConversionError, match="subjects.*non-unique"):
        convert(
            MetadataFormat.CODEMETA,
            DataCiteJson(),
            source,
            source_version=CodeMetaVersion.V4_0,
        )

    input_path = tmp_path / "codemeta.json"
    input_path.write_text(json.dumps(source))
    output = tmp_path / "datacite.json"
    output.write_text("previous export")
    report = tmp_path / "report.json"
    result = CliRunner().invoke(
        cli,
        [
            "convert",
            "--source-version",
            "4.0",
            "--to",
            "datacite.json",
            "--output",
            str(output),
            "--conversion-report",
            str(report),
            str(input_path),
        ],
    )
    assert result.exit_code == 1
    assert "subjects" in result.stderr and "non-unique" in result.stderr
    assert output.read_text() == "previous export"
    assert not report.exists()


@pytest.mark.parametrize(
    ("invalid_field", "pointer", "keyword"),
    [
        ("schemaVersion", "", "required"),
        ("titles", "/titles", "uniqueItems"),
        ("version", "/version", "type"),
    ],
)
def test_datacite_schema_checks_submitted_converter_output(
    tmp_path, invalid_field, pointer, keyword
):
    target = DataCiteJson()
    result = convert(
        MetadataFormat.SOFTWARE_METADATA,
        target,
        {
            "title": "Tool",
            "creators": [{"kind": "person", "name": "Ada"}],
            "publisher": {"kind": "organization", "name": "Archive"},
            "publication_year": 2024,
        },
    )
    document = serialize(result.value, target)
    validate_document(document, target)
    path = tmp_path / "datacite.json"
    path.write_text(document, encoding="utf-8")
    runner = CliRunner()
    args = ["validate", "--report", "jsonl", str(path)]
    assert runner.invoke(cli, args).exit_code == 0

    submitted = json.loads(document)
    if invalid_field == "schemaVersion":
        del submitted[invalid_field]
    elif invalid_field == "titles":
        submitted[invalid_field] *= 2
    else:
        submitted[invalid_field] = None
    with pytest.raises(ValueError, match="Invalid datacite"):
        validate_document(submitted, target)
    path.write_text(json.dumps(submitted), encoding="utf-8")
    rejected = runner.invoke(cli, args)
    assert rejected.exit_code == 1
    (finding,) = json.loads(rejected.stdout)["findings"]
    assert (finding["check"], finding["pointer"], finding["keyword"]) == (
        "datacite-schema",
        pointer,
        keyword,
    )


@pytest.mark.parametrize("format_name", ["datacite", "datacite.json"])
@pytest.mark.parametrize(
    "source_kind", ["software-metadata", "collected-software-metadata"]
)
def test_cli_round_trips_versioned_datacite_json(
    tmp_path: Path, format_name: str, source_kind: str
) -> None:
    url = "https://example.org/tool"
    metadata = {
        "title": "Tool",
        "creators": [{"kind": "person", "name": "Ada"}],
        "publisher": {"kind": "organization", "name": "Archive"},
        "publication_year": 2024,
        "identifiers": [{"value": "10.1234/tool", "scheme": "DOI"}],
        "url": url,
    }
    source = tmp_path / "input.json"
    output = tmp_path / "datacite.json"
    options = []
    if source_kind == "collected-software-metadata":
        data = {
            "metadata": metadata,
            "sources": [
                {
                    "id": "page",
                    "uri": url,
                    "kind": "release",
                    "retrieved_at": "2026-10-19T00:00:00Z",
                }
            ],
            "fields": [
                {
                    "path": key,
                    "status": "retrieved",
                    "selected_evidence": 0,
                    "evidence": [
                        {
                            "source_id": "page",
                            "value": value,
                            "acquisition": "retrieved",
                        }
                    ],
                }
                for key, value in metadata.items()
            ],
        }
    else:
        data = metadata
        options = ["--allow-unprovenanced"]
    source.write_text(json.dumps(data), encoding="utf-8")

    runner = CliRunner()
    converted = runner.invoke(
        cli,
        [
            "convert",
            "--from",
            source_kind,
            "--to",
            format_name,
            "--version",
            "4.6",
            "--output",
            str(output),
            *options,
            str(source),
        ],
    )
    assert converted.exit_code == 0, converted.output
    assert json.loads(output.read_text(encoding="utf-8"))["url"] == url

    validated = runner.invoke(
        cli, ["validate", "--format", format_name, "--version", "4.6", str(output)]
    )
    assert validated.exit_code == 0, validated.output
    inferred = runner.invoke(cli, ["validate", str(output)])
    assert inferred.exit_code == 0, inferred.output


@pytest.mark.parametrize("content", ["", "<resource"])
def test_cli_distinguishes_malformed_and_schema_invalid_xml(
    tmp_path: Path, content: str
) -> None:
    malformed = tmp_path / "malformed.xml"
    malformed.write_text(content, encoding="utf-8")
    invalid = tmp_path / "invalid.xml"
    schema_url = "https://schema.datacite.org/meta/kernel-4.6/metadata.xsd"
    invalid.write_text(
        f'<resource xmlns="{DATACITE_NAMESPACE}" xmlns:xsi="{XSI_NAMESPACE}" '
        f'xsi:schemaLocation="{DATACITE_NAMESPACE} {schema_url}"/>',
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "validate",
            "--format",
            "datacite.xml",
            "--version",
            "4.6",
            "--report",
            "jsonl",
            "--summary",
            str(malformed),
            str(invalid),
        ],
    )

    assert result.exit_code == 1, result.output
    malformed_record, invalid_record, summary = map(
        json.loads, result.stdout.splitlines()
    )
    assert malformed_record["findings"][0]["check"] == "input"
    assert invalid_record["findings"][0]["check"] == "input-model"
    assert summary["malformed"] == summary["failed"] == 1


def test_cli_rejects_datacite_doctype_and_continues_validating(tmp_path: Path) -> None:
    schema_url = "https://schema.datacite.org/meta/kernel-4.6/metadata.xsd"
    document = f"""<resource xmlns="{DATACITE_NAMESPACE}" xmlns:xsi="{XSI_NAMESPACE}"
      xsi:schemaLocation="{DATACITE_NAMESPACE} {schema_url}">
      <identifier identifierType="DOI">10.1234/tool</identifier>
      <creators><creator><creatorName>Ada</creatorName></creator></creators>
      <titles><title>Tool</title></titles>
      <publisher>Press</publisher>
      <publicationYear>2024</publicationYear>
      <resourceType resourceTypeGeneral="Software"/>
    </resource>"""
    with_doctype = tmp_path / "with-doctype.xml"
    valid = tmp_path / "valid.xml"
    with_doctype.write_text(f"<!DOCTYPE resource>\n{document}", encoding="utf-8")
    valid.write_text(document, encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "validate",
            "--format",
            "datacite.xml",
            "--version",
            "4.6",
            "--report",
            "jsonl",
            "--summary",
            str(with_doctype),
            str(valid),
        ],
    )

    assert result.exit_code == 1, result.output
    rejected, accepted, summary = map(json.loads, result.stdout.splitlines())
    assert rejected["file"] == str(with_doctype)
    assert rejected["result"] == "fail"
    assert rejected["findings"][0]["check"] == "input-model"
    assert "DOCTYPE" in rejected["findings"][0]["message"]
    assert accepted["file"] == str(valid)
    assert accepted["result"] == "pass"
    assert summary["passed"] == summary["failed"] == 1
    assert summary["malformed"] == 0


def _git_repository(path: Path) -> Path:
    path.mkdir()
    subprocess.run(
        ["git", "init", "--quiet"],
        cwd=path,
        check=True,
        capture_output=True,
    )
    return path


@pytest.mark.parametrize(
    "name",
    [
        "repository",
        pytest.param(
            "repository ",
            marks=pytest.mark.skipif(os.name == "nt", reason="trailing space in path"),
        ),
    ],
)
def test_skill_install_uses_git_repository_root(
    tmp_path: Path, monkeypatch, name: str
) -> None:
    runner = CliRunner()
    repository = _git_repository(tmp_path / name)
    nested_directory = repository / "src" / "package"
    nested_directory.mkdir(parents=True)
    monkeypatch.chdir(nested_directory)

    result = runner.invoke(
        cli,
        [
            "skill",
            "install",
            "research-software-metadata",
        ],
    )

    destination = repository / ".agents" / "skills" / "research-software-metadata"
    assert result.exit_code == 0, result.output
    assert (destination / "SKILL.md").is_file()
    assert (destination / "references" / "collection-contract.md").is_file()


def test_skill_install_requires_force_to_replace_its_path(
    tmp_path: Path, monkeypatch
) -> None:
    runner = CliRunner()
    repository = _git_repository(tmp_path / "repository")
    monkeypatch.chdir(repository)
    arguments = [
        "skill",
        "install",
        "research-software-metadata",
    ]

    assert runner.invoke(cli, arguments).exit_code == 0

    second = runner.invoke(cli, arguments)

    assert second.exit_code != 0
    assert "already exists" in second.output

    skill_root = repository / ".agents/skills"
    installed = skill_root / "research-software-metadata"
    stale_file = installed / "stale.txt"
    stale_file.write_text("old contents", encoding="utf-8")
    neighboring_skill = skill_root / "another-skill"
    neighboring_skill.mkdir()
    neighboring_file = neighboring_skill / "SKILL.md"
    neighboring_file.write_text("neighboring skill", encoding="utf-8")

    replaced = runner.invoke(cli, [*arguments, "--force"])

    assert replaced.exit_code == 0, replaced.output
    assert (installed / "SKILL.md").is_file()
    assert not stale_file.exists()
    assert neighboring_file.read_text(encoding="utf-8") == "neighboring skill"


@pytest.mark.parametrize("with_marker", [True, False], ids=["with-marker", "empty"])
def test_unforced_install_preserves_concurrent_destination(
    tmp_path: Path, monkeypatch, with_marker: bool
) -> None:
    repository = _git_repository(tmp_path / "repository")
    monkeypatch.chdir(repository)
    name = "research-software-metadata"
    first = repository / ".agents/skills" / name
    competing = repository / ".claude/skills" / name
    marker = competing / "marker.txt"
    check_destination = skills._check_destination
    competing_stat = None

    def create_competing_directory_after_check(destination: Path, force: bool) -> None:
        nonlocal competing_stat
        check_destination(destination, force)
        if destination == competing and first.is_dir():
            destination.mkdir()
            competing_stat = destination.stat()
            if with_marker:
                marker.write_bytes(b"installed by another process")

    monkeypatch.setattr(
        skills, "_check_destination", create_competing_directory_after_check
    )
    result = CliRunner().invoke(cli, ["skill", "install", name, "--agent", "all"])

    assert result.exit_code == 1, result.output
    assert "already exists" in result.output
    assert competing_stat is not None
    assert os.path.samestat(competing_stat, competing.stat())
    if with_marker:
        assert list(competing.iterdir()) == [marker]
        assert marker.read_bytes() == b"installed by another process"
    else:
        assert list(competing.iterdir()) == []
    assert list(first.parent.iterdir()) == []
    assert list(competing.parent.iterdir()) == [competing]


def test_skill_rollback_preserves_a_replaced_install(
    tmp_path: Path, monkeypatch
) -> None:
    repository = _git_repository(tmp_path / "repository")
    monkeypatch.chdir(repository)
    name = "research-software-metadata"
    first = repository / ".agents/skills" / name
    second = repository / ".claude/skills" / name
    publish = skills._rename_noreplace

    def replace_first_before_second_publish(src, name, dst, target) -> None:
        if dst.path / target == second:
            first.rename(tmp_path / "initial-install")
            first.mkdir()
            (first / "marker").write_bytes(b"replacement")
            second.mkdir()
        publish(src, name, dst, target)

    monkeypatch.setattr(
        skills, "_rename_noreplace", replace_first_before_second_publish
    )
    result = CliRunner().invoke(cli, ["skill", "install", name, "--agent", "all"])

    assert result.exit_code == 1, result.output
    assert "already exists" in result.output
    assert (first / "marker").read_bytes() == b"replacement"
    assert second.is_dir()


def test_skill_install_all_agents(tmp_path: Path, monkeypatch) -> None:
    runner = CliRunner()
    repository = _git_repository(tmp_path / "repository")
    monkeypatch.chdir(repository)

    result = runner.invoke(
        cli,
        [
            "skill",
            "install",
            "research-software-metadata",
            "--agent",
            "all",
        ],
    )

    assert result.exit_code == 0
    assert (repository / ".agents/skills/research-software-metadata/SKILL.md").is_file()
    assert (repository / ".claude/skills/research-software-metadata/SKILL.md").is_file()


def test_skill_install_requires_git_repository(tmp_path: Path, monkeypatch) -> None:
    runner = CliRunner()
    outside_repository = tmp_path / "not-a-repository"
    outside_repository.mkdir()
    monkeypatch.chdir(outside_repository)

    result = runner.invoke(
        cli,
        ["skill", "install", "research-software-metadata"],
    )

    assert result.exit_code != 0
    assert "must be run from inside a Git repository" in result.output


def test_skill_install_checks_all_destinations_before_writing(
    tmp_path: Path, monkeypatch
) -> None:
    repository = _git_repository(tmp_path / "repository")
    (repository / ".claude/skills/research-software-metadata").mkdir(parents=True)
    monkeypatch.chdir(repository)

    result = CliRunner().invoke(
        cli, ["skill", "install", "research-software-metadata", "--agent", "all"]
    )

    assert result.exit_code == 1
    assert "already exists" in result.output
    assert not (repository / ".agents").exists()


def test_skill_install_rejects_a_destination_outside_the_repository(
    tmp_path: Path, monkeypatch
) -> None:
    repository = _git_repository(tmp_path / "repository")
    outside = tmp_path / "outside"
    outside.mkdir()
    (repository / ".agents").symlink_to(outside, target_is_directory=True)
    monkeypatch.chdir(repository)

    result = CliRunner().invoke(
        cli, ["skill", "install", "research-software-metadata", "--force"]
    )

    assert result.exit_code == 1
    assert "redirected from the expected path" in result.output
    assert list(outside.iterdir()) == []


def test_skill_force_install_rejects_the_checkout_root(
    tmp_path: Path, monkeypatch
) -> None:
    name = "research-software-metadata"
    repository = _git_repository(tmp_path / name)
    project_file = repository / "project.txt"
    project_file.write_text("original contents", encoding="utf-8")
    (repository / ".agents").mkdir()
    (repository / ".agents/skills").symlink_to(tmp_path, target_is_directory=True)
    monkeypatch.chdir(repository)

    def unexpected_rename(*args):
        pytest.fail("unexpected rename during preflight")

    monkeypatch.setattr(skills, "_rename", unexpected_rename)
    result = CliRunner().invoke(cli, ["skill", "install", name, "--force"])

    assert result.exit_code == 1, result.output
    assert "redirected from the expected path" in result.output
    assert (repository / ".git").is_dir()
    assert project_file.read_text(encoding="utf-8") == "original contents"
    assert list(tmp_path.iterdir()) == [repository]


def test_skill_force_install_rejects_a_redirect_inside_the_checkout(
    tmp_path: Path, monkeypatch
) -> None:
    name = "research-software-metadata"
    repository = _git_repository(tmp_path / "repository")
    other_directory = repository / "docs"
    existing = other_directory / name
    existing.mkdir(parents=True)
    project_file = existing / "notes.txt"
    project_file.write_text("original contents", encoding="utf-8")
    (repository / ".agents").mkdir()
    (repository / ".agents/skills").symlink_to(
        other_directory, target_is_directory=True
    )
    monkeypatch.chdir(repository)

    def unexpected_staging(*args, **kwargs):
        pytest.fail("unexpected staging outside the expected skill directory")

    monkeypatch.setattr(skills, "_copy_resource_tree", unexpected_staging)
    result = CliRunner().invoke(cli, ["skill", "install", name, "--force"])

    assert result.exit_code == 1, result.output
    assert "redirected from the expected path" in result.output
    assert project_file.read_text(encoding="utf-8") == "original contents"


def test_skill_force_install_rejects_a_symlink_at_the_expected_path(
    tmp_path: Path, monkeypatch
) -> None:
    name = "research-software-metadata"
    repository = _git_repository(tmp_path / "repository")
    destination = repository / ".agents/skills" / name
    destination.parent.mkdir(parents=True)
    destination.symlink_to(destination.name, target_is_directory=True)
    monkeypatch.chdir(repository)

    result = CliRunner().invoke(cli, ["skill", "install", name, "--force"])

    assert result.exit_code == 1, result.output
    assert "must not be a symlink" in result.output
    assert destination.is_symlink()


def test_skill_install_restores_previous_copies_if_replacement_fails(
    tmp_path: Path, monkeypatch
) -> None:
    repository = _git_repository(tmp_path / "repository")
    monkeypatch.chdir(repository)
    args = ["skill", "install", "research-software-metadata", "--agent", "all"]
    runner = CliRunner()
    assert runner.invoke(cli, args).exit_code == 0
    for directory in (".agents", ".claude"):
        path = repository / directory / "skills/research-software-metadata/SKILL.md"
        path.write_text(directory, encoding="utf-8")

    rename = skills._rename

    def fail_claude_replacement(src, name, dst, target) -> None:
        if name == "new" and dst.path.parent.name == ".claude":
            raise OSError("replacement failed")
        rename(src, name, dst, target)

    monkeypatch.setattr(skills, "_rename", fail_claude_replacement)
    result = runner.invoke(cli, [*args, "--force"])

    assert result.exit_code == 1
    assert "replacement failed" in result.output
    for directory in (".agents", ".claude"):
        path = repository / directory / "skills/research-software-metadata/SKILL.md"
        assert path.read_text(encoding="utf-8") == directory


@pytest.mark.parametrize("force", [False, True])
def test_skill_install_keeps_publication_bound_to_verified_parent(
    tmp_path, monkeypatch, force
):
    repository = _git_repository(tmp_path / "repository")
    monkeypatch.chdir(repository)
    parent = repository / ".agents/skills"
    original = repository / ".agents/original-skills"
    name = "research-software-metadata"
    previous = parent / name / "previous.txt"
    if force:
        previous.parent.mkdir(parents=True)
        previous.write_text("keep", encoding="utf-8")
    publish_method = "_rename" if force else "_rename_noreplace"
    publish = getattr(skills, publish_method)

    def change_parent_at_publication(src, entry, dst, target):
        if entry == "new" and target == name:
            if os.name == "nt":
                with pytest.raises(PermissionError):
                    parent.rename(original)
            else:
                parent.rename(original)
                parent.mkdir()
        publish(src, entry, dst, target)
        if os.name != "nt" and entry == "new" and target == name:
            assert (original / name / "SKILL.md").is_file()
            assert list(parent.iterdir()) == []

    monkeypatch.setattr(skills, publish_method, change_parent_at_publication)
    if os.name == "nt":
        assert skills.install_skill(name, force=force) == [parent / name]
        assert (parent / name / "SKILL.md").is_file()
    else:
        with pytest.raises(ValueError, match="parent changed"):
            skills.install_skill(name, force=force)
        assert list(parent.iterdir()) == []
        if force:
            assert list(original.iterdir()) == [original / name]
            assert (original / name / previous.name).read_text() == "keep"
        else:
            assert list(original.iterdir()) == []
