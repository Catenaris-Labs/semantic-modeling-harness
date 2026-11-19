---
name: semantic-modeling
description: Write a semantic model (a formal, executable description, preferably in Lean) of a piece of real code, and check with the smh harness that the code agrees with it. Use when asked to model, specify or formalize code, to write a Lean model or spec of an implementation, to check that an implementation matches its model or spec, or to investigate smh mismatches, rejections or trace drift.
---

# Semantic modeling with smh

You write a **semantic model** of some code: what it should do, as an executable
definition. `smh` runs the model and the real code on the same inputs and
lists every input where they disagree. A model that agrees with the code on
every checked input is one whose proofs say something about the code.

"Semantic model" here never means a machine-learning model.

Read `reference.md` (next to this file) for the protocol, the domain types and
the config format. This file is the workflow.

## Ground rules

1. **Model the intended behavior, not the code's text.** Write the model from
   the specification, the docs, the tests and the code's evident purpose. If
   you transliterate the implementation line by line, the model inherits its
   bugs and the check proves nothing. Use a different structure from the code
   where you reasonably can.
2. **Never edit the model just to make a mismatch go away.** Every change to
   the model after a mismatch needs a reason you can state: which rule you got
   wrong, and the evidence (a doc line, a test, the user's answer). If you
   cannot tell whether the model or the code is right, ask the user.
3. **Do not change the code under test** unless the user asked you to fix it.
   Report the bug with its counterexample instead.
4. **Keep logic out of probes.** A probe translates JSON to a call and back.
   The one transformation allowed is canonicalizing representation (e.g.
   sorting a set into a list), and you must say so in the probe.
5. **Never report "agrees" for what was not checked.** Say how many cases,
   exhaustive or random, which output fields were observed, and what was
   stubbed.

## Workflow

### 1. Scope the unit

Pick one unit with a clear boundary: a function, a class, a module's public
API, or a state machine. Find its entry point, its inputs, its outputs, and
every dependency that is not a plain input (clock, network, filesystem,
randomness, plugins, other services). Read the code, its tests and its docs.

Write down, before modeling, the rules you believe the unit follows. If a rule
is ambiguous, ask the user rather than guessing; their answer is part of the
specification.

### 2. Describe the input domain (`domain.json`)

- Every input the behavior depends on is a field, including the answers of
  stubbed dependencies (e.g. `"approval": {"optional": {"enum": ["granted", "rejected"]}}`).
- Start **small and finite** (short lists, few enum values, small int ranges)
  so `smh check` is exhaustive: most bugs show up on small inputs.
- Then widen: drop `maxLen`, use `{"int": [0, null]}` or `{"string": {}}`.
  The domain becomes infinite, `check` generates random cases from a seed,
  mixes in boundary values (integer limits, emoji, combining accents, NUL,
  quotes) and shrinks counterexamples.
- List in `observe` the output fields the model must match exactly.
- `smh count domain.json` tells you the size. Keep exhaustive runs under
  roughly 100k cases; use `--sample N` beyond that.

**Stateful code**: make one field a list of operations, a list of a `union`:

```json
"steps": {"list": {"of": {"union": {"tag": "op", "cases": {
  "grant": {"tool": {"enum": ["read", "write"]}},
  "call":  {"tool": {"enum": ["read", "write"]}}}}}, "maxLen": 4}}
```

Each case is a whole sequence replayed from a **fresh state**, and the output
has one entry per step (`{"steps": [{}, {"runs": true}]}`), so a mismatch
names the first step that went wrong (`differs at steps[3].runs`).

### 3. Write the probe for each implementation

One command per implementation that reads `{"id", "input"}` lines and writes
`{"id", "output"}` lines. It:

- calls the real code, in its own language when possible;
- replaces every external dependency with the value given in `input`;
- starts each case from fresh state;
- writes `{"id": n, "error": "..."}` when the code raises, instead of crashing;
- reads until end of input and exits 0.

See `reference.md` for a probe template.

### 4. Write the semantic model

**Lean (preferred).** Computable definitions with `FromJson`/`ToJson`
instances, served by the `Smh` library (`lean/` in the smh repository):

```lean
import Smh
def semantics (i : Input) : Output := ...   -- the definition you prove things about
theorem some_property (i : Input) : ... := by ...
def main : IO Unit := Smh.serve semantics
```

Rules for Lean models:

- The definition you prove theorems about must be the one `main` serves.
  Do not use `@[implemented_by]`, `@[extern]` or `partial` in the model:
  they make the executed code differ from the proved definition.
- Mind numeric semantics. Lean's `Nat`/`Int` never overflow; if the code uses
  fixed-width integers, either use `UInt32`/`Int32`-style types in the model
  or bound the domain, and say which.
- If several answers are correct, or the spec says what an answer must
  satisfy rather than how to compute it, write a decidable `Spec` and serve it
  as a judge: `def main : IO Unit := Smh.serveSpec Spec`. Use `Smh.serveJudge`
  to give reasons for rejections.
- Theorems with `sorry` are allowed while drafting; list them in the report.

**Reference model in another language** when Lean is not set up yet: a short
program in the same protocol. Keep it as plain as possible; it is a stepping
stone, and the Lean model can later be checked against it (list it as an
implementation in a config whose `semantics` is the Lean executable).

Mixed: answers that are unique go in `observe` and are compared with
`semantics`; the rest is checked by `judge`. Config needs at least one.

### 5. Trace the model to the source

Write `trace.json`: for each model definition, the file and line span it was
written from. Then pin it:

```bash
smh trace pin trace.json --root <checkout>
```

Later, `smh trace check` reports spans whose text changed, so the model can be
re-read against them.

### 6. Check

```bash
smh check smh.json --report report.json
```

Exit `0`: everything agrees. `1`: mismatches or rejections, all in
`report.json`. `2`: the check could not be completed (a subject did not
start, crashed, hung, wrote bad JSON, or skipped, repeated or invented a
case): fix that first, it is never a pass. A crash message names the input
that causes it, which is often itself a bug worth reporting; "the cases affect
each other" means a probe keeps state between cases.

### 7. Triage every counterexample

For each mismatch or rejection (start with the shrunk, smallest ones) decide
which of three things is wrong, and write down the evidence:

| Cause | Typical evidence | Action |
|---|---|---|
| **The implementation** | the model follows a documented rule the code breaks | report it as a bug with the counterexample |
| **The model** | the code's behavior is intended (docs, tests, user) and the model missed it | fix the model, and say what rule changed |
| **The harness setup** | the probe translates wrongly, or the input cannot happen in real use | fix the probe or narrow the domain, and say so |

Watch for: `true` vs `1` (smh compares strictly), a missing field vs `null`,
integer overflow, string length in code points vs UTF-16 units vs bytes,
unordered collections, time and randomness.

Re-run until every remaining counterexample is classified.

### 8. Report

Tell the user:

- what unit was modeled, where the model and the configs are;
- the rules the model encodes, and the theorems proved (and any `sorry`);
- coverage: exhaustive over N cases or N random cases with seed S, the
  observed fields, the bounds, what was stubbed and how;
- each counterexample with its classification and evidence;
- what is not covered.
