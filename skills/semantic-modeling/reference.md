# smh reference

## Install

As a Claude Code plugin (skill and `smh` together; `smh` is then on the PATH
of the Bash tool):

```
/plugin marketplace add Catenaris-Labs/semantic-modeling-harness
/plugin install semantic-modeling@semantic-modeling-harness
```

Or as a Python package:

```bash
pip install git+https://github.com/Catenaris-Labs/semantic-modeling-harness
```

or, from a checkout, `pip install -e <checkout>`, run `<checkout>/bin/smh`, or
run `python3 -m smh` from the checkout. Python 3.9+, no dependencies; macOS
and Linux (not Windows).

Lean models depend on the `Smh` library in the repository's `lean/` folder.
Copy it into your work directory (its build writes `.lake/` into the folder)
and depend on the copy in the model's `lakefile.toml`:
`path = "smh-lean"`; or use the `git` dependency:

```toml
[[require]]
name = "smh"
git = "https://github.com/Catenaris-Labs/semantic-modeling-harness"
subDir = "lean"
```

Use the Lean version in `lean/lean-toolchain`.

## Commands

| Command | What it does |
|---|---|
| `smh count <domain>` | Number of cases, or `infinite` (also above 10^100 cases, as deep recursive types and long sequences reach; such domains are sampled). |
| `smh enumerate <domain> [--sample N --seed S]` | Print cases, one per line, as smh sends them: `{"id": 0, "input": {...}}`. |
| `smh check <config> [--only NAME...] [--show K] [--report FILE] [--sample N --seed S] [--baseline REPORT] [--no-shrink] [--fail-fast] [--batch N] [--jobs N] [--timeout SECONDS] [--semantics CMD] [--judge CMD] [--precondition CMD] [--domain FILE] [--observe FIELDS] [--coverage FILE[:START-END] \| --coverage @LIST]... [--coverage-object FILE]...` | Check implementations. The overrides replace the config's entries (an empty one, `--precondition ""`, removes it); commands still run in the config's directory, `--domain` is relative to where you run smh. `--coverage` reports the lines of those files each implementation ran (G: Coverage). |
| `smh mutate <config> [--impl NAME] (--source FILE[:START-END] \| --source @LIST \| --patch DIFF)... [--build CMD] [--max N] [--min-score PCT] [--baseline REPORT] [--no-shrink \| --shrink-all] [--report FILE]`, plus the sampling, `--batch`, `--jobs`, `--timeout` and override options of `check` | Mutation testing; see below. |
| `smh trace pin\|check <trace.json> --root <dir> [--force]` | Pin or check source-span hashes; see G: Tracing. |
| `smh trace view <trace.json> --root <dir> [--model PATH] [--rules FILE] [--out FILE]` | HTML page: each source span next to its Lean definitions; see G: Tracing. |
| `smh model init [DIR] [--smh DIR] [--name LIB]` | Create the shared model's Lean package (default `model/`), depending on the nearby copy of `Smh` (else git); see G: Shared model. |
| `smh model status [PROJECT] [--model DIR] [--min-units N] [--show K] [--check]` | Units not importing or not refining the shared model, redefined shared types, recurring types and fields; `--check` builds the units and reports refinements resting on `sorry` or other axioms; exit 0 / 1 / 2 (no units). |

- Cases go to subjects in batches of 50,000 (`--batch N`); each batch starts
  each subject again, so memory stays bounded however large the domain.
  `timeout` applies to each subject run, i.e. to one batch.
- Runs of 500+ cases are split among up to `--jobs N` copies of the subject
  running at once (default: the CPU count, at most 8), so probes must not
  write to shared files. `--jobs 1` runs one copy at a time.
- Infinite domains default to 1000 random cases (seed 0), all distinct;
  counterexamples among random cases are shrunk unless `--no-shrink`.
- `trace check` exits 1 on changed spans (with suggested new lines when the
  pinned first and last lines are found elsewhere) and reports spans that
  only moved as MOVED (exit 0). `trace pin` follows moved spans, refuses to
  re-pin changed ones without `--force` (exit 1), and stops on lines past the
  end of a file (exit 2). It prints each span's first and last line.

## Config (`smh.json`)

```json
{
  "domain": "domain.json",
  "semantics": "lean/.lake/build/bin/my-semantics",
  "judge": "python3 judge.py",
  "precondition": "lean/.lake/build/bin/my-semantics precondition",
  "timeout": 60,
  "implementations": {
    "python": "python3 probe.py",
    "javascript": "node probe.js"
  }
}
```

At least one of `semantics` and `judge`. `timeout` (seconds per subject run,
default 600) and `jobs` (copies of a subject run at once) are optional. A
command may carry arguments (`"semantics": "lean/.lake/build/bin/my-model python"`).
Commands run in the config's directory and are split like a shell command
line (no pipes or redirection).

**Recorded cases** (a whole system, checked against the shared model):
`"cases": "runs.jsonl"` in place of `"domain"`, a JSON Lines file with one
recorded run per line, `{"name": "...", "input": {...}, "output": {...}}`
(`"error"` in place of `"output"` for a run that failed as a whole; `name`
optional, shown with each mismatch). The recorded outputs are one more
implementation, named by `"recorded"` (default `recorded`); `implementations`
becomes optional, and live ones run on the same recorded inputs.
`observe`, `tolerance`, `signedZero` and `compareErrors` go at the top level
of the config. No shrinking, no `precondition`, no mutating the recording;
`--sample N` checks N of the runs; reports say `"mode": "recorded"`.

## Domain file

| Key | Meaning |
|---|---|
| `fields` | the input fields and their types (below) |
| `observe` | the output fields compared with the semantic model; may be left out with only a judge |
| `types` | named types for `ref`, for recursive data |
| `steps` | the list field holding a sequence of operations, which a precondition can repair |
| `tolerance` | per observed field: numbers need only be this close, nested ones too: `{"rel": 1e-9, "abs": 1e-12}`, or a number (absolute) |
| `signedZero` | observed fields where -0.0 differs from 0 (by default they compare equal) |
| `compareErrors` | `true`: two `error` answers agree only when their texts are equal |

A binary tree, in the format Lean's `deriving FromJson` reads for
`inductive Tree | leaf | node (value : Nat) (left right : Tree)`:

```json
"types": {"Tree": {"union": {"encoding": "external", "cases": {
  "leaf": {}, "node": {"value": {"int": [0, 2]}, "left": {"ref": "Tree"}, "right": {"ref": "Tree"}}}}}},
"fields": {"tree": {"ref": "Tree", "maxDepth": 3}}
```

## Domain types

