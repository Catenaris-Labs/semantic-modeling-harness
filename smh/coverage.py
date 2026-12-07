"""Line coverage of the code under test during a check (`smh check --coverage`).

Which lines of the implementation's source did the checked cases run? smh
asks each language's own runtime, through the environment of the
implementation's processes, so probes need no change:

  * Python: a `sitecustomize` module put first on PYTHONPATH records the lines
    run in the files asked about (`sys.monitoring` from Python 3.12, else
    `sys.settrace`), and writes them when the process exits.
  * JavaScript and TypeScript run by Node: NODE_V8_COVERAGE makes Node write
    V8's block coverage when it exits.
  * C, C++, Rust and anything else built with LLVM's source-based coverage
    (`clang -fprofile-instr-generate -fcoverage-mapping`, or
    `RUSTFLAGS="-C instrument-coverage"`): LLVM_PROFILE_FILE says where the
    profile goes; `llvm-profdata` and `llvm-cov` read it with the instrumented
    binaries or libraries given by `--coverage-object`.

A line counts when it holds code: for Python, the lines its compiled code
starts statements on; for LLVM, the lines `llvm-cov` reports; for JavaScript
and TypeScript, lines with code other than brackets and separators. Coverage
says what ran, not what the check compared: `smh mutate` measures that.
"""
from __future__ import annotations

import dis
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import mutate as mutate_mod

