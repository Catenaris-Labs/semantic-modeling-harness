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
6. **When you must guess, guess strict.** If a rule is ambiguous and you cannot
   ask, pick the reading that makes the check stricter, so the ambiguity shows
   up as counterexamples you report, instead of being absorbed by the model
   where nobody sees it. When two readings are equally strict (both are
   deterministic, or each makes a different implementation fail), prefer the
   governing statement (the standard, or the general interface the class
   documents itself as following) over any one implementation's docs. Record
   the question and the reading you chose.
7. **Allowed variation is the user's decision, not yours.** If implementations
   may legitimately differ (options, platforms, documented dialects), do not
   build that freedom into the model on your own: first check them all against
   one model, report every difference, and only then, with the user's
   agreement (or, when you cannot ask, as a clearly labeled second check),
   model the variants. That labeled variant is also what step 9 breaks when
   the strict model fails everywhere.

## Workflow

### 1. Scope the unit

Pick one unit with a clear boundary: a function, a class, a module's public
API, or a state machine. Find its entry point, its inputs, its outputs, and
every dependency that is not a plain input (clock, network, filesystem,
randomness, plugins, other services).

Read the docs, the tests and any standard the code claims to follow **before**
the code, and write down the rules you believe the unit follows, numbered
(R1, R2, ...) so the model and the report can cite them. Then read the code to
find inputs and edge cases you missed, and add rules for them only when the
docs or tests support them. If a rule is ambiguous, ask the user; their answer
is part of the specification (when you cannot ask, follow ground rule 6).

If you cannot read the docs or the standard (offline, or no docs exist), say
so, write the rules from what you know, mark which rules rest on memory, and
treat them as less certain in the report.

For a small function the model may end up shaped like the code anyway. That is
acceptable when the rules came from the docs; the defense is then the typed
intermediate forms and the theorems, which state the rules independently of
how they are computed.

### 2. Describe the input domain (`domain.json`)

- Every input the behavior depends on is a field, including the answers of
  stubbed dependencies (e.g. `"approval": {"optional": {"enum": ["granted", "rejected"]}}`).
- Start **small and finite** (short lists, few enum values, small int ranges)
  so `smh check` is exhaustive: most bugs show up on small inputs.
- Then widen: drop `maxLen`, use `{"int": [0, null]}`, or a string without
  `maxLen`. The domain becomes infinite, `check` generates random cases from a
  seed and shrinks counterexamples.
- **Strings: choose the alphabet from the input's structure.** The plain
  `{"string": {}}` draws letters and digits plus boundary characters (emoji,
  combining accent, NUL, quotes, whitespace), and nothing else: no `/`, `.`,
  `,` or other separators. For structured text (paths, CSV, URLs, commands),
  give an `alphabet` with the separators, a couple of distinct names (so you
  can tell which one an operation acted on), and the boundary characters you
  want, since an alphabet replaces the built-in boundary characters. Repeating
  a character in the alphabet makes it more frequent in random cases; it does
  not change exhaustive enumeration.
- Random cases are distinct inputs: a repeat is drawn again.
- **Check that random cases reach the interesting structure.** Look at
  `smh enumerate domain.json --sample 1000` and count how often the patterns
  your rules are about actually occur (e.g. a `..` that cancels a name). If it
  is a few percent, bias the alphabet or rely on the exhaustive run for them.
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

When a step can fail as specified behavior (`ValueError` on a closed file),
record it as that step's output and carry on: `{"error": "ValueError"}`, the
exception's class name, not its message. That is representation, not logic,
and the model answers the same way for that step. Use a whole-case `error`
only when the sequence cannot continue at all.

Use union `"weights"` to make some operations rarer in random cases (a
`"close"` drawn as often as anything else ends most sequences early).

**Inputs the code is not meant to accept.** If some combinations are invalid
(an index past the end, `pop` on an empty queue, `write` before `open`), do not
let them into the check: write a **precondition**, as part of the model, and
add `"precondition": "<model command> precondition"` to the config. It answers
`{"valid": true}` or `{"valid": false, "reason": ...}`. For stateful code, name
the sequence field with `"steps": "steps"` in the domain and have the
precondition return the first forbidden step (`"step": k`); smh repairs the
sequence by dropping it, so random sequences stay long and valid. Do not
encode validity in the domain by hand, and do not let the probe skip invalid
steps: both hide what the specification says. Watch the `precondition:` line
smh prints; if most inputs are invalid, reshape the domain.

