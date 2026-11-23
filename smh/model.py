"""The shared model: one Lean library every unit's model is written in terms of.

Each unit gets its own Lean package, so without a shared library every unit
defines its own call, session and turn types, and nothing ties one unit's
model to another's. `smh model init` creates the shared library (a Lean
package, `model/` by default); units require it and import it, and a concept
two units need is defined there once.

`smh model status` reads the Lean packages under a directory, without
building them, and reports
- units that do not import the shared model (with the lines to add),
- types a unit defines that the shared model already has,
- types defined in several units with the same members (one concept, defined
  several times), and
- fields that recur across units with the same name and type (candidate
  shared identities, such as `callId : String`), and
- for each unit, its refinements: definitions of type `Smh.Refinement` (the
  unit's machine is a view of a shared machine) or `Smh.FnRefinement` (its
  function is a shared function read through input and output maps). A unit
  without one shares types but not behavior. `--check` builds the units and
  asks Lean which axioms each refinement rests on, reporting `sorry`.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from . import view as view_mod

DEFAULT_DIR = "model"
# The Lean version of the Smh library (lean/lean-toolchain), used when no copy
# of the library is found to take it from.
LEAN_TOOLCHAIN = "leanprover/lean4:v4.36.0"
# Directories never searched for Lean packages.
_SKIP = {".lake", "node_modules", ".git", "__pycache__"}
# A type and a field recur when this many units have them.
MIN_UNITS = 3
_TYPE_KINDS = {"structure", "inductive", "class", "abbrev"}
_PRIMITIVE = {"String", "Nat", "Int", "Bool", "Char", "Float", "UInt8", "UInt16", "UInt32", "UInt64",
              "Int8", "Int16", "Int32", "Int64", "USize", "F64"}


# --- Lean packages ---------------------------------------------------------

def _toml_string(text: str, key: str) -> Optional[str]:
    m = re.search(rf'^\s*{key}\s*=\s*"([^"]*)"', text, re.M)
    return m.group(1) if m else None


def package(path: str) -> Optional[Dict[str, Any]]:
    """A Lean package's name, libraries and required packages (name -> path or
    None), read from lakefile.toml or lakefile.lean; None if there is neither."""
    toml, lean = os.path.join(path, "lakefile.toml"), os.path.join(path, "lakefile.lean")
    if os.path.isfile(toml):
        with open(toml, encoding="utf-8") as f:
            text = f.read()
        # Split into [[table]] sections; the top part has the package name.
        parts = re.split(r"^\s*\[\[\s*([\w.]+)\s*\]\]\s*$", text, flags=re.M)
        name = _toml_string(parts[0], "name") or os.path.basename(os.path.abspath(path))
        libs, requires = [], {}
        for kind, body in zip(parts[1::2], parts[2::2]):
            n = _toml_string(body, "name")
            if not n:
                continue
            if kind == "lean_lib":
                libs.append(n)
            elif kind == "require":
                requires[n] = _toml_string(body, "path")
        return {"name": name, "libs": libs, "requires": requires, "lakefile": toml}
    if os.path.isfile(lean):
        with open(lean, encoding="utf-8") as f:
            text = f.read()
        m = re.search(r"^\s*package\s+«?([\w.-]+)»?", text, re.M)
        name = m.group(1) if m else os.path.basename(os.path.abspath(path))
        libs = re.findall(r"^\s*(?:@\[[^\]]*\]\s*)?lean_lib\s+«?([\w.]+)»?", text, re.M)
        requires = {}
        for m in re.finditer(r'^\s*require\s+(?:"[^"]*"\s*/\s*)?«?([\w.-]+)»?(?:\s+from\s+"([^"]*)")?', text, re.M):
            requires[m.group(1)] = m.group(2)
        return {"name": name, "libs": libs, "requires": requires, "lakefile": lean}
    return None


def find_packages(root: str) -> List[Tuple[str, Dict[str, Any]]]:
    """Every Lean package under `root` (not inside another package's .lake)."""
    out = []
    for d, subdirs, _names in os.walk(root):
        subdirs[:] = sorted(s for s in subdirs if s not in _SKIP and not s.startswith("."))
        pkg = package(d)
        if pkg:
            out.append((d, pkg))
    return out


def _is_smh(pkg: Dict[str, Any]) -> bool:
    return pkg["name"].lower() == "smh" or "Smh" in pkg["libs"]


def lean_files(path: str, nested: List[str]) -> List[str]:
    """The .lean files of the package at `path`, leaving out packages nested in it."""
    files = []
    nested_abs = {os.path.abspath(n) for n in nested}
    for d, subdirs, names in os.walk(path):
        subdirs[:] = sorted(s for s in subdirs if s not in _SKIP and not s.startswith(".")
                            and os.path.abspath(os.path.join(d, s)) not in nested_abs)
        files.extend(os.path.join(d, n) for n in sorted(names) if n.endswith(".lean"))
    return [f for f in files if os.path.basename(f) not in ("lakefile.lean",)]


# --- Lean declarations -----------------------------------------------------

_IMPORT = re.compile(r"^\s*import\s+(.+)$")
_FIELD = re.compile(r"^\s+([a-z_][\w']*)\s*:\s*(.+?)\s*(?::=.*)?$")
_CTOR = re.compile(r"^\s*\|\s*([\w']+)")
_HEAD = re.compile(r"[A-Za-z_][\w.']*")


def imports(path: str) -> List[str]:
    with open(path, encoding="utf-8") as f:
        out = []
        for line in f:
            m = _IMPORT.match(line)
            if m:
                out.extend(m.group(1).split())
    return out


def types(path: str) -> List[Dict[str, Any]]:
    """The types a Lean file declares: name (last component), kind, line, and
    members (structure fields as `name : Type`, or constructor names)."""
    out = []
    for d in view_mod.declarations(path):
        if d["kind"] not in _TYPE_KINDS or not d["name"]:
            continue
        lines = d["text"].split("\n")
        start = next((i for i, l in enumerate(lines) if view_mod._DECL.match(l)), 0)
        fields, ctors = [], []
        body = lines[start + 1:]
        head = lines[start]
        if d["kind"] == "inductive" and "|" in head:      # inductive T | a | b
            body = ["| " + c for c in head.split("|")[1:]] + body
        for line in body:
            code = line.split("--")[0].rstrip()
            if not code.strip() or code.strip().startswith(("deriving", "/-", "-/")):
                continue
            m = _CTOR.match(code)
            if m:
                ctors.append(m.group(1))
                continue
            m = _FIELD.match(code)
            if m and d["kind"] in ("structure", "class"):
                fields.append((m.group(1), " ".join(m.group(2).split())))
        out.append({"name": d["name"].split(".")[-1], "full": d["name"], "kind": d["kind"],
                    "path": path, "line": d["first"], "fields": fields, "ctors": ctors})
    return out


_NS_OPEN = re.compile(r"^\s*(namespace|section)\b[ \t]*([\w.']*)")
_NS_END = re.compile(r"^\s*end\b[ \t]*([\w.']*)\s*$")
_REFINES = re.compile(r"(?<![\w.])(?:Smh\.)(Fn)?Refinement\b")
_REFINES_OPEN = re.compile(r"(?<![\w.])(?:Smh\.)?(Fn)?Refinement\b")
_OPEN_SMH = re.compile(r"^\s*open\b[^\n]*(?<![\w.])Smh\b", re.M)


def _namespaces(lines: List[str]) -> List[str]:
    """The namespace each line is in."""
    stack: List[Tuple[str, str]] = []
    out = []
    for line in lines:
        out.append(".".join(n for k, n in stack if k == "namespace" and n))
        m = _NS_OPEN.match(line)
        if m:
            stack.append((m.group(1), m.group(2)))
        elif _NS_END.match(line) and stack:
            stack.pop()
    return out


def module_name(path: str, package_dir: str) -> str:
    rel = os.path.relpath(path, package_dir)
    return os.path.splitext(rel)[0].replace(os.sep, ".")


def refinements(path: str, package_dir: str) -> List[Dict[str, Any]]:
    """The refinements a Lean file declares: definitions whose type is
    `Smh.Refinement ...` or `Smh.FnRefinement ...` (`Refinement` alone after
    `open Smh`), with their full names."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    lines = text.split("\n")
    ns = _namespaces(lines)
    pattern = _REFINES_OPEN if _OPEN_SMH.search(text) else _REFINES
    out = []
    for d in view_mod.declarations(path):
        if d["kind"] not in ("def", "theorem", "abbrev", "instance", "opaque") or not d["name"]:
            continue
        decl = d["text"].split("\n")
        start = next((i for i, l in enumerate(decl) if view_mod._DECL.match(l)), 0)
        signature = " ".join(decl[start:]).split(":=")[0]
        signature = re.split(r"\bwhere\b", signature)[0]
        m = pattern.search(signature)
        if not m:
            continue
        name = d["name"]
        line = d["first"] - 1 + start
        if name.startswith("_root_."):
            full = name[len("_root_."):]
        else:
            full = f"{ns[line]}.{name}" if ns[line] else name
        out.append({"name": name, "full": full, "type": " ".join(signature[m.start():].split()),
                    "fn": bool(m.group(1)), "path": path, "line": line + 1,
                    "module": module_name(path, package_dir), "private": "private" in decl[start].split(name)[0]})
    return out


def _members(t: Dict[str, Any]) -> set:
    return {f for f, _ in t["fields"]} | set(t["ctors"])


# --- Status ----------------------------------------------------------------

def _rel(path: str, root: str) -> str:
    r = os.path.relpath(path, root)
    return "." if r == "." else r


def status(root: str, model_dir: Optional[str] = None, min_units: int = MIN_UNITS,
           check: bool = False) -> Dict[str, Any]:
    root = os.path.abspath(root)
    if model_dir is None:
        beside = os.path.join(root, DEFAULT_DIR)
        model_dir = beside if package(beside) else None
    elif not package(model_dir):
        raise ValueError(f"{model_dir}: no lakefile.toml or lakefile.lean: not a Lean package")
    model_dir = os.path.abspath(model_dir) if model_dir else None

    packages = find_packages(root)
    dirs = [d for d, _ in packages]
    shared: Optional[Dict[str, Any]] = None
    shared_types: Dict[str, Dict[str, Any]] = {}
    if model_dir:
        pkg = package(model_dir)
        nested = [d for d in dirs if d != model_dir and d.startswith(model_dir + os.sep)]
        files = lean_files(model_dir, nested)
        shared_names = set()
        for f in files:
            for t in types(f):
                shared_types.setdefault(t["name"], t)
            for d in view_mod.declarations(f):
                if d["name"]:
                    shared_names.add(d["name"].split(".")[-1])
        shared = {"dir": model_dir, "name": pkg["name"], "libs": pkg["libs"] or [pkg["name"].capitalize()],
                  "types": shared_types, "names": shared_names}

    units = []
    for d, pkg in packages:
        if _is_smh(pkg) or (model_dir and os.path.abspath(d) == model_dir):
            continue
        nested = [o for o in dirs if o != d and o.startswith(d + os.sep)]
        files = lean_files(d, nested)
        if not files:
            continue
        imported = sorted({i for f in files for i in imports(f)})
        unit_types = [t for f in files for t in types(f)]
        unit = {"dir": d, "name": pkg["name"], "lakefile": pkg["lakefile"], "requires": pkg["requires"],
                "types": unit_types, "files": len(files)}
        if shared:
            roots = shared["libs"]
            unit["imports_shared"] = any(i.split(".")[0] in roots for i in imported)
            unit["requires_shared"] = shared["name"] in pkg["requires"]
            unit["redefines"] = [t for t in unit_types if t["name"] in shared_types]
            refs = [r for f in files for r in refinements(f, d)]
            for r in refs:
                r["shared"] = _mentions_shared(r["type"], shared, files)
            unit["refinements"] = refs
            if check and refs:
                unit["proofs"] = check_proofs(d, refs)
        units.append(unit)

    # The same concept in several units: a type name defined in `min_units` or
    # more units, or in two or more whose members largely agree.
    by_name: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = {}
    for u in units:
        seen = set()
        for t in u["types"]:
            if t["name"] in seen or t["name"] in shared_types:
                continue
            seen.add(t["name"])
            by_name.setdefault(t["name"], []).append((u, t))
    repeated = []
    for name, defs in by_name.items():
        if len(defs) < 2:
            continue
        member_sets = [_members(t) for _, t in defs]
        counts: Dict[str, int] = {}
        for s in member_sets:
            for m in s:
                counts[m] = counts.get(m, 0) + 1
        common = sorted((m for m, c in counts.items() if c >= 2), key=lambda m: (-counts[m], m))
        # Pairs whose members mostly coincide.
        alike = 0
        for i in range(len(member_sets)):
            for j in range(i + 1, len(member_sets)):
                a, b = member_sets[i], member_sets[j]
                if a and b and len(a & b) >= 2 and len(a & b) * 2 >= min(len(a), len(b)):
                    alike += 1
        if alike or len(defs) >= min_units:
            pairs = len(defs) * (len(defs) - 1) // 2
            repeated.append({"name": name, "units": [u["dir"] for u, _ in defs],
                             "kinds": sorted({t["kind"] for _, t in defs}), "common": common,
                             "alike": alike, "agreement": alike / pairs})
    # Most alike first: the share of pairs of definitions whose members agree.
    repeated.sort(key=lambda r: (-round(r["agreement"], 2), -len(r["units"]), r["name"]))

    # Fields with the same name and type in several units, unless the type is
    # already the shared model's.
    fields: Dict[Tuple[str, str], set] = {}
    for u in units:
        for t in u["types"]:
            for name, ty in t["fields"]:
                heads = [h.split(".")[-1] for h in _HEAD.findall(ty)]
                if any(h in shared_types for h in heads):
                    continue
                fields.setdefault((name, ty), set()).add(u["dir"])
    recurring = sorted(({"field": f, "type": ty, "units": sorted(us)} for (f, ty), us in fields.items()
                        if len(us) >= min_units),
                       key=lambda r: (-len(r["units"]), r["field"]))
    # Identities first: a primitive type, or a type that is itself defined in several units.
    for r in recurring:
        heads = [h.split(".")[-1] for h in _HEAD.findall(r["type"])]
        r["primitive"] = all(h in _PRIMITIVE or h in ("List", "Option", "Array") for h in heads)

    return {"root": root, "shared": shared, "units": units, "repeated": repeated, "recurring": recurring,
            "smh_copies": [d for d, p in packages if _is_smh(p)]}


def _mentions_shared(type_text: str, shared: Dict[str, Any], files: List[str]) -> bool:
    """Whether a refinement's type names something in the shared model: a
    name under its library's namespace (`Model.system`), or a shared name the
    unit has opened."""
    roots = shared["libs"]
    names = [n for n in _HEAD.findall(type_text) if not n.startswith("Smh.") and n not in ("Refinement", "FnRefinement")]
    if any(n.split(".")[0] in roots for n in names):
        return True
    opened = False
    for f in files:
        with open(f, encoding="utf-8") as fh:
            if re.search(rf"^\s*open\b[^\n]*\b(?:{'|'.join(map(re.escape, roots))})\b", fh.read(), re.M):
                opened = True
    return opened and any(n in shared["names"] for n in names)


# Axioms every Lean proof may use; anything else (sorryAx, Lean.ofReduceBool
# from native_decide, a declared axiom) is reported.
STANDARD_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
BUILD_TIMEOUT = 1800


def lake() -> Optional[str]:
    found = shutil.which("lake")
    if found:
        return found
    elan = os.path.expanduser("~/.elan/bin/lake")
    return elan if os.path.exists(elan) else None


def check_proofs(unit_dir: str, refs: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Build the unit and ask Lean which axioms each refinement rests on.
    Returns, by full name, {"ok": bool, "problem": str, "axioms": [...]}."""
    tool = lake()
    if not tool:
        return {r["full"]: {"ok": False, "problem": "not checked: Lean (lake) is not installed"} for r in refs}
    # The modules themselves: a package without default targets builds nothing on `lake build`.
    modules = list(dict.fromkeys(r["module"] for r in refs))
    try:
        build = subprocess.run([tool, "build", *modules], cwd=unit_dir, capture_output=True, text=True, timeout=BUILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {r["full"]: {"ok": False, "problem": f"lake build took over {BUILD_TIMEOUT}s"} for r in refs}
    if build.returncode != 0:
        lines = [l for l in (build.stdout + build.stderr).splitlines() if "error" in l.lower()] or \
                (build.stdout + build.stderr).splitlines()
        return {r["full"]: {"ok": False, "problem": "lake build failed: " + (lines[0].strip() if lines else "")}
                for r in refs}
    out: Dict[str, Dict[str, Any]] = {}
    public = [r for r in refs if not r["private"]]
    for r in refs:
        if r["private"]:
            out[r["full"]] = {"ok": False, "problem": "private: make it public so its axioms can be printed"}
    if not public:
        return out
    modules = list(dict.fromkeys(r["module"] for r in public))
    source = "".join(f"import {m}\n" for m in modules) + "".join(f"#print axioms {r['full']}\n" for r in public)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "SmhAxioms.lean")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        try:
            run = subprocess.run([tool, "env", "lean", path], cwd=unit_dir, capture_output=True, text=True,
                                 timeout=BUILD_TIMEOUT)
            text = run.stdout + run.stderr
        except subprocess.TimeoutExpired:
            text = ""
    found: Dict[str, List[str]] = {}
    for m in re.finditer(r"'([^']+)' depends on axioms: \[([^\]]*)\]", text):
        found[m.group(1).replace("«", "").replace("»", "")] = [a.strip() for a in m.group(2).split(",") if a.strip()]
    for m in re.finditer(r"'([^']+)' does not depend on any axioms", text):
        found[m.group(1).replace("«", "").replace("»", "")] = []
    errors = [l.strip() for l in text.splitlines() if "error" in l]
    for r in public:
        if r["full"] not in found:
            out[r["full"]] = {"ok": False, "problem": "could not print its axioms: " + (errors[0] if errors else text.strip()[:200])}
            continue
        extra = [a for a in found[r["full"]] if a not in STANDARD_AXIOMS]
        if "sorryAx" in extra:
            problem = "rests on sorry"
        elif extra:
            problem = "uses axioms beyond the standard three: " + ", ".join(extra)
        else:
            problem = ""
        out[r["full"]] = {"ok": not extra, "problem": problem, "axioms": found[r["full"]]}
    return out


def _require(unit: Dict[str, Any], shared: Dict[str, Any]) -> str:
    """The dependency on the shared model, as the unit's lakefile writes it."""
    # Lake resolves `..` after following links, so the path is between real paths.
    rel = os.path.relpath(os.path.realpath(shared["dir"]), os.path.realpath(unit["dir"]))
    if unit["lakefile"].endswith(".toml"):
        return f'[[require]]\nname = "{shared["name"]}"\npath = "{rel}"'
    return f'require {shared["name"]} from "{rel}"'


def report(data: Dict[str, Any], show: int = 10) -> Tuple[List[str], int]:
    """Text lines and the exit code: 0 when every unit imports the shared model,
    redefines none of its types and refines it (with `check`: by proofs without
    sorry), 1 otherwise, 2 when there are no units."""
    root, shared, units = data["root"], data["shared"], data["units"]
    out: List[str] = []
    if not units:
        out.append(f"no Lean packages with .lean files under {root} (other than the Smh library)")
        return out, 2

    def more(items: List[Any]) -> List[str]:
        return [f"  ... and {len(items) - show} more"] if len(items) > show else []

    if shared:
        connected = [u for u in units if u["imports_shared"]]
        refining = [u for u in units if any(r["shared"] for r in u["refinements"])]
        out.append(f'shared model: {_rel(shared["dir"], root)} (package {shared["name"]}, '
                   f'library {", ".join(shared["libs"])}): {len(shared["types"])} types')
        out.append(f"units: {len(units)} Lean packages, {len(connected)} import the shared model, "
                   f"{len(refining)} refine it")
        islands = [u for u in units if not u["imports_shared"]]
        if islands:
            out.append("")
            out.append(f"NOT CONNECTED ({len(islands)}): the unit's model does not import the shared model. "
                       f"Add `import {shared['libs'][0]}` to its Lean files and, where it is missing, the "
                       "dependency to its lakefile (then run `lake update " + shared["name"] + "` in the unit):")
            for u in islands[:show]:
                out.append(f'  {_rel(u["dir"], root)}')
                if not u["requires_shared"]:
                    out.extend("      " + l for l in _require(u, shared).split("\n"))
            out.extend(more(islands))
        redefining = [u for u in units if u["redefines"]]
        if redefining:
            out.append("")
            out.append(f"REDEFINES A SHARED TYPE ({sum(len(u['redefines']) for u in redefining)}): "
                       "use the shared type (extend it if this unit needs more), or rename this one if it is a different concept")
            rows = [(u, t) for u in redefining for t in u["redefines"]]
            for u, t in rows[:show]:
                s = shared["types"][t["name"]]
                out.append(f'  {_rel(t["path"], root)}:{t["line"]}  {t["kind"]} {t["full"]}'
                           f'  (shared: {_rel(s["path"], root)}:{s["line"]} {s["full"]})')
            out.extend(more(rows))
        loose = [u for u in connected if u not in refining]
        if loose:
            out.append("")
            out.append(f"NO REFINEMENT ({len(loose)}): the unit uses the shared types, but nothing ties its "
                       "behavior to the shared model. Define `Smh.Refinement <shared machine> <unit machine>` "
                       "(or `Smh.FnRefinement <shared function> <unit function>`) and prove it:")
            for u in loose[:show]:
                other = [r for r in u["refinements"] if not r["shared"]]
                note = f'  (its refinements name nothing in the shared model: {other[0]["full"]})' if other else ""
                out.append(f'  {_rel(u["dir"], root)}{note}')
            out.extend(more(loose))
        rows = [(u, r) for u in refining for r in u["refinements"] if r["shared"]]
        if rows:
            out.append("")
            out.append(f"REFINEMENTS ({len(rows)} in {len(refining)} units)")
            for u, r in rows[:show]:
                proof = u.get("proofs", {}).get(r["full"])
                verdict = "" if proof is None else ("  proved" if proof["ok"] else f'  NOT PROVED: {proof["problem"]}')
                out.append(f'  {_rel(r["path"], root)}:{r["line"]}  {r["full"]} : {r["type"]}{verdict}')
            out.extend(more(rows))
            failed = [(u, r, u["proofs"][r["full"]]) for u in units for r in u["refinements"]
                      if u.get("proofs", {}).get(r["full"]) and not u["proofs"][r["full"]]["ok"]]
            if failed:
                out.append("")
                out.append(f"NOT PROVED ({len(failed)}):")
                for u, r, p in failed[:show]:
                    out.append(f'  {_rel(r["path"], root)}:{r["line"]}  {r["full"]}: {p["problem"]}')
                out.extend(more(failed))
    else:
        out.append(f"no shared model under {root}: every unit defines its own types and nothing ties one "
                   f"unit's model to another's. Create one with `smh model init` ({DEFAULT_DIR}/), "
                   "or give --model DIR")
        out.append(f"units: {len(units)} Lean packages")

    if data["repeated"]:
        out.append("")
        out.append(f"SAME TYPE NAME IN SEVERAL UNITS ({len(data['repeated'])}): "
                   "one concept defined several times? Move it into the shared model")
        for r in data["repeated"][:show]:
            where = ", ".join(_rel(d, root) for d in r["units"][:4]) + (" ..." if len(r["units"]) > 4 else "")
            common = f'; common members: {", ".join(r["common"][:8])}' if r["common"] else ""
            out.append(f'  {r["name"]}  ({"/".join(r["kinds"])}) in {len(r["units"])} units: {where}{common}')
        out.extend(more(data["repeated"]))
    if data["recurring"]:
        identities = [r for r in data["recurring"] if r["primitive"]]
        others = [r for r in data["recurring"] if not r["primitive"]]
        rows = identities + others
        out.append("")
        out.append(f"RECURRING FIELDS ({len(rows)}): the same name and type in {MIN_UNITS}+ units; an ID kept "
                   "as a plain String or Nat is a candidate for its own shared type")
        for r in rows[:show]:
            out.append(f'  {r["field"]} : {r["type"]}  in {len(r["units"])} units')
        out.extend(more(rows))

    checked = any("proofs" in u for u in units)
    proved = all(p["ok"] for u in units for p in u.get("proofs", {}).values())
    ok = bool(shared) and proved and all(
        u["imports_shared"] and not u["redefines"] and any(r["shared"] for r in u["refinements"]) for u in units)
    out.append("")
    if ok:
        out.append("ok     every unit imports the shared model and refines it"
                   + ("; every refinement is proved without sorry" if checked else
                      " (proofs not checked: --check builds the units and looks for sorry)"))
    else:
        out.append("not ok: the unit models are not tied to one shared model")
    return out, 0 if ok else 1


# --- Init ------------------------------------------------------------------

_TEMPLATE = '''import Smh

/-!
# The shared model

The vocabulary every unit's semantic model is written in: the identities (one
type per kind of ID), the entities and the states they go through, and the
events that move them. A unit's model imports this library and adds only what
is particular to that unit; a concept two units need is defined here, once.

The behavior lives here too: a machine (`Smh.Machine State Event`) for each
part of the system, or one for all of it, and shared functions. Each unit
proves that its own model is a view of one of them (`Smh.Refinement`,
`Smh.FnRefinement`), so what is proved here holds of every unit's view, and
what a unit proves of its view holds of the shared machine's states.

`smh model status` lists the units that do not import this library or do not
refine it, the types a unit defines that are already here, and the types and
fields that recur across units (candidates to move here); `--check` reports
refinements that rest on `sorry`.
-/

namespace {lib}

-- An identity as its own type, so a call ID cannot be passed where a session
-- ID is expected. Replace this example with your project's identities.
-- structure SessionId where
--   value : String
--   deriving DecidableEq, Repr, Lean.ToJson, Lean.FromJson

-- A part of the system as a machine. Replace with your project's.
-- def approvals : Smh.Machine ApprovalState ApprovalEvent where
--   init := ...
--   step s e := ...

end {lib}
'''


def _lib_name(dir_name: str) -> str:
    parts = re.split(r"[^A-Za-z0-9]+", dir_name)
    name = "".join(p[:1].upper() + p[1:] for p in parts if p)
    if not name or not name[0].isalpha():
        name = "Model" + name
    return name


def _find_smh(start: str) -> Optional[str]:
    """A copy of the Smh library at most two levels below `start`."""
    for d, subdirs, _names in os.walk(start):
        depth = os.path.relpath(d, start).count(os.sep) + (0 if d == start else 1)
        subdirs[:] = sorted(s for s in subdirs if s not in _SKIP and not s.startswith(".")) if depth < 2 else []
        pkg = package(d)
        if pkg and _is_smh(pkg):
            return d
    return None


def init(directory: str, smh_path: Optional[str] = None, name: Optional[str] = None) -> Dict[str, Any]:
    """Create the shared model's Lean package in `directory`; refuses if it
    already holds a lakefile."""
    directory = os.path.abspath(directory)
    if package(directory):
        raise ValueError(f"{directory} already holds a Lean package")
    if smh_path is None:
        smh_path = _find_smh(os.path.dirname(directory))
    elif not package(smh_path):
        raise ValueError(f"{smh_path}: not a Lean package (give the folder of your copy of the Smh library)")
    lib = name or _lib_name(os.path.basename(directory))
    pkg_name = lib[:1].lower() + lib[1:]
    toolchain = LEAN_TOOLCHAIN
    if smh_path:
        rel = os.path.relpath(os.path.realpath(smh_path), os.path.realpath(directory))
        require = f'[[require]]\nname = "smh"\npath = "{rel}"\n'
        tc = os.path.join(smh_path, "lean-toolchain")
        if os.path.isfile(tc):
            with open(tc, encoding="utf-8") as f:
                toolchain = f.read().strip() or toolchain
    else:
        require = ('[[require]]\nname = "smh"\n'
                   'git = "https://github.com/VeriInfra-Lab/semantic-modeling-harness"\nsubDir = "lean"\n')
    os.makedirs(directory, exist_ok=True)
    files = {
        "lakefile.toml": f'name = "{pkg_name}"\ndefaultTargets = ["{lib}"]\n\n{require}\n'
                         f'[[lean_lib]]\nname = "{lib}"\n',
        "lean-toolchain": toolchain + "\n",
        f"{lib}.lean": _TEMPLATE.format(lib=lib),
    }
    for fname, text in files.items():
        path = os.path.join(directory, fname)
        if os.path.exists(path):
            raise ValueError(f"{path} already exists")
    for fname, text in files.items():
        with open(os.path.join(directory, fname), "w", encoding="utf-8") as f:
            f.write(text)
    return {"dir": directory, "package": pkg_name, "lib": lib, "smh": smh_path, "files": sorted(files)}