| Type | Values |
|---|---|
| `{"bool": true}` | `false`, `true` |
| `{"enum": [v, ...]}` | the listed JSON values |
| `{"int": [lo, hi]}` | integers from lo to hi inclusive; `null` for no bound. `{"int": {"min": lo, "max": hi, "edges": [...], "spread": "digits"}}`: `edges` adds your own boundary values (with their neighbors) to random cases; `"spread": "digits"` draws random values evenly by digit count and makes the field random-only |
| `{"float": {"min": a, "max": b, "special": false, "edges": [1e21]}}` | doubles, random only, mixed with boundary values (±0, subnormals, the largest double, 2^53, 0.1, ...) and your own `edges`; with `"special": true` also NaN and ±∞, sent as the strings `"NaN"`, `"Infinity"`, `"-Infinity"` (Python's `float()` and JavaScript's `Number()` read them). -0.0 counts as below 0.0: `"min": 0` leaves it out |
| `{"string": {"alphabet": "ab", "minLen": a, "maxLen": b, "surrogates": false}}` | strings; finite only with both `alphabet` and `maxLen` (see below) |
| `{"optional": T}` | `null` or a T |
| `{"list": {"of": T, "minLen": a, "maxLen": b}}` | lists of T; no `maxLen` means unbounded |
| `{"record": {"x": T1, "y": T2}}` | objects with these fields |
| `{"map": {"keys": K, "values": V, "minLen": a, "maxLen": b}}` | objects with distinct keys (K: a `string` type or an `enum` of strings) |
| `{"union": {"tag": "op", "cases": {"push": {"x": T}, "pop": {}}, "weights": {"pop": 0.2}}}` | `{"op": "push", "x": ...}` or `{"op": "pop"}`; with `"encoding": "external"`, `{"push": {"x": ...}}` or `"pop"` (Lean's derived format); `weights` (default 1 each) only changes how often a case is drawn |
| `{"ref": "Tree", "maxDepth": 3}` | a value of a named type from `types`. `maxDepth` bounds the recursion (finite, enumerable); without it, random and growing with the case size. Out of depth, a union case needing the type is left out and a list or map of it is empty |

Strings without `alphabet` are random only: letters, digits and 15% boundary
characters (space, newline, tab, NUL, `"`, `\`, `é`, `e`+combining accent,
zero-width space, `中`, `😀`), never separators such as `/` or `.`. With an
`alphabet`, characters come only from it, and a character repeated in it is
drawn more often in random cases. Random strings now and then take a
buffer-boundary length (255–257, 1023–1024, 4095–4097, 65535–65536) when
`maxLen` allows. `"surrogates": true` adds lone U+D800 and U+DFFF.

## Protocol

One JSON object per line, UTF-8, both ways. smh writes input with every
non-ASCII character escaped (`"\u00e9"`), so line readers that also end lines
at U+2028 (Node's `readline`) are safe; answers may contain raw UTF-8, and
only `\n` ends a line. All input is written at once, then stdin is closed.
The subject must answer every id exactly once (any order), with the integer
id it was sent, and exit 0. `output` must be an object. Stderr is ignored,
except that its last lines are shown on a crash.

- semantics and implementations: in `{"id": 7, "input": {...}}`, out
  `{"id": 7, "output": {...}}` or `{"id": 7, "error": "..."}`.
- precondition: in `{"id": 7, "input": {...}}`, out `{"id": 7, "valid": true}`
  or `{"id": 7, "valid": false, "reason": "...", "step": 3}` (`step` optional:
  the first forbidden step of the `steps` field; smh drops it and asks again).
  Invalid inputs are left out, random domains are generated until enough are
  valid, shrinking keeps to valid inputs, and the report has
  `run.preconditionStats`.
- judge: in `{"id": 7, "input": {...}, "output": {...}}` (or `"error"` instead
  of `"output"` when the implementation failed), out
  `{"id": 7, "verdict": "accept"}` or
  `{"id": 7, "verdict": "reject", "reason": "..."}`.

Exit 2 means the check could not be completed: never a pass. On a crash smh
reruns halves of the cases to name the one that crashes it; if neither half
crashes alone, the subject keeps state between cases. On a timeout it names
the first case left unanswered, and stops everything the subject started.

**Comparison** is strict JSON equality on the observed fields: `true` differs
from `1`, a missing field differs from `null`, `1` equals `1.0`; numbers
within a field's `tolerance`; a non-finite double equals its string form
(`NaN` and `"NaN"`); -0.0 equals 0 unless the field is in `signedZero`. Two
`error` answers agree unless `compareErrors` is set. Have probes and model
report the class name only and set `compareErrors`: the model follows the
code, so a different exception class (ValueError, not OverflowError) is a
mismatch whether or not the docs name it; otherwise it goes unnoticed. Leave
it off only when implementations name their errors differently by design.

## Baseline

`--baseline REPORT` (on `check` and `mutate`) takes a report from an earlier
`check`. A failure with the same input and the same answers as one in that
report is known: it is counted (`knownCount`) but does not fail the run. Any
other failure is new, including a known input whose answers changed. Known
differences that no longer occur are noted (`noLongerSeen`). A report written
by a baseline run lists the known failures it saw (`knownMismatches`,
`knownRejections`), so it can be the next baseline, even written over the
baseline file itself. A truncated report cannot be a baseline. Shrinking only
keeps inputs whose failures are new. Baselines are matched by implementation
name: smh warns when the baseline has no results for a name it checks.

## Mutation testing

`smh mutate` changes the implementation one mutant at a time and runs the
check on each. The check must pass on the unchanged code first (with
`--baseline` for known differences); with `--build`, smh builds the unchanged
code before that check.

**Mutants.**
- `--source FILE[:START-END]` (repeatable; `@LIST` reads such specs from a
  file, one per line): comparison and logic operators, `true`/`false`,
  constants + 1, dropped negations, deleted statements. Comments, strings and
  C preprocessor lines are left alone. Deleted statements are assignments and
  calls (in Python; in C-like languages when they end in `;`; in JavaScript or
  TypeScript also lines that are whole statements without one) and a `raise`
  or `throw` on its own line (the code then goes on where it should fail). In TypeScript and Rust, `<`
  and `>` are mutated only with spaces around them (not in `Vec<u8>` or
  `Array<number>`), and Rust macro calls (`println!`) keep their `!`. Labels ending
  "(in an assert)" change an assertion.
- `--patch DIFF`: a hand-written bug as a unified diff. Paths are relative to
  where smh runs, `a/`/`b/` prefixes optional; text before the diff is the
  description. Applied with the `patch` command.

**Outcomes.** `killed`, `crashed`, `timeout` and `fixes-known` count as
detected; `survived` as missed; `invalid` and `equivalent` are left out. The
score is detected / (detected + survived).
- `fixes-known` (with `--baseline`): no new failure, but known differences no
  longer occur; the detail says how many, `example` shows one. Often the fix
  for a known bug: read it.
- `invalid`: does not parse or build. Python is compiled in process,
  JavaScript checked with `node --check`, TypeScript with Node's type
  stripper, or the project's own `typescript` package for syntax Node cannot
  strip (enums, parameter properties); a file neither can read unchanged is
  not checked,
  C/C++ with `cc -fsyntax-only`; Rust and other languages need `--build CMD`,
  whose first `error` line is the detail.
- `equivalent`: the compiler produces the same code (Python bytecode, V8
  bytecode for JavaScript and TypeScript plus their literal values, which the
  bytecode dump leaves out; optimized assembly for C and Rust;
  for Rust only when the file compiles on its own). A change only to
  TypeScript types is equivalent. Bytecode only drops what
  the compiler discards (spacing, code after a `return`); optimized assembly
  also catches some real equivalents. A redundant guard (`< 0` vs `<= 0`
  where 0 gives the same result anyway) compiles differently everywhere:
  classify those survivors yourself. In C/C++, a mutant inside `#if`/`#ifdef` is
  never called equivalent (the equivalence build may compile it out).
- `crashed`: a crashing hand-written bug comes with the input that crashes
  it; a generated one with the last line of stderr.

**Survivors** get a reach diagnosis: smh inserts a crash at the line
(`raise SystemExit(97)`, `process.exit(97);`, `__builtin_trap();`,
`{ extern crate std; std::process::exit(97); }`, ...), rebuilds with
`--build`, and reruns the check. `reached: false`: no case runs the line.
`reached: true`: some case does (with an example), but none shows the
change. A line inside a multi-line expression (an object literal, a long
condition), where no statement can go, is judged by the statement holding it
("the statement starting at line N"). `reached: null`: unknown, and the detail says why: the line runs when
the module loads (module or class level, a definition), or no crash can be
inserted or built there, or the language has no crash statement in smh. `smh mutate` prints survivors
grouped by these diagnoses.

**Examples.** Every caught hand-written bug is printed with an input that
shows it, shrunk among random cases (several of the smallest killing inputs
are shrunk, the smallest result kept); `--no-shrink` turns this off,
`--shrink-all` also shrinks for generated mutants.

**Running.** Mutants are tried several at a time (`--jobs N`). Each worker
gets a copy of the smallest directory holding the config and the mutated
files, so the originals are never changed by a worker. Version control,
`.lake`, virtualenvs and build output are linked rather than
copied, unless a mutated file is inside them; `node_modules` is rebuilt one
level deep, so that workspace packages (npm, yarn, pnpm links into the
project) lead into the copy; with `--build`, each copy
builds into its own empty `target/`, `build/` or `dist/` (the first build in
each compiles the dependencies). Commands must reach the implementation by
paths relative to the config, inside that directory: an absolute path, or one
leading out of it, makes smh try mutants one at a time, in place, as does a
copy over 100,000 files or 1 GB (on macOS files are cloned, at no disk cost).
Before using the copies, smh appends a crash to each Python, JavaScript or
TypeScript file to mutate, in one copy: if the check there does not notice
but notices it in the original, something (a link, a loader's own paths)
still leads to the original, and mutants are tried one at a time too. smh
says why in each case. In place, files are restored
after each mutant, a leftover `FILE.smh-mutate-backup` means an interrupted
run, and the restored code is rebuilt at the end. Each subject run of a
mutant may take 10x the unmutated check (at least 5 s), times the number of
workers (they share the CPU), and never more than the config's `timeout`. A
mutant that loops forever costs that long, so set a `timeout` of a few times
the unmutated check before mutating: `"timeout": 600` lets each such mutant
run for minutes. Subjects run with `PYTHONDONTWRITEBYTECODE=1`, so a stale
`.pyc` never stands in for a mutant.

## Reports

`check --report FILE`:

```json
{"run": {"smh": "0.1.0", "config": "/abs/smh.json", "mode": "exhaustive",
         "cases": 87381, "batch": 50000, "jobs": 8, "domainSize": 87381, "seed": null,
         "observe": ["result"], "semantics": "...", "judge": null, "timeout": 600, "shrink": false},
 "results": {"python": {"command": "python3 probe.py", "mismatchCount": 0, "rejectionCount": 0,
                        "mismatches": [], "rejections": [], "truncated": false}}}
```

`mode` is `exhaustive`, `sample` (part of a finite domain) or `random` (an
infinite domain). With `--coverage`, `run.coverage` lists the specs and each
result has `coverage`: `{"code": 44, "run": 41, "percent": 93.2, "files":
[{"path", "lines", "loaded", "code", "run", "notRun": ["12", "30-31"]}],
"notes": [...]}`, counted over the files the implementation loaded. `mismatchCount` and `rejectionCount` are exact; at most
10,000 of each are kept (`truncated`). Each mismatch has `input`,
`semantics`, `implementation`, `at` (where they first differ) and, when
shrunk, `shrunk` with the same fields. With a baseline, results also have
`knownCount`, `knownMismatches`, `knownRejections` and `noLongerSeen`.

`mutate --report FILE` writes `{"run": {...}, "score": {...}, "mutants": [...]}`.
`run` adds `jobs` (processes in all) and `workers` (mutants tried at once).
`score` has `killed`, `crashed`, `timeout`, `fixes-known`, `survived`,
`invalid`, `equivalent`, `valid`, `detected` and `percent`. Each mutant has
`label` (the operator, or the patch and its description), `path`, `line`,
`column`, `before`, `after` (empty for inserted or deleted lines), `patch`,
`status`, `detail`, `example` (an input that showed it, when known),
`exampleShrunk` and, for survivors, `reach`:
`{"reached": true|false|null, "detail": ..., "example": ...}`.

## Probe templates

### For a sequence of steps

```python
import json, sys
from mypackage import Thing

for line in sys.stdin:
    case = json.loads(line)
    thing = Thing()                       # fresh state for every case
    out = []
    for step in case["input"]["steps"]:
        try:
            if step["op"] == "write":
                out.append({"value": thing.write(step["s"])})
            elif step["op"] == "close":
                out.append({"value": thing.close()})
        except Exception as e:            # a step may fail as specified; record it and go on
            out.append({"error": type(e).__name__})
    print(json.dumps({"id": case["id"], "output": {"steps": out}}), flush=True)
```

### For one call (Python)

```python
import json, sys
from mypackage import thing          # the real code

for line in sys.stdin:
    case = json.loads(line)
    i = case["input"]
    try:
        kwargs = {"b": i["b"]} if i["b"] is not None else {}   # null: use the default
        result = thing(i["a"], **kwargs)
        answer = {"id": case["id"], "output": {"result": result}}
    except Exception as e:            # the code failed on this input
        # The class only: with "compareErrors": true it is compared with the
        # model's, and messages differ between implementations.
        answer = {"id": case["id"], "error": type(e).__name__}
    print(json.dumps(answer), flush=True)   # so a timeout names the case that hangs
```

### For one call (TypeScript)

Node 22.18 or later runs `.ts` files directly (it strips the types; enums
and namespaces need `node --experimental-transform-types`). Read all of
stdin, then answer each line (`readline` is fine too):

```typescript
import { thing } from './thing.ts'    // the real code

let text = ''
process.stdin.setEncoding('utf8')
process.stdin.on('data', (chunk: string) => { text += chunk })
process.stdin.on('end', () => {
  for (const line of text.split('\n')) {
    if (!line.trim()) continue
    const { id, input } = JSON.parse(line) as { id: number, input: { a: number, b: string } }
    try {
      console.log(JSON.stringify({ id, output: { result: thing(input.a, input.b) } }))
    } catch (e) {
      console.log(JSON.stringify({ id, error: (e as Error).constructor.name }))
    }
  }
})
```

Run it as `node probe.ts`.

### For one call (Rust)

A binary in the crate under test, with `serde` and `serde_json`
(`examples/gate/impl_rust`):

```rust
use serde::Deserialize;
use std::io::{self, BufRead, Write};

#[derive(Deserialize)]
struct Case { id: i64, input: Input }

#[derive(Deserialize)]
struct Input { a: u32, b: String }

fn main() {
    std::panic::set_hook(Box::new(|_| {}));           // keep stderr quiet
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        let line = line.unwrap();
        if line.trim().is_empty() { continue; }
        let case: Case = serde_json::from_str(&line).unwrap();
        let i = case.input;
        // A panic the specification allows is an answer, not a crash.
        let answer = match std::panic::catch_unwind(|| mycrate::thing(i.a, &i.b)) {   // the real code
            Ok(Ok(result)) => serde_json::json!({"id": case.id, "output": {"result": result}}),
            Ok(Err(e)) => serde_json::json!({"id": case.id, "error": format!("{:?}", e)}),
            Err(_) => serde_json::json!({"id": case.id, "error": "panic"}),
        };
        writeln!(out, "{}", answer).unwrap();
    }
}
```

Build it (`cargo build --release`) and use the binary as the command
(`"impl_rust/target/release/probe"`). Leave `catch_unwind` out when a panic
is a bug: the process then ends, and smh names the input that crashes it.

- **Integers beyond 64 bits.** smh and Lean's `Int` carry any size exactly,
  but serde_json reads `i128`/`u128` only into typed fields: not through
  `serde_json::Value`, and not inside internally tagged enums, which buffer
  values as `Value`. Use a typed struct per case, or an externally tagged
  union (`"encoding": "external"`, `#[derive(Deserialize)] enum`).
- **When the probe's own dependencies use the crate under test** (serde_json
  depends on itoa): a `path` dependency on your copy makes cargo build two
  crates of that name, so mutants do not reach the probe's JSON code. Check
  `cargo tree` for it; if both resolve to one crate, a mutant could break
  the JSON itself and look like a crash of the code under test.
- In `#![no_std]` crates smh still inserts its reach probe
  (`{ extern crate std; std::process::exit(97); }`), as long as the build
  has std.

## Lean templates

Compute mode:

```lean
import Lean.Data.Json
import Smh
open Lean

structure Input where
  a : Nat
  b : List Bool
  deriving FromJson

structure Output where
  result : Bool
  deriving ToJson

def semantics (i : Input) : Output := ⟨...⟩

theorem property (i : Input) : (semantics i).result = ... := by ...

def main : IO Unit := Smh.serve semantics
```

Judge mode, from a decidable specification:

```lean
def Spec (i : Input) (o : Output) : Prop := ...
instance (i : Input) (o : Output) : Decidable (Spec i o) := by unfold Spec; infer_instance

def main : IO Unit := Smh.serveSpec Spec
```

JSON for Lean types:

- Enums: `deriving FromJson, ToJson` reads and writes constructors without
  arguments as strings (`"allow"`), what an smh `enum` sends.
- Unions: give the domain's union `"encoding": "external"`; then
  `deriving FromJson` on `inductive Op | push (x : Nat) | pop` reads
  `{"push": {"x": 3}}` and `"pop"` directly.
- Records inside an inductive: a constructor with fields is read in the
  external form `{"ctor": {"field": ...}}`, never as a plain record; make the
  domain an external `union` with that one case, or use a `structure`.
- Objects: Lean's `Json.obj` keeps keys sorted, so a `map` decoded in Lean
  loses member order. When order matters (serializers, ordered dicts), send a
  list of `{"k": ..., "v": ...}` members and reject duplicate keys in a
  precondition.
- Optional fields: derived `ToJson` leaves out an `Option` field that is
  `none` instead of writing `null`, and smh compares a missing field as
  different from `null`. When the code writes `null`, write `ToJson` by hand
  (or send the field always, as `null` or a value, from both sides).
- Doubles: use `Smh.F64` (`structure Output where v : Smh.F64 deriving ToJson`),
  not `Float`: Lean's own `ToJson Float` rounds (0.30000000000000004 → 0.3,
  5e-324 → 0). `Smh.F64` is exact for every double except the sign of zero:
  Lean's JSON numbers have no -0, so an input -0.0 reads as 0.0 and an output
  -0.0 is written as 0. Outputs compare -0.0 equal to 0 unless the field is
  in the domain's `"signedZero"` list. When the sign of zero matters, send a double as
  `{"neg": {"bool": true}, "mag": {"float": {"min": 0}}}` and rebuild it with
  `copysign` in the probes. NaN and ±∞ are the strings above.
- A model whose specified answer is a failure: `Smh.serveExcept f` with
  `f : Input → Except String Output`. A judge whose specification says some
  inputs must fail: `Smh.serveJudgeExcept j` with
  `j : Input → Except String Output → Option String`; `.error msg` carries the
  implementation's error (have probes report the exception class, and check
  it: accepting any error lets mutants that crash survive).

