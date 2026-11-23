---
name: semantic-modeling
description: Write a semantic model (a formal, executable description, preferably in Lean) of a piece of real code, and check with the smh harness that the code agrees with it. Use when asked to model, specify or formalize code, to write a Lean model or spec of an implementation, to check that an implementation matches its model or spec, or to investigate smh mismatches, rejections or trace drift.
---

# Semantic modeling with smh

You write a **semantic model** of some code: what it should do, as an executable
definition (never a machine-learning model). `smh` runs the model and the real
code on the same inputs and lists every input where they disagree. Two things
must hold before the model's proofs say something about the code: the model is
**correct** (it says what the code is meant to do: steps 1–5) and it is
**accurate** (the code does what the model says: steps 7–8). Step 9 shows the
check is strong enough that code differing from the model would be caught.

This file is the workflow. `reference.md` (next to it) has the commands, the
formats, templates, and the detailed guidance each step points to as
"→ G: section".

**Setup.** Installed as the Claude Code plugin, `smh` is on the PATH and the
harness is at `${CLAUDE_PLUGIN_ROOT}`; otherwise run `python3 -m smh` from a
checkout or `pip install` it (reference: Install). For Lean models, copy the
`Smh` library (`${CLAUDE_PLUGIN_ROOT}/lean`, or `<checkout>/lean`) into your
work directory and depend on the copy (`path = "smh-lean"`): its build writes
into the folder, and the plugin's folder changes with every update. Check
`smh --version` before starting.

## Ground rules

1. **Model the intended behavior, not the code's text.** Write the rules from
   the docs, tests and standards; a line-by-line transliteration inherits the
   code's bugs.
