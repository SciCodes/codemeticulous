from __future__ import annotations

import errno
import os
import shutil
import subprocess
import sys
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


def _check_destination(destination: Path, force: bool) -> None:
    if destination.is_symlink():
        raise ValueError(f"Skill destination must not be a symlink: {destination}")
    try:
        resolved = destination.resolve()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Cannot resolve skill destination: {destination}") from exc
    if resolved != destination:
        raise ValueError(
            f"Skill destination redirected from the expected path {destination} to {resolved}"
        )
    if destination.exists():
        if not force:
            raise FileExistsError(
                f"{destination} already exists; use --force to replace it"
            )
        if not destination.is_dir():
            raise ValueError(f"Skill destination must be a directory: {destination}")


def _rename_noreplace(source: Path, destination: Path) -> None:
    """Publish a staged directory only if the destination name is still free."""
    if os.name == "nt":
        # Windows rename already fails if the destination exists.
        source.rename(destination)
        return

    import ctypes

    if sys.platform == "darwin":
        symbol = "renameatx_np"
        at_fdcwd, flags = -2, 0x4  # AT_FDCWD, RENAME_EXCL
    elif sys.platform.startswith(("linux", "freebsd")):
        symbol = "renameat2"
        at_fdcwd, flags = -100, 0x1  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise OSError(
            errno.ENOTSUP, "Atomic no-replace rename is unavailable", destination
        )

    rename = getattr(ctypes.CDLL(None, use_errno=True), symbol, None)
    if rename is None:
        raise OSError(
            errno.ENOTSUP, f"Atomic no-replace rename requires {symbol}", destination
        )
    rename.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    rename.restype = ctypes.c_int
    if (
        rename(at_fdcwd, os.fsencode(source), at_fdcwd, os.fsencode(destination), flags)
        != 0
    ):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), destination)


def _withdraw_install(
    destination: Path, staging: Path, installed: os.stat_result
) -> None:
    # Only reclaim the directory published by this transaction.
    try:
        current = destination.lstat()
    except FileNotFoundError:
        return
    if not os.path.samestat(installed, current):
        return
    withdrawn = staging / "withdrawn"
    destination.rename(withdrawn)
    if os.path.samestat(installed, withdrawn.lstat()):
        withdrawn.rename(staging / "new")
    else:
        # The destination changed during the rename. If restoring it collides
        # again, leave the displaced entry in staging for recovery.
        try:
            _rename_noreplace(withdrawn, destination)
        except OSError as exc:
            raise OSError(
                f"Could not restore {destination}; retained {withdrawn}"
            ) from exc


def install_skill(
    name: str,
    agent: str = "codex",
    force: bool = False,
) -> list[Path]:
    if agent not in AGENT_DIRECTORIES:
        raise ValueError(f"Unsupported coding agent: {agent}")

    source = bundled_skill(name)
    project = git_repository_root()
    destinations = [
        project / directory / name for directory in AGENT_DIRECTORIES[agent]
    ]
    for destination in destinations:
        _check_destination(destination, force)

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
                _check_destination(destination, force)
                prepared = staging / "new"
                installed = prepared.stat()
                if force:
                    if destination.exists():
                        previous = staging / "previous"
                        destination.rename(previous)
                        rollback.callback(_rename_noreplace, previous, destination)
                    prepared.rename(destination)
                else:
                    try:
                        _rename_noreplace(prepared, destination)
                    except FileExistsError as exc:
                        raise FileExistsError(
                            f"{destination} already exists; use --force to replace it"
                        ) from exc
                rollback.callback(_withdraw_install, destination, staging, installed)
            rollback.pop_all()
        completed = True
    finally:
        for _, staging in staged:
            # Keep any entries we could not safely restore.
            if completed or not any(
                os.path.lexists(staging / name) for name in ("previous", "withdrawn")
            ):
                shutil.rmtree(staging, ignore_errors=True)

    return destinations
