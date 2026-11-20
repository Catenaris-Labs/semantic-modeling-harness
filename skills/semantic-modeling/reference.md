# smh reference

## Install

```bash
pip install git+https://github.com/Lizn-zn/semantic-modeling-harness
```

or, from a checkout, `pip install -e <checkout>`, or run `python3 -m smh` from
the checkout. Python 3.9+, no dependencies.

Lean models depend on the `Smh` library in the repository's `lean/` folder.
In the model's `lakefile.toml`:

```toml
[[require]]
name = "smh"
git = "https://github.com/Lizn-zn/semantic-modeling-harness"
subDir = "lean"
```

(or `path = "<checkout>/lean"`). Use the Lean version in `lean/lean-toolchain`.

## Commands

| Command | What it does |
|---|---|
| `smh count <domain>` | Number of cases, or `infinite`. |
| `smh enumerate <domain> [--sample N --seed S]` | Print cases, one JSON object per line. |
| `smh check <config> [--only NAME...] [--show K] [--report FILE] [--sample N --seed S] [--batch N] [--timeout SECONDS] [--no-shrink] [--fail-fast] [--baseline REPORT] [--semantics CMD] [--judge CMD] [--precondition CMD] [--domain FILE]` | Check implementations. The last three replace the config's entries; commands still run in the config's directory, `--domain` is relative to where you run smh. |
| `smh mutate <config> [--impl NAME] (--source FILE[:START-END] \| --patch DIFF)... [--build CMD] [--max N] [--min-score PCT] [--baseline REPORT] [--report FILE]` (plus `--domain`, `--semantics`, `--judge`, `--sample`, `--seed`, `--timeout`) | Mutation testing; see below. |
| `smh trace pin\|check <trace.json> --root <dir>` | Pin or check source-span hashes. Paths are relative to `--root` or absolute. |

Cases are sent in batches of 50,000 (`--batch N`); each batch starts each subject again, and memory stays bounded however large the domain. `timeout` applies to each subject run, i.e. to one batch.
Infinite domains default to 1000 random cases (seed 0), all distinct.
Counterexamples found among random cases are shrunk unless `--no-shrink`.
`trace pin` prints the first and last line of every span it pins.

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
default 600) is optional. A command may carry arguments
(`"semantics": "lean/.lake/build/bin/my-model python"`). Commands run in the config's directory
and are split like a shell command line (no pipes or redirection).

## Domain types

| Type | Values |
|---|---|
| `{"bool": true}` | `false`, `true` |
| `{"enum": [v, ...]}` | the listed JSON values |
| `{"int": [lo, hi]}` | integers from lo to hi inclusive; `null` for no bound |
| `{"optional": T}` | `null` or a T |
| `{"list": {"of": T, "minLen": a, "maxLen": b}}` | lists of T; no `maxLen` means unbounded |
| `{"string": {"alphabet": "ab", "minLen": a, "maxLen": b}}` | strings; finite only with both `alphabet` and `maxLen` |