Precondition, for a state machine (`size` is the state):

```lean
def allowed (size : Nat) : Op → Option String
  | .push _ => if size < 3 then none else some "push on a full queue"
  | .pop => if size > 0 then none else some "pop on an empty queue"

def precondition (i : Input) : Option Smh.Invalid :=
  Smh.firstForbidden 0 allowed next i.steps

def main (args : List String) : IO Unit :=
  match args with
  | [] => Smh.serve semantics
  | ["precondition"] => Smh.servePrecondition precondition
  | _ => throw (IO.userError "usage: model [precondition]")
```

Variants selected by a command-line argument (one config per variant):

```lean
def main (args : List String) : IO Unit :=
  match args with
  | ["python"] => Smh.serve (semantics .python)
  | ["node"] => Smh.serve (semantics .node)
  | _ => throw (IO.userError "usage: my-model python|node")
```

`Smh.serveJudge (fun i o => if ... then none else some "reason")` gives
reasons; it rejects every implementation error.

`lakefile.toml`:

```toml
name = "mymodel"
defaultTargets = ["my-semantics"]

[[require]]
name = "smh"
path = "smh-lean"                  # your copy of the repository's lean/

[[lean_lib]]
name = "MyModel"

[[lean_exe]]
name = "my-semantics"
root = "Main"
```

