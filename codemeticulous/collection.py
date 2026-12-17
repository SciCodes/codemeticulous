from __future__ import annotations

import os
import stat
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from codemeticulous.validation import Finding

FileOutcome = Literal["passed", "failed", "unreadable", "malformed", "incomplete"]


class FindingCount(TypedDict):
    check: str
    files: int
    keyword: NotRequired[str]


class SummaryRecord(TypedDict):
    type: str
    files: int
    passed: int
    failed: int
    unreadable: int
    malformed: int
    discovery_errors: int
    incomplete: NotRequired[int]
    warnings: NotRequired[int]
    top_findings: list[FindingCount]


def _excluded(directory: Path, root: Path, patterns: tuple[str, ...]) -> bool:
    if not patterns:
        return False
    relative = directory.relative_to(root).as_posix()
    return any(
        fnmatchcase(relative if "/" in pattern else directory.name, pattern)
        for pattern in patterns
    )


def collection_paths(
    explicit_paths: tuple[str, ...],
    roots: tuple[Path, ...],
    excludes: tuple[str, ...],
    on_error: Callable[[OSError], None],
) -> Iterator[str]:
    yield from explicit_paths
    if not roots:
        return
    seen = {os.path.abspath(path) for path in explicit_paths}
    for root in roots:
        for directory, children, files in os.walk(root, onerror=on_error):
            parent = Path(directory)
            children[:] = sorted(
                name
                for name in children
                if not _excluded(parent / name, root, excludes)
            )
            if "codemeta.json" not in files:
                continue
            path = parent / "codemeta.json"
            try:
                mode = path.lstat().st_mode
            except OSError as exc:
                on_error(exc)
                continue
            absolute = os.path.abspath(path)
            if stat.S_ISREG(mode) and absolute not in seen:
                seen.add(absolute)
                yield str(path)


@dataclass
class CollectionSummary:
    outcomes: Counter[FileOutcome] = field(default_factory=Counter)
    findings: Counter[tuple[str, str]] = field(default_factory=Counter)
    discovery_errors: int = 0
    warnings: int = 0

    @property
    def files(self) -> int:
        return self.outcomes.total()

    def record(self, outcome: FileOutcome, findings: list[Finding]) -> None:
        self.outcomes[outcome] += 1
        self.warnings += sum(f.get("severity") == "warning" for f in findings)
        if outcome == "failed" or any(f.get("severity") == "warning" for f in findings):
            self.findings.update(
                {(finding["check"], finding.get("keyword", "")) for finding in findings}
            )

    def as_record(self) -> SummaryRecord:
        top_findings = []
        for (check, keyword), count in sorted(
            self.findings.items(), key=lambda entry: (-entry[1], entry[0])
        ):
            group: FindingCount = {"check": check, "files": count}
            if keyword:
                group["keyword"] = keyword
            top_findings.append(group)
        record: SummaryRecord = {
            "type": "summary",
            "files": self.files,
            "passed": self.outcomes["passed"],
            "failed": self.outcomes["failed"],
            "unreadable": self.outcomes["unreadable"],
            "malformed": self.outcomes["malformed"],
            "discovery_errors": self.discovery_errors,
            "top_findings": top_findings,
        }
        if self.outcomes["incomplete"]:
            record["incomplete"] = self.outcomes["incomplete"]
        if self.warnings:
            record["warnings"] = self.warnings
        return record
