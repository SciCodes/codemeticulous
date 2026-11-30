"""Verify that release metadata agrees with the package version."""

import argparse
import json
import re
import tomllib
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

import yaml

ROOT = Path(__file__).resolve().parents[1]


def testpypi_wheel_url(version: str) -> str:
    url = f"https://test.pypi.org/pypi/codemeticulous/{quote(version, safe='')}/json"
    with urlopen(url, timeout=15) as response:
        artifacts = json.load(response)["urls"]
    filename = f"codemeticulous-{version}-py3-none-any.whl"
    for artifact in artifacts:
        if artifact["filename"] == filename:
            return f"{artifact['url']}#sha256={artifact['digests']['sha256']}"
    raise ValueError(f"TestPyPI does not list {filename}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Check the Git tag against the package version.")
    parser.add_argument(
        "--stable", action="store_true", help="Require a stable version."
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument(
        "--version", action="store_true", help="Print the version only."
    )
    output.add_argument(
        "--testpypi-wheel",
        action="store_true",
        help="Print the exact TestPyPI wheel URL.",
    )
    args = parser.parse_args()

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]
    if args.version:
        print(version)
        return
    if args.testpypi_wheel:
        try:
            print(testpypi_wheel_url(version))
        except (OSError, ValueError) as exc:
            parser.error(f"cannot find the TestPyPI wheel for {version}: {exc}")
        return

    expected_tag = f"v{version}"
    if args.tag is not None and args.tag != expected_tag:
        parser.error(f"expected tag {expected_tag}, got {args.tag}")
    if args.stable and not re.fullmatch(
        r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version
    ):
        parser.error(
            f"a stable GitHub release requires a MAJOR.MINOR.PATCH version, got {version}"
        )

    versions = {
        "CITATION.cff": yaml.safe_load(
            (ROOT / "CITATION.cff").read_text(encoding="utf-8")
        ).get("version"),
        "codemeta.json": json.loads(
            (ROOT / "codemeta.json").read_text(encoding="utf-8")
        ).get("version"),
    }
    for filename, recorded in versions.items():
        if recorded != version:
            parser.error(f"{filename} version {recorded!r} must match {version}")

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if not re.search(
        rf"^## \[{re.escape(version)}\](?: - .+)?$", changelog, re.MULTILINE
    ):
        parser.error(f"CHANGELOG.md needs an entry for {version}")

    print(f"Release metadata match {expected_tag}.")


if __name__ == "__main__":
    main()