Build with `lake build`; the executable is `.lake/build/bin/my-semantics`.

A shared machine, served for recorded runs (`{"steps": [...]}` in, one
observation per step out):

```lean
def approvals : Smh.Machine State Event where
  init := ...
  step s e := ...

/-- What the system shows of `e`, arriving in state `s`. -/
def observe (s : State) (e : Event) : Seen := ...

def main : IO Unit := Smh.serveMachine approvals observe
```

## Examples in the repository

| Example | Shows |
|---|---|
| `examples/gate` | one model, implementations in Python, JavaScript, TypeScript, C and Rust (`smh.rust.json`, after `cargo build --release` in `impl_rust/`); a Lean model with proofs (`lean/`, `smh.lean.json`); realistic bug patches for `smh mutate --patch` (`bugs/`) |
| `examples/dispatch` | judge mode: several correct answers; a Lean `Spec` judge (`smh.lean.json`) |
| `examples/approvals` | stateful sequences of unbounded length, shrinking |
| `examples/preview` | unbounded strings and integers; a UTF-16 bug found and shrunk |
| `examples/ringbuffer` | a precondition repairing push/pop sequences; a wrap-around bug; external union encoding with Lean `deriving`; Lean model and precondition (`lean/`, `smh.lean.json`) |
| `examples/tree` | a recursive `Tree` type (exhaustive to depth 4, random beyond); an iterative traversal with a pre-order bug, shrunk to a two-node tree; a Lean model deriving `FromJson` for the tree, with theorems |
| `examples/variance` | doubles and a per-field tolerance; a one-pass variance caught on clustered data; a Lean model with exact rationals and `Smh.F64`; `smh.stdlib.json` finds Python 3.9's `statistics.pvariance` failing on subnormals |

