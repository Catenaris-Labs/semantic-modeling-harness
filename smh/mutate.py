"""Mutation testing: how strong is a check?

A check that passes may mean the code is right, or that the check could not
have noticed it being wrong (a domain too narrow, an output field not in
`observe`, a judge too lenient). To tell these apart, make many small,
mechanical changes to the implementation ("mutants": `<` to `<=`, `and` to
`or`, `true` to `false`, a constant plus one, a negation dropped, a call or
assignment deleted) and run the
check on each. A mutant the check fails on is killed. A mutant it passes
survives, and points at a blind spot, unless the change does not alter
behavior at all (an equivalent mutant).

Mutations are textual, so they work on most C-like and Python-like languages
without parsing them. Comments and string literals are left alone.

Each mutant ends up as one of:

  killed      the check reports mismatches or rejections;
  crashed     a subject crashed on it (counts as detected);
  timeout     a subject hung on it (counts as detected);
  fixes-known with a baseline, no new failure but known ones gone: the
              check sees the change, which often fixes a known bug (counts
              as detected);
  survived    the check passes: a blind spot, or an equivalent mutant;
  invalid     it does not compile or parse: not a test of the check at all;
  equivalent  it compiles to the same code as the original, so it cannot
              change behavior.

The score counts killed, crashed, timeout and fixes-known among the mutants that are
neither invalid nor equivalent. For each survivor, a second run with a crash
inserted at its line tells whether any case reaches that line: if none does,
the domain is the gap; if some do, the output (observe, judge) is.

Besides generated mutants, `--patch` applies hand-written bugs (unified
diffs), such as the realistic mistakes an agent can write for this code.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import multiprocessing
import queue as queue_mod
import subprocess
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple


class Mutant(NamedTuple):
    path: str
    line: int          # 1-based
    column: int        # 1-based
    operator: str
    before: str        # the source line as it was
    after: str         # the same line, mutated
    text: str          # the whole mutated file


_LINE_COMMENT = {".py": ("#",), ".rb": ("#",), ".sh": ("#",)}
_C_LIKE_COMMENT = ("//",)


# Rust: a quote that starts a character literal ('x', '\n', '\u{1F600}'); any
# other quote starts a lifetime or a label ('a, 'outer). And raw strings,
# r"..." or r#"..."# (also b"r..."), which end at a quote and as many #.
_RUST_CHAR = re.compile(r"'(\\[^']{1,10}|[^\\'\n])'")
_RUST_RAW = re.compile(r'b?r(#*)"')


def code_mask(text: str, ext: str) -> List[bool]:
    """For each character: True when it is code, False inside a comment or string."""
    line_comments = _LINE_COMMENT.get(ext, _C_LIKE_COMMENT)
    block = ext not in _LINE_COMMENT       # /* ... */ in C-like languages
    triple = ext == ".py"                  # Python's """...""" and '''...'''
    rust = ext == ".rs"
    mask = [True] * len(text)
    i, n = 0, len(text)
    while i < n:
        at_line_start = text[text.rfind("\n", 0, i) + 1:i].strip() == ""
        if block and at_line_start and text[i] == "#":
            # A C preprocessor line (#include <x.h>, #define ...), with its continuations.
            j = i
            while True:
                j = text.find("\n", j)
                if j < 0 or text[j - 1] != "\\":
                    break
                j += 1
            j = n if j < 0 else j
        elif any(text.startswith(c, i) for c in line_comments):
            j = text.find("\n", i)
            j = n if j < 0 else j
        elif block and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
        elif rust and text[i] == "'" and not _RUST_CHAR.match(text, i):
            i += 1                         # a lifetime or a label: code
            continue
        elif rust and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")) and _RUST_RAW.match(text, i):
            hashes = _RUST_RAW.match(text, i).group(1)
            start = text.index('"', i) + 1
            j = text.find('"' + hashes, start)
            j = n if j < 0 else j + 1 + len(hashes)
        elif triple and text.startswith(('"""', "'''"), i):
            q = text[i:i + 3]
            j = text.find(q, i + 3)
            j = n if j < 0 else j + 3
        elif text[i] in "\"'`":
            q = text[i]
            j = i + 1
            while j < n and text[j] != q and not (text[j] == "\n" and q != "`"):
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
        else:
            i += 1
            continue
        for k in range(i, j):
            mask[k] = False
        i = j
    return mask


def _const(m: "re.Match[str]") -> str:
    return str(int(m.group(0)) + 1)