Strings without `alphabet` are random only: letters, digits, and 15% boundary
characters (space, newline, tab, NUL, `"`, `\`, `é`, `e`+combining accent,
zero-width space, `中`, `😀`). They never contain separators such as `/` or
`.`. With an `alphabet`, characters come only from it (no built-in boundary
characters), and a character repeated in the alphabet is drawn more often in
random cases; enumeration lists each string once.
| `{"record": {"x": T1, "y": T2}}` | objects with these fields |
| `{"union": {"tag": "op", "cases": {"push": {"x": T}, "pop": {}}, "weights": {"pop": 0.2}}}` | `{"op": "push", "x": ...}` or `{"op": "pop"}`; `weights` (optional, default 1 each) only changes how often a case is drawn in random cases |

The domain file: `{"fields": {name: type, ...}, "observe": [output field, ...], "steps": name}`.
`observe` may be omitted when only a judge is used. `steps` (optional) names
the list field holding a sequence of operations, which a precondition can
repair.

## Protocol

One JSON object per line, UTF-8, both ways. All input is written at once and
then stdin is closed. The subject must answer every id exactly once (any
order), with the integer id it was sent, and exit 0. `output` must be an
object. Stderr is ignored, except that its last lines are shown on a crash.

Exit 2 means the check could not be completed. On a crash smh reruns halves
of the cases to name the one that crashes it; if neither half crashes alone,
the subject keeps state between cases. On a timeout it names the first case
left unanswered.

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

## Mutation testing

`smh mutate` changes the implementation one mutant at a time and runs the
check on each. The check must pass on the unchanged code first.

- `--source FILE[:START-END]`: generated mutants (comparison and logic
  operators, `true`/`false`, constants + 1, dropped negations, deleted calls
  and assignments; comments, strings and C preprocessor lines untouched).
- `--patch DIFF`: a hand-written bug as a unified diff. Paths in it are
  relative to where smh runs, `a/`/`b/` prefixes optional; text before the
  diff is the description. Applied with the `patch` command.
- Outcomes: `killed`, `crashed`, `timeout` (all detected), `survived`,
  `invalid` (does not parse/build: Python compiled in process, JavaScript
  `node --check`, C/C++ `cc -fsyntax-only`, or `--build CMD` exiting non-zero)
  and `equivalent` (same Python bytecode or same C assembly at `-O2`). The
  score is detected / (killed + crashed + timeout + survived).
- Each survivor gets a reach diagnosis: smh inserts a crash at its line
  (`raise SystemExit(97)`, `process.exit(97);`, `__builtin_trap();`, ...) and
  reruns the check. `reached: false` means no case runs the line. `reached:
  null` means no crash could be inserted there (a declaration, an unsupported
  language, or a line that runs when the module loads: module or class level,
  a `def` header, a top-level C declaration).
- In C/C++, a mutant inside `#if`/`#ifdef` is never called equivalent: the
  equivalence build uses plain flags, which may compile that code out.
- Files are edited in place and restored; a leftover `FILE.smh-mutate-backup`
  means an interrupted run. Each mutant may take 10x the unmutated run (at
  least 5 s).

### With a language's own mutation tool

These tools make syntax-aware mutants and run a test command per mutant; let
that command be the smh check. Any non-zero exit (1 mismatches, 2 crash or
error) counts as killed. The recipes below were not tried here; check your
tool's documentation for the exact option names.

- **A test in your suite** (works with any tool that runs your tests, e.g.
  mutmut, PIT, cargo-mutants):

  ```python
  # test_semantics.py
  import subprocess
  def test_agrees_with_semantic_model():
      assert subprocess.run(["python3", "-m", "smh", "check", "smh.json",
                             "--only", "python", "--fail-fast"]).returncode == 0
  ```

- **Stryker** (JavaScript/TypeScript): the command test runner,
  `{"testRunner": "command", "commandRunner": {"command": "python3 -m smh check smh.json --only javascript --fail-fast"}, "mutate": ["src/**/*.js"]}`.
- **cosmic-ray** (Python): `test-command = "python3 -m smh check smh.json --only python --fail-fast"`.

## Baseline

`--baseline REPORT` (on `check` and `mutate`) takes a report from an earlier
`check`. A failure with the same input and the same answers as one in that
report is known: it is counted (`knownCount`) but does not fail the run. Any
other failure is new, including a known input whose answers changed. Known
differences that no longer occur are noted (`noLongerSeen`). A report written
by a baseline run lists the known failures it saw (`knownMismatches`,
`knownRejections`), so it can be the next baseline, even written over the
baseline file itself. A report whose results were truncated cannot be a
baseline. Shrinking only keeps inputs whose failures are new. With `mutate`, the unchanged
code must have no new failures, and only new failures detect a mutant.

## Mutant report

`smh mutate --report` writes `{"run": {...}, "score": {...}, "mutants": [...]}`.
`score` has `killed`, `crashed`, `timeout`, `survived`, `invalid`,
`equivalent`, `valid`, `detected` and `percent`. Each mutant has `label` (the
operator or the patch and its description), `path`, `line`, `column`,
`before`, `after` (empty for inserted or deleted lines), `status` (one of the
outcomes above), `detail`, `example` (an input that showed it, when known)
and, for survivors, `reach`: `{"reached": true|false|null, "detail": ...,
"example": ...}`.

## Report file

`--report FILE` writes:

```json
{"run": {"smh": "0.1.0", "config": "/abs/smh.json", "mode": "exhaustive",
         "cases": 87381, "batch": 50000, "domainSize": 87381, "seed": null, "observe": ["result"],
         "semantics": "...", "judge": null, "timeout": 600, "shrink": false},
 "results": {"python": {"command": "python3 probe.py", "mismatchCount": 0, "rejectionCount": 0,
                        "mismatches": [], "rejections": [], "truncated": false}}}
```

`mode` is `exhaustive`, `sample` (part of a finite domain) or `random` (an
infinite domain). Each result also has `mismatchCount` and `rejectionCount`
(exact), and `truncated`: at most 10,000 of each are kept in the report. Each mismatch has `input`, `semantics`, `implementation`,
`at` (where they first differ) and, when shrunk, `shrunk` with the same fields.

## Comparison

Comparison is strict JSON equality on the observed fields: `true` differs from
`1`, a missing field differs from `null`, `1` equals `1.0`. Two `error`
answers agree.

## Probe template for a sequence of steps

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
    print(json.dumps({"id": case["id"], "output": {"steps": out}}))
```

## Probe template (Python)

```python
import json, sys
from mypackage import thing          # the real code

for line in sys.stdin:
    case = json.loads(line)
    i = case["input"]
    try:
        result = thing(i["a"], i["b"])
        answer = {"id": case["id"], "output": {"result": result}}
    except Exception as e:            # the code failed on this input
        answer = {"id": case["id"], "error": f"{type(e).__name__}: {e}"}
    print(json.dumps(answer))
```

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
reasons. Enumerations need hand-written `FromJson` instances that read the
JSON strings (see `examples/gate/lean/Gate.lean`).

`lakefile.toml`:

```toml
name = "mymodel"
defaultTargets = ["my-semantics"]

[[require]]
name = "smh"
path = "<checkout>/lean"

[[lean_lib]]
name = "MyModel"

[[lean_exe]]
name = "my-semantics"
root = "Main"
```

Build with `lake build`; the executable is `.lake/build/bin/my-semantics`.

## Examples in the repository

| Example | Shows |
|---|---|
| `examples/gate` | one model, implementations in Python, JavaScript and C; a Lean model with proofs (`lean/`, `smh.lean.json`); realistic bug patches for `smh mutate --patch` (`bugs/`) |
| `examples/dispatch` | judge mode: several correct answers; a Lean `Spec` judge (`smh.lean.json`) |
| `examples/approvals` | stateful sequences of unbounded length, shrinking |
| `examples/preview` | unbounded strings and integers; a UTF-16 bug found and shrunk |
| `examples/ringbuffer` | a precondition repairing push/pop sequences; a wrap-around bug; Lean model and precondition (`lean/`, `smh.lean.json`) |