2. **Never edit the model just to make a mismatch go away.** Every change
   after a mismatch needs a stated reason and evidence (a doc line, a test,
   the user's answer). If you cannot tell who is right, ask the user.
3. **Do not change the code under test** unless asked. Report bugs with their
   counterexamples.
4. **Keep logic out of probes.** A probe translates JSON to a call and back.
   Canonicalizing representation (sorting a set, an exception's class name)
   is allowed and must be stated in the probe.
5. **Never report "agrees" for what was not checked.** Give the number of
   cases, exhaustive or random, the observed fields, and what was stubbed.
6. **When you must guess, guess strict.** If a rule is ambiguous and you
   cannot ask, take the reading that makes the check stricter, so the
   ambiguity shows up as counterexamples. If two readings are equally strict,
   prefer the governing statement (the standard, the general interface) over
   one implementation's docs. Record the question and your choice.
7. **Allowed variation is the user's decision.** Check all implementations of
   one behavior against one model first and report every difference. Model
   variants (dialects, options) only with the user's agreement, or, when you
   cannot ask, as a clearly labeled second check.

## Workflow

### 1. Scope and write the rules
Pick one unit with a clear boundary (a function, a class, a module's
interface, a state machine) and list its inputs, outputs and external
dependencies. smh compares JSON answers of functions and of state machines
replayed from fresh state; concurrency, performance, real I/O and memory
safety are outside what it can check: say so rather than stretch it. Read the
docs, tests and standards **before** the code, and write numbered rules (R1,
R2, ...). Then read the code for missed inputs and edge cases. (When you must
touch the code earlier, say to copy it for a probe, search for just the lines
you need rather than reading it.) Ask the user about ambiguous rules; mark
rules written from memory when docs are not available. Keep the rules in one
file next to the model (`RULES.md`, or the model's doc comment) with their
sources, and trace it like code. → G: Rules

When the project has, or will have, more than one unit, the units share one
model: read the shared model and run `smh model status` first, or create it
with `smh model init`. This unit's identities, entities and events come from
there; a concept a second unit needs moves there now. Once the shared model
has machines, check them against recorded runs of the real system (a config
with `"cases"`, served by `Smh.serveMachine`). → G: Shared model

### 2. Describe the input domain (`domain.json`)
Every input the behavior depends on is a field, including the answers of
stubbed dependencies. Start small and finite, so the check is exhaustive; then
widen to unbounded types for random cases with boundary values and shrinking.
Choose string alphabets from the input's structure, and check that random
cases reach the structures your rules are about. List the compared output
fields in `observe`, with a `tolerance` for floating-point results.
- **Stateful code:** a `steps` list of a `union` of operations, replayed from a
  fresh state per case, one output per step; a step's specified error is that
  step's output (`{"error": "ValueError"}`).
- **Inputs the docs leave undefined** (an index past the end, a heap call on a
  list that is not a heap): write a **precondition** as part of the model, not
  domain tricks or probe logic. An input whose rejection *is* specified
  (`pop` raising on an empty queue) is not invalid: its error is the output.
→ G: Domains, Stateful code, Preconditions

### 3. Several implementations of one behavior
Check them against one model first; every difference is a result for the
user, even when each implementation documents its own behavior. Count how
they differ from each other with one probe as `--semantics`. Variants come
later (ground rule 7), selected with `--semantics "<model> <variant>"`.
→ G: Several implementations

### 4. Write a probe per implementation
It calls the real code, replaces every external dependency with the value in
`input`, starts each case from fresh state, reports failures as `error`
(the exception's class; set `"compareErrors": true` when the class is
specified) instead of crashing, reads to end of input and exits 0. One probe
may serve several implementations, selected by an argument.
→ reference: Probe templates

### 5. Write the semantic model
Prefer Lean: computable definitions served by the `Smh` library
(`Smh.serve`; `Smh.serveSpec` for a decidable spec as a judge,
`Smh.serveJudgeExcept` when the judge must accept specified failures;
`Smh.servePrecondition`). Derive JSON instances; use `Smh.F64` for doubles
(it cannot carry the sign of zero). The definition you prove theorems about
must be the one that runs: no `implemented_by`, `extern` or `partial`. Mind fixed-width
integers. List any `sorry` in the report. A short reference model in another
language is a stepping stone, later checked against the Lean one. Import the
shared model rather than defining its types again, and prove the unit's model
is a view of it (`Smh.Refinement`, `Smh.FnRefinement`); `smh model status
--check` must list the refinement as proved. → G: Lean models, Shared model

### 6. Trace the model to its sources
Write `trace.json` (model definition → file and line span, or document and
version), run `smh trace pin`, and check the first and last lines it prints.
When the code changes, `smh trace check` names the spans to re-read; re-pin a
changed span (`--force`) only after the model matches it again (the check
passes with a baseline of classified differences). For code without source on
disk, pin a snapshot or version and say what will not be detected. Name the
Lean declarations in each entry (`"model": [...]`) so `smh trace view` can
show code and model side by side for a reviewer.
→ G: Tracing

### 7. Check
`smh check smh.json --report report.json`. Exit 0 agrees, 1 has
counterexamples, 2 means the check could not be completed: never a pass; fix
it first. A crash names the input that causes it (often a bug worth
reporting); "the cases affect each other" means a probe keeps state between
cases. Keep the report: it records what was checked.

### 8. Triage every counterexample
For each one, starting with the smallest, decide what is wrong and write down
the evidence:

| Cause | Evidence | Action |
|---|---|---|
| the implementation | the model follows a documented rule the code breaks | report a bug with the counterexample |
| the model | the behavior is intended (docs, tests, user) | fix the model, state which rule changed |
| the setup | the probe translates wrongly, or the input cannot happen | fix the probe or the domain, say so |

With thousands, classify every one with a script over the report; zero may
remain unexplained. When all are classified, save the report: as `--baseline`
it makes exactly those differences known in later runs. → G: Triage

### 9. Show the check can fail
A clean run proves little on its own: the domain may miss the inputs, or
`observe` the fields, where code and model would part.
- Break one rule in a model that currently **passes** (behind a flag) and
  confirm the check fails (`--show 1`, no `--report`: these reports are large).
- Write 3–10 **realistic bugs** this code could contain as patches and run
  `smh mutate --patch`; then **generated mutants** with `smh mutate --source`.
  Use `--baseline` when the implementation has known differences.
- Classify every survivor by its reach diagnosis: not reached (widen the
  domain or add an operation that reaches that state, guarded by a
  precondition; or unreachable through this interface), reached but unseen
  (add the input, the observed field, or tighten the judge), reach unknown
  (read the line: load-time code can still be a real gap), or equivalent
  (say why). A surviving realistic bug matters most. A `fixes-known` mutant
  may be the fix for a known bug: read it.
→ G: Mutation testing

### 10. Report
Lead with what the user most needs to know: "all agree" is not the headline if
the implementations disagree with each other. Include:
- the unit, and where the model and configs are;
- with several units: what the unit takes from the shared model, what it
  added there, its refinement (proved or not), and what `smh model status
  --check` still reports;
- the rules, the theorems, and any `sorry`;
- coverage: cases, mode, seed, observed fields, bounds, stubs;
- every counterexample with its classification and evidence;
- differences between implementations, with counts and smallest examples;
- the failing wrong variant, the realistic bugs and mutants killed, and each
  survivor classified;
- the questions you would have asked and the readings you chose;
- what is not covered.
