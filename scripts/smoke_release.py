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
                "--check-input-model",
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

        for format_name, output, export_version, validation_version in (
            ("codemeta.json", "4.0/codemeta.json", None, "4.0"),
            ("cff", "CITATION.cff", None, None),
            ("datacite.json", "datacite.json", "4.6", "4.6"),
            ("datacite.xml", "4.5/datacite.xml", "4.5", "4.5"),
            ("datacite.xml", "4.6/datacite.xml", "4.6", "4.6"),
            ("datacite.xml", "4.7/datacite.xml", "4.7", "4.7"),
        ):
            (root / output).parent.mkdir(exist_ok=True)
            export_options = (
                ("--target-version", export_version) if export_version else ()
            )
            validation_options = (
                ("--version", validation_version) if validation_version else ()
            )
            subprocess.run(
                [
                    cli,
                    "convert",
                    "--to",
                    format_name,
                    *export_options,
                    "--output",
                    output,
                    "codemeta.json",
                ],
                cwd=root,
                check=True,
            )
            subprocess.run(
                [cli, "validate", *validation_options, output],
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
                "--target-version",
                "3.0",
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
        legacy_path = root / "2.0" / "codemeta.json"
        legacy_path.parent.mkdir()
        legacy_path.write_text(
            json.dumps(
                {
                    "@context": "https://doi.org/10.5063/schema/codemeta-2.0",
                    "@type": "https://schema.org/SoftwareSourceCode",
                    "name": "Archived example",
                    "identifier": [{"@type": "doi", "value": "10.1234/example"}],
                    "contIntegration": ci,
                }
            ),
            encoding="utf-8",
        )
        subprocess.run(
            [cli, "validate", "--version", "2.0", str(legacy_path)],
            cwd=root,
            check=True,
        )
        legacy_upgrade = subprocess.check_output(
            [
                cli,
                "convert",
                "--source-version",
                "2.0",
                "--to",
                "codemeta",
                "--conversion-report",
                "conversion-report.json",
                str(legacy_path),
            ],
            cwd=root,
            text=True,
        )
        upgraded_record = json.loads(legacy_upgrade)
        report = json.loads(
            (root / "conversion-report.json").read_text(encoding="utf-8")
        )
        if (
            (report["source_format"], report["source_version"])
            != ("codemeta.json", "2.0")
            or (report["target_format"], report["target_version"])
            != ("codemeta.json", "4.0")
            or not report["transformations"]
        ):
            raise RuntimeError(
                "Unexpected conversion report for the CodeMeta 2.0 upgrade"
            )
        if (
            upgraded_record.get("@context") != "https://w3id.org/codemeta/4.0"
            or upgraded_record.get("continuousIntegration") != ci
            or upgraded_record.get("identifier")
            != [
                {
                    "@type": "PropertyValue",
                    "value": "10.1234/example",
                    "propertyID": "doi",
                }
            ]
        ):
            raise RuntimeError("CodeMeta 2.0 upgrade did not preserve archive metadata")
        if args.check_skill:
            check_skill_installation(cli, root)
    print(f"Installed codemeticulous {installed} passed the CLI smoke test.")


if __name__ == "__main__":
    main()
