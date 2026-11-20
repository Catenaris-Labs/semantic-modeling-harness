"""Copies of a project, so that several mutants can be tried at once.

`smh mutate` changes source files and reruns the check. To try mutants in
parallel, each worker gets its own copy of the smallest directory holding the
config and every file to mutate, and runs the check there. The originals are
never touched by parallel workers.

Most of a copy is real files: an interpreter resolves symlinks to find a
script's directory (Python's sys.path[0], Node's module resolution), so a
probe reached through a link would import the original code. Directories that
are large and never mutated (dependencies, build output, version control) are
linked instead, unless they hold a file to mutate.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from typing import Iterable, List, Optional

# Linked rather than copied, unless they hold a file to mutate.
LINKED = {".git", ".hg", ".svn", "node_modules", ".lake", ".venv", "venv", "env", "target", "build", "dist",
          ".tox", ".mypy_cache", ".pytest_cache", ".gradle", ".idea", ".vscode"}
# Build output. With a build command, each copy builds into its own, empty
# one: several builds into one linked directory would overwrite each other's
# binaries (and cargo would serialize them on its lock).
BUILD_OUTPUT = {"target", "build", "dist"}
# Left out: caches that would otherwise be shared between copies.
SKIPPED = {"__pycache__"}
# A copy larger than this is not worth making for each worker.
MAX_FILES = 20_000
MAX_BYTES = 500 * 1024 * 1024


class TooLarge(Exception):
    pass


def root_for(paths: Iterable[str]) -> str:
    """The smallest directory holding every path (files or directories)."""
    dirs = [p if os.path.isdir(p) else os.path.dirname(p) for p in (os.path.abspath(p) for p in paths)]
    return os.path.commonpath(dirs)


def plan_size(root: str, keep: List[str]) -> None:
    """Raise TooLarge when copying `root` (as copy() would) is too big."""
    files = size = 0
    for src, _ in _walk(root, _ancestors(root, keep)):
        files += 1
        size += os.lstat(src).st_size
        if files > MAX_FILES or size > MAX_BYTES:
            raise TooLarge(f"{root} has more than {MAX_FILES} files or {MAX_BYTES // 2**20} MB to copy")


def _ancestors(root: str, keep: List[str]) -> set:
    """Directories under `root` that hold a file to mutate: these are never linked."""
    out = set()
    for path in keep:
        d = os.path.dirname(os.path.abspath(path))
        while d.startswith(root) and d not in out:
            out.add(d)
            d = os.path.dirname(d)
    return out


def _linked(entry: os.DirEntry, needed: set, heavy: bool) -> bool:
    """Link this directory instead of copying it? Inside a heavy directory
    (entered only for a mutated file), every directory off that path is linked."""
    return entry.path not in needed and (heavy or entry.name in LINKED)


def _walk(src: str, needed: set, heavy: bool = False):
    """(file, kind) for every regular file a copy would contain."""
    for entry in os.scandir(src):
        if entry.is_symlink():
            continue
        if entry.is_dir():
            if entry.name in SKIPPED or _linked(entry, needed, heavy):
                continue
            yield from _walk(entry.path, needed, heavy or entry.name in LINKED)
        elif entry.is_file():
            yield entry.path, "file"


def _copy(src: str, dst: str, needed: set, heavy: bool = False, fresh_builds: bool = False) -> None:
    os.makedirs(dst, exist_ok=True)
    for entry in os.scandir(src):
        target = os.path.join(dst, entry.name)
        if entry.is_symlink():
            os.symlink(os.readlink(entry.path), target)
        elif entry.is_dir():
            if entry.name in SKIPPED:
                continue
            if fresh_builds and not heavy and entry.name in BUILD_OUTPUT and entry.path not in needed:
                os.makedirs(target)
            elif _linked(entry, needed, heavy):
                os.symlink(entry.path, target)
            else:
                _copy(entry.path, target, needed, heavy or entry.name in LINKED, fresh_builds)
        else:
            shutil.copy2(entry.path, target)


class Copies:
    """`count` copies of `root`, removed on exit. `path(i, p)` maps an original
    path under `root` to its place in copy i."""

    def __init__(self, root: str, count: int, keep: List[str], fresh_builds: bool = False):
        self.root = root
        self.count = count
        self.keep = keep
        self.fresh_builds = fresh_builds
        self.dir: Optional[str] = None
        self.dirs: List[str] = []

    def __enter__(self) -> "Copies":
        self.dir = tempfile.mkdtemp(prefix="smh-mutate-")
        needed = _ancestors(self.root, self.keep)
        try:
            for i in range(self.count):
                d = os.path.join(self.dir, str(i), os.path.basename(self.root) or "root")
                _copy(self.root, d, needed, fresh_builds=self.fresh_builds)
                self.dirs.append(d)
        except BaseException:
            shutil.rmtree(self.dir, ignore_errors=True)
            raise
        return self

    def path(self, i: int, original: str) -> str:
        rel = os.path.relpath(os.path.abspath(original), self.root)
        return os.path.normpath(os.path.join(self.dirs[i], rel))

    def __exit__(self, *exc: object) -> None:
        if self.dir:
            shutil.rmtree(self.dir, ignore_errors=True)


def mentions(command: Optional[str], root: str) -> bool:
    """Whether a command names a path inside `root` absolutely: in a copy it
    would still run the original files."""
    if not command:
        return False
    forms = {root, os.path.realpath(root)}
    return any(f in command for f in forms if f not in ("/", ""))
