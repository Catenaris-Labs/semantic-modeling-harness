"""Side by side: the source each trace entry points at, and the model written from it.

`smh trace view FILE` writes one self-contained HTML page. Each trace entry
shows its source span (code or documentation, with a few lines around it and
whether it still matches its pin) next to the Lean declarations it stands for,
and the theorems that mention them.

An entry finds its declarations by the names in `model` (a list), or else by
the names in its `semantics` text that are declared in the model files; failing
that, by the rule identifiers in that text (`R4`, `V9`, `R1-R4`), in the
declarations whose text mentions them. Lines that mention those rules are
marked.

With a rules file (`RULES.md` next to the trace file, or `--rules`), each
entry also shows the text of the rules it names and of those its Lean
declarations mention (`-- R4a` in a comment), so a reviewer reads the
documented rule, the code and the model together.
"""
from __future__ import annotations

import html
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from . import trace as trace_mod

CONTEXT = 8   # lines shown before and after a source span

# A declaration starts at column 0 (after modifiers and attributes).
_DECL = re.compile(r"^(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable|partial|unsafe|nonrec)\s+)*"
                   r"(def|theorem|lemma|abbrev|structure|inductive|class|instance|opaque|axiom|example)\b\s*([^\s:({\[]*)")
# Lines that end the previous declaration.
_BREAK = re.compile(r"^(?:/--|@\[|namespace\b|end\b|section\b|open\b|variable\b|#|set_option\b|attribute\b|mutual\b)")
_NAME = re.compile(r"[A-Za-z_][\w.']*")
_NS_OPEN = re.compile(r"^\s*(namespace|section)\b[ \t]*([\w.']*)")
_NS_END = re.compile(r"^\s*end\b[ \t]*([\w.']*)\s*$")


def namespaces(lines: List[str]) -> List[str]:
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


def full_name(namespace: str, name: str) -> str:
    """A declaration's name with the namespace it is declared in."""
    if name.startswith("_root_."):
        return name[len("_root_."):]
    return f"{namespace}.{name}" if namespace and name else name
_RULE = re.compile(r"\b([A-Z])(\d+)([a-z]?)(?:\s*[-–]\s*\1?(\d+))?\b")


def _model_files(paths: List[str]) -> List[str]:
    files = []
    for p in paths:
        if os.path.isfile(p):
            files.append(p)
            continue
        for d, subdirs, names in os.walk(p):
            subdirs[:] = sorted(s for s in subdirs if not s.startswith("."))
            files.extend(os.path.join(d, n) for n in sorted(names) if n.endswith(".lean"))
    return files


def declarations(path: str) -> List[Dict[str, Any]]:
    """Every top-level declaration in a Lean file: kind, name, first and last
    line (a doc comment just above is included), and its text."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    ns = namespaces(lines)
    starts = []
    for i, line in enumerate(lines):
        m = _DECL.match(line)
        if m:
            starts.append((i, m.group(1), m.group(2)))
    out = []
    for k, (i, kind, name) in enumerate(starts):
        first = i
        if first > 0 and lines[first - 1].rstrip().endswith("-/"):     # the doc comment above
            j = first - 1
            while j > 0 and "/-" not in lines[j]:
                j -= 1
            first = j
        end = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        last = i
        for j in range(i + 1, end):
            if lines[j] and not lines[j][0].isspace() and _BREAK.match(lines[j]):
                break
            if lines[j].strip():
                last = j
        out.append({"kind": kind, "name": name, "full": full_name(ns[i], name), "path": path, "first": first + 1, "last": last + 1,
                    "text": "\n".join(lines[first:last + 1])})
    return out


# A rule in a rules file: a line opening with its identifier, bold or not,
# in a list item or not: `**R1　Default allow.** ...`, `- **A1 ...**`, `  - R4a　...`.
_RULE_START = re.compile(r"^(\s*)(?:[-*+]\s+)?(?:\*\*)?([A-Z]\d+[a-z]?)(?=[\s.:：　*])")


def rule_texts(path: str) -> Dict[str, Dict[str, Any]]:
    """Each rule in a Markdown rules file: its text (to the next rule, heading
    or unindented paragraph) and first line."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    out: Dict[str, Dict[str, Any]] = {}
    i = 0
    while i < len(lines):
        m = _RULE_START.match(lines[i])
        if not m or m.group(2) in out:
            i += 1
            continue
        indent = len(m.group(1))
        j = i + 1
        while j < len(lines):
            line = lines[j]
            if _RULE_START.match(line) or line.startswith("#"):
                break
            if not line.strip():
                nxt = next((l for l in lines[j + 1:] if l.strip()), "")
                if len(nxt) - len(nxt.lstrip()) <= indent:
                    break
            j += 1
        text = "\n".join(l[indent:] if l[:indent].isspace() else l for l in lines[i:j]).strip()
        out[m.group(2)] = {"text": re.sub(r"^[-*+]\s+", "", text), "line": i + 1}
        i = j
    return out