Decide what the code should do on invalid input separately. If rejecting it
is specified behavior (an error, an exception), that is worth its own check
without the precondition, where the model answers `error` for invalid inputs.

### 3. Several implementations of the same behavior

When two or more implementations are meant to do the same thing (ports to
other languages, a library and its reimplementation, two versions), check
them all against **one** model first. Every difference you find is a result
for the user, even when each implementation documents its own behavior: show
how many cases differ and the smallest examples. Only then, if the user agrees
the differences are intended, model the variants (ground rule 7).

To count how often two implementations differ from **each other** (the model
check gives each one's differences from the model, not from one another), run
one implementation's probe as the semantic model:
`smh check smh.json --only node --semantics "python3 probe_python.py"`.

For variants, give the model a command-line argument
(`def main (args : List String) : IO Unit` in Lean) and select it with
`--semantics "lean/.lake/build/bin/my-model python"`, rather than writing a
config per variant. `--domain` likewise swaps the domain file.

### 4. Write the probe for each implementation

One command per implementation that reads `{"id", "input"}` lines and writes
`{"id", "output"}` lines. It:

- calls the real code, in its own language when possible;
- replaces every external dependency with the value given in `input`;
- starts each case from fresh state;
- writes `{"id": n, "error": "..."}` when the code raises, instead of crashing;
- reads until end of input and exits 0.

See `reference.md` for a probe template.

### 5. Write the semantic model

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
- Serve the precondition with `Smh.servePrecondition`; for a state machine,
  `Smh.firstForbidden init allowed next steps` returns the first forbidden
  step. See `examples/ringbuffer/lean`.
- If several answers are correct, or the spec says what an answer must
  satisfy rather than how to compute it, write a decidable `Spec` and serve it
  as a judge: `def main : IO Unit := Smh.serveSpec Spec`. Use `Smh.serveJudge`
  to give reasons for rejections.
- Theorems with `sorry` are allowed while drafting; list them in the report.
- The `Smh` library depends only on Lean core: no Mathlib, so no `tauto`,
  `aesop` or Mathlib lemmas. `simp`, `omega`, `decide`, `rcases` and the core
  `List`/`String` lemmas are available. Its first build writes `.lake/` inside
  the smh checkout's `lean/` folder. If you must not touch that checkout,
  copy the `lean/` folder into your work directory and point `path` at the
  copy, or use the `git` dependency (`reference.md`).

**Reference model in another language** when Lean is not set up yet: a short
program in the same protocol. Keep it as plain as possible; it is a stepping
stone, and the Lean model can later be checked against it (list it as an
implementation in a config whose `semantics` is the Lean executable).

Mixed: answers that are unique go in `observe` and are compared with
`semantics`; the rest is checked by `judge`. Config needs at least one.

### 6. Trace the model to the source

Write `trace.json`: for each model definition (put its name in the
`"semantics"` field), the file and line span it was written from. Paths are
relative to `--root`, or absolute (for a file outside the checkout, such as a
standard library module). Then pin it:

```bash
smh trace pin trace.json --root <checkout>
```

Later, `smh trace check` reports spans whose text changed, so the model can be
re-read against them.

Code with no source file (a runtime's built-ins, a compiled dependency) cannot
be traced this way. Pin what you can, such as a snapshot of its source
(`fn.toString()` in JavaScript, `inspect.getsource(fn)` in Python) or its
version string, and say in the report that changes to the parts you could not
reach will not be detected. `smh trace pin` prints the first and last line of
each span: check them, since an off-by-one span pins silently otherwise. When the model was written from a document rather than code, say
which document and version.

### 7. Check

```bash
smh check smh.json --report report.json
```

The report file records what was run (mode, number of cases, domain size,
seed, observed fields, commands) next to every mismatch and rejection; keep it
as the evidence for the coverage you report.

Exit `0`: everything agrees. `1`: mismatches or rejections, all in
`report.json`. `2`: the check could not be completed (a subject did not
start, crashed, hung, wrote bad JSON, or skipped, repeated or invented a
case): fix that first, it is never a pass. A crash message names the input
that causes it, which is often itself a bug worth reporting; "the cases affect
each other" means a probe keeps state between cases.

### 8. Triage every counterexample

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

Re-run until every remaining counterexample is classified. Then save the
report: passed as `--baseline` to later runs (and to `smh mutate`), it makes
exactly those classified differences known, so only new ones fail.

**Thousands of counterexamples.** Exhaustive runs are not shrunk and print
only a few. Do not classify by eye: write a small script over `report.json`
that assigns every mismatch to one numbered rule (or to "unexplained"), and
report the counts per rule, the smallest example of each, and zero
unexplained. This script is analysis, not a probe, so it may contain logic.

### 9. Make sure the check can fail

A first run with no counterexamples proves little until you know the check
would have caught a wrong answer. Before reporting agreement, run at least one
deliberately wrong variant and confirm `smh check` fails on it: a model with
one rule changed (e.g. behind a command-line flag), or another implementation
that is known to differ. If it still passes, the domain or `observe` is too
weak: widen it before trusting the result. Report the variant and how many
cases it failed on.

Break a model that currently **passes** for that implementation (for example
the agreed variant), so the failure comes only from the broken rule. Breaking
a model that already fails tells you little: the counts merely shift.

Then measure the check with mutants of the implementation, in two parts.

**Realistic bugs (do this first).** Write 3 to 10 bugs this code could
plausibly contain, each as a unified diff with a one-line description before
it, in a `bugs/` folder. Draw them from the code and from the pitfalls in step
8: an off-by-one or a hard-coded limit, overflow, Unicode length, a missing
null or empty case, ordering, a rule from your list applied in the wrong
place, state kept or reset at the wrong time. Paths in the diff are relative
to where you run smh (`diff -u --label a/PATH --label b/PATH PATH new` or
`git diff` both work).

```bash
smh mutate smh.json --impl NAME --patch bugs/one.diff --patch bugs/two.diff --report bugs.json
```

**Generated mutants**, for breadth:

```bash
smh mutate smh.json --impl NAME --source path/to/code.py:START-END --report mutants.json
```

Point `--source` at the lines the implementation runs for this unit (not the
probe, not the model).

`smh mutate` needs a check that passes on the unchanged code. If the
implementation has known, classified differences (real bugs you are
reporting, an agreed divergence), save the check's report and pass it as
`--baseline`: those exact failures are then known, the check passes, and a
mutant is detected only by failures that are new. Do not narrow the domain
or write a precondition to hide known bugs; the baseline keeps them visible
in every report. If an implementation has no source you can edit (a compiled
built-in), it cannot be mutated: say so, and rely on the broken-model check
and on mutating the other implementations. Use `--build` when the language is not Python,
JavaScript or C, so mutants that do not build are counted as invalid rather
than as detected.

For each survivor, smh reports whether any case runs its line. Decide and
write down:

- **not reached**: the domain is the gap. Widen it so some case runs the
  line, and run again. If no input to the interface you check can reach the
  line (code only other callers use), it is equivalent for this check: say
  so;
- **reached, but no case shows the change**: find the input that would (a
  longer list, another value, a boundary) and add it to the domain, or add the
  missing field to `observe`, or tighten the judge;
- **equivalent**: the change cannot alter observable behavior (say why), or
  alters it only through something the harness cannot observe, such as a
  memory error in C (say so: that is a limit of the check, not a pass).

A surviving realistic bug matters more than a surviving generated mutant.
Report both scores, and each survivor with its classification.

### 10. Report

Tell the user:

- what unit was modeled, where the model and the configs are;
- the rules the model encodes, and the theorems proved (and any `sorry`);
- coverage: exhaustive over N cases or N random cases with seed S, the
  observed fields, the bounds, what was stubbed and how;
- each counterexample with its classification and evidence;
- differences between implementations, with counts and the smallest examples,
  even when each one documents its own behavior;
- the check that was shown to fail on a wrong variant, the realistic bugs
  and generated mutants it kills, and every survivor classified;
- the questions you would have asked and the readings you chose;
- what is not covered.

Lead with what the user most needs to know. "All agree" is not the headline
if the implementations disagree with each other on a quarter of the inputs.