PYTHON = {".py"}
NODE = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}
LLVM = {".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".rs", ".m", ".mm", ".swift"}

# Written into a directory put first on PYTHONPATH. Kept free of anything a
# probe could notice: it imports only the standard library, chains to any
# sitecustomize further down the path, and does nothing without its variables.
_SITECUSTOMIZE = r'''
import os as _os
import sys as _sys


def _smh_coverage():
    import atexit, json
    files = set(json.loads(_os.environ["SMH_COVERAGE_PY_FILES"]))
    out = _os.environ["SMH_COVERAGE_OUT"]
    hits = {}
    real = {}

    def target(filename):
        try:
            return real[filename]
        except KeyError:
            path = _os.path.realpath(_os.path.abspath(filename))
            real[filename] = path if path in files else None
            return real[filename]

    if hasattr(_sys, "monitoring"):
        mon = _sys.monitoring
        tool = next((t for t in range(5, 0, -1) if mon.get_tool(t) is None), None)
    else:
        mon, tool = None, None
    if tool is not None:
        mon.use_tool_id(tool, "smh coverage")

        def line(code, lineno):
            path = target(code.co_filename)
            if path is not None:
                hits.setdefault(path, set()).add(lineno)
            return mon.DISABLE

        mon.register_callback(tool, mon.events.LINE, line)
        mon.set_events(tool, mon.events.LINE)
    else:
        import threading

        def local(frame, event, arg):
            if event == "line":
                hits[frame_path[frame.f_code]].add(frame.f_lineno)
            return local

        frame_path = {}

        def call(frame, event, arg):
            code = frame.f_code
            if code not in frame_path:
                path = target(code.co_filename)
                if path is None:
                    return None
                frame_path[code] = path
                hits.setdefault(path, set())
            return local

        _sys.settrace(call)
        threading.settrace(call)

    def write():
        _os.makedirs(out, exist_ok=True)
        name = _os.path.join(out, "py-%d.json" % _os.getpid())
        with open(name, "w") as f:
            json.dump({p: sorted(ls) for p, ls in hits.items()}, f)

    atexit.register(write)


if _os.environ.get("SMH_COVERAGE_OUT") and _os.environ.get("SMH_COVERAGE_PY_FILES"):
    try:
        _smh_coverage()
    except Exception as _e:  # coverage must never change what the probe does
        _sys.stderr.write("smh coverage: not recording: %r\n" % (_e,))

# Then whatever sitecustomize the environment would have run without smh.
_here = _os.path.dirname(_os.path.abspath(__file__))
_saved = list(_sys.path)
_sys.path[:] = [p for p in _sys.path if _os.path.abspath(p or ".") != _here]
del _sys.modules["sitecustomize"]
try:
    import sitecustomize  # noqa: F401
except ImportError:
    pass
finally:
    _sys.path[:] = _saved
'''


class Target:
    """A source file to measure, optionally only lines lo..hi."""

    def __init__(self, spec: str):
        path, lines = mutate_mod.parse_source(spec)
        if not os.path.isfile(path):
            raise ValueError(f"--coverage: source file not found: {path}")
        self.spec = spec
        self.path = os.path.realpath(os.path.abspath(path))
        self.shown = path
        self.lines = lines
        self.ext = os.path.splitext(path)[1].lower()
        if self.ext not in PYTHON | NODE | LLVM:
            raise ValueError(f"--coverage: no way to measure {path!r}: smh measures Python, JavaScript and "
                             "TypeScript run by Node, and code built with LLVM's source-based coverage "
                             f"({', '.join(sorted(LLVM))})")
        with open(path, encoding="utf-8", newline="") as f:
            self.text = f.read()

    def within(self, line: int) -> bool:
        return self.lines is None or self.lines[0] <= line <= self.lines[1]


def targets_from(specs: Iterable[str]) -> List[Target]:
    """--coverage arguments, with @LIST files read as one spec per line."""
    out: List[Target] = []
    for spec in specs:
        if spec.startswith("@"):
            with open(spec[1:], encoding="utf-8") as f:
                out.extend(Target(line.strip()) for line in f
                           if line.strip() and not line.lstrip().startswith("#"))
        else:
            out.append(Target(spec))
    return out


# ---------------------------------------------------------------- which lines hold code

def python_lines(text: str, filename: str) -> Set[int]:
    """Lines Python's compiled code starts a statement on."""
    lines: Set[int] = set()
    todo = [compile(text, filename, "exec", dont_inherit=True)]
    while todo:
        code = todo.pop()
        lines.update(line for _, line in dis.findlinestarts(code) if line is not None and line > 0)
        todo.extend(c for c in code.co_consts if hasattr(c, "co_code"))
    return lines


_PUNCTUATION = set("{}()[];, \t\r")


_STRIP_TS = r"""
const m = require("module"); let text = "";
process.stdin.setEncoding("utf8"); process.stdin.on("data", c => { text += c });
process.stdin.on("end", () => process.stdout.write(m.stripTypeScriptTypes(text, { mode: "strip" })));
"""


def _strip_types(text: str) -> Optional[str]:
    """TypeScript as Node runs it: types replaced by spaces, so offsets stay put.
    None when Node cannot strip it here (old Node, syntax it cannot strip)."""
    if not shutil.which("node"):
        return None
    try:
        p = subprocess.run(["node", "--no-warnings", "-e", _STRIP_TS], input=text, capture_output=True,
                           text=True, encoding="utf-8", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout if p.returncode == 0 and len(p.stdout) == len(text) else None


_stripped: Dict[str, Optional[str]] = {}


def node_lines(text: str, ext: str) -> Dict[int, List[int]]:
    """Lines with code, and for each the character offsets of that code. In
    TypeScript, lines that are only types do not count: Node never runs them."""
    if ext in (".ts", ".mts", ".cts"):
        if text not in _stripped:
            _stripped[text] = _strip_types(text)
        text = _stripped[text] or text
        ext = ".js"
    mask = mutate_mod.code_mask(text, ext)
    out: Dict[int, List[int]] = {}
    line = 1
    for i, ch in enumerate(text):
        if ch == "\n":
            line += 1
        elif mask[i] and not ch.isspace():
            out.setdefault(line, []).append(i)
        elif not mask[i] and ch in "\"'`" and (i == 0 or mask[i - 1]):
            out.setdefault(line, []).append(i)      # a line that is only a string literal still runs
    return {n: offs for n, offs in out.items() if any(text[i] not in _PUNCTUATION for i in offs)}


def _utf16_offsets(text: str) -> List[int]:
    """For each character, its offset in UTF-16 code units (what V8 counts)."""
    out, k = [], 0
    for ch in text:
        out.append(k)
        k += 2 if ord(ch) > 0xFFFF else 1
    return out


# ---------------------------------------------------------------- collecting

class Collector:
    """Sets up each implementation's environment and reads back what ran."""

    def __init__(self, targets: List[Target], objects: List[str]):
        self.targets = targets
        self.objects = [os.path.abspath(o) for o in objects]
        self.root = tempfile.mkdtemp(prefix="smh-coverage-")
        self.py_files = sorted({t.path for t in targets if t.ext in PYTHON})
        if self.py_files:
            os.makedirs(os.path.join(self.root, "site"))
            with open(os.path.join(self.root, "site", "sitecustomize.py"), "w", encoding="utf-8") as f:
                f.write(_SITECUSTOMIZE)

    def close(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def _dir(self, name: str) -> str:
        return os.path.join(self.root, "runs", str(abs(hash(name))))

    def env(self, name: str) -> Dict[str, str]:
        """The environment for implementation `name`'s processes."""
        env = dict(os.environ)
        out = self._dir(name)
        os.makedirs(out, exist_ok=True)
        if self.py_files:
            site = os.path.join(self.root, "site")
            env["PYTHONPATH"] = site + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
            env["SMH_COVERAGE_OUT"] = out
            env["SMH_COVERAGE_PY_FILES"] = json.dumps(self.py_files)
        if any(t.ext in NODE for t in self.targets):
            env["NODE_V8_COVERAGE"] = os.path.join(out, "v8")
        if any(t.ext in LLVM for t in self.targets):
            os.makedirs(os.path.join(out, "llvm"), exist_ok=True)
            env["LLVM_PROFILE_FILE"] = os.path.join(out, "llvm", "%p-%m.profraw")
        return env

    def result(self, name: str) -> Dict[str, Any]:
        """Per target: the lines holding code and those that ran, for `name`."""
        out = self._dir(name)
        ran: Dict[str, Set[int]] = {}
        seen: Set[str] = set()           # files the implementation loaded at all
        notes: List[str] = []
        for f in glob.glob(os.path.join(out, "py-*.json")):
            with open(f, encoding="utf-8") as fh:
                for path, lines in json.load(fh).items():
                    ran.setdefault(path, set()).update(lines)
                    seen.add(path)
        self._read_v8(os.path.join(out, "v8"), ran, seen)
        llvm_lines: Dict[str, Dict[int, int]] = {}
        if any(t.ext in LLVM for t in self.targets):
            note = self._read_llvm(os.path.join(out, "llvm"), llvm_lines)
            if note:
                notes.append(note)
        files = []
        for t in self.targets:
            if t.ext in PYTHON:
                code = python_lines(t.text, t.path)
            elif t.ext in NODE:
                code = set(node_lines(t.text, t.ext))
            else:
                counts = llvm_lines.get(t.path, {})
                if counts:
                    seen.add(t.path)
                code = set(counts)
                ran.setdefault(t.path, set()).update(n for n, c in counts.items() if c > 0)
            code = {n for n in code if t.within(n)}
            run = {n for n in ran.get(t.path, set()) if n in code}
            files.append({"path": t.shown, "lines": list(t.lines) if t.lines else None,
                          "loaded": t.path in seen, "code": len(code), "run": len(run),
                          "notRun": _ranges(sorted(code - run))})
        loaded = [f for f in files if f["loaded"]]
        total = sum(f["code"] for f in loaded)
        run = sum(f["run"] for f in loaded)
        return {"files": files, "code": total, "run": run,
                "percent": round(100.0 * run / total, 1) if total else None, "notes": notes}

    def _read_v8(self, where: str, ran: Dict[str, Set[int]], seen: Set[str]) -> None:
        by_path = {t.path: t for t in self.targets if t.ext in NODE}
        if not by_path:
            return
        for f in glob.glob(os.path.join(where, "coverage-*.json")):
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
            for script in data.get("result", []):
                url = script.get("url", "")
                if not url.startswith("file://"):
                    continue
                from urllib.parse import unquote, urlparse
                path = os.path.realpath(unquote(urlparse(url).path))
                t = by_path.get(path)
                if t is None:
                    continue
                seen.add(path)
                ranges = [r for fn in script.get("functions", []) for r in fn.get("ranges", [])]
                # Ranges nest; paint outer ones first so inner blocks override them.
                ranges.sort(key=lambda r: (r["startOffset"], -r["endOffset"]))
                lines = node_lines(t.text, t.ext)
                units = _utf16_offsets(t.text)
                hit = ran.setdefault(path, set())
                # Each code character's count is that of the innermost range around it.
                for n, offsets in lines.items():
                    if n in hit:
                        continue
                    for i in offsets:
                        u = units[i]
                        count = None
                        for r in ranges:
                            if r["startOffset"] > u:
                                break
                            if u < r["endOffset"]:
                                count = r["count"]
                        if count:
                            hit.add(n)
                            break

    def _read_llvm(self, where: str, lines: Dict[str, Dict[int, int]]) -> Optional[str]:
        raws = glob.glob(os.path.join(where, "*.profraw"))
        if not raws:
            return ("no LLVM coverage profile was written: build the code with source-based coverage "
                    "(clang -fprofile-instr-generate -fcoverage-mapping, or RUSTFLAGS=\"-C instrument-coverage\")")
        if not self.objects:
            return "an LLVM coverage profile was written, but no --coverage-object names the instrumented binary"
        profdata, cov = llvm_tool("llvm-profdata"), llvm_tool("llvm-cov")
        if profdata is None or cov is None:
            return "llvm-profdata and llvm-cov are needed to read LLVM coverage, and were not found"
        merged = os.path.join(where, "merged.profdata")
        p = subprocess.run([profdata, "merge", "-sparse", "-o", merged, *raws], capture_output=True, text=True)
        if p.returncode != 0:
            return f"llvm-profdata failed: {(p.stderr or p.stdout).strip().splitlines()[-1:]}"
        args = [cov, "export", "-format=lcov", "-instr-profile", merged, self.objects[0]]
        for o in self.objects[1:]:
            args += ["-object", o]
        p = subprocess.run(args, capture_output=True, text=True)
        if p.returncode != 0:
            return f"llvm-cov failed: {(p.stderr or p.stdout).strip().splitlines()[-1:]}"
        current: Optional[Dict[int, int]] = None
        for line in p.stdout.splitlines():
            if line.startswith("SF:"):
                current = lines.setdefault(os.path.realpath(line[3:]), {})
            elif line.startswith("DA:") and current is not None:
                n, c = line[3:].split(",")[:2]
                current[int(n)] = max(current.get(int(n), 0), int(c))
        return None


def llvm_tool(name: str) -> Optional[str]:
    """An LLVM tool: on the PATH, from Xcode, or from Rust's llvm-tools component."""
    found = shutil.which(name)
    if found:
        return found
    for d in os.environ.get("PATH", "").split(os.pathsep):     # Debian and Ubuntu: llvm-cov-18
        hits = sorted(glob.glob(os.path.join(d, name + "-[0-9]*")), reverse=True)
        if hits:
            return hits[0]
    if sys.platform == "darwin" and shutil.which("xcrun"):
        p = subprocess.run(["xcrun", "--find", name], capture_output=True, text=True)
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.strip()
    if shutil.which("rustc"):
        p = subprocess.run(["rustc", "--print", "sysroot"], capture_output=True, text=True)
        if p.returncode == 0:
            hits = glob.glob(os.path.join(p.stdout.strip(), "lib", "rustlib", "*", "bin", name))
            if hits:
                return hits[0]
    return None


def _ranges(lines: List[int]) -> List[str]:
    """[3, 4, 5, 9] -> ["3-5", "9"]."""
    out: List[str] = []
    for n in lines:
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return [f"{a}" if a == b else f"{a}-{b}" for a, b in out]


def summary(name: str, cov: Dict[str, Any]) -> List[str]:
    """Lines to print for one implementation."""
    loaded = [f for f in cov["files"] if f["loaded"]]
    if not loaded:
        msg = f"coverage  {name}: none of the --coverage files ran"
        return [msg + (f" ({cov['notes'][0]})" if cov["notes"] else "")]
    where = ", ".join(f["path"] + (f":{f['lines'][0]}-{f['lines'][1]}" if f["lines"] else "") for f in loaded)
    out = [f"coverage  {name}: {cov['run']} of {cov['code']} lines with code ran ({cov['percent']}%) in {where}"]
    for f in loaded:
        if f["notRun"]:
            shown = f["notRun"][:12]
            more = f" and {len(f['notRun']) - 12} more" if len(f["notRun"]) > 12 else ""
            out.append(f"          not run in {f['path']}: lines {', '.join(shown)}{more}")
    return out