def _expand(ids: List[str], known: Dict[str, Any]) -> List[str]:
    """The known rules for `ids`, a rule followed by its parts (R4: R4, R4a, R4b)."""
    out = []
    for r in ids:
        out.extend(k for k in known if k == r or (re.fullmatch(r"[a-z]", k[len(r):] or "-") and k.startswith(r)))
    return list(dict.fromkeys(out))


def rules(text: str) -> List[str]:
    """Rule identifiers in `text`, with ranges spelled out: "R1-R3, V9" -> R1, R2, R3, V9."""
    out: List[str] = []
    for m in _RULE.finditer(text):
        letter, start, sub, end = m.group(1), int(m.group(2)), m.group(3), m.group(4)
        if end and int(end) >= start and int(end) - start < 50:
            out.extend(f"{letter}{n}" for n in range(start, int(end) + 1))
        else:
            out.append(f"{letter}{start}{sub}")
    return list(dict.fromkeys(out))


def _mentions(text: str, ids: List[str]) -> bool:
    return any(re.search(rf"\b{re.escape(r)}(?![0-9])", text) for r in ids)


def _status(root: str, source: Dict[str, Any]) -> Tuple[str, Optional[Tuple[int, int]]]:
    """same / moved / changed / unpinned / missing, and where to show the span."""
    start, end = source["lines"]
    try:
        current = trace_mod._span_hash(root, source)
    except (OSError, ValueError):
        return "missing", None
    if "sha256" not in source:
        return "unpinned", (start, end)
    if current == source["sha256"]:
        return "same", (start, end)
    moved = trace_mod._moved_to(root, source)
    if moved is not None:
        return "moved", moved
    return "changed", (start, end)


