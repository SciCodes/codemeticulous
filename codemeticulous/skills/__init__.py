from __future__ import annotations

import os
import shutil
import subprocess
from contextlib import ExitStack
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from tempfile import mkdtemp

SKILL_NAMES = ("research-software-metadata",)

AGENT_DIRECTORIES = {
    "codex": (Path(".agents/skills"),),
    "copilot": (Path(".agents/skills"),),
    "claude": (Path(".claude/skills"),),
    "all": (
        Path(".agents/skills"),
        Path(".claude/skills"),
    ),
}


def bundled_skill(name: str) -> Traversable:
    if name not in SKILL_NAMES:
        raise ValueError(f"Unknown bundled skill: {name}")

    return files(__package__).joinpath(name)


def _copy_resource_tree(source: Traversable, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)

    for child in source.iterdir():
        target = destination / child.name

        if child.is_dir():
            _copy_resource_tree(child, target)
        else:
            with child.open("rb") as source_file, target.open("wb") as target_file:
                shutil.copyfileobj(source_file, target_file)


def git_repository_root(start: Path | None = None) -> Path:
    """Return the Git repository root containing *start*."""

    working_directory = (start or Path.cwd()).resolve()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=working_directory,
            check=True,
            capture_output=True,
        )
    except FileNotFoundError as exc:
        raise ValueError("Git is required to install a bundled skill") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError(
            "Skill installation must be run from inside a Git repository"
        ) from exc

    return Path(os.fsdecode(result.stdout.removesuffix(b"\n"))).resolve()


def _check_destination(project: Path, destination: Path, force: bool) -> Path:
    if destination.is_symlink():
        raise ValueError(f"Skill destination must not be a symlink: {destination}")
    try:
        resolved = destination.resolve()
    except RuntimeError as exc:
        raise ValueError(f"Cannot resolve skill destination: {destination}") from exc
    if resolved == project:
        raise ValueError(
            f"Skill destination resolves to the Git repository root: {destination}"
        )
    if not resolved.is_relative_to(project):
        raise ValueError(
            f"Skill destination is outside the Git repository: {destination}"
        )
    if destination.exists():
        if not force:
            raise FileExistsError(
                f"{destination} already exists; use --force to replace it"
            )
        if not destination.is_dir():
            raise ValueError(f"Skill destination must be a directory: {destination}")
    return resolved


def install_skill(
    name: str,
    agent: str = "codex",
    force: bool = False,
) -> list[Path]:
    if agent not in AGENT_DIRECTORIES:
        raise ValueError(f"Unsupported coding agent: {agent}")

    source = bundled_skill(name)
    project = git_repository_root()
    destinations: dict[Path, Path] = {}
    for relative_directory in AGENT_DIRECTORIES[agent]:
        destination = project / relative_directory / name
        resolved = _check_destination(project, destination, force)
        destinations.setdefault(resolved, destination)

    staged: list[tuple[Path, Path]] = []
    completed = False
    try:
        for destination in destinations:
            destination.parent.mkdir(parents=True, exist_ok=True)
            staging = Path(mkdtemp(prefix=f".{name}-", dir=destination.parent))
            staged.append((destination, staging))
            _copy_resource_tree(source, staging / "new")

        with ExitStack() as rollback:
            for destination, staging in staged:
                _check_destination(project, destination, force)
                previous = staging / "previous"
                if destination.exists():
                    destination.rename(previous)
                    rollback.callback(previous.rename, destination)
                prepared = staging / "new"
                prepared.rename(destination)
                rollback.callback(destination.rename, prepared)
            rollback.pop_all()
        completed = True
    finally:
        for _, staging in staged:
            # Keep the backup available if restoring it failed.
            if completed or not (staging / "previous").exists():
                shutil.rmtree(staging, ignore_errors=True)

    return list(destinations.values())