# Detailed guidance

The workflow in `SKILL.md` points here as "→ G: section".

## G: Rules

The rules are the specification. The model is not written from them (it is
written from the code); the theorems and judges are (G: Proving the
specification).

- Number the rules (R1, R2, ...) so theorems, judges and the report can cite
  them. Every rule names its source: a doc page and section, a test, a
  standard's clause. A rule read off the code under test is not
  specification: it says what the code does, which the model already says.
- If the docs or the standard cannot be read (offline, none exist), say so,
  write the rules from what you know, mark which rest on memory, and treat
  them as less certain in the report. Docstrings and comments in the code
  are documentation too: cite them, and note that they are the authors' own
  claims, not an outside specification.
- Thin docs (a README example and a few doc comments) leave rules resting on
  common conventions: decimal notation, Array semantics, ISO 8601. Name the
  convention as the source of each such rule, so a reader can tell it from
  what the authors promised.
- The docs are silent on a behavior: it is not specified. List it as a
  question; the user's answer becomes a rule whose source is that answer.

## G: Domains

- Most bugs show up on small inputs: start with short lists, few enum values
  and small int ranges, so `smh check` is exhaustive. `smh count` gives the
  size. Exhaustive runs go in batches, so millions of cases are fine when a
  subject is fast (3.6 million took a little over two minutes); beyond that,
  or for slow subjects, use `--sample N`. `smh count` counts before any
  precondition, which can drop a large share (duplicate keys in small key
  alphabets); its statistics line gives the cases actually checked.
- Then widen (drop `maxLen`, `{"int": [0, null]}`, strings without `maxLen`):
  `check` generates distinct random cases from a seed and shrinks
  counterexamples.
- **Strings.** The built-in characters hold no separators. For structured
  text (paths, CSV, URLs, commands) give an `alphabet` with the separators,
  two or more distinct names (to tell which one an operation acted on), and
  the boundary characters you want: an alphabet replaces the built-in ones.
- **Optional parameters** are `optional` fields, and the probe leaves the
  argument out when the field is `null` (Probe templates), so the default
  values are checked: a probe that always passes every argument never runs
  them, and a changed default survives mutation.
- **Binary data** travels as JSON: a base64 string or a list of byte values
  (`{"list": {"of": {"int": [0, 255]}}}`, which shrinks well), decoded by the
  probe and the model alike.
- **Text with a fixed shape** (dates, versions, addresses): one alphabet
  rarely produces a valid one. Send the parts as separate fields (each with
  its own alphabet, valid and invalid values) and have the probe and the
  model join them the same way; say so in the probe. Joining is translation,
  not logic.
- **Doubles.** Use `{"float": {...}}` for numeric inputs; add `"special": true`
  when the code should handle NaN and infinities. Give float outputs a
  `tolerance` unless the specification fixes every bit. Uniform random
  doubles rarely trigger cancellation or overflow; for those, add a domain of
  clustered values (an `enum` of nearby large numbers) or of extremes. Values
  where the code switches behavior (1e21 and 1e-7 for number printing) go in
  the float's `"edges"`.
- **Structured inputs.** Objects with variable keys are `map`s (unordered in a
  Lean model: see Lean templates when member order matters). Trees, nested
  expressions and other recursive data are named types under `"types"` used
  with `{"ref": ..., "maxDepth": n}`: exhaustive to that depth, and without
  `maxDepth` random and deeper as cases grow. Integers sent to JavaScript lose
  precision above 2^53 (`JSON.parse` reads doubles): bound such fields to
  ±9007199254740991 unless that precision is what you are checking. For
  wide ranges, uniform values are nearly all as long as the bound: use
  `"spread": "digits"` and `edges` at the type's limits, then check with
  `smh enumerate` that every length you care about occurs.
- **Equal elements.** When answers differ only in which of several equal
  elements comes first (stable sorting, `insort_left` vs `insort_right`,
  first-match vs last-match), plain values make those bugs invisible: send
  elements that compare equal but stay distinguishable, such as
  `{"key": 1, "tag": 3}` compared by key (the probe wraps them in an object
  ordered by key only), and observe the tags.
- **Inputs that must be sorted, heap-ordered or otherwise shaped.** A
  precondition alone leaves random valid inputs tiny (few random lists are
  sorted). Generate the shape instead: send what determines it (counts per
  value, gaps between consecutive values) and have the probe and the model
  build the input the same way, stated in the probe; keep the precondition
  for the edges you send as they are. Then count the distribution over valid
  cases (the `precondition:` line), not over all of them.
- **Check the distribution.** Run `smh enumerate domain.json --sample 1000` and
  count how often the patterns your rules are about occur (a `..` that cancels
  a name, a pop after a wrap-around). If only a few percent, bias the alphabet,
  add union `weights`, or rely on the exhaustive run.

## G: Stateful code

```json
"steps": {"list": {"of": {"union": {"tag": "op", "cases": {
  "grant": {"tool": {"enum": ["read", "write"]}},
  "call":  {"tool": {"enum": ["read", "write"]}}}}}, "maxLen": 4}}
```

- Each case is a whole sequence replayed from a fresh state; the output has
  one entry per step (`{"steps": [{}, {"runs": true}]}`), so a mismatch names
  the first step that went wrong (`differs at steps[3].runs`).
- A step that fails as specified behavior (`ValueError` on a closed file)
  records `{"error": "ValueError"}` (the class name, not the message) as that
  step's output, and the sequence goes on; the model answers the same way.
  Use a whole-case `error` only when the sequence cannot continue.
- Union `"weights"` make operations rarer: a `close` drawn as often as anything
  else ends most random sequences early.
- Exhaustive sequences grow fast (a dozen operations with arguments: two
  steps are already about a million cases). Add a setup field, such as
  `"init": {"int": [0, 6]}` meaning "start from push(1..init)", and check one
  or two operations from every setup exhaustively; leave long sequences to
  random cases. The setup is part of the input, and the model applies it too.
- Observe a returned container by its contents and its identity
  (`{"items": [...], "self": true}` when the method returns the receiver);
  map `undefined` to `null` in the probe and say so.

## G: Preconditions

- Add `"precondition": "<model command> precondition"` to the config. It
  answers `{"valid": true}` or `{"valid": false, "reason": ...}`.
- For stateful code, name the sequence with `"steps": "steps"` in the domain
  and return the first forbidden step (`"step": k`): smh drops it and asks
  again, so random sequences stay long and valid.
- Do not encode validity in the domain by hand, and do not let the probe skip
  invalid steps: both hide what the specification says.
- Watch the `precondition:` line smh prints; if most inputs are invalid,
  reshape the domain.
- Undefined in the docs is not invalid for the model. When the docs are
  silent on an edge (`hi < lo`, a negative `hi`), the model still gives the
  code's answer and the check still covers it; the question goes to the user
  (G: Rules). Use a precondition only for inputs the code cannot be given:
  undefined behavior (a C read past the end), a call its types forbid, a
  state no operation sequence reaches.