def build(trace_file: str, root: str, model: List[str], rules_file: Optional[str] = None) -> Dict[str, Any]:
    """The page's data: entries with their source excerpt, declarations and rules."""
    entries = trace_mod.load(trace_file)
    known = rule_texts(rules_file) if rules_file else {}
    decls = [d for f in _model_files(model) for d in declarations(f)]
    base = os.path.dirname(os.path.abspath(trace_file))
    for d in decls:
        d["path"] = os.path.relpath(d["path"], base)
    by_name: Dict[str, List[int]] = {}
    for k, d in enumerate(decls):
        if d["name"]:
            # As written, and every dotted suffix of the full name: `bisectLeft`,
            # `Bisect.bisectLeft` and `Model.Bisect.bisectLeft` all find it.
            parts = d["full"].split(".")
            keys = {d["name"]} | {".".join(parts[j:]) for j in range(len(parts))}
            for key in keys:
                by_name.setdefault(key, []).append(k)
    theorems = [k for k, d in enumerate(decls) if d["kind"] in ("theorem", "lemma")]

    out = []
    for entry in entries:
        source = entry["source"]
        label = entry.get("semantics", "")
        status, span = _status(root, source)
        excerpt: Dict[str, Any] = {"path": source["path"], "pinned": source["lines"], "status": status}
        if span is not None:
            lines = trace_mod._lines(root, source)
            lo, hi = max(1, span[0] - CONTEXT), min(len(lines), span[1] + CONTEXT)
            excerpt.update(span=list(span), first=lo, text="\n".join(lines[lo - 1:hi]))
        names = entry.get("model")
        if isinstance(names, str):
            names = [names]
        if names is None:
            names = [n for n in dict.fromkeys(_NAME.findall(label)) if n in by_name]
        ids = rules(label)
        found = [k for n in names for k in by_name.get(n, [])]
        how = "named"
        if not found and ids:
            found = [k for k, d in enumerate(decls) if d["kind"] not in ("theorem", "lemma") and _mentions(d["text"], ids)]
            how = "rules"
        found = list(dict.fromkeys(found))
        about = []
        for k in found:
            name = decls[k]["name"]
            short = name.split(".")[-1]
            about.extend(t for t in theorems if t not in found and short and
                         re.search(rf"(?<![\w.']){re.escape(short)}(?![\w'])", decls[t]["text"].split(":=")[0]))
        cited = rules(label) + [r for k in found for r in rules(decls[k]["text"])]
        out.append({"semantics": label, "source": excerpt, "decls": found, "theorems": list(dict.fromkeys(about)),
                    "rules": ids, "how": how if found else "none", "ruleTexts": _expand(cited, known)})
    return {"trace": os.path.relpath(os.path.abspath(trace_file)), "root": root, "entries": out,
            "rules": known, "rulesFile": os.path.relpath(rules_file, base) if rules_file else None,
            "decls": decls}