# (name, pattern, replacement). A replacement is a string or a function of the match.
OPERATORS: List[Tuple[str, str, object]] = [
    ("< to <=", r"(?<![<>=!-])<(?![<=])", "<="),
    ("<= to <", r"(?<![<>=!])<=(?!=)", "<"),
    ("> to >=", r"(?<![<>=!-])>(?![>=])", ">="),
    (">= to >", r"(?<![<>=!])>=(?!=)", ">"),
    ("=== to !==", r"===", "!=="),
    ("!== to ===", r"!==", "==="),
    ("== to !=", r"(?<![=!<>])==(?!=)", "!="),
    ("!= to ==", r"!=(?!=)", "=="),
    ("&& to ||", r"&&", "||"),
    ("|| to &&", r"\|\|", "&&"),
    ("and to or", r"\band\b", "or"),
    ("or to and", r"\bor\b", "and"),
    ("not dropped", r"\bnot\s+", ""),
    ("! dropped", r"!(?!=)", ""),
    ("true to false", r"\btrue\b", "false"),
    ("false to true", r"\bfalse\b", "true"),
    ("True to False", r"\bTrue\b", "False"),
    ("False to True", r"\bFalse\b", "True"),
    ("constant + 1", r"(?<![\w.])\d+(?![\w.])", _const),
    ("+ to -", r"(?<![+e])\+(?![+=])", "-"),
    ("- to +", r"(?<![-e])-(?![-=>])", "+"),
]


_PY_KEYWORDS = {"return", "def", "class", "if", "elif", "else", "for", "while", "try", "except", "finally",
                "with", "import", "from", "raise", "pass", "break", "continue", "global", "nonlocal",
                "yield", "assert", "async", "await", "lambda", "del", "match", "case"}
_C_KEYWORDS = {"return", "if", "else", "for", "while", "do", "switch", "case", "default", "break", "continue",
               "goto", "const", "let", "var", "function", "class", "import", "export", "throw", "try",
               "catch", "finally", "new", "delete", "typeof", "struct", "enum", "static", "int", "long",
               "short", "char", "bool", "float", "double", "unsigned", "signed", "void", "size_t", "auto",
               "yield", "await", "async"}
# A statement worth deleting: a call, an assignment, or an increment, such as
# `store.add(x)`, `total += 1`, `count++;`. Declarations and control flow are
# left alone, since deleting them mostly breaks the build rather than testing
# the check.
_STATEMENT = re.compile(r"^(\s*)([A-Za-z_][\w.\[\]\->]*)\s*(\(.*\)|[-+*/%|&^]?=(?!=).*|\+\+|--)\s*;?\s*$")


_RAISE = re.compile(r"^(\s*)raise\b")
_THROW = re.compile(r"^(\s*)throw\b")


def _deletions(path: str, text: str, mask: List[bool], line_starts: List[int]) -> List[Tuple[int, str]]:
    """(line number, replacement line) for each statement that can be deleted."""
    ext = os.path.splitext(path)[1].lower()
    python = ext == ".py"
    keywords = _PY_KEYWORDS if python else _C_KEYWORDS
    lines = text.split("\n")
    codes = ["".join(ch if mask[line_starts[no] + i] else " " for i, ch in enumerate(line)).rstrip()
             for no, line in enumerate(lines)]
    out = []
    for no, code in enumerate(codes, 1):
        # A raise or throw left out: the code goes on where it should have
        # failed, a common real bug. (One spanning lines leaves its rest
        # behind, which the syntax check turns into an invalid mutant.)
        thrown = _RAISE.match(code) if python else (_THROW.match(code) if ext in _JS | _TS else None)
        if thrown:
            out.append((no, thrown.group(1) + ("pass" if python else ";")))
            continue
        m = _STATEMENT.match(code)
        if not m or m.group(2).split(".")[0] in keywords:
            continue
        if not python and not code.endswith(";"):
            # JavaScript may leave semicolons out: a line is a whole statement
            # unless it, or the next line, shows that the expression goes on.
            # (Mutants are syntax-checked with node, so a wrong guess is invalid.)
            if ext not in _JS | _TS or code.endswith(_JS_CONTINUES):
                continue
            following = next((c.strip() for c in codes[no:] if c.strip()), "")
            if following.startswith(_JS_CONTINUED):
                continue
        out.append((no, m.group(1) + ("pass" if python else ";")))
    return out


# A line ending this way continues on the next one, and a next line starting
# this way continues the previous one (JavaScript without semicolons).
_JS_CONTINUES = ("{", "(", "[", ",", "+", "-", "*", "/", "%", "&", "|", "^", "=", "?", ":", "<", ">", "!", "~", ".")
_JS_CONTINUED = (".", "?", ":", "[", "(", "+", "-", "*", "/", "%", "&", "|", "^", "=", ",", "<", ">", "`")


def parse_source(spec: str) -> Tuple[str, Optional[Tuple[int, int]]]:
    """`file` or `file:START-END` (1-based, inclusive)."""
    m = re.fullmatch(r"(.+):(\d+)-(\d+)", spec)
    if m:
        lo, hi = int(m.group(2)), int(m.group(3))
        if lo < 1 or lo > hi:
            raise ValueError(f"bad line range in {spec!r}")
        return m.group(1), (lo, hi)
    return spec, None


def _not_an_operator(ext: str, name: str, text: str, s: int, e: int) -> bool:
    """Matches that are syntax rather than an operator, in languages with
    generics and macros: `Vec<u8>` and `Array<number>` (comparisons are
    written with spaces around them, as rustfmt and prettier do), Rust
    macro calls such as `println!(`, and TypeScript non-null assertions."""
    if ext in _RS | _TS and name in ("< to <=", "> to >="):
        return not (s > 0 and text[s - 1].isspace() and e < len(text) and text[e].isspace())
    if ext in _RS and name == "! dropped":
        return s > 0 and (text[s - 1].isalnum() or text[s - 1] == "_")
    if ext in _TS and name == "! dropped":
        # A non-null assertion (`agent!.session`, `f()!`), which only types read.
        return s > 0 and (text[s - 1].isalnum() or text[s - 1] in "_$)]")
    return False