- What the code does on invalid input is a separate question. If rejecting it
  is specified (an error, an exception), check that separately, without the
  precondition, with the model answering `error` for invalid inputs.

## G: Translation tools

Before writing the model by hand, look for a tool that translates code in
the unit's language into Lean. Use it when it passes the trial below;
otherwise translate by hand. A tool's output is a **first draft of the
model**, never an accurate model: every tool simplifies the language's
semantics somewhere (an integer for a JavaScript number, an exception
treated as unreachable), and only `smh check` against the real code shows
where. Everything the workflow says about the model applies to a
generated model unchanged.

**Find candidates.** Start from the table below, and always run one quick
online search as well (the field moves fast, and a recent "none known" can
already be stale); tell the user what you found so the table can be
updated. A candidate you cannot try here (installing is not allowed, it
needs a download the user has not approved) is recorded as "found, not
tried: <reason>", and you translate by hand.

| Language | Tool | Output | Last checked | Notes |
|---|---|---|---|---|
| Rust | Aeneas (with Charon) | Lean | 2026-11, not tried | safe Rust subset; a functional translation of borrows |
| Rust | hax | F*, Rocq, Lean | 2026-11, not tried | confirm that the Lean backend is usable |
| TypeScript | LemmaScript (`lsc gen --backend=lean`) | Lean, Dafny | 2026-11, docs read | `//@` contracts in the source; `number` becomes an integer by default, `throw` is unreachable, no `await`; Lean backend pins Lean 4.34 |
| Python | lp2 (PyPI), PastaLean (paper) | Lean | 2026-11, found by search, not tried | |
| JavaScript, C | none known that outputs Lean | | 2026-11 | C tools mostly target Rocq or Isabelle (usable only for comparison) |

**Trial on this unit, not on the tool's docs.** It is usable only if all
of these hold:

1. It outputs **Lean that computes**: the generated definitions can run
   under `Smh.serve` (no `partial`, `implemented_by`, axioms or
   noncomputable definitions in what runs). Output in another prover cannot
   be checked, refined or proved about here; at most it is a second
   opinion.
2. Its Lean version builds alongside the `Smh` library and the shared
   model, or the output builds on ours.
3. It covers the language features this unit uses (exceptions, floats,
   async, classes, mutation through aliases). Coverage of part of the unit
   is fine: translate the rest by hand, and say which parts are which.
4. Its documented simplifications are known: each one becomes a
   precondition, a domain bound, or a "not covered" line in the report,
   and the check confirms it.
5. It installs on macOS and Linux, is maintained, and its license allows
   the use.
6. The generated model builds, and `smh check` against the real code ends
   with every difference classified (G: Triage).

**Working with generated code.**
- Do not edit generated files. Put the probe's JSON instances, the
  `Smh.serve` entry point, the theorems and the refinement in your own
  files that import them; to fix a translation error, wrap or replace the
  definition in your own file and say why.
- The generated types rarely match the shared model's: tie them with a
  refinement (G: Shared model) rather than rewriting the output.
- Trace the generated model to the source as usual, and record the tool and
  its version in the trace entry's `semantics` text. When the code changes,
  regenerate, then rerun the check, the proofs and the refinement before
  `smh trace pin --force`.
- Report the tool, its version, its options, what it generated and what
  you wrote by hand.

## G: Lean models

- Write the model from the code: its order of checks, early returns, error
  paths and limits, so a reader can hold each definition against its span
  (`smh trace view`). Keep it total and typed rather than a transliteration
  of mutable code: a fold for a loop, a `match` for a switch.
- The definition you prove theorems about must be the one `main` serves; do
  not use `@[implemented_by]`, `@[extern]` or `partial` in the model.
- Lean's `Nat`/`Int` never overflow: for fixed-width code use
  `UInt32`/`Int32`-style types or bound the domain, and say which.
- Floating point: specify the exact result rather than another floating-point
  algorithm: convert doubles with `Smh.floatToRat`, compute in `Rat`, and
  round once at the end with `Smh.ratToFloat` (nearest double, ties to even,
  subnormals and overflow as IEEE 754), as in `examples/variance/lean`. Read
  and write doubles as `Smh.F64`. `Rat` is in Lean core (with `Rat.floor`,
  `Rat.ceil`).
- Serve it with `Smh.serve` (`Smh.serveExcept` when the code's answer can be
  a failure) and derive the JSON instances; Lean templates has the details
  (unions, optional fields, doubles as `Smh.F64`).
- Preconditions: `Smh.servePrecondition`, with `Smh.firstForbidden init
  allowed next steps` for a state machine (`examples/ringbuffer/lean`).
- `Smh` uses Lean core only: no Mathlib (no `tauto`, `aesop`); `simp`,
  `omega`, `decide`, `rcases` and core `List`/`String` lemmas are there.
  Depend on a copy of it in your work directory (Install).
- `sorry` is fine while drafting; list every one in the report.
- With more than one unit, the unit's types come from the shared model
  (G: Shared model).
- Rebuild before every check and stop if `lake build` fails: smh runs
  whatever executable is there, and a stale one produces bogus mismatches.
- A reference model in another language (when Lean is not set up yet) stays
  as plain as possible; later list it as an implementation in a config whose
  `semantics` is the Lean executable.

## G: Shared model

A project with more than one unit has one shared model: a Lean package
(`smh model init`, default `model/`) that every unit's model imports. Without
it each unit invents its own call, session and turn types and no property
across units can even be stated.

- **Before a new unit**, read the shared model and `smh model status`. Write
  the unit's types in terms of the shared ones (`Model.CallId`, not
  `callId : String`); add what only this unit needs in the unit.
- **A concept a second unit needs moves into the shared model** (with its
  doc comment and rule citations), and the first unit then imports it. Do it
  when the second unit needs it, not later: by the tenth unit nobody merges
  ten `Phase` types.
- **Identities get their own types** (`structure CallId where value :
  String`), so a call ID cannot stand where a session ID is meant. Derive
  `DecidableEq, Repr, Lean.ToJson, Lean.FromJson` so units can serve them.
- **Per-unit protocol types stay per unit**: the `Input`, `Output` and
  `Trace` a unit's probe exchanges belong to that unit. `status` still lists
  them under "same type name"; say so in the report rather than merging them.
- **Each unit proves it is a view of the shared model.** The shared model
  holds machines (`Smh.Machine State Event`) for the parts of the system and
  shared functions; the unit declares a refinement and proves it:

  ```lean
  def machine : Smh.Machine Nat Unit where      -- the unit's own model
    init := 0
    step n _ := n + 1

  def refinement : Smh.Refinement Model.counters machine where
    state s := s.a                               -- shared state → unit state
    event | .incA => some () | .incB => none     -- events the unit sees
    init := rfl
    step s ev := by cases ev <;> rfl
  ```

  A unit that is a function: `Smh.FnRefinement sharedFn unitFn` with
  `input`, `output` and `agrees : ∀ a, unitFn a = output (sharedFn (input
  a))`. A unit whose model is a judge over scenarios still has a machine
  inside (the state its expectations are computed from): refine that.
- What the library gives from a refinement `r`: `r.run events` (replaying
  shared events and projecting = the unit replaying the projected events),
  `r.invariant P hP hx` (a property of all reachable unit states holds of the
  projection of every reachable shared state), `r.trans` (compose unit → part
  → system). Prove properties that span units on the shared machine; prove
  per-unit properties on the unit's machine and carry them over.