def render(data: Dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    title = html.escape(os.path.basename(data["trace"]))
    return _PAGE.replace("__TITLE__", title).replace("__DATA__", payload)


_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Trace view: __TITLE__</title>
<style>
:root {
  --bg: #fbfbfa; --panel: #ffffff; --text: #1f2328; --muted: #6e7781; --line: #e4e4e0;
  --hl: #fff4c2; --hl-edge: #d4a72c; --rule: #e8f1ff; --sel: #eef2f7;
  --kw: #8250df; --str: #0a6b3d; --com: #8a8f98; --num: #b35900;
  --same: #1a7f37; --moved: #9a6700; --changed: #cf222e; --none: #6e7781;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #121416; --panel: #1a1d21; --text: #e6e6e6; --muted: #8b949e; --line: #2d3137;
    --hl: #3b3417; --hl-edge: #b08a1e; --rule: #1d2a3d; --sel: #23282e;
    --kw: #c297ff; --str: #7ee2a8; --com: #7d8590; --num: #ffa657;
    --same: #3fb950; --moved: #d29922; --changed: #f85149; --none: #8b949e;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text);
  font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
header { padding: 10px 16px; border-bottom: 1px solid var(--line); display: flex; gap: 12px; align-items: baseline; flex-wrap: wrap; }
header h1 { font-size: 15px; margin: 0; }
header .meta { color: var(--muted); font-size: 12px; }
.app { display: grid; grid-template-columns: 280px 1fr; height: calc(100vh - 45px); }
nav { border-right: 1px solid var(--line); overflow: auto; }
nav input { width: calc(100% - 16px); margin: 8px; padding: 6px 8px; border: 1px solid var(--line);
  border-radius: 6px; background: var(--panel); color: var(--text); font: inherit; }
nav button { display: block; width: 100%; text-align: left; border: 0; background: none; color: inherit;
  padding: 7px 12px; cursor: pointer; font: inherit; border-left: 3px solid transparent; }
nav button:hover { background: var(--sel); }
nav button.on { background: var(--sel); border-left-color: var(--hl-edge); }
nav .sub { display: block; color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; vertical-align: 1px; }
main { display: grid; grid-template-columns: 1fr 1fr; min-width: 0; overflow: hidden; }
section { overflow: auto; min-width: 0; padding: 12px 14px 40px; }
section + section { border-left: 1px solid var(--line); }
h2 { font-size: 13px; margin: 0 0 8px; color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: .04em; }
.head { margin-bottom: 8px; font-size: 13px; }
.head code { font-size: 12px; }
.badge { display: inline-block; padding: 1px 7px; border-radius: 10px; font-size: 11px; border: 1px solid currentColor; margin-left: 6px; }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; margin-bottom: 12px; overflow: hidden; }
.card .title { padding: 6px 10px; border-bottom: 1px solid var(--line); font-size: 12px; color: var(--muted); display: flex; justify-content: space-between; gap: 8px; }
.card .title b { color: var(--text); font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-weight: 600; }
pre { margin: 0; font: 12.5px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace; overflow-x: auto; }
.ln { display: block; padding: 0 10px 0 0; white-space: pre; }
.ln i { display: inline-block; width: 3.5em; padding-right: 10px; text-align: right; color: var(--muted); font-style: normal; user-select: none; }
.wrap .ln { white-space: pre-wrap; overflow-wrap: anywhere; }
.ln.in { background: var(--hl); box-shadow: inset 3px 0 var(--hl-edge); }
.ln.rule { background: var(--rule); }
.k { color: var(--kw); } .s { color: var(--str); } .c { color: var(--com); font-style: italic; } .n { color: var(--num); }
.note { color: var(--muted); font-size: 13px; padding: 8px 0; }
.rules { margin-bottom: 14px; }
.rule { padding: 6px 10px; border-bottom: 1px solid var(--line); font-size: 13px; white-space: pre-wrap; }
.rule:last-child { border-bottom: 0; }
.rule .id { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-weight: 600; margin-right: 6px; }
.rule .at { float: right; color: var(--muted); font-size: 11px; margin-left: 8px; }
.rule.named { box-shadow: inset 3px 0 var(--hl-edge); }
.rule code { font-size: 12px; background: var(--sel); padding: 0 3px; border-radius: 3px; }
.links { font-size: 12px; color: var(--muted); padding: 6px 10px; border-top: 1px solid var(--line); }
.links a { color: inherit; margin-right: 8px; cursor: pointer; text-decoration: underline dotted; }
details summary { cursor: pointer; color: var(--muted); font-size: 13px; margin: 6px 0; }
@media (max-width: 900px) {
  .app { grid-template-columns: 1fr; height: auto; }
  nav { max-height: 30vh; border-right: 0; border-bottom: 1px solid var(--line); }
  main { grid-template-columns: 1fr; }
  section + section { border-left: 0; border-top: 1px solid var(--line); }
}
</style>
</head>
<body>
<header><h1>Trace view</h1><span class="meta" id="meta"></span></header>
<div class="app">
  <nav><input id="q" placeholder="Filter entries" aria-label="Filter entries"><div id="list"></div></nav>
  <main><section id="src"></section><section id="model"></section></main>
</div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById("data").textContent);
const color = { same: "var(--same)", moved: "var(--moved)", changed: "var(--changed)",
                missing: "var(--changed)", unpinned: "var(--none)" };
