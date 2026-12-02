"""Exercise the installed CLI from outside the source tree."""

import argparse
import json
import shutil
import subprocess
import sysconfig
import tempfile
from importlib.metadata import version
from pathlib import Path


def check_skill_installation(cli: str, root: Path) -> None:
    name = "research-software-metadata"
    subprocess.run(["git", "init", "--quiet"], cwd=root, check=True)
    subprocess.run(
        [cli, "skill", "install", name, "--agent", "all"], cwd=root, check=True
    )
    expected_files = (
        "SKILL.md",
        "references/collection-contract.md",
        "references/report-template.md",
        "references/source-discovery.md",
        "references/supported-formats.md",
    )
    for directory in (".agents", ".claude"):
        skill = root / directory / "skills" / name
        for filename in expected_files:
            path = skill / filename
            if not path.is_file() or path.stat().st_size == 0:
                raise RuntimeError(f"Missing or empty installed skill file: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected_version")
    parser.add_argument(
        "--check-skill",
        action="store_true",
        help="Install the bundled skill using Git.",
    )
    args = parser.parse_args()
    if args.check_skill and shutil.which("git") is None:
        parser.error("Git is required for --check-skill")
    installed = version("codemeticulous")
    if installed != args.expected_version:
        parser.error(f"expected version {args.expected_version}, found {installed}")

    cli = shutil.which("codemeticulous", path=sysconfig.get_path("scripts"))
    if cli is None:
        parser.error("codemeticulous console script is missing")

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        record_id = "https://doi.org/10.1234/example"
        readme = "https://example.org/tool/readme"
        issue_tracker = "https://example.org/tool/issues"
        ci = ["https://example.org/tool/ci", "https://example.org/tool/checks"]
        language = {
            "@type": "ComputerLanguage",
            "name": "Python",
            "url": "https://www.python.org/",
        }
        cli_version = subprocess.check_output([cli, "--version"], cwd=root, text=True)
        if cli_version.strip() != f"codemeticulous, version {installed}":
            raise RuntimeError(f"Unexpected CLI version output: {cli_version!r}")
        (root / "codemeta.json").write_text(
            json.dumps(
                {
                    "@context": "https://w3id.org/codemeta/3.0",
                    "@type": "SoftwareSourceCode",
                    "@id": record_id,
                    "name": "Example",
                    "description": "A release smoke test.",
                    "fileFormat": "application/zip",
                    "readme": readme,
                    "issueTracker": issue_tracker,
                    "continuousIntegration": ci,
                    "programmingLanguage": language,
                    "datePublished": "2024-01-01",
                    "publisher": {"@type": "Organization", "name": "Example Archive"},
                    "author": {
                        "@type": "Person",
                        "name": "Ada Lee",
                        "givenName": "Ada",
                        "familyName": "Lee",
                    },
                }
            ),
            encoding="utf-8",
        )
        (root / "profile.json").write_text(
            '{"type": "object", "required": ["description"]}', encoding="utf-8"
        )
        report = subprocess.run(
            [
                cli,
                "validate",
                "--schema",
                "profile.json",
                "--discover",
                ".",
                "--report",
                "jsonl",
                "--summary",
            ],
            cwd=root,
            check=True,
            stdout=subprocess.PIPE,
            text=True,
        )
        summary = json.loads(report.stdout.splitlines()[-1])
        if (
            summary["type"] != "summary"
            or summary["files"] != 1
            or summary["passed"] != 1
        ):
            raise RuntimeError(f"Unexpected validation summary: {summary}")

        for format_name, output, version_options in (
            ("codemeta.json", "4.0/codemeta.json", ("--version", "4.0")),
            ("cff", "CITATION.cff", ()),
            ("datacite.xml", "4.5/datacite.xml", ("--version", "4.5")),
            ("datacite.xml", "4.6/datacite.xml", ("--version", "4.6")),
            ("datacite.xml", "4.7/datacite.xml", ("--version", "4.7")),
        ):
            (root / output).parent.mkdir(exist_ok=True)
            subprocess.run(
                [
                    cli,
                    "convert",
                    "--to",
                    format_name,
                    *version_options,
                    "--output",
                    output,
                    "codemeta.json",
                ],
                cwd=root,
                check=True,
            )
            subprocess.run(
                [cli, "validate", *version_options, output],
                cwd=root,
                check=True,
            )
        converted = subprocess.run(
            [
                cli,
                "convert",
                "--from",
                "codemeta",
                "--source-version",
                "4.0",
                "--to",
                "codemeta",
                "4.0/codemeta.json",
            ],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
        v4 = json.loads((root / "4.0/codemeta.json").read_text(encoding="utf-8"))
        v3 = json.loads(converted.stdout)
        if (
            v4.get("@context") != "https://w3id.org/codemeta/4.0"
            or v4.get("encodingFormat") != "application/zip"
            or v3.get("@context") != "https://w3id.org/codemeta/3.0"
            or v3.get("fileFormat") != ["application/zip"]
        ):
            raise RuntimeError("CodeMeta version or file format did not round-trip")
        if (
            v4.get("@id") != record_id
            or v4.get("readme") != readme
            or v4.get("programmingLanguage") != language
        ):
            raise RuntimeError(
                "The CodeMeta upgrade changed compatible source properties"
            )
        for record in (v4, v3):
            if (
                record.get("issueTracker") != issue_tracker
                or record.get("continuousIntegration") != ci
            ):
                raise RuntimeError("CodeMeta development links did not round-trip")
        if args.check_skill:
            check_skill_installation(cli, root)
    print(f"Installed Codemeticulous {installed} passed the CLI smoke test.")


if __name__ == "__main__":
    main()
