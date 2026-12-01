import json
import os
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

import codemeticulous.skills as skills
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

    assert result.exit_code != 0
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


def test_cli_accepts_bom_encoded_structured_collection_input() -> None:
    runner = CliRunner()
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
    with runner.isolated_filesystem():
        with open("collection.json", "w", encoding="utf-8-sig") as file:
            json.dump(collection, file)

        result = runner.invoke(
            cli,
            [
                "convert",
                "--from",
                "collected-software-metadata",
                "--to",
                "software-metadata",
                "--version",
                "1",
                "collection.json",
            ],
        )

    assert result.exit_code == 0
    assert json.loads(result.stdout)["title"] == "Tool"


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
    assert "download_url: download URL is unsupported by DataCite" in result.stderr
    assert "DataCite XML requires a DOI identifier" in result.stderr


def test_cli_validation_failure_is_nonzero() -> None:
    runner = CliRunner()
    with runner.isolated_filesystem():
        with open("input.json", "w", encoding="utf-8") as file:
            json.dump({"@type": "SoftwareSourceCode"}, file)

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

    assert result.exit_code != 0
    assert "Failed to validate" in result.stderr
    assert "Missing required field 'name'" in result.stderr


def test_cli_round_trips_versioned_datacite_xml(tmp_path: Path) -> None:
    source = tmp_path / "codemeta.json"
    output = tmp_path / "datacite.xml"
    source.write_text(
        json.dumps(
            {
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
    for version in ("4.5", "4.6"):
        converted = runner.invoke(
            cli,
            [
                "convert",
                "-f",
                "codemeta",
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
                "-f",
                "datacite.xml",
                "--version",
                version,
                "--report",
                "jsonl",
                str(output),
            ],
        )
        assert validated.exit_code == 0, validated.output
        assert json.loads(validated.stdout)["result"] == "pass"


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

    def unexpected_rename(source: Path, target: Path) -> Path:
        pytest.fail(f"unexpected rename during preflight: {source} to {target}")

    monkeypatch.setattr(Path, "rename", unexpected_rename)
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

    monkeypatch.setattr(skills, "mkdtemp", unexpected_staging)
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

    rename = Path.rename

    def fail_claude_replacement(source: Path, target: Path) -> Path:
        if source.name == "new" and target.parent.parent.name == ".claude":
            raise OSError("replacement failed")
        return rename(source, target)

    monkeypatch.setattr(Path, "rename", fail_claude_replacement)
    result = runner.invoke(cli, [*args, "--force"])

    assert result.exit_code == 1
    assert "replacement failed" in result.output
    for directory in (".agents", ".claude"):
        path = repository / directory / "skills/research-software-metadata/SKILL.md"
        assert path.read_text(encoding="utf-8") == directory
