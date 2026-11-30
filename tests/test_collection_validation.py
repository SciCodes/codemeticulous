import errno
import json
from pathlib import Path

from click.testing import CliRunner

from codemeticulous import collection
from codemeticulous.cli import cli


def write_document(path: Path, document: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_discovery_and_summary_over_a_mixed_collection(tmp_path: Path) -> None:
    root = tmp_path / "records"
    root_file = write_document(root / "codemeta.json", {"description": "Root"})
    invalid = write_document(root / "z/codemeta.json", {"license": 7})
    second_invalid = write_document(
        root / "a/codemeta.json", {"description": 9, "license": 7}
    )
    malformed = root / "b/codemeta.json"
    malformed.parent.mkdir()
    malformed.write_text("{", encoding="utf-8")
    missing = root / "missing.json"
    write_document(root / "nested/vendor/codemeta.json", {})
    write_document(root / "generated/cache/codemeta.json", {})
    write_document(root / "ignored/other.json", {})
    outside = write_document(tmp_path / "outside/codemeta.json", {})
    (root / "link").symlink_to(outside.parent, target_is_directory=True)
    (root / "linked-file").mkdir()
    (root / "linked-file/codemeta.json").symlink_to(outside)
    schema = write_document(
        tmp_path / "profile.json",
        {
            "type": "object",
            "required": ["description"],
            "properties": {
                "description": {"type": "string"},
                "license": {"type": "string"},
            },
        },
    )

    result = CliRunner().invoke(
        cli,
        [
            "validate",
            "--format",
            "codemeta",
            "--discover",
            str(root),
            "--discover",
            str(root / "a"),
            "--exclude",
            "vendor",
            "--exclude",
            "generated/cache",
            "--schema",
            str(schema),
            "--report",
            "jsonl",
            "--summary",
            str(missing),
            str(root_file),
        ],
    )

    assert result.exit_code == 1
    assert result.stderr == ""
    *files, summary = map(json.loads, result.stdout.splitlines())
    assert [file["file"] for file in files] == list(
        map(str, (missing, root_file, second_invalid, malformed, invalid))
    )
    assert summary == {
        "type": "summary",
        "files": 5,
        "passed": 1,
        "failed": 2,
        "unreadable": 1,
        "malformed": 1,
        "discovery_errors": 0,
        "top_findings": [
            {"check": "community-schema", "keyword": "type", "files": 2},
            {"check": "community-schema", "keyword": "required", "files": 1},
        ],
    }


def test_discovery_reports_traversal_errors_and_continues(
    tmp_path: Path, monkeypatch
) -> None:
    write_document(tmp_path / "codemeta.json", {"name": "Tool"})

    def walk(root, *, onerror):
        onerror(PermissionError(errno.EACCES, "Permission denied", root / "private"))
        yield str(root), [], ["codemeta.json"]

    monkeypatch.setattr(collection.os, "walk", walk)
    result = CliRunner().invoke(
        cli,
        ["validate", "-f", "codemeta", "--discover", str(tmp_path), "--summary"],
    )

    assert result.exit_code == 1
    assert "Discovery error:" in result.stderr
    assert "private" in result.stderr
    assert "Collection summary: 1 total, 1 passed" in result.stdout
    assert "1 discovery error." in result.stdout


def test_discovery_with_no_matches_reports_an_empty_summary(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli,
        [
            "validate",
            "-f",
            "codemeta",
            "--discover",
            str(tmp_path),
            "--report",
            "jsonl",
            "--summary",
        ],
    )

    assert result.exit_code == 1
    assert "No codemeta.json files found" in result.stderr
    assert json.loads(result.stdout)["files"] == 0
