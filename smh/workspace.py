"""Copies of a project, so that several mutants can be tried at once.

`smh mutate` changes source files and reruns the check. To try mutants in
parallel, each worker gets its own copy of the smallest directory holding the
config and every file to mutate, and runs the check there. The originals are
never touched by parallel workers.

Most of a copy is real files: an interpreter resolves symlinks to find a
script's directory (Python's sys.path[0], Node's module resolution), so a
probe reached through a link would import the original code. Directories that
are large and never mutated (dependencies, build output, version control) are
linked instead, unless they hold a file to mutate. A `node_modules` directory
is rebuilt one level deep instead: workspace packages (npm, yarn, pnpm) are
relative links into the project, and must lead into the copy, not back to the
original.

Even so, a copy may not redirect everything (a loader with its own idea of
paths), so `smh mutate` first checks that a crash written into a copy is seen.
"""
from __future__ import annotations

import ctypes
import os
import shlex
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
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
# Rebuilt one level deep (and two for @scope directories), so that the
# relative links of workspace packages lead into the copy.
NODE_MODULES = "node_modules"
# A copy larger than this is not worth making for each worker.
MAX_FILES = 100_000
MAX_BYTES = 1024 * 1024 * 1024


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
            if entry.name in SKIPPED or _linked(entry, needed, heavy) or entry.name == NODE_MODULES:
                continue
            yield from _walk(entry.path, needed, heavy or entry.name in LINKED)
        elif entry.is_file():
            yield entry.path, "file"


def _copy(src: str, dst: str, needed: set, heavy: bool = False, fresh_builds: bool = False,
          root: Optional[str] = None) -> None:
    root = root or src
    os.makedirs(dst, exist_ok=True)
    for entry in os.scandir(src):
        target = os.path.join(dst, entry.name)
        if entry.is_symlink():
            _relink(entry, src, target, root)
        elif entry.is_dir():
            if entry.name in SKIPPED:
                continue
            if fresh_builds and not heavy and entry.name in BUILD_OUTPUT and entry.path not in needed:
                os.makedirs(target)
            elif entry.name == NODE_MODULES and not heavy and entry.path not in needed:
                _copy_shallow(entry.path, target, root, depth=1)
            elif _linked(entry, needed, heavy):
                os.symlink(entry.path, target)
            else:
                _copy(entry.path, target, needed, heavy or entry.name in LINKED, fresh_builds, root)
        else:
            _copy_file(entry.path, target)


def _relink(entry: os.DirEntry, src: str, target: str, root: str) -> None:
    """Copy a symlink: a relative one leading inside `root` keeps leading
    inside the copy; one leading out of it keeps leading to the same place."""
    link = os.readlink(entry.path)
    if not os.path.isabs(link) and not _inside(os.path.join(src, link), root):
        link = os.path.realpath(entry.path)
    os.symlink(link, target)


def _copy_shallow(src: str, dst: str, root: str, depth: int) -> None:
    """A node_modules directory: its links copied (workspace packages lead
    into the copy), its files copied, its directories linked, except @scope
    directories, which are treated the same way one level further down."""
    os.makedirs(dst)
    for entry in os.scandir(src):
        target = os.path.join(dst, entry.name)
        if entry.is_symlink():
            _relink(entry, src, target, root)
        elif entry.is_dir():
            if depth > 0 and entry.name.startswith("@"):
                _copy_shallow(entry.path, target, root, depth - 1)
            else:
                os.symlink(entry.path, target)
        else:
            _copy_file(entry.path, target)


def _clonefile():
    """macOS clonefile(2): a copy-on-write copy that costs no disk space."""
    if sys.platform != "darwin":
        return None
    try:
        fn = ctypes.CDLL(None, use_errno=True).clonefile
    except (OSError, AttributeError):
        return None
    fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    return fn


_CLONE = _clonefile()


def _copy_file(src: str, dst: str) -> None:
    if _CLONE is not None and _CLONE(os.fsencode(src), os.fsencode(dst), 0) == 0:
        return
    shutil.copy2(src, dst)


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
        self.dirs = [os.path.join(self.dir, str(i), os.path.basename(self.root) or "root") for i in range(self.count)]
        try:
            # Mostly waiting on the file system, so threads make it faster.
            with ThreadPoolExecutor(max_workers=min(self.count, 8)) as pool:
                for _ in pool.map(lambda d: _copy(self.root, d, needed, fresh_builds=self.fresh_builds), self.dirs):
                    pass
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


def _inside(path: str, root: str) -> bool:
    path, root = os.path.realpath(path), os.path.realpath(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def bypasses(command: Optional[str], base: str, root: str) -> Optional[str]:
    """The path in a command, run from `base`, that a copy of `root` would not
    redirect: one naming a file under `root` absolutely (the copy would still
    run the original), or a relative one climbing out of `root`. None if none."""
    if not command:
        return None
    try:
        tokens = shlex.split(command)
    except ValueError:
        return None
    for token in tokens:
        for part in {token, token.split("=", 1)[-1]}:
            if not part or part.startswith("-"):
                continue
            if os.path.isabs(part):
                if _inside(part, root):
                    return part
            elif os.sep in part or part.startswith("."):
                resolved = os.path.normpath(os.path.join(base, part))
                if os.path.exists(resolved) and not _inside(resolved, root):
                    return part
    return None