const words = {
  ts: "abstract as async await break case catch class const continue default delete do else enum export extends false finally for from function if implements import in instanceof interface let new null of private protected public readonly return static super switch this throw true try type typeof undefined var void while yield",
  py: "and as assert async await break class continue def del elif else except False finally for from global if import in is lambda None nonlocal not or pass raise return True try while with yield",
  c: "break case char const continue default do double else enum extern false float for goto if int long return short signed sizeof static struct switch true typedef union unsigned void volatile while",
  rs: "as break const continue crate else enum false fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait true type unsafe use where while",
  lean: "def theorem lemma abbrev structure inductive class instance where match with fun if then else let have show by do return deriving namespace end open section variable private protected noncomputable partial termination_by decreasing_by at simp omega rfl intro cases induction exact calc"
};
function lang(path) {
  const e = path.split(".").pop().toLowerCase();
  if (["ts","tsx","mts","cts","js","jsx","mjs","cjs"].includes(e)) return "ts";
  if (e === "py") return "py"; if (["c","h","cc","cpp","hpp"].includes(e)) return "c";
  if (e === "rs") return "rs"; if (e === "lean") return "lean"; return "text";
}
const esc = s => s.replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
function paint(line, l, state) {
  // state.block: inside a block comment carried across lines
  if (l === "text") return esc(line);
  const kw = new Set((words[l] || "").split(" "));
  const lineCom = l === "py" ? "#" : (l === "lean" ? "--" : "//");
  const open = l === "lean" ? "/-" : (l === "py" ? null : "/*"), close = l === "lean" ? "-/" : "*/";
  let out = "", i = 0;
  while (i < line.length) {
    if (state.block) {
      const j = line.indexOf(close, i);
      const end = j < 0 ? line.length : j + close.length;
      out += '<span class="c">' + esc(line.slice(i, end)) + "</span>"; i = end;
      if (j >= 0) state.block = false; continue;
    }
    if (open && line.startsWith(open, i)) { state.block = true; continue; }
    if (line.startsWith(lineCom, i)) { out += '<span class="c">' + esc(line.slice(i)) + "</span>"; break; }
    const ch = line[i];
    if (ch === '"' || ch === "'" || ch === "`") {
      if (l === "lean" && ch === "'") { out += esc(ch); i++; continue; }
      let j = i + 1; while (j < line.length && line[j] !== ch) j += line[j] === "\\" ? 2 : 1;
      out += '<span class="s">' + esc(line.slice(i, j + 1)) + "</span>"; i = j + 1; continue;
    }
    const w = /^[A-Za-z_][\w']*/.exec(line.slice(i));
    if (w) { out += kw.has(w[0]) ? '<span class="k">' + w[0] + "</span>" : esc(w[0]); i += w[0].length; continue; }
    const n = /^\d[\d_.xXa-fA-F]*/.exec(line.slice(i));
    if (n) { out += '<span class="n">' + esc(n[0]) + "</span>"; i += n[0].length; continue; }
    out += esc(ch); i++;
  }
  return out;
}
function code(text, first, path, mark) {
  const l = lang(path), state = { block: false };
  return '<pre' + (l === "text" ? ' class="wrap"' : "") + ">" + text.split("\n").map((line, k) => {
    const n = first + k, cls = mark(n, line);
    return '<span class="ln' + (cls ? " " + cls : "") + '" data-n="' + n + '"><i>' + n + "</i>" + paint(line, l, state) + "</span>";
  }).join("") + "</pre>";
}
function inline(text) {
  // The little Markdown rules are written in: bold, code, links (shown as their text).
  return esc(text).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");
}
function ruleRe(ids) {
  return ids.length ? new RegExp("\\b(" + ids.map(r => r.replace(/[^\w]/g, "")).join("|") + ")(?![0-9])") : null;
}
let current = 0;
function list() {
  const q = document.getElementById("q").value.toLowerCase();
  document.getElementById("list").innerHTML = D.entries.map((e, k) => {
    const hay = (e.semantics + " " + e.source.path + " " + e.decls.map(d => D.decls[d].name).join(" ")).toLowerCase();
    if (q && !hay.includes(q)) return "";
    const lines = e.source.pinned.join("-");
    return '<button class="' + (k === current ? "on" : "") + '" data-k="' + k + '">' +
      '<span class="dot" style="background:' + color[e.source.status] + '"></span>' + esc(e.semantics || "(unnamed)") +
      '<span class="sub">' + esc(e.source.path.split("/").pop() + ":" + lines) + " · " +
      (e.decls.length ? e.decls.length + " model decl" + (e.decls.length > 1 ? "s" : "") : "no model decl") + "</span></button>";
  }).join("");
}
function show(k) {
  current = k; list();
  const e = D.entries[k], s = e.source, re = ruleRe(e.rules);
  const status = { same: "matches its pin", moved: "moved unchanged", changed: "changed since pinned",
                   missing: "cannot be read", unpinned: "not pinned" }[s.status];
  let left = "<h2>Source</h2><div class='head'><code>" + esc(s.path) + "</code> lines " + s.pinned.join("–") +
    '<span class="badge" style="color:' + color[s.status] + '">' + status + "</span>" +
    (s.status === "moved" ? " now at " + s.span.join("–") : "") + "</div>";
  if (s.text !== undefined) {
    left += '<div class="card">' + code(s.text, s.first, s.path, n => n >= s.span[0] && n <= s.span[1] ? "in" : "") + "</div>";
  } else left += '<p class="note">The file or the lines cannot be read under ' + esc(D.root) + ".</p>";
  document.getElementById("src").innerHTML = left;

  let right = "";
  if (e.ruleTexts.length) {
    const named = new Set(e.rules);
    right += "<details class='rules' open><summary>Rules (" + e.ruleTexts.length + ") from " + esc(D.rulesFile) +
      "</summary><div class='card'>" + e.ruleTexts.map(id => {
        const r = D.rules[id], isNamed = [...named].some(n => id === n || id.startsWith(n) && /^[a-z]$/.test(id.slice(n.length)));
        return '<div class="rule' + (isNamed ? " named" : "") + '"><span class="at">' + esc(D.rulesFile) + ":" + r.line +
          "</span>" + inline(r.text) + "</div>";
      }).join("") + "</div></details>";
  }
  right += "<h2>Lean model</h2><div class='head'>" + esc(e.semantics) +
    (e.rules.length ? ' <span class="badge" style="color:var(--muted)">' + esc(e.rules.join(" ")) + "</span>" : "") + "</div>";
  if (e.how === "rules") right += '<p class="note">No declaration has a name from this entry; shown are those that mention its rules.</p>';
  if (!e.decls.length) right += '<p class="note">No Lean declaration found for this entry. Name it in the trace entry: <code>"model": ["name"]</code>.</p>';
  const card = (d, k) => {
    const others = D.entries.map((x, j) => j).filter(j => j !== current && D.entries[j].decls.includes(k));
    return '<div class="card"><div class="title"><span>' + esc(d.kind) + " <b>" + esc(d.name) + "</b></span><span>" +
      esc(d.path) + ":" + d.first + "</span></div>" +
      code(d.text, d.first, d.path, (n, line) => re && re.test(line) ? "rule" : "") +
      (others.length ? '<div class="links">Also traced from: ' + others.map(j =>
        '<a data-k="' + j + '">' + esc(D.entries[j].semantics || D.entries[j].source.path) + "</a>").join("") + "</div>" : "") + "</div>";
  };
  right += e.decls.map(k => card(D.decls[k], k)).join("");
  if (e.theorems.length) {
    right += "<details open><summary>Theorems about these declarations (" + e.theorems.length + ")</summary>" +
      e.theorems.map(k => card(D.decls[k], k)).join("") + "</details>";
  }
  document.getElementById("model").innerHTML = right;
  const hit = document.querySelector("#src .ln.in");
  if (hit) hit.scrollIntoView({ block: "center" });
  document.getElementById("model").scrollTop = 0;
  try { history.replaceState(null, "", "#" + k); } catch (_) {}
}
document.getElementById("meta").textContent = D.trace + " · " + D.entries.length + " entries · source root " + D.root;
document.getElementById("q").addEventListener("input", list);
document.body.addEventListener("click", ev => {
  const t = ev.target.closest("[data-k]");
  if (t) show(+t.dataset.k);
});
const start = parseInt(location.hash.slice(1), 10);
show(start >= 0 && start < D.entries.length ? start : 0);
</script>
</body>
</html>
"""
