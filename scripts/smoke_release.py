"""Exercise the installed CLI from outside the source tree."""

import argparse
import json
import shutil
import subprocess
import sysconfig
import tempfile
from importlib.metadata import version
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected_version")
    args = parser.parse_args()
    installed = version("codemeticulous")
    if installed != args.expected_version:
        parser.error(f"expected version {args.expected_version}, found {installed}")

    cli = shutil.which("codemeticulous", path=sysconfig.get_path("scripts"))
    if cli is None:
        parser.error("codemeticulous console script is missing")

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "codemeta.json").write_text(
            json.dumps(
                {
                    "@context": "https://w3id.org/codemeta/3.0",
                    "@type": "SoftwareSourceCode",
                    "name": "Example",
                    "description": "A release smoke test.",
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
                "--format",
                "codemeta",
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

        subprocess.run(
            [
                cli,
                "convert",
                "--from",
                "codemeta",
                "--to",
                "cff",
                "--output",
                "CITATION.cff",
                "codemeta.json",
            ],
            cwd=root,
            check=True,
        )
        subprocess.run(
            [cli, "validate", "--format", "cff", "CITATION.cff"],
            cwd=root,
            check=True,
        )
    print(f"Installed Codemeticulous {installed} passed the CLI smoke test.")


if __name__ == "__main__":
    main()