- **Check the shared machine against the running system.** Record real runs
  (the project's test driver or logs write `runs.jsonl`: the events as
  `input.steps`, what the system showed after each as `output.steps`) and
  serve the machine with `Smh.serveMachine machine observe`
  (`observe state event`: what is seen of the event in the state it arrived
  in; the state after it is `machine.step state event`). Use a config with
  `"cases"` (Config). Record IDs the system allocates as symbols the events
  name, not as values the model must guess. A mismatch means the shared
  model misreads the system (fix it, citing the code) or the recording is
  wrong. Bugs come from the specification: a documented claim stated as a
  theorem about the shared machine that fails, with a recorded run that
  reproduces the counterexample. With the
  units refining the machine, an agreeing run agrees with each unit's
  projection too (`Refinement.run`).
- **When the refinement does not go through**, one of the two models misreads
  the code: the unit sees an event the shared machine does not have, or the
  projection loses state the unit depends on. Fix the one that misreads it,
  citing the code (ground rule 2), or the projection; never change a model
  just to make the proof easier.
- The refinement must be a public, named definition whose type is written
  `Smh.Refinement ...` / `Smh.FnRefinement ...` (`Refinement ...` after
  `open Smh`) so `status` finds it. `status --check` builds each unit and
  prints the axioms of each refinement; `sorry`, `native_decide`
  (`Lean.ofReduceBool`) or a declared axiom fails the check.
- A unit joins with a dependency in its lakefile (`status` prints the exact
  lines with the relative path) and `import Model`; run `lake update model`
  in the unit once, then rebuild it.
- `status` exits 1 while any unit does not import the shared model,
  redefines one of its types or has no refinement of it (with `--check`, one
  resting on `sorry`). A redefinition that is really a different
  concept is renamed, not merged.