def mutants(path: str, text: str, lines: Optional[Tuple[int, int]] = None) -> List[Mutant]:
    """Every single-change mutant of `text`, in source order, without duplicates."""
    ext = os.path.splitext(path)[1].lower()
    mask = code_mask(text, ext)
    line_starts = [0] + [i + 1 for i, ch in enumerate(text) if ch == "\n"]
    source_lines = text.split("\n")
    found: Dict[str, Mutant] = {}
    for name, pattern, repl in OPERATORS:
        for m in re.finditer(pattern, text):
            s, e = m.start(), m.end()
            if not all(mask[s:e]) or _not_an_operator(ext, name, text, s, e):
                continue
            line = _line_of(line_starts, s)
            if lines and not (lines[0] <= line <= lines[1]):
                continue
            new = repl(m) if callable(repl) else repl  # type: ignore[operator]
            mutated = text[:s] + new + text[e:]
            if mutated == text or mutated in found:
                continue
            col = s - line_starts[line - 1]
            before = source_lines[line - 1]
            after = before[:col] + new + before[col + (e - s):]
            # A changed assertion can only make the code fail less: such
            # survivors are usually weakened checks, so say so in the label.
            label = name + (" (in an assert)" if _ASSERT.match(before) else "")
            found[mutated] = Mutant(path, line, col + 1, label, before, after, mutated)
    for no, replacement in _deletions(path, text, mask, line_starts):
        if lines and not (lines[0] <= no <= lines[1]):
            continue
        mutated_lines = list(source_lines)
        mutated_lines[no - 1] = replacement
        mutated = "\n".join(mutated_lines)
        if mutated != text and mutated not in found:
            col = len(replacement) - len(replacement.lstrip()) + 1
            found[mutated] = Mutant(path, no, col, "statement deleted", source_lines[no - 1], replacement, mutated)
    return sorted(found.values(), key=lambda mu: (mu.line, mu.column, mu.operator))


_ASSERT = re.compile(r"\s*(assert\b|assert\s*\(|console\.assert\s*\(|static_assert\b)")


def _line_of(line_starts: List[int], pos: int) -> int:
    lo, hi = 0, len(line_starts) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if line_starts[mid] <= pos:
            lo = mid
        else:
            hi = mid - 1
    return lo + 1


BACKUP_SUFFIX = ".smh-mutate-backup"


