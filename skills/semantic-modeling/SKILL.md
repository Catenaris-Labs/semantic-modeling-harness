---
name: semantic-modeling
description: Write a semantic model (a formal, executable description, preferably in Lean) of a piece of real code, and check with the smh harness that the code agrees with it. Use when asked to model, specify or formalize code, to write a Lean model or spec of an implementation, to check that an implementation matches its model or spec, or to investigate smh mismatches, rejections or trace drift.
---

# Semantic modeling with smh

You write a **semantic model** of some code: what the code does, as an
executable Lean definition (never a machine-learning model). Two layers, kept
apart:

- **The model follows the code.** It is written from the code, and `smh`
  shows it is **accurate**: the model and the real code give the same answers
  on the same inputs (steps 2–4 and 6–9; step 9 shows the check is strong
  enough that code differing from the model would be caught).
- **The specification follows the documentation.** Each documented claim,
  with its source, is a theorem about the model (steps 1 and 5). A proved
  theorem says the code meets the claim, as far as the model is accurate; a
  theorem that fails, with a counterexample reproduced on the real code, is a
  bug or a question for the authors.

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

1. **The model comes from the code; the specification from the docs.** Write
   the model by reading the code, and model what it does, bugs included: a
   model that already does the right thing hides the bug it should expose.
   Write the specification from the docs, tests and standards, never from the
   code: a claim read off the code proves nothing about it. The model never
   encodes what the code should do, and the specification never restates
   what it does.
2. **Fix the model to the code, never the specification to the model.** A
   `smh check` mismatch means the model (or the probe, or the domain) misreads
   the code: fix it, citing the code it now follows. A theorem that does not
   go through is a result: never weaken the claim, add a hypothesis the docs
   do not state, or change the model to make it provable.
3. **Do not change the code under test** unless asked. Report bugs with the
   failed claim, its source, and the counterexample on the real code.
4. **Keep logic out of probes.** A probe translates JSON to a call and back.
   Canonicalizing representation (sorting a set, an exception's class name)
   is allowed and must be stated in the probe.
5. **Never report "agrees" or "proved" for what was not checked.** Give the
   number of cases, exhaustive or random, the observed fields, and what was
   stubbed; for each claim, whether its theorem is proved, fails, or has a
   `sorry`.
6. **When a documented claim is ambiguous, state it strictly.** If you cannot
   ask, take the reading that is harder to satisfy, so the ambiguity shows up
   as a failed theorem. If two readings are equally strict, prefer the
   governing statement (the standard, the general interface) over one
   implementation's docs. Record the question and your choice. Behavior the
   docs do not mention is not specified: list it as a question, do not fill
   it in from the code.
7. **Allowed variation is the user's decision.** Several implementations of
   one behavior: write the model from the one the user names (else say which
   you chose), check all the others against it, and report every difference.

## Workflow

### 1. Scope and write the specification
Pick one unit with a clear boundary (a function, a class, a module's
interface, a state machine) and list its inputs, outputs and external
dependencies. smh compares JSON answers of functions and of state machines
replayed from fresh state; concurrency, performance, real I/O and memory
safety are outside what it can check: say so rather than stretch it. Read the
docs, tests and standards **before** the code, and write the claims they make
as numbered rules (R1, R2, ...), each with its source. Reading the code first
would let it seep into the specification. Ask the user about ambiguous
claims; mark claims written from memory when docs are not available. Keep the
rules in one file next to the model (`RULES.md`, or the model's doc comment)
and trace it like code. → G: Rules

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
- **Inputs the code cannot be given** (undefined behavior in C, a call the
  interface's types forbid, a state no operation sequence reaches): a
  **precondition**, not domain tricks or probe logic. Inputs the docs leave
  undefined are still checked: the model gives the code's answer, and the
  theorems take the docs' conditions as hypotheses. An error the code raises
  (`pop` on an empty queue) is the output, not an invalid input.
→ G: Domains, Stateful code, Preconditions

### 3. Several implementations of one behavior
Write the model from one of them (ground rule 7) and check all against it;
every difference is a result for the user, even when each implementation
documents its own behavior. Count how they differ from each other with one
probe as `--semantics`. An implementation that differs by design gets its own
model variant, selected with `--semantics "<model> <variant>"`, and the
specification's theorems are proved for each variant.
→ G: Several implementations

### 4. Write a probe per implementation
It calls the real code, replaces every external dependency with the value in
`input`, starts each case from fresh state, reports failures as `error`
(the exception's class; set `"compareErrors": true` when the class is
specified) instead of crashing, reads to end of input and exits 0. One probe
may serve several implementations, selected by an argument.
→ reference: Probe templates

### 5. Write the semantic model, then the specification's theorems
Now read the code, and write in Lean what it does: its cases, its order of
checks, its error paths, its limits, including what the specification
forbids. Name the code each definition comes from (step 6). Then state each
rule as a theorem about the model, citing the rule, and prove it. A theorem
that fails: write the counterexample as a Lean `example` or theorem
(`¬ claim`), reproduce it on the real code (a domain case or a test), and
report it (ground rule 3). A decidable rule can also run as a judge on the
code's answers (`Smh.serveSpec`), so it is checked on every case, not only
proved about the model.
Use computable definitions served by the `Smh` library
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

### 6. Trace the model to the code
Write `trace.json` (model definition → the file and line span it was written
from; a rule → its document and version), run `smh trace pin`, and check the first and last lines it prints.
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
| the model | it misreads the code: the code line the model got wrong | fix the model, cite the code it now follows; then re-check the theorems that use it |
| the setup | the probe translates wrongly, or the input cannot happen | fix the probe or the domain, say so |
| the environment | the code depends on something the probe does not fix (time, randomness, a global) | make it an input, say so |

A **judge rejection** is different: the judge is the specification, so a
rejected answer is the code breaking a rule (report it, as for a failed
theorem) unless the judge misstates the rule or the setup is wrong.

With thousands, classify every one with a script over the report; zero may
remain unexplained. When all are classified, save the report: as `--baseline`
it makes exactly those differences known in later runs. → G: Triage

### 9. Show the check can fail
A clean run proves little on its own: the domain may miss the inputs, or
`observe` the fields, where code and model would part.
- Break the model in one place where it currently **passes** (behind a flag)
  and confirm the check fails (`--show 1`, no `--report`: these reports are large).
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
- the specification: each rule with its source, and its theorem: proved,
  failed (with the Lean counterexample and its reproduction on the real
  code), or `sorry`;
- coverage: cases, mode, seed, observed fields, bounds, stubs;
- every check counterexample with its classification and evidence (each
  fixed in the model or the setup), so the model's accuracy is shown;
- differences between implementations, with counts and smallest examples;
- the failing wrong variant, the realistic bugs and mutants killed, and each
  survivor classified;
- the questions you would have asked and the readings you chose;
- what is not covered.