- Changing a shared type changes every unit that uses it: rebuild them all
  (a loop over the units' `lake build`) and rerun their checks.

## G: Several implementations

- One implementation may expose more than the others (a constant like
  itoa's `MAX_STR_LEN`, an extra method): put the shared fields in the main
  config's `observe`, and check the extra ones for that implementation alone
  with `--only NAME --observe shared,extra` (on `check` and `mutate`).
- Ports, reimplementations, versions: write the model from one (the user's
  choice) and check all against it. Show
  for each difference how many cases differ and the smallest examples, even
  when each implementation documents its own behavior.
- The model check gives each one's differences from the model. To count how
  they differ from each other, run one probe as the model, comparing every
  field they output (a judged field is not in `observe`):
  `smh check smh.json --only node --semantics "python3 probe_python.py" --observe steps,lists`.
- Variants: give the model a command-line argument
  (`def main (args : List String) : IO Unit`) and select it with
  `--semantics "lean/.lake/build/bin/my-model python"`; `--domain` swaps the
  domain file. No need for a config per variant.
- When the strict model fails everywhere and you cannot ask, the labeled
  variant (ground rule 7) is also what you break when showing the check can
  fail.

## G: Tracing

- `trace.json` is a list of entries, one per model definition:

  ```json
  [{"semantics": "runs", "source": {"path": "src/gate.c", "lines": [8, 20]}}]
  ```

  Paths are relative to `--root` or absolute. `smh trace pin` adds
  `"sha256"` to each source and rewrites the file in its own formatting
  (edit it with a JSON tool afterwards, not with `sed`). It prints the first
  and last line of each span: check them, an off-by-one span pins silently
  otherwise.
- After the code changes: `smh trace check`. MOVED spans only shifted (run
  `pin` to record the new lines). For each DRIFT span, re-read the code
  against the model, fix the model (or the span's `lines`), rerun the check
  and the proofs, and only then `smh trace pin --force`. The same goes for a span
  whose `lines` you corrected after pinning (an off-by-one): fix `lines`,
  check the first and last lines `pin` prints, and pin with `--force`. smh
  suggests new lines when it finds the span's pinned first and last lines
  elsewhere in the file; a rewrite leaves no such trace, so find each
  definition by reading.
- A new version of the code changes the model where the code changed: the
  model follows the code. The specification changes only with the docs.
  Re-prove the theorems: one that held before and fails now is a regression
  to report, never a reason to weaken the claim.
- "The model matches it again" means: the check passes, with `--baseline`
  for known, classified differences, and every new difference classified.
- Trace the module's public surface too (its exports, the constructor), not
  only the method bodies: an export renamed in a new version breaks the
  probe, and that is a change to notice.
- Code with no source on disk (built-ins, compiled dependencies): pin a
  snapshot (`fn.toString()` in JavaScript, `inspect.getsource(fn)` in Python)
  or a version string, and say that changes elsewhere will not be detected.
- The rules: name the document and its version. To pin it, save the parts
  you used as a text file (a snapshot) and trace its lines; when a verbatim
  copy is not possible (copyright, a page read only in summary), trace
  `RULES.md` with each rule's source URL, version and the date it was read.
- `smh trace view` writes `trace.html` (or `--out FILE`): each span next to the
  Lean declarations written from it and the theorems that mention them. An
  entry finds them by `"model": ["name", ...]` (bare or with its namespace),
  else by names in `semantics`
  that the model declares, else by rule identifiers there (`R4`, `R1-R3`) in
  the declarations' text. Give `"model"` when the `semantics` text names no
  declaration; `view` lists the entries with none. Lean files: `lean/` next
  to the trace file, or `--model PATH` (repeatable). Rules: `RULES.md` next
  to the trace file, or `--rules FILE`; each entry shows the rules it names
  and those its declarations cite in comments (`-- R4a`), so cite rule
  identifiers in the model's comments.

## G: Coverage

`smh check --coverage FILE[:START-END]` (repeatable, `@LIST` for a file of
specs) reports, per implementation, how many lines with code in those spans
the checked cases ran, and which did not run. Give it the spans in
`trace.json`, the code the model was written from.

- Python: measured as it runs (a `sitecustomize` smh puts first on
  PYTHONPATH; one already on the path still runs). Not measured under
  `python -I`, `-S` or `-E`. The module's docstring and `def` lines count
  as run when the module loads.
- JavaScript and TypeScript run by Node: Node's own coverage
  (NODE_V8_COVERAGE). Lines that are only TypeScript types do not count.
- C, C++, Rust and other LLVM languages: build the code under test with
  source-based coverage (`clang -fprofile-instr-generate -fcoverage-mapping`,
  `RUSTFLAGS="-C instrument-coverage"`; `-O0` keeps lines apart) and name
  the built binary or library with `--coverage-object`. smh sets
  LLVM_PROFILE_FILE and reads the profile with `llvm-profdata` and
  `llvm-cov` (from the PATH, Xcode, or Rust's `llvm-tools` component, which
  must match the compiler's LLVM version). Coverage builds are slower:
  measure in a separate run, not in the one you mutate.
- Coverage is by line: a line whose condition ran counts as run even if the
  `return` after it on the same line did not. Shrinking's extra runs count
  too: they are checked cases.
- Every line not run is a finding: widen the domain or add the operation
  that reaches it, or say why no input through this interface can (dead
  code, a defensive branch the types rule out). A line not run cannot be
  checked, and its mutants survive as "not reached".
- Coverage says what ran, not what was compared: a line can run and its
  result still go unobserved. The mutation score measures that; report
  both.

## G: Triage

- Watch for `true` vs `1` (compared strictly), a missing field vs `null`,
  integer overflow, string length in code points vs UTF-16 units vs bytes,
  unordered collections, time and randomness.
- Exhaustive runs are not shrunk and print only a few counterexamples. Write a
  script over `report.json` that assigns every mismatch to one cause (a model
  definition with the code line it misreads, the probe, the domain) or to
  "unexplained"; report the counts per cause, the smallest example of
  each, and zero unexplained. That script is analysis, so it may contain
  logic.
- Once everything is classified, save the report and pass it as `--baseline`
  to later runs and to `smh mutate`.
- Reports keep at most 10,000 failures per implementation (`truncated`);
  a truncated report cannot be classified completely or be a baseline. Use
  fewer cases (`--sample`) or the exhaustive domain for classification.
- In random sequences, a known bug that strikes early hides every later step
  (the first difference is all that counts). When known bugs are frequent,
  rely on short exhaustive sequences (see G: Stateful code) and count how
  many random cases are fully compared.

## G: Mutation testing

1. **A wrong variant.** Break the model in one place (a condition, a case)
   where it currently passes for
   that implementation (behind a flag) and confirm the check fails; report
   how many cases. If it still passes, the domain or `observe` is too weak.
   Run it with `--show 1` and without `--report`: it fails on many cases, and
   the report would keep up to 10,000 of them.
2. **Realistic bugs first.** Write 3–10 bugs the code could plausibly
   contain, each a unified diff with a one-line description before it, in
   `bugs/`: an off-by-one or hard-coded limit, overflow, Unicode length, a
   missing null or empty case, ordering, a rule applied in the wrong place,
   state kept or reset at the wrong time. Paths are relative to where smh runs
   (`diff -u --label a/PATH --label b/PATH PATH new`, or `git diff`).
   `smh mutate smh.json --impl NAME --patch bugs/one.diff --patch bugs/two.diff --report bugs.json`
3. **Generated mutants** for breadth:
   `smh mutate smh.json --impl NAME --source path/to/code.py:START-END --report mutants.json`.
   Point `--source` at lines the implementation runs for this unit, not the
   probe or the model (`@LIST` with the spans from `trace.json` works well).
   Use `--build` for Rust and for languages other than Python, JavaScript,
   TypeScript and C, so mutants that do not build count as invalid.
   Survivors labeled "(in an assert)" are usually weakened checks:
   equivalent, unless the assertion is how the code reports errors.
4. **Known differences.** `smh mutate` needs a check that passes on the
   unchanged code. With known, classified differences, pass the saved report
   as `--baseline`; do not narrow the domain or write a precondition to hide
   known bugs. An implementation with no editable source cannot be mutated:
   say so and rely on the wrong variant and the other implementations.
5. **Survivors.** Classify each by its reach diagnosis:
   - not reached: widen the domain so some case runs the line; if no input to
     this interface can reach it, it is equivalent for this check;
   - reached but unseen: add the input that would show it (a longer list,
     another value, a boundary), the missing `observe` field, or tighten the
     judge. When the judge accepts any valid answer on purpose (a layout the
     docs leave open), a mutant can still differ from the other
     implementations: rerun it with one of them as `--semantics` and
     `--observe` widened, and say which oracle killed it;
   - reach unknown: the line runs when the code loads (a definition, a class
     attribute, a module constant, a default argument value), or no probe
     could be inserted; read it and decide. A changed default that survives
     usually means the probe always passes that argument (G: Domains). These can be real gaps: a deleted `__radd__ = __add__`
     surviving means `td + date` is never checked;
   - equivalent: say why, or name what the harness cannot observe (a memory
     error in C: a limit of the check, not a pass).
   `smh mutate` prints survivors grouped by these diagnoses. A model that
   accepts any error where the code must fail lets mutants that crash
   (deleted assignments raising `NameError`) survive: compare the error class.
   Report both scores, each as detected of valid with its counts (killed,
   crashed, timeout, fixes-known; survived; and the equivalent and invalid
   left out), and every survivor; a surviving realistic bug matters more
   than a generated one. Run the patches and the generated mutants
   separately, so each score is its own.

## G: Proving the specification

The theorems and judges are the specification, written from the rules
(G: Rules); they are about the model, and say something about the code only
as far as the check has shown the model accurate.

- A theorem must state the rule independently of how the model computes it
  ("for every input with P, the output has Q"), not unfold the definition: a
  theorem proved by `rfl` or a single `simp` of the definition usually
  restates the model and checks nothing. Typed intermediate forms help.
  The exception: a documented claim that is the code's structure ("equivalent
  to `a.insert(bisect_left(a, x), x)`") is expected to hold by definition;
  say so in the report.
- Cite the rule in a comment on each theorem (`-- R4`), so the report and
  `smh trace view` can tie them together.
- A theorem that does not go through: first make sure the proof, not the
  claim, is what is stuck. Then look for a counterexample: write it as a Lean
  `example` or theorem stating `¬ claim` for concrete values, run the same
  input through the real code (a case in an enum domain, or a test), and
  report the rule, its source, the Lean counterexample and the code's answer.
  Never weaken the claim, add a hypothesis the docs do not state, or change
  the model to make it provable (ground rule 2).
- Inputs the docs leave undefined are hypotheses of the theorem, not
  preconditions of the check: the model still answers them as the code does.
- A model with variants (G: Several implementations): prove each theorem for
  each variant, and report the ones that fail per variant.
- Concrete examples in theorems (`toOrdinal 1 1 1 = 1`, a date's weekday, a
  rounding) usually need `decide +kernel`: plain `decide` and `rfl` get stuck
  on ordinary `Int`, `List` and `Rat` computations, not only on doubles. A
  long tuple may have no `Decidable` equality instance; compare `List`s.
  `Except` has none either: state examples on `(f i).toOption`. Definitions
  by well-founded recursion (`termination_by`) do not reduce in the kernel:
  unfold them with `rw [f]` and `simp`.
- Several correct answers, or a spec saying what an answer must satisfy: write
  a decidable `Spec` and serve it as a judge (`Smh.serveSpec`), or
  `Smh.serveJudge` for reasons. Unique answers go in `observe` against
  `semantics`, the rest to the judge; a config needs at least one. The judge
  receives the implementation's whole output, including fields not in
  `observe`; the semantic model only has to output the observed fields.
- Answers that may be errors: `Smh.serveJudgeExcept` (Lean templates), both
  for specified failures (check the exception class) and for inputs outside
  the rules' hypotheses, which may raise and must be accepted.
  `Smh.serveSpec` and `Smh.serveJudge` reject every error.
- A layout the governing standard leaves open (`1.0` vs `1` vs `1e0`, the
  order of a set): the model gives the layout its code produces; the judge
  (the specification) accepts exactly the forms the standard allows, which is
  the strict reading of ground rule 6; then count how the implementations
  differ in layout (G: Several implementations).
- A judge rejection is the code breaking a rule (report it as for a failed
  theorem), unless the judge misstates the rule or the setup is wrong.
- `sorry` is fine while drafting; list every theorem that still has one.
