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
| `smh check <config> [--only NAME...] [--show K] [--report FILE] [--sample N --seed S] [--timeout SECONDS] [--no-shrink]` | Check implementations. |
| `smh trace pin\|check <trace.json> --root <dir>` | Pin or check source-span hashes. |

Infinite domains default to 1000 random cases (seed 0). Counterexamples found
among random cases are shrunk unless `--no-shrink`.

## Config (`smh.json`)

```json
{
  "domain": "domain.json",
  "semantics": "lean/.lake/build/bin/my-semantics",
  "judge": "python3 judge.py",
  "timeout": 60,
  "implementations": {
    "python": "python3 probe.py",
    "javascript": "node probe.js"
  }
}
```

At least one of `semantics` and `judge`. `timeout` (seconds per subject run,
default 600) is optional. Commands run in the config's directory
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
| `{"record": {"x": T1, "y": T2}}` | objects with these fields |
| `{"union": {"tag": "op", "cases": {"push": {"x": T}, "pop": {}}}}` | `{"op": "push", "x": ...}` or `{"op": "pop"}` |

The domain file: `{"fields": {name: type, ...}, "observe": [output field, ...]}`.
`observe` may be omitted when only a judge is used.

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
- judge: in `{"id": 7, "input": {...}, "output": {...}}` (or `"error"` instead
  of `"output"` when the implementation failed), out
  `{"id": 7, "verdict": "accept"}` or
  `{"id": 7, "verdict": "reject", "reason": "..."}`.

Comparison is strict JSON equality on the observed fields: `true` differs from
`1`, a missing field differs from `null`, `1` equals `1.0`. Two `error`
answers agree.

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
| `examples/gate` | one model, implementations in Python, JavaScript and C; a Lean model with proofs (`lean/`, `smh.lean.json`) |
| `examples/dispatch` | judge mode: several correct answers; a Lean `Spec` judge (`smh.lean.json`) |
| `examples/approvals` | stateful sequences of unbounded length, shrinking |
| `examples/preview` | unbounded strings and integers; a UTF-16 bug found and shrunk |