class SourceGuard:
    """Writes mutants into a source file in place, and always puts the original back.

    A backup is kept next to the file while mutating; if a run is killed
    hard, the next run finds it and refuses to start until it is restored.
    """

    def __init__(self, path: str):
        self.path = path
        self.backup = path + BACKUP_SUFFIX
        if os.path.exists(self.backup):
            raise ValueError(f"{self.backup} exists: an earlier `smh mutate` run was interrupted. "
                             f"Check that {path} is the original (e.g. `mv {self.backup} {path}`), then rerun.")
        with open(path, encoding="utf-8", newline="") as f:
            self.original = f.read()

    def __enter__(self) -> "SourceGuard":
        with open(self.backup, "w", encoding="utf-8", newline="") as f:
            f.write(self.original)
        return self

    def write(self, text: str) -> None:
        with open(self.path, "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def __exit__(self, *exc: object) -> None:
        self.write(self.original)
        os.remove(self.backup)


class Candidate(NamedTuple):
    """One change to try: a generated mutant or a patch."""
    label: str                 # "< to <=" or the patch file and its description
    path: str                  # the file the change starts in
    line: int                  # its first changed line, in the original
    column: int
    before: str                # that line, before and after
    after: str
    texts: Dict[str, str]      # every changed file: path -> new text
    patch: bool = False        # a hand-written bug rather than a generated mutant


def from_mutant(mu: Mutant) -> Candidate:
    return Candidate(mu.operator, mu.path, mu.line, mu.column, mu.before, mu.after,
                     {os.path.abspath(mu.path): mu.text})


# --- patches -----------------------------------------------------------------

def _patch_targets(patch_text: str, cwd: str) -> Tuple[int, List[str]]:
    """The -p strip level and the files a unified diff changes."""
    paths = [line[4:].split("\t")[0].strip() for line in patch_text.splitlines() if line.startswith("+++ ")]
    if not paths:
        raise ValueError("not a unified diff (no '+++ ' line)")
    if any(os.path.isabs(p) or ".." in p.split("/") for p in paths):
        raise ValueError("file paths in the diff must be relative to where smh runs, without '..'")
    for strip in (1, 0):
        files = ["/".join(p.split("/")[strip:]) if strip else p for p in paths]
        if all(os.path.isfile(os.path.join(cwd, f)) for f in files):
            return strip, files
    raise ValueError(f"cannot find the files it changes: {', '.join(paths)} "
                     "(paths are relative to where smh runs)")


def _description(patch_text: str) -> str:
    """The first line of text before the diff, if the patch has one."""
    for line in patch_text.splitlines():
        if line.startswith(("--- ", "diff ", "Index: ")):
            break
        text = line.lstrip("#/ ").strip()
        if text:
            return text
    return ""


def from_patch(patch_path: str, cwd: str) -> Candidate:
    """Apply a patch to temporary copies of the files it changes, and capture the result."""
    with open(patch_path, encoding="utf-8") as f:
        patch_text = f.read()
    try:
        strip, files = _patch_targets(patch_text, cwd)
    except ValueError as e:
        raise ValueError(f"{patch_path}: {e}") from None
    if shutil.which("patch") is None:
        raise ValueError("applying patches needs the `patch` command")
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        for rel in files:
            os.makedirs(os.path.dirname(os.path.join(tmp, rel)) or tmp, exist_ok=True)
            shutil.copyfile(os.path.join(cwd, rel), os.path.join(tmp, rel))
        proc = subprocess.run(["patch", f"-p{strip}", "--batch", "--forward", "-s", "-i",
                               os.path.abspath(patch_path)], cwd=tmp, capture_output=True, text=True)
        if proc.returncode != 0:
            raise ValueError(f"{patch_path} does not apply: {(proc.stdout + proc.stderr).strip()}")
        texts = {}
        for rel in files:
            with open(os.path.join(tmp, rel), encoding="utf-8", newline="") as f:
                texts[os.path.abspath(os.path.join(cwd, rel))] = f.read()
    first = sorted(texts)[0]
    with open(first, encoding="utf-8", newline="") as f:
        original = f.read()
    line, before, after = _first_change(original, texts[first])
    desc = _description(patch_text)
    label = os.path.basename(patch_path) + (f": {desc}" if desc else "")
    return Candidate(label, os.path.relpath(first, cwd), line, 1, before, after, texts, patch=True)


def _first_change(old: str, new: str) -> Tuple[int, str, str]:
    a, b = old.split("\n"), new.split("\n")
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag != "equal":
            # An inserted line has no "before", a deleted one no "after".
            before = a[i1] if tag != "insert" and i1 < len(a) else ""
            after = b[j1] if tag != "delete" and j1 < len(b) else ""
            return i1 + 1, before, after
    return 1, "", ""


# --- validity and equivalence ------------------------------------------------

_JS = {".js", ".mjs", ".cjs"}
_TS = {".ts", ".mts", ".cts"}
_C = {".c"}
_CXX = {".cc", ".cpp", ".cxx"}
_RS = {".rs"}

# JavaScript from a TypeScript file: Node's own type stripper (Node 22.13+),
# or, for syntax it cannot strip (enums, parameter properties), the
# project's own `typescript` package, when it can be found from the file.
_TS_TO_JS = r"""
function toJs(file, src) {
  try { return require("node:module").stripTypeScriptTypes(src); }
  catch (e) {
    if (e.code !== "ERR_UNSUPPORTED_TYPESCRIPT_SYNTAX") throw e;
    let ts;
    try { ts = require(require.resolve("typescript", { paths: [require("path").dirname(file)] })); }
    catch { throw e; }
    const out = ts.transpileModule(src, { fileName: file, reportDiagnostics: true,
      compilerOptions: { target: ts.ScriptTarget.ESNext, module: ts.ModuleKind.ESNext } });
    if (out.diagnostics && out.diagnostics.length) {
      throw new SyntaxError(ts.flattenDiagnosticMessageText(out.diagnostics[0].messageText, " "));
    }
    return out.outputText;
  }
}
"""
# Checks TypeScript syntax by turning it into JavaScript, then checks that
# with `node --check`.
_TS_CHECK = _TS_TO_JS + r"""
const fs = require("fs"), os = require("os"), path = require("path"), cp = require("child_process");
const file = process.argv[1];
let js;
try {
  js = toJs(file, fs.readFileSync(file, "utf8"));
} catch (e) { console.error(String(e.message).split("\n")[0]); process.exit(1); }
const out = path.join(os.tmpdir(), `smh-ts-${process.pid}${file.endsWith(".cts") ? ".cjs" : ".mjs"}`);
fs.writeFileSync(out, js);
const r = cp.spawnSync(process.execPath, ["--check", out], { encoding: "utf8" });
fs.unlinkSync(out);
if (r.status !== 0) { console.error((r.stderr || "").trim().split("\n").filter(Boolean).pop() || "syntax error"); process.exit(1); }
"""


def syntax_error(path: str, text: str) -> Optional[str]:
    """Why `text` (already written to `path`) does not parse, or None.

    Python is compiled in process; JavaScript is checked with `node --check`,
    TypeScript with Node's type stripper, and C/C++ with `cc -fsyntax-only`,
    when those are installed. Other languages, Rust included, are not checked
    here: use --build for them (`cargo build`).
    """
    ext = os.path.splitext(path)[1].lower()
    if ext == ".py":
        try:
            compile(text, path, "exec")
        except (SyntaxError, ValueError) as e:
            return f"SyntaxError: {e}"
        return None
    if ext in _JS and shutil.which("node"):
        cmd = ["node", "--check", path]
    elif ext in _TS and shutil.which("node"):
        cmd = ["node", "--no-warnings", "-e", _TS_CHECK, path]
    elif ext in _C | _CXX and shutil.which("cc"):
        cmd = ["cc", "-fsyntax-only", "-w", path] if ext in _C else ["c++", "-fsyntax-only", "-w", path]
    else:
        return None
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        return lines[0] if lines else f"{cmd[0]} failed"
    return None


# Prints the JavaScript of a TypeScript file.
_TS_PRINT = _TS_TO_JS + r"""
const file = process.argv[1];
process.stdout.write(toJs(file, require("fs").readFileSync(file, "utf8")));
"""
# Compiles JavaScript read from stdin as a script, or as an ES module when it
# has import/export, without running it. Nothing else is loaded: with
# --no-lazy --print-bytecode, every function compiled is printed.
_JS_BYTECODE = r"""
const vm = require("vm");
const src = require("fs").readFileSync(0, "utf8");
try { new vm.Script(src, { filename: "x.js" }); }
catch (e) {
  if (!(e instanceof SyntaxError)) throw e;
  new vm.SourceTextModule(src, { identifier: "x.mjs" });
}
"""
_ADDRESS = re.compile(r"0x[0-9a-f]+")
# Comments (dropped), then string, template, keyword and number literals.
_JS_TOKEN = re.compile(r"""//[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`"""
                       r"|\b(?:true|false|null|undefined)\b|(?<![\w$.])(?:0[xXoObB][\da-fA-F_]+|\d[\d_]*(?:\.\d*)?"
                       r"(?:[eE][+-]?\d+)?)n?(?![\w$])|(?<![\w$)\]])\.\d+", re.S)
_SOURCE_POSITION = re.compile(r"^\s*\d+\s+[SEse]>\s*")   # S/E: statement/expression; lower case too


def compiled_form(path: str, text: str) -> Optional[bytes]:
    """What the code compiles to, for spotting mutants that cannot change behavior.

    Python: the marshalled code object. JavaScript and TypeScript: V8
    bytecode. C/C++ and Rust: optimized assembly, when a compiler is
    installed. The file must already hold `text`. Otherwise None.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext == ".py":
        try:
            code = compile(text, os.path.basename(path), "exec")
        except (SyntaxError, ValueError):
            return None
        return repr(_code_signature(code)).encode("utf-8")
    if ext in _C | _CXX and shutil.which("cc"):
        compiler = "cc" if ext in _C else "c++"
        # Compiled from its own directory by base name: the file name lands in
        # the assembly, and copies of the project sit at other paths.
        proc = subprocess.run([compiler, "-S", "-O2", "-w", "-o", "-", os.path.basename(path)],
                              capture_output=True, cwd=os.path.dirname(os.path.abspath(path)))
        return proc.stdout if proc.returncode == 0 else None
    if ext in _JS | _TS and shutil.which("node"):
        # V8 bytecode of every function, compiled eagerly without running the
        # file. The dump also holds Node's own functions, which compile the
        # same way every run; addresses and source positions are dropped.
        if ext in _TS:
            js = subprocess.run(["node", "--no-warnings", "-e", _TS_PRINT, path], capture_output=True, text=True)
            if js.returncode != 0:
                return None
            source = js.stdout
        else:
            with open(path, encoding="utf-8", newline="") as f:
                source = f.read()
        proc = subprocess.run(["node", "--no-warnings", "--experimental-vm-modules", "--no-lazy",
                               "--print-bytecode", "-e", _JS_BYTECODE], input=source, capture_output=True, text=True)
        if proc.returncode != 0:
            return None
        lines = (_SOURCE_POSITION.sub("", _ADDRESS.sub("", line)).strip() for line in proc.stdout.splitlines())
        # The dump shows constant object and array literals only as
        # `<ObjectBoilerplateDescription[2]>`, not their values: compare the
        # literals of the JavaScript (types already removed) as well.
        literals = [m.group() for m in _JS_TOKEN.finditer(source) if not m.group().startswith("/")]
        return ("\n".join(lines) + "\n" + json.dumps(literals)).encode("utf-8")
    if ext in _RS and shutil.which("rustc"):
        # A file that compiles on its own as a library (no `crate::` paths or
        # dependencies); other Rust files get no equivalence check. One codegen
        # unit, so the assembly is one stream; link-dead-code, since small
        # public functions are otherwise left to the crates that inline them.
        proc = subprocess.run(["rustc", "--edition", "2021", "--crate-type", "lib", "--crate-name", "smh_eq", "-O",
                               "-C", "codegen-units=1", "-C", "link-dead-code", "--emit", "asm=-", "-A", "warnings",
                               os.path.basename(path)],
                              capture_output=True, cwd=os.path.dirname(os.path.abspath(path)))
        return proc.stdout if proc.returncode == 0 and proc.stdout else None
    return None


# What a code object does, without where it came from. Since Python 3.11 a
# code object also records line and column positions, so `return True` and
# `return (True)` differ byte for byte; positions cannot change behavior, so
# they are left out. The exception table (3.11+) is kept: it is behavior.
_CODE_FIELDS = ("co_code", "co_names", "co_varnames", "co_freevars", "co_cellvars", "co_flags",
                "co_argcount", "co_posonlyargcount", "co_kwonlyargcount", "co_nlocals", "co_name",
                "co_exceptiontable")


def _code_signature(code: object) -> tuple:
    fields = tuple((f, getattr(code, f)) for f in _CODE_FIELDS if hasattr(code, f))
    consts = tuple(_code_signature(c) if hasattr(c, "co_code") else (type(c).__name__, repr(c))
                   for c in getattr(code, "co_consts"))
    return fields + (("co_consts", consts),)


# --- reachability --------------------------------------------------------------

# A statement that stops the program at once, per language. In Python it is a
# BaseException, so a probe's `except Exception` does not swallow it.
_CRASH = {".py": "raise SystemExit(97)", ".js": "process.exit(97);", ".mjs": "process.exit(97);",
          ".cjs": "process.exit(97);", ".ts": "process.exit(97);", ".mts": "process.exit(97);",
          ".cts": "process.exit(97);", ".c": "__builtin_trap();",
          ".cc": "__builtin_trap();", ".cpp": "__builtin_trap();", ".cxx": "__builtin_trap();",
          ".java": "System.exit(97);", ".go": 'panic("smh: reached")', ".rs": "{ extern crate std; std::process::exit(97); }"}  # also in #![no_std] crates
_CONTINUES = ("elif", "else", "except", "finally", "case", "default", "}", "catch")


def reach_probe(path: str, original: str, line: int) -> Optional[str]:
    """`original` with a crash just before line `line` runs (or just inside it,
    for a line that continues a block such as `else:`). None when unsupported."""
    stmt = _CRASH.get(os.path.splitext(path)[1].lower())
    lines = original.split("\n")
    if stmt is None or not 1 <= line <= len(lines):
        return None
    target = lines[line - 1]
    stripped = target.lstrip()
    indent = target[:len(target) - len(stripped)]
    if not _inside_function(path, lines, line):
        # A crash here would run when the module loads, not when a case runs this line.
        return None
    if stripped.startswith(_CONTINUES):
        # Put it first in the block this line opens.
        nxt = next((l for l in lines[line:] if l.strip()), "")
        inner = nxt[:len(nxt) - len(nxt.lstrip())]
        if len(inner) <= len(indent):
            return None
        return "\n".join(lines[:line] + [inner + stmt] + lines[line:])
    return "\n".join(lines[:line - 1] + [indent + stmt] + lines[line - 1:])


def _statement_start(lines: List[str], line: int) -> Optional[int]:
    """The line opening the expression that line `line` continues: the
    nearest earlier line indented less (`const x = {`, `return f(`), or None."""
    def indent(text: str) -> int:
        return len(text) - len(text.lstrip())
    if not 1 <= line <= len(lines):
        return None
    own = indent(lines[line - 1])
    for k in range(line - 1, 0, -1):
        text = lines[k - 1]
        if not text.strip():
            continue
        if indent(text) < own:
            return None if text.lstrip().startswith(_CONTINUES) else k
    return None


def _inside_function(path: str, lines: List[str], line: int) -> bool:
    """Is line `line` inside a function body (so it runs per call, not at load time)?

    Python: some enclosing, less indented line is a `def`, and the line is not
    itself a `def` or `class` header. C-like: the line is indented (top-level
    lines are declarations and definitions, not statements).
    """
    target = lines[line - 1]
    stripped = target.lstrip()
    indent = len(target) - len(stripped)
    if os.path.splitext(path)[1].lower() != ".py":
        return indent > 0
    if stripped.startswith(("def ", "async def ", "class ", "@")):
        return False
    for prev in reversed(lines[:line - 1]):
        p = prev.lstrip()
        if not p or p.startswith("#"):
            continue
        p_indent = len(prev) - len(p)
        if p_indent < indent:
            if p.startswith(("def ", "async def ")):
                return True
            indent = p_indent
            if indent == 0:
                return False
    return False


def in_preprocessor_conditional(text: str, line: int) -> bool:
    """Is line `line` inside #if/#ifdef/#ifndef ... #endif? Such code may be
    compiled differently by the real build than by the equivalence check."""
    depth = 0
    for no, raw in enumerate(text.split("\n"), 1):
        if no == line:
            return depth > 0
        s = raw.strip()
        if s.startswith("#"):
            directive = s[1:].lstrip()
            if directive.startswith(("if", "ifdef", "ifndef")):
                depth += 1
            elif directive.startswith("endif"):
                depth = max(depth - 1, 0)
    return False


# --- running -------------------------------------------------------------------

class Outcome(NamedTuple):
    status: str                # killed, crashed, timeout, fixes-known or survived
    detail: str
    example: Optional[object]  # an input that shows it, when known
    shrunk: bool = False       # the example was shrunk


# Languages whose files are read when the check runs (no build step), where a
# copy of the project may still load the original: a link, or a loader with
# its own idea of paths, leading back to it.
_INTERPRETED = {".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}


def unredirected(paths: List[str], copy: "Worker", local: "Worker") -> Optional[str]:
    """A file to mutate whose changes the check run in a copy does not see,
    or None. A crash is appended to the file in the copy; if the check there
    does not notice but notices the same crash in the original, the copy
    still runs the original. (A file the check never loads is fine.)"""
    for p in paths:
        stmt = _CRASH.get(os.path.splitext(p)[1].lower())
        if stmt is None or os.path.splitext(p)[1].lower() not in _INTERPRETED:
            continue
        with open(p, encoding="utf-8", newline="") as f:
            original = f.read()
        probe = original + ("" if original.endswith("\n") else "\n") + stmt + "\n"
        if _sees(copy.path(p), original, probe, copy):
            continue
        guard = SourceGuard(p)
        with guard:
            if _sees(p, original, probe, local):
                return p
    return None


def _sees(path: str, original: str, probe: str, worker: "Worker") -> bool:
    """Does the check notice `probe` written over `path`? (True when it cannot tell.)"""
    try:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(probe)
        if worker.build is not None and worker.build() is not None:
            return True
        return worker.check(False, False).status != "survived"
    finally:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(original)
        if worker.build is not None:
            worker.build()


class Worker(NamedTuple):
    """Where one worker tries mutants: `path` maps an original file to the file
    it edits (the same file, or its place in a copy), and `check`/`build` run
    there."""
    path: Callable[[str], str]
    check: Callable[[bool, bool], Outcome]
    build: Optional[Callable[[], Optional[str]]] = None


def run(candidates: List[Candidate], check: Callable[[bool, bool], Outcome],
        build: Optional[Callable[[], Optional[str]]] = None,
        progress: Optional[Callable[[int, int], None]] = None,
        workers: Optional[List[Worker]] = None) -> List[Dict[str, object]]:
    """Try each candidate, always restoring the files it changed.

    `check(locate, shrink_example)` runs the check on the files as they are
    now (shrinking the input that kills the change, if asked); `build()`
    returns why the current files do not build, or None. With several
    `workers` (each with its own copy of the files), candidates are tried
    in parallel; results keep the candidates' order.
    """
    paths = sorted({p for c in candidates for p in c.texts})
    for p in paths:      # checked here: copies would carry the backup along
        SourceGuard(p)
    if not workers:
        workers = [Worker(lambda p: p, check, build)]
    originals: Dict[str, str] = {}
    for p in paths:
        with open(p, encoding="utf-8", newline="") as f:
            originals[p] = f.read()
    original_forms = {p: compiled_form(p, originals[p]) for p in paths}
    # A checker that rejects the unchanged file (TypeScript enums, which
    # Node's type stripping cannot handle) would mark every mutant invalid.
    checkable = {p for p in paths if syntax_error(p, originals[p]) is None}
    results: List[Optional[Dict[str, object]]] = [None] * len(candidates)
    lock = threading.Lock()
    queue = iter(range(len(candidates)))
    done = [0]

    def work(worker: Worker) -> None:
        # Guards are keyed by the original path; each writes the worker's file.
        guards = {p: SourceGuard(worker.path(p)) for p in paths}
        entered: List[SourceGuard] = []
        try:
            for g in guards.values():
                g.__enter__()
                entered.append(g)
            while True:
                with lock:
                    k = next(queue, None)
                if k is None:
                    return
                results[k] = _try(candidates[k], guards, original_forms, worker.check, worker.build, checkable)
                with lock:
                    done[0] += 1
                    if progress:
                        progress(done[0] - 1, len(candidates))
        finally:
            for g in entered:
                g.__exit__()

    if len(workers) == 1:
        work(workers[0])
        # Built in place: the last build was of a mutant (or a reach probe).
        # Build the restored code again, so later checks run the original.
        if workers[0].build is not None:
            error = workers[0].build()
            if error is not None:
                raise ValueError(f"the restored code does not build: {error}")
    elif "fork" in multiprocessing.get_all_start_methods():
        # Processes, not threads: comparing a run's answers is Python work,
        # and threads would take turns on it. Forked children share the
        # closures without pickling them.
        for k, record in _run_forked(candidates, workers, paths, original_forms, checkable):
            results[k] = record
            done[0] += 1
            if progress:
                progress(done[0] - 1, len(candidates))
    else:
        with ThreadPoolExecutor(max_workers=len(workers)) as pool:
            futures = [pool.submit(work, w) for w in workers]
        for f in futures:
            f.result()
    return [r for r in results if r is not None]


def _run_forked(candidates: List[Candidate], workers: List[Worker], paths: List[str],
                original_forms: Dict[str, Optional[bytes]], checkable: set):
    """Yield (index, record) as forked workers finish candidates."""
    ctx = multiprocessing.get_context("fork")
    tasks, out = ctx.Queue(), ctx.Queue()

    def child(worker: Worker) -> None:
        guards = {p: SourceGuard(worker.path(p)) for p in paths}
        entered: List[SourceGuard] = []
        try:
            for g in guards.values():
                g.__enter__()
                entered.append(g)
            while True:
                k = tasks.get()
                if k is None:
                    break
                out.put((k, _try(candidates[k], guards, original_forms, worker.check, worker.build, checkable)))
        except BaseException:
            out.put((-1, traceback.format_exc()))
        finally:
            for g in entered:
                g.__exit__()
            out.put(None)

    procs = [ctx.Process(target=child, args=(w,), daemon=True) for w in workers]
    for proc in procs:
        proc.start()
    # Fed after forking: the queue's feeder thread must not exist at fork time.
    for k in range(len(candidates)):
        tasks.put(k)
    for _ in workers:
        tasks.put(None)
    finished, error = 0, None
    try:
        while finished < len(procs):
            try:
                item = out.get(timeout=5)
            except queue_mod.Empty:
                if any(not proc.is_alive() and proc.exitcode not in (0, None) for proc in procs):
                    error = error or "a mutation worker died"
                    break
                continue
            if item is None:
                finished += 1
            elif item[0] == -1:
                error = error or item[1]
            else:
                yield item
    finally:
        for proc in procs:
            proc.join(timeout=10)
            if proc.is_alive():
                proc.terminate()
    if error:
        raise ValueError(f"a mutation worker failed:\n{error}")


def _try(cand: Candidate, guards: Dict[str, "SourceGuard"], original_forms: Dict[str, Optional[bytes]],
         check: Callable[[bool, bool], Outcome], build: Optional[Callable[[], Optional[str]]],
         checkable: Optional[set] = None) -> Dict[str, object]:
    record: Dict[str, object] = {"label": cand.label, "path": cand.path, "line": cand.line, "column": cand.column,
                                 "before": cand.before, "after": cand.after, "patch": cand.patch}
    try:
        for p, text in cand.texts.items():
            guards[p].write(text)
        invalid = next((f"{os.path.basename(p)}: {e}" for p, t in cand.texts.items()
                        if checkable is None or p in checkable
                        for e in [syntax_error(guards[p].path, t)] if e), None)
        if invalid is None and build is not None:
            invalid = build()
        if invalid is not None:
            return {**record, "status": "invalid", "detail": invalid}
        forms = {p: compiled_form(guards[p].path, t) for p, t in cand.texts.items()}
        # The equivalence build uses plain flags; inside #if blocks the real build may differ.
        conditional = any(os.path.splitext(p)[1].lower() in _C | _CXX and
                          in_preprocessor_conditional(guards[p].original, cand.line)
                          for p in cand.texts)
        if not conditional and all(forms[p] is not None and forms[p] == original_forms[p] for p in cand.texts):
            return {**record, "status": "equivalent", "detail": "compiles to the same code as the original"}
        # The change is still applied here, so its killing input can be shrunk.
        # Hand-written bugs are few: when one crashes a subject, find the input.
        outcome = check(cand.patch, cand.patch)
    finally:
        for p in cand.texts:
            guards[p].write(guards[p].original)
    record.update(status=outcome.status, detail=outcome.detail)
    if outcome.example is not None:
        record["example"] = outcome.example
        record["exampleShrunk"] = outcome.shrunk
    if outcome.status == "survived":
        record["reach"] = _reach(cand, guards, check, build, checkable)
    return record


def _reach(cand: Candidate, guards: Dict[str, "SourceGuard"],
           check: Callable[[bool, bool], Outcome],
           build: Optional[Callable[[], Optional[str]]] = None,
           checkable: Optional[set] = None) -> Dict[str, object]:
    """Does any case run the survivor's line? Crash there and see whether the check notices."""
    guard = guards.get(os.path.abspath(cand.path))
    if guard is None:
        return {"reached": None, "detail": "unknown"}
    probe = reach_probe(cand.path, guard.original, cand.line)
    if probe is None:
        lines = guard.original.split("\n")
        if os.path.splitext(cand.path)[1].lower() not in _CRASH:
            why = "no crash statement is known for this language"
        elif 1 <= cand.line <= len(lines) and not _inside_function(cand.path, lines, cand.line):
            why = "the line runs when the module loads (module or class level, a definition), not per case"
        else:
            why = "no place inside this line's block to insert a crash"
        return {"reached": None, "detail": f"unknown: {why}"}
    syntax_checked = checkable is None or os.path.abspath(cand.path) in checkable
    where = "this line"
    try:
        guard.write(probe)
        if syntax_checked and syntax_error(guard.path, probe):
            # Inside a multi-line expression (an object literal, a long
            # condition): crash just before the statement holding it instead.
            start = _statement_start(guard.original.split("\n"), cand.line)
            probe = reach_probe(cand.path, guard.original, start) if start else None
            if probe is not None:
                guard.write(probe)
            if probe is None or syntax_error(guard.path, probe):
                return {"reached": None,
                        "detail": "unknown: a crash cannot be inserted at this line (e.g. a declaration)"}
            where = f"the statement starting at line {start}"
        failed = build() if build is not None else None
        if failed is not None:
            return {"reached": None, "detail": f"unknown: the code does not build with a crash inserted here ({failed})"}
        outcome = check(True, False)
    finally:
        guard.write(guard.original)
    if outcome.status == "survived":
        return {"reached": False, "detail": f"no case runs {where}"}
    reach: Dict[str, object] = {"reached": True, "detail": f"some case runs {where}"}
    if outcome.example is not None:
        reach["example"] = outcome.example
    return reach
