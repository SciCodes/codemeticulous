from __future__ import annotations

import errno
import os
import shutil
import stat
import subprocess
import sys
from contextlib import ExitStack
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from uuid import uuid4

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


@dataclass
class _Directory:
    """Use relative names with a directory fd, or a pinned path on Windows."""

    path: Path
    fd: int | None

    def entry(self, name: str) -> Path:
        return self.path / name if self.fd is None else Path(name)

    def stat(self, name: str) -> os.stat_result:
        return os.stat(self.entry(name), dir_fd=self.fd, follow_symlinks=False)

    def mkdir(self, name: str, mode: int = 0o777) -> None:
        os.mkdir(self.entry(name), mode, dir_fd=self.fd)

    def open_child(self, name: str, handles: ExitStack) -> _Directory:
        return _open_directory(self.path / name, self.entry(name), self.fd, handles)


def _open_directory(
    path: Path, entry: Path, parent_fd: int | None, handles: ExitStack
) -> _Directory:
    if os.name == "nt":
        from ._windows import pin_directory

        handles.enter_context(pin_directory(path))
        return _Directory(path, None)
    fd = os.open(entry, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    handles.callback(os.close, fd)
    return _Directory(path, fd)


def _copy_resource_tree(source: Traversable, parent: _Directory, name: str) -> None:
    parent.mkdir(name)
    with ExitStack() as handles:
        directory = parent.open_child(name, handles)
        for child in source.iterdir():
            if child.is_dir():
                _copy_resource_tree(child, directory, child.name)
            else:
                flags = (
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                )
                with child.open("rb") as src:
                    fd = os.open(
                        directory.entry(child.name), flags, 0o666, dir_fd=directory.fd
                    )
                    with os.fdopen(fd, "wb") as dst:
                        shutil.copyfileobj(src, dst)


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

    return Path(os.fsdecode(result.stdout.removesuffix(b"\n")))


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


def _rename(src: _Directory, name: str, dst: _Directory, target: str) -> None:
    os.rename(src.entry(name), dst.entry(target), src_dir_fd=src.fd, dst_dir_fd=dst.fd)


def _rename_noreplace(src: _Directory, name: str, dst: _Directory, target: str) -> None:
    """Publish a staged directory only if the destination name is still free."""
    if os.name == "nt":
        # Windows rename already fails if the destination exists.
        src.entry(name).rename(dst.entry(target))
        return

    import ctypes

    if sys.platform == "darwin":
        symbol = "renameatx_np"
        flags = 0x4  # RENAME_EXCL
    elif sys.platform.startswith(("linux", "freebsd")):
        symbol = "renameat2"
        flags = 0x1  # RENAME_NOREPLACE
    else:
        raise OSError(
            errno.ENOTSUP, "Atomic no-replace rename is unavailable", dst.path / target
        )

    rename = getattr(ctypes.CDLL(None, use_errno=True), symbol, None)
    if rename is None:
        raise OSError(
            errno.ENOTSUP,
            f"Atomic no-replace rename requires {symbol}",
            dst.path / target,
        )
    rename.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    rename.restype = ctypes.c_int
    if rename(src.fd, os.fsencode(name), dst.fd, os.fsencode(target), flags) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), dst.path / target)


def _withdraw_install(
    parent: _Directory, name: str, stage: _Directory, installed: os.stat_result
) -> None:
    try:
        current = parent.stat(name)
    except FileNotFoundError:
        return
    if not os.path.samestat(installed, current):
        return
    _rename(parent, name, stage, "withdrawn")
    if os.path.samestat(installed, stage.stat("withdrawn")):
        _rename(stage, "withdrawn", stage, "new")
    else:
        _rename_noreplace(stage, "withdrawn", parent, name)


def _cleanup_stage(
    parent: _Directory, stage_name: str, identity: os.stat_result
) -> None:
    try:
        if not os.path.samestat(parent.stat(stage_name), identity):
            return
        os.rmdir(parent.entry(stage_name), dir_fd=parent.fd)
    except FileNotFoundError:
        pass
    except OSError as exc:
        # Leave a nonempty staging directory for recovery if rollback failed.
        if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):
            raise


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

    staged = []
    with ExitStack() as handles:
        root = _open_directory(
            Path(project.anchor), Path(project.anchor), None, handles
        )
        for component in project.parts[1:]:
            root = root.open_child(component, handles)
        for destination in destinations:
            parent = root
            for component in destination.parent.relative_to(project).parts:
                try:
                    parent.mkdir(component)
                except FileExistsError:
                    pass
                parent = parent.open_child(component, handles)
            stage_name = f".{name}-{uuid4().hex}"
            parent.mkdir(stage_name, 0o700)
            handles.callback(
                _cleanup_stage, parent, stage_name, parent.stat(stage_name)
            )
            stage = parent.open_child(stage_name, handles)
            handles.callback(
                shutil.rmtree, stage.entry("new"), ignore_errors=True, dir_fd=stage.fd
            )
            _copy_resource_tree(source, stage, "new")
            staged.append((parent, stage, destination))

        with ExitStack() as rollback:
            for parent, stage, destination in staged:
                _check_destination(destination, force)
                _check_parent(parent)
                installed = stage.stat("new")
                if force:
                    try:
                        _rename(parent, name, stage, "previous")
                    except FileNotFoundError:
                        pass
                    else:
                        rollback.callback(
                            _rename_noreplace, stage, "previous", parent, name
                        )
                        if not stat.S_ISDIR(stage.stat("previous").st_mode):
                            raise ValueError(
                                f"Skill destination must be a directory: {destination}"
                            )
                publish = _rename if force else _rename_noreplace
                try:
                    publish(stage, "new", parent, name)
                except FileExistsError as exc:
                    raise FileExistsError(
                        f"{destination} already exists; use --force to replace it"
                    ) from exc
                rollback.callback(_withdraw_install, parent, name, stage, installed)
            for parent, _, _ in staged:
                _check_parent(parent)
            rollback.pop_all()
        if force:
            for _, stage, _ in staged:
                shutil.rmtree(
                    stage.entry("previous"), ignore_errors=True, dir_fd=stage.fd
                )
    return destinations


def _check_parent(parent: _Directory) -> None:
    if parent.fd is not None and (
        parent.path.resolve() != parent.path
        or not os.path.samestat(os.fstat(parent.fd), parent.path.stat())
    ):
        raise ValueError(
            f"Skill destination parent changed during installation: {parent.path}"
        )
