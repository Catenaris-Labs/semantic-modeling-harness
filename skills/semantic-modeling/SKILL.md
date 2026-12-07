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
  on the same inputs, and a check strong enough that code differing from the
  model would be caught (part 2 of the workflow).
- **The specification follows the documentation.** Each documented claim,
  with its source, is a theorem about the model (parts 1 and 3). A proved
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
`smh --version` before starting; if `lake` is not found, add `~/.elan/bin`
to the PATH.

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

Three parts: what the code must do (the specification), what it does (the
model, shown accurate), and whether the one meets the other (the proofs).
Write the specification before reading the code. Theorems may be drafted as
soon as the model exists, but count as results only once the check shows the
model accurate: a proof about an inaccurate model says nothing about the code.

### Part 1. The specification

#### 1. Scope the unit
Pick one unit with a clear boundary (a function, a class, a module's
interface, a state machine) and list its inputs, outputs and external
dependencies. smh compares JSON answers of functions, of state machines
replayed from fresh state, and of recorded runs of a whole system;
concurrency, performance, real I/O and memory safety are outside what it can
check: say so rather than stretch it.
- **Several units** share one model. Read it and run `smh model status`
  first, or create it with `smh model init`: this unit's identities,
  entities and events come from there. → G: Shared model
- **Several implementations of one behavior:** the model follows the one the
  user names (ground rule 7); all the others are checked against it.
  → G: Several implementations

#### 2. Write the specification
Read the docs, tests and standards **before** the code, and write the claims
they make as numbered rules (R1, R2, ...), each with its source. Reading the
code first would let it seep into the specification. Ask the user about
ambiguous claims (ground rule 6); mark claims written from memory when docs
are not available. Keep the rules in one file next to the model (`RULES.md`,
or the model's doc comment) and trace it like code. → G: Rules

### Part 2. The model, shown accurate

#### 3. Describe the input domain (`domain.json`)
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
  undefined are still checked: the model gives the code's answer. An error
  the code raises (`pop` on an empty queue) is the output, not an invalid
  input.
→ G: Domains, Stateful code, Preconditions

#### 4. Write a probe per implementation
It calls the real code, replaces every external dependency with the value in
`input`, starts each case from fresh state, reports failures as `error`
(the exception's class, with `"compareErrors": true`: the model follows the
code, so it must raise the same class whether or not the docs name it)
instead of crashing, flushes each answer, reads to end of input and exits 0.
Leave out an optional argument when its field is `null`, so defaults are
checked too. One probe may serve several implementations, selected by an
argument.
→ reference: Probe templates

#### 5. Write the model from the code
**First look for a translation tool** for the unit's language (the table in
the reference, else an online search) and try it on this unit. If it
produces Lean that runs under `Smh.serve` and covers the unit, its output is
the model's first draft; everything below still applies, and the check
decides whether it is accurate. Otherwise, and for the parts it does not
cover, translate by hand. → G: Translation tools

Read the code and write in Lean what it does: its cases, its order of
checks, its error paths, its limits, its bugs. Name the code each definition
comes from, for the trace. The definition that runs is the one theorems
will be about: computable and total, no `implemented_by`, `extern` or
`partial`; mind fixed-width integers; use `Smh.F64` for doubles. A short reference
model in another language is a stepping stone, later checked against the
Lean one. → G: Lean models, reference: Lean templates
- **Several units:** import the shared model rather than defining its types
  again, move a concept a second unit needs there now, and prove the unit's
  model is a view of it (`Smh.Refinement`, `Smh.FnRefinement`); `smh model
  status --check` must list the refinement as proved. → G: Shared model
- **Several implementations:** one that differs by design gets its own model
  variant, selected with `--semantics "<model> <variant>"`.
  → G: Several implementations

#### 6. Trace the model to the code
Write `trace.json` (model definition → the file and line span it was written
from; a rule → its document and version), run `smh trace pin`, and check the
first and last lines it prints. When the code changes, `smh trace check`
names the spans to re-read; re-pin a changed span (`--force`) only after the
model matches it again (the check passes with a baseline of classified
differences). For code without source on disk, pin a snapshot or version
and say what will not be detected. Name the Lean declarations in each entry
(`"model": [...]`) so `smh trace view` can show code and model side by side
for a reviewer. → G: Tracing

#### 7. Check
`smh check smh.json --coverage @spans.txt --report report.json`, where
`spans.txt` lists the traced source spans (`FILE:START-END`, one per line).
Exit 0 agrees, 1 has counterexamples, 2 means the check could not be
completed: never a pass; fix it first. A crash names the input that causes it
(often a bug worth reporting); "the cases affect each other" means a probe
keeps state between cases. Keep the report: it records what was checked.
`--coverage` reports which lines of the spans the cases ran; read every line
not run: widen the domain until the cases reach it, or say why no input can.
Compiled code needs an LLVM coverage build. → G: Coverage
- **Several implementations:** every difference from the model is a result
  for the user, even when each implementation documents its own behavior;
  count how they differ from each other with one probe as `--semantics`.
- **Shared machines:** check them against recorded runs of the real system
  too (a config with `"cases"`, served by `Smh.serveMachine`).
  → G: Shared model

#### 8. Triage every counterexample
For each one, starting with the smallest, decide what is wrong and write down
the evidence:

| Cause | Evidence | Action |
|---|---|---|
| the model | it misreads the code: the code line the model got wrong | fix the model, cite the code it now follows; then re-check the theorems that use it |
| the setup | the probe translates wrongly, or the input cannot happen | fix the probe or the domain, say so |
| the environment | the code depends on something the probe does not fix (time, randomness, a global) | make it an input, say so |

With thousands, classify every one with a script over the report; zero may
remain unexplained. When all are classified, save the report: as `--baseline`
it makes exactly those differences known in later runs. → G: Triage

#### 9. Show the check can fail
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
  (add the input, the observed field, or tighten a judge), reach unknown
  (read the line: load-time code can still be a real gap), or equivalent
  (say why). A surviving realistic bug matters most. A `fixes-known` mutant
  may be the fix for a known bug: read it.
- Once the specification runs as a judge (step 10), rerun the patches with
  the judge alone (`--semantics ""`): it shows which bugs the specification
  catches and which only the model does (bugs on unspecified inputs).
→ G: Mutation testing

### Part 3. Does the code meet the specification?

#### 10. Prove the specification
State each rule as a theorem about the model, citing the rule, and prove it;
with model variants, for each variant. The theorem's hypotheses are what the
docs state or clearly imply (record each implied one as a question); the
strict reading (ground rule 6) applies to the claim, not to them. They are
hypotheses, not preconditions: the check still covers those inputs. A theorem that does not go
through is a result (ground rule 2): write the counterexample as a Lean
`example` or theorem (`¬ claim`), reproduce it on the real code (a domain
case or a test), and report it (ground rule 3). A decidable rule also runs
as a judge on the code's answers (`Smh.serveSpec`; `Smh.serveJudgeExcept`
when some answers may be errors: specified failures, or unspecified inputs
that raise), so it is checked on every
case, not only proved about the model; add it to the config and check again.
A **judge rejection** is the code breaking a rule (report it, as for a
failed theorem) unless the judge misstates the rule or the setup is wrong.
When the code changes, the model follows it (the trace names what to
re-read) and the theorems are proved again: one that held before and fails
now is a regression.
→ G: Proving the specification

#### 11. Report
Lead with what the user most needs to know: "all agree" is not the headline if
the implementations disagree with each other. Include:
- the unit, and where the model and configs are; a translation tool used
  (name, version, options), and which parts were generated or written by hand;
- with several units: what the unit takes from the shared model, what it
  added there, its refinement (proved or not), and what `smh model status
  --check` still reports;
- the specification: each rule with its source, and its theorem: proved,
  failed (with the Lean counterexample and its reproduction on the real
  code), or `sorry`;
- coverage: cases, mode, seed, observed fields, bounds, stubs; and line
  coverage of the traced spans per implementation ("41 of 44 lines ran"),
  with each line not run and why (or why it was not measured);
- every check counterexample with its classification and evidence (each
  fixed in the model or the setup), so the model's accuracy is shown;
- differences between implementations, with counts and smallest examples;
- the failing wrong variant; the mutation score of the realistic bugs and,
  separately, of the generated mutants, each as detected of valid with the
  counts behind it ("12 of 13; 1 survived; 3 equivalent and 2 invalid left
  out"); and each survivor classified;
- the questions you would have asked and the readings you chose;
- what is not covered.
