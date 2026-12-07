# semantic-modeling-harness

English | [中文](README.zh-CN.md)

A tool that checks whether a semantic model and the real code agree. The code under test can be written in any language.

Here a "semantic model" means a formal description written from the code, not a machine-learning model.

The repository name and the command name `smh` are both provisional.

## The problem

Formal proofs about code usually start with semantic modeling: you write the code's logic down as a semantic model, then prove that the model has the properties you care about. What gets proved is the model, not the code. If the model and the code disagree, the proof says nothing about the code.

This tool covers the step in between. It gives the same inputs to the semantic model and to the real code and compares the results. Every input where they disagree is listed, and each one is a concrete counterexample.

The documentation is the specification; the Lean model is the code. Two separate questions decide what the proofs say about the code:

| | Compares | Settled by |
|---|---|---|
| Is the model **accurate**? | the model with the code | `smh check`, whose strength `smh mutate` measures |
| Does the code meet its **specification**? | the model with the documentation | each documented claim, with its source, as a Lean theorem about the model; a claim that fails has a counterexample to reproduce on the code |

`smh` answers the first, and the proofs answer the second only as far as the first holds. The workflow (the agent skill) keeps the two apart: the model is written from the code, bugs included, and the specification from the documentation, never from the code. A mismatch is fixed in the model, citing the code; a claim is never weakened to make it provable.

What smh does, from the code to a semantic model shown accurate:

```mermaid
flowchart LR
  code[/"Code under test"/]
  tool{"Existing<br/>code-to-Lean<br/>tool?"}
  model["Lean model<br/>of the code"]
  check{{"smh check<br/>model vs. code"}}
  mutate{{"smh mutate<br/>plant bugs"}}
  acc(["Model is<br/>accurate"])

  code --> tool
  tool -- "yes: its draft" --> model
  tool -- "no: by hand" --> model
  model --> check
  code -- "through a probe" --> check
  check -. "differ:<br/>fix model" .-> model
  check -- "all agree" --> mutate
  mutate -. "bug got through:<br/>widen inputs" .-> check
  mutate -- "all caught" --> acc

  classDef input fill:#f1f5f9,stroke:#64748b,color:#0f172a
  classDef decide fill:#fef3c7,stroke:#d97706,color:#78350f
  classDef model fill:#dcfce7,stroke:#16a34a,color:#14532d
  classDef cmd fill:#ffffff,stroke:#16a34a,stroke-width:2px,color:#14532d
  classDef good fill:#16a34a,stroke:#15803d,color:#ffffff
  class code input
  class tool decide
  class model model
  class check,mutate cmd
  class acc good
```

- **Write the model.** Read the code and write in Lean what it does, bugs included. When an existing code-to-Lean translation tool fits the code, start from its draft.
- **`smh check`** gives the same inputs to the model and to the real code (through a small probe that calls it) and lists every input where they differ. A difference means the model misreads the code: fix the model and check again.
- **`smh mutate`** plants bugs in the code and runs the check again. A bug that gets through shows inputs or outputs the check does not look at yet: widen them and check again.
- When every bug is caught, the model is accurate. What it is used for next, such as proving the documentation's claims about it in Lean, is outside smh.

## Why it is not tied to a language

The tool talks to everything it checks in a single format: one JSON object per line.

```
harness → subject   {"id": 7, "input": {...}}
subject → harness   {"id": 7, "output": {...}}
```

Anything that can read a line of JSON and write a line of JSON can be plugged in. The semantic model and the implementations in every language are connected the same way, and the tool never needs to know what language is on the other side. See [docs/protocol.md](docs/protocol.md).

`examples/gate` contains the same permission gate written five times, in Python, JavaScript, TypeScript, C and Rust, all checked against one semantic model.

## Quick start

Runs on macOS and Linux (Windows is not supported). Requires Python 3.9 or later, with no third-party dependencies. The examples also use `node` (22.18 or later, which runs TypeScript) and `cc`, the Rust example uses `cargo`, and the Lean examples use Lean 4.

```bash
python3 -m smh check examples/gate/smh.json
```

Output:

```
ok        python: agrees with the semantic model on all 126 cases
ok        javascript: agrees with the semantic model on all 126 cases
ok        c: agrees with the semantic model on all 126 cases
ok        typescript: agrees with the semantic model on all 126 cases
```

The Rust version has its own config, since it is built first: `cargo build --release --manifest-path examples/gate/impl_rust/Cargo.toml`, then `python3 -m smh check examples/gate/smh.rust.json`.

Now an implementation with a deliberate bug (an approved call skips the guards):

```bash
python3 -m smh check examples/gate/smh.buggy.json
```

```
MISMATCH  javascript-buggy: 4 of 126 cases differ from the semantic model
  input          {"decision": "ask", "approval": "granted", "hasAgent": true, "guards": [true]}
  semantics      {"runs": false}
  implementation {"runs": true}
  ...
```

Exit codes: `0` everything agrees, `1` something disagrees, `2` the check could not be completed: a subject did not start, crashed, timed out, or skipped, repeated or invented a case. Exit 2 is never a pass. For a crash, the error names the case that causes it; for a hang, the first case left unanswered.

## Commands

| Command | What it does |
|---|---|
| `smh count <domain>` | How many cases the input domain has, or `infinite`. |
| `smh enumerate <domain>` | Print every case, one per line. |
| `smh check <config> [--coverage <file>[:lines]]` | Check each implementation against the semantic model and/or the judge, and report disagreements; with `--coverage`, also which lines of the code the cases ran. |
| `smh mutate <config> --source <file>[:lines]` | Measure how strong a check is: how many small changes to the code it catches. |
| `smh trace pin\|check <file> --root <dir>` | Record, or check for changes in, the source spans a semantic model was written from. |
| `smh trace view <file> --root <dir>` | Write an HTML page showing each traced source span next to the Lean definitions written from it. |
| `smh model init [dir]` | Create the shared model: a Lean library every unit's model imports, so the units share one vocabulary. |
| `smh model status [project] [--check]` | List units that do not import or refine the shared model, types they redefine, and types and fields that recur across units; `--check` reports refinements resting on `sorry`. |

Cases go to the subjects in batches of 50,000 (`--batch N`), so memory stays small however large the domain is: a 2-million-case check peaks at about 150 MB. Each batch starts each subject again, so a subject with a slow start (one that compiles code, say) benefits from larger batches. An exhaustive run over more than a million cases prints a note suggesting `--sample`. Runs of 500 cases or more are split among several copies of each subject running at once (`--jobs N`, by default the number of CPUs up to 8), so subjects must not share files or other state between runs.

`check` and `enumerate` both accept `--sample N --seed S`: when the domain is too large, check only N cases. The same seed always picks the same cases. `check` also takes `--semantics`, `--judge` and `--domain` to replace the config's entries for one run, for example to check a variant of the model.

## Using it on your own project

You need three things:

1. **An input domain** (`domain.json`): which values each input field can take, and which output fields to compare. Supported types are `bool`, `enum`, `int`, `float`, `optional`, `list`, `string`, `map`, `record`, `union` and named, recursive types (`ref`); see [docs/protocol.md](docs/protocol.md). Combinations the code is not meant to accept are excluded by a precondition (see below).
2. **A semantic model**: a command that reads inputs and writes outputs in the format above. It can be a Lean semantic model built with the `Smh` library (see below), or a reference version written in another language to start with. If an input has more than one correct answer, use a **judge** instead of it, or alongside it (see Judge mode below).
3. **Implementations**: one or more commands in the same format that call the real code.

Put them in a config file:

```json
{
  "domain": "domain.json",
  "semantics": "python3 semantics.py",
  "implementations": {
    "javascript": "node impl_js/probe.js",
    "c": "python3 impl_c/probe.py"
  }
}
```

Commands run in the directory that contains the config file. Each subject run may take 600 seconds; set `"timeout"` in the config, or pass `--timeout`, to change it.

## Unbounded inputs and shrinking

A field with no upper bound makes the domain infinite: `{"int": [0, null]}`, `{"string": {}}`, or a `list` without `maxLen`. `smh count` then prints `infinite`, and `check` generates random cases from a seed instead of enumerating (1000 by default; `--sample N --seed S` to choose). Random values are mixed with boundary values that languages treat differently: integer limits (2^31, 2^53, 2^64 and their neighbors), and characters such as emoji, combining accents, NUL, quotes and zero-width spaces.

When random cases fail, `check` **shrinks** the counterexamples: it keeps trying smaller inputs from the same domain (shorter lists and strings, integers closer to 0, earlier enum values) while they still fail the same way, and shows the smallest it finds. `--no-shrink` turns this off.

`examples/preview` has a JavaScript preview function that counts UTF-16 units instead of characters. Among 1000 random strings, `check` finds 28 failures and shrinks them to this one:

```bash
python3 -m smh check examples/preview/smh.buggy.json
```

```
MISMATCH  javascript-utf16: 28 of 1000 cases differ from the semantic model
  input          {"text": "😀", "limit": 1}
                 (shrunk from case 38; --report keeps the original)
  semantics      {"preview": "😀"}
  implementation {"preview": "\ud83d\u2026"}
```

## Stateful code

To check sequences such as "do A, then B", make one input field a list of operations, using a tagged `union`:

```json
"steps": {"list": {"of": {"union": {"tag": "op", "cases": {
  "grant":  {"tool": {"enum": ["read", "write"]}},
  "revoke": {"tool": {"enum": ["read", "write"]}},
  "call":   {"tool": {"enum": ["read", "write"]}}}}}}}
```

Each case is one whole sequence. The semantic model and the probe both replay it from a fresh state and answer with one output per step. When they disagree, the report names the first step that differs.

`examples/approvals` has an approval store that counts grants, so a single revoke does not undo two grants. Over random sequences of any length, the counterexample shrinks to four steps:

```bash
python3 -m smh check examples/approvals/smh.buggy.json
```

```
MISMATCH  counting: 181 of 1000 cases differ from the semantic model
  input          {"steps": [{"op": "grant", "tool": "read"}, {"op": "grant", "tool": "read"}, {"op": "revoke", "tool": "read"}, {"op": "call", "tool": "read"}]}
                 (shrunk from case 110; --report keeps the original)
  semantics      {"steps": [{}, {}, {}, {"runs": false}]}
  implementation {"steps": [{}, {}, {}, {"runs": true}]}
  differs at     steps[3].runs
```

## Constraints and preconditions

Each field of a domain takes its values independently, but code under test is rarely meant to accept every combination: an index must be inside the list, `pop` needs a non-empty queue, `write` needs an open file. Checking such inputs only shows that the implementation rejects inputs it was never meant to take, and random sequences of operations are mostly invalid after a few steps.

A **precondition** says which inputs are valid. It is part of the specification, so it is a subject like the semantic model, usually the same program with an argument:

```json
{
  "domain": "domain.json",
  "semantics": "python3 semantics.py",
  "precondition": "python3 semantics.py precondition",
  "implementations": {"ring": "python3 probe.py ring"}
}
```

It answers each input with `{"valid": true}` or `{"valid": false, "reason": "..."}`. Invalid inputs are left out; for random domains, smh generates more until it has enough valid ones. For a sequence of operations (named by `"steps"` in the domain file), the answer can name the first step that is not allowed, `{"valid": false, "step": 3}`: smh drops that step and asks again, until the sequence is valid. Every valid sequence is kept unchanged and every invalid one is repaired into a valid one, so an exhaustive run covers exactly the valid sequences. Shrinking only proposes valid inputs too.

`examples/ringbuffer` is a queue of capacity 3 built on a ring buffer, where pushing needs room and popping needs an item. The buggy version forgets the head index when pushing, which only matters after the buffer has wrapped:

```bash
python3 -m smh check examples/ringbuffer/smh.buggy.json
```

```
precondition: kept 1000 of 1119 inputs; 865 repaired by dropping steps, 97 repaired into one already kept, 0 invalid
MISMATCH  buggy: 707 of 1000 cases differ from the semantic model
  input          {"steps": [{"push": {"x": 0}}, "pop", {"push": {"x": 0}}, "pop"]}
                 (shrunk from case 74; --report keeps the original)
  semantics      {"steps": [{}, {"value": 0}, {}, {"value": 0}]}
  implementation {"steps": [{}, {"value": 0}, {}, {"value": null}]}
  differs at     steps[3].value
```

In Lean, `Smh.servePrecondition` serves a precondition, and `Smh.firstForbidden` finds the first forbidden step of a state machine (`examples/ringbuffer/lean`, checked by `smh.lean.json`). If fewer than 10% of inputs are valid, smh suggests reshaping the domain instead.

## Maps and trees

Objects with variable keys are `map`s: `{"map": {"keys": {"enum": ["a", "b", "c"]}, "values": {"bool": true}, "maxLen": 2}}`. Recursive data is a named type under `"types"`, referred to with `ref`:

```json
"types": {"Tree": {"union": {"encoding": "external", "cases": {
  "leaf": {}, "node": {"value": {"int": [0, 2]}, "left": {"ref": "Tree"}, "right": {"ref": "Tree"}}}}}},
"fields": {"tree": {"ref": "Tree", "maxDepth": 4}}
```

Each reference uses one level of `maxDepth`, so this domain holds every tree up to depth 4: 7,204 of them, checked exhaustively. Without `maxDepth`, trees are random and grow with the case size. Shrinking also replaces a node by one of its subtrees, which takes a large failing tree down quickly. The `external` encoding is exactly the JSON Lean's `deriving FromJson` reads for `inductive Tree | leaf | node (value : Nat) (left right : Tree)`.

`examples/tree` summarizes a binary tree (size, height, in-order values). An iterative JavaScript version agrees with the model on all 7,204 small trees and on random ones. A version that records each value on its first visit (pre-order) is caught; among random trees the smallest counterexample is shrunk to two nodes with the values 0 and 1:

```
MISMATCH  javascript-preorder: 657 of 1000 cases differ from the semantic model
  input          {"tree": {"node": {"value": 0, "left": {"node": {"value": 1, "left": "leaf", "right": "leaf"}}, "right": "leaf"}}}
  semantics      {"size": 2, "height": 2, "inorder": [1, 0]}
  implementation {"size": 2, "height": 2, "inorder": [0, 1]}
```

With unbounded integer values the same check also reports that JavaScript reads integers above 2^53 inexactly (`JSON.parse` uses doubles), so the random domain keeps values within ±(2^53 - 1).

## Floating point

Doubles get their own domain type, `{"float": {"min": a, "max": b, "special": true}}`: random values mixed with the boundary values where languages and algorithms part ways (±0, subnormals, the largest double, 2^53, 0.1). With `"special": true`, NaN and ±∞ are drawn too; JSON has no such values, so they travel as the strings `"NaN"`, `"Infinity"` and `"-Infinity"`, which Python's `float()`, JavaScript's `Number()` and Lean all read. Since floating-point results rarely match to the last bit, an observed field can have a tolerance: `"tolerance": {"variance": {"rel": 1e-9}}`. `-0.0` and `0` compare equal unless a field is listed in `"signedZero"`.

`examples/variance` checks population variance. The semantic model computes it exactly with fractions and rounds once. A two-pass JavaScript implementation agrees within the tolerance (without it, 792 of 1000 cases differ in the last bits). A one-pass `E[x²] - E[x]²` version agrees on uniformly random doubles, which are spread too widely to cancel, and is caught by a domain of clustered values near 10^9:

```
MISMATCH  javascript-one-pass: 324 of 341 cases differ from the semantic model
  input          {"xs": [1000000000.0, 1000000000.5]}
  semantics      {"variance": 0.0625}
  implementation {"variance": 0}
```

The same check against Python 3.9.6's `statistics.pvariance` (`smh.stdlib.json --sample 3000 --seed 3`) finds it failing with `AssertionError: negative sum of square deviations` on subnormal inputs, shrunk to `{"xs": [5e-324, 0.0]}`.

In Lean, `Smh.F64` reads and writes doubles exactly (Lean's own `ToJson Float` rounds 0.30000000000000004 to 0.3), except the sign of zero, which Lean's JSON numbers cannot hold; and the variance model computes on the exact rationals the doubles stand for (`Smh.floatToRat`), rounding once at the end to the nearest double (`Smh.ratToFloat`, checked against Python's `float(Fraction)` on 20,000 cases including ties, subnormals and overflow).

## Judge mode

What we have described so far is compute mode: the semantic model computes the answer, and the tool checks that both sides are equal. That requires each input to have exactly one correct answer.

Some specifications allow several correct answers, such as "pick any free agent", or say only what an answer must satisfy, not how to compute it. For those, use judge mode: the tool runs the implementation first, then sends each input together with the implementation's answer to a **judge**, which accepts or rejects it.

```
harness → judge     {"id": 7, "input": {...}, "output": {...}}
judge → harness     {"id": 7, "verdict": "reject", "reason": "agent 0 is not free (free agents: [1])"}
```

Add `judge` to the config. You need at least one of `semantics` and `judge`, and you can have both: list the fields with a single correct answer in `observe` for the semantic model to compare, and let the judge check the rest.

```json
{
  "domain": "domain.json",
  "semantics": "python3 semantics.py",
  "judge": "python3 judge.py",
  "implementations": {"lowest-first": "python3 probe.py lowest"}
}
```

`examples/dispatch` has two implementations: one picks the lowest-numbered free agent, the other the highest. Their answers differ, but both follow the rules, so both pass. In compute mode alone, one of them would be reported as wrong. A third, buggy implementation forgets to exclude the reserved agent, and the judge rejects it:

```bash
python3 -m smh check examples/dispatch/smh.buggy.json
```

```
MISMATCH  ignores-reserved: 6 of 60 cases differ from the semantic model
  ...
REJECTED  ignores-reserved: the judge rejects 11 of 60 answers
  input          {"busy": [false, false], "reserved": 0}
  implementation {"agent": 0, "queued": false}
  reason         agent 0 is not free (free agents: [1])
  ...
```

In Lean, a judge is usually `decide` applied to the specification: `def judge (i : Input) (o : Output) : Bool := decide (Spec i o)`. `decide` guarantees that it returns true exactly when `Spec i o` holds, so there is no separate proof needed that the executable version matches the specification.

Judge mode can only find answers that break the specification. If the specification is loose, a buggy answer can still be accepted.

## Known differences

Once every counterexample is classified, some differences are known: a documented divergence, a bug reported but not fixed yet. Save that report and pass it as `--baseline` to later runs: a failure with the same input and the same answers is counted as known and does not fail the run; anything else is new, including a known input whose answers changed.

```bash
python3 -m smh check examples/gate/smh.buggy.json --report known.json     # exit 1: 4 mismatches, classified
python3 -m smh check examples/gate/smh.buggy.json --baseline known.json   # exit 0
```

```
ok        javascript-buggy: no new differences from the semantic model on all 126 cases (4 known differences from the baseline)
```

This is what lets `smh check` run in a project's CI while known bugs are open, and lets `smh mutate` measure a check on an implementation that has them: with `--baseline`, the unchanged code passes, and a mutant counts as detected only by new failures. Differences in the baseline that no longer occur are noted.

## Lean semantic models

`lean/` is a small Lean library, `Smh`, that serves Lean definitions in the harness protocol. The definitions you prove theorems about are the ones that run:

```lean
def runs (i : Input) : Bool := resolve i = .allow && !i.guards.any id

theorem guard_blocks (i : Input) (h : true ∈ i.guards) : runs i = false := by ...

def main : IO Unit := Smh.serve semantics          -- compute mode
```

For judge mode, write a decidable specification and serve it with `Smh.serveSpec Spec`: the judge accepts an answer exactly when `Spec input output` holds. When the specification says some inputs must fail, `Smh.serveJudgeExcept` gives the judge the implementation's error too.

- `examples/gate/lean`: the gate as a Lean model with three proved theorems. `smh.lean.json` checks the Python, JavaScript and C implementations against it, and also checks the Python reference model against it.
- `examples/dispatch/lean`: the dispatcher's specification as a Lean judge, with two proved theorems about it. It rejects the same 11 answers as the Python judge.

Requires Lean 4 (the version is in `lean/lean-toolchain`). Build with `lake build` in the example's `lean/` folder.

## How strong is a check?

A check that passes may mean the code is right, or that the check could not have noticed it being wrong: the domain never reaches the input that matters, `observe` leaves out the field that changes, or the judge accepts too much. `smh mutate` measures this by changing the implementation and seeing whether the check notices. The check must pass on the unchanged implementation first.

**Generated mutants.** `--source FILE[:START-END]` makes small changes one at a time: `<` to `<=`, `and` to `or`, `true` to `false`, a constant plus one, a negation dropped, a call, assignment, `raise` or `throw` deleted. Comments, strings and C preprocessor lines are left alone. With `--baseline`, a mutant that adds no new failure but makes known ones disappear is reported as `fixes-known`: it often is the fix for a known bug. Mutants are tried several at a time, each in its own copy of the project (`--jobs N`); 156 mutants of a linked-list library over 8,239 cases take 11 seconds instead of 43. Before trusting the copies, smh checks that a change written into one is actually run there (a workspace link or a loader could lead back to the original); if not, it tries mutants one at a time.

**Hand-written bugs.** `--patch FILE.diff` applies a unified diff as one mutant; text before the diff is its description. Syntactic mutants rarely look like real mistakes, so the skill has the agent write the bugs this code could plausibly contain (overflow, Unicode, ordering, a hard-coded limit, state kept too long) and checks that the check catches them.

```bash
python3 -m smh mutate examples/gate/smh.json --impl c \
  --patch examples/gate/bugs/approved-skips-guards.diff \
  --patch examples/gate/bugs/ask-ignores-agent.diff \
  --patch examples/gate/bugs/only-two-guards.diff
```

```
SURVIVED  1 reached: cases run these lines, but none shows the change: the domain may lack the input that would (other values, longer lists), ...
  examples/gate/impl_c/gate.c:16:1  only-two-guards.diff: Only the first two guards are consulted (a hard-coded limit).
    e.g. {"decision": "allow", "approval": null, "hasAgent": false, "guards": []}
    - for (size_t i = 0; i < guard_count; i++) {
    + for (size_t i = 0; i < guard_count && i < 2; i++) {
mutants   c: the check kills 2 of 3 valid mutants (67%) on all 126 cases
          killed 2, crashed 0, timed out 0, survived 1 (reached 1, not reached 0, reach unknown 0); invalid 0, equivalent 0
```

The gate's domain has at most two guards, so a bug that ignores the third cannot show. With `"maxLen": 3` the same patch is killed.

**What each mutant becomes.**

| Outcome | Meaning | In the score |
|---|---|---|
| killed | the check reports mismatches or rejections | detected |
| crashed, timeout | a subject crashed or hung on it | detected |
| survived | the check passes | missed |
| invalid | it does not parse or build (Python is compiled, JavaScript checked with `node --check`, TypeScript with Node's type stripper or the project's `typescript` package, C with `cc -fsyntax-only`; `--build CMD` for Rust and anything else) | left out |
| equivalent | it compiles to the same code as the original (Python or V8 bytecode, C or Rust assembly at `-O2`), so it cannot change behavior. Bytecode only drops what the compiler discards, such as code after a `return` or a change only to TypeScript types; redundant guards still need a person's or agent's reason | left out |

**Why a mutant survived.** For each survivor, `smh mutate` inserts a crash at its line and runs the check again. If the check still passes, no case runs that line: the domain is the gap. If it fails, cases do run the line but none shows the change: the domain may still lack the right values, `observe` may miss the field, the judge may be too lenient, or the mutant is equivalent in a way the compiler cannot see. On the C gate, `i <= guard_count` survives as "reached": it reads one element past the array, which happens to be `false`, and output comparison cannot see memory errors.

- Source files are changed in place and always restored. A backup sits next to each file while mutating; if a run is killed, the next one refuses to start until the backup is dealt with.
- Mutate only code the implementation runs; `--source FILE:START-END` limits the lines.
- `--min-score PERCENT` makes the exit code 1 below a threshold; `--report` writes every mutant, its outcome, an input that killed it, and the reach diagnosis.
- Each hand-written bug that is caught is printed with an input that shows it; among random cases that input is shrunk, so it is usually the minimal example to report (`--no-shrink` to skip, `--shrink-all` to shrink for generated mutants too).

**Line coverage.** The mutation score says whether the check notices changes; coverage says which code the checked cases ran at all. `smh check --coverage FILE[:START-END]` reports, per implementation, how many lines with code in those spans ran and lists those that did not:

```
coverage  python: 7 of 9 lines with code ran (77.8%) in lib.py
          not run in lib.py: lines 8, 13
```

Python is measured as it runs, JavaScript and TypeScript through Node's own coverage; C, C++ and Rust need a build with LLVM's source-based coverage, named with `--coverage-object`. A line that never runs cannot be checked: widen the domain until it runs, or say why no input can reach it. Reports should give both numbers: coverage of the traced code, and the mutation score.

## Tracking source changes

A semantic model is written from one version of the source. When the source changes, the model may be out of date. `trace.json` records which lines of which file each semantic model definition corresponds to:

```json
[{"semantics": "runs", "source": {"path": "impl_c/gate.c", "lines": [8, 20]}}]
```

```bash
python3 -m smh trace pin   examples/gate/trace.json --root examples/gate   # record a hash of those lines
python3 -m smh trace check examples/gate/trace.json --root examples/gate   # later, check whether they changed
```

Only file paths, line numbers and text hashes are used, so this works for any language. When lines are inserted above a span, `check` reports it as moved, not changed, and `pin` records the new lines. A span whose text changed is not re-pinned unless `--force` is given, so pinning never silently claims the model was re-read.

To read the model against the code, `trace view` writes a single HTML page (no server, nothing fetched): each entry's source span on the left, with a few lines around it and whether it still matches its pin, and on the right the Lean definitions written from it, with the theorems that mention them.

```bash
python3 -m smh trace view examples/gate/trace.json --root examples/gate   # writes examples/gate/trace.html
```

An entry finds its definitions by name: those listed in `"model": ["runs"]`, or else the names in its `semantics` text that the model declares. Failing that, rule identifiers in the text (`R4`, `R1-R3`) select the definitions that mention them, and those lines are marked. The Lean files are `lean/` next to the trace file, or `--model PATH`. With a file of numbered rules (`RULES.md` next to the trace file, or `--rules FILE`), each entry also shows the text of the rules it names and of those its Lean definitions cite in comments (`-- R4a`), so the documented rule, the code and the model can be read together.

## One model for many units

Each unit (a function, a module, a state machine) gets its own Lean package. Left at that, a project with many units ends up with as many models: every unit defines its own call, session and turn types, nothing ties one unit's model to another's, and no property that spans units can be stated. The shared model is one Lean library that every unit's model imports. Identities, entities, their states and the events that move them are defined there once; a unit adds only what is particular to it.

```bash
python3 -m smh model init                 # creates model/ (lakefile.toml, lean-toolchain, Model.lean)
python3 -m smh model status               # reads every Lean package under the current directory
```

`init` depends the new library on your copy of the `Smh` library when it finds one nearby (else on the git repository). `status` reads the Lean packages without building them and reports:

- units whose model does not import the shared model, with the dependency to add to each unit's lakefile (then `lake update model` in the unit);
- types a unit defines that the shared model already has;
- type names defined in several units, most alike first, with the members they have in common: one concept defined several times;
- fields with the same name and type in three or more units (`callId : String`): an ID kept as a plain string is a candidate for its own shared type.

Sharing types is half of it; the other half is behavior. The shared model holds machines (`Smh.Machine State Event`: a start state and a step function) for the parts of the system, and each unit proves that its own model is a view of one of them with an `Smh.Refinement`: a projection of the shared state onto the unit's state, of each shared event onto the unit's event (or none, for events it does not see), and a proof that the two agree step by step.

```lean
def refinement : Smh.Refinement Model.counters machine where
  state s := s.a                                  -- the unit sees counter A
  event | .incA => some () | .incB => none
  init := rfl
  step s ev := by cases ev <;> rfl
```

From that proof the library gives the rest: replaying any shared event sequence and projecting equals the unit's replay of the projected events (`Refinement.run`), so a property the unit proves of its reachable states holds of every reachable shared state (`Refinement.invariant`), and refinements compose, unit to part to system (`Refinement.trans`). A unit that is a function uses `Smh.FnRefinement`: its function is a shared function read through an input and an output map.

`status` lists each unit's refinements and the units that import shared types but refine nothing. With `--check` it builds each unit and asks Lean which axioms every refinement rests on, reporting `sorry` and anything beyond the standard three. It exits 0 when every unit imports the shared model, redefines none of its types and refines it (with `--check`, by proofs without `sorry`), 1 otherwise, and 2 when there are no units.
### Checking the shared model against the running system

The refinements tie the units to the shared model, and each unit's check ties its model to its code. What remains is the shared model itself: does the whole system behave as its machines say? A system run (a browser session, a host process) cannot be generated from a domain and replayed in a probe, but it can be recorded. A config can name a JSON Lines file of recorded runs in place of a domain:

```json
{"cases": "runs.jsonl", "observe": ["steps"], "semantics": "model/.lake/build/bin/model", "recorded": "host"}
```

```
{"name": "stop during approval", "input": {"steps": ["submit", "ask", "stop"]}, "output": {"steps": [...]}}
```

smh sends each recorded input to the semantic model and compares the answer with what the system showed, as if the recording were one more implementation (named by `"recorded"`, default `recorded`): mismatches name the run and the first differing step, a judge reads the recorded answers, and a report of classified differences works as a baseline. `observe`, `tolerance`, `signedZero` and `compareErrors` go at the top of the config, since there is no domain file. Live implementations listed next to the recording run on the same recorded inputs, which turns real runs into inputs for a component's probe. Recorded inputs are not shrunk, and the recording cannot be mutated.

On the Lean side, `Smh.serveMachine m observe` serves a shared machine: it replays each input's `steps` from the start state and answers what `observe` sees of each event in the state it arrived in. Writing the recordings (from logs, a test driver, a network capture) is the project's part; the format is the line above. Because each unit refines the shared machine, a recorded run that agrees with the shared machine also agrees, after projection, with every unit's model (`Refinement.run`).

## Writing semantic models with an agent

`skills/semantic-modeling/` is an agent skill (`SKILL.md` and `reference.md`) for writing semantic models with this harness: how to scope a unit, describe its domain, write probes, write the model in Lean, trace it to the source, state the documentation's claims as theorems about the model, and triage each counterexample: a check mismatch is a misreading in the model or a fault in the setup, a theorem that fails is a bug in the code (or a question for its authors). It insists that the model is written from the code and the specification from the documentation, and that a claim is never weakened to make it provable.

The repository is also a Claude Code plugin, and its own marketplace. Installing it brings the skill and puts `smh` (`bin/smh`, which needs only `python3`) on the PATH of Claude's shell:

```
/plugin marketplace add Catenaris-Labs/semantic-modeling-harness
/plugin install semantic-modeling@semantic-modeling-harness
```

The skill is then `/semantic-modeling:semantic-modeling`, and Claude also uses it on its own when asked to model or specify code. While the repository is private, adding the marketplace needs git access to it (an SSH key, or `gh auth login` and `gh auth setup-git`). To try a checkout without installing it, start Claude Code with `claude --plugin-dir <checkout>`, or link only the skill: `ln -s "$PWD/skills/semantic-modeling" ~/.claude/skills/semantic-modeling` (then run smh as `python3 -m smh` or `<checkout>/bin/smh`).

## Scope

What smh is for, and what it deliberately is not:

- **Users.** Agents first: the skill drives the work, and output and reports are made to be read and classified by an agent. People can read the README and run every command by hand.
- **Code under test.** Any language can speak the protocol. Python, JavaScript, TypeScript, C and Rust get full support: probe templates, examples, and syntax and equivalence checks in mutation testing. Other languages use `--build` and hand-written bug patches.
- **Semantic models.** Lean is the language for models: the `Smh` library is Lean-only, on Lean 4.36 with the core library (no Mathlib). A model in another language works with smh, but without a library or proofs.
- **Behavior.** Functions, state machines replayed from a fresh state, and recorded runs of the whole system replayed through the shared model. Time, randomness and outside services become inputs the probe fills in. Out of scope: concurrency and interleavings, performance, real I/O and networks, and memory safety (a C read past an array that happens to give the right value looks correct).
- **Data.** Inputs and outputs are JSON values. Binary data travels as base64 or a list of byte values; objects shared between two places (aliasing) and cycles cannot be expressed.
- **Size.** One function, class or module interface checked at a time; not whole services or systems. The units' models share one Lean library (`smh model`), so a project has one vocabulary rather than one per unit.
- **Mutation testing.** Built-in mutants for Python, JavaScript, TypeScript, C and Rust (Rust with `--build "cargo build --release"`); other languages through hand-written patches and `--build`.
- **Agents.** Claude Code, as a plugin or a skill. Other agents can read `skills/semantic-modeling/` as plain Markdown, untested.
- **Platforms.** macOS and Linux, Python 3.9 or later.

## What exists and what does not

**What exists**
- Finite domains, enumerated in full or sampled; infinite domains, generated at random with boundary values.
- Checking implementations against a semantic model (compute mode), and with a judge (judge mode).
- Shrinking counterexamples found among random cases.
- Line coverage of the code under test during a check (`--coverage`): Python, JavaScript and TypeScript as they run, C, C++ and Rust through LLVM coverage builds.
- Mutation testing (`smh mutate`): generated mutants and hand-written bug patches, with invalid and equivalent mutants left out of the score and a reach diagnosis for each survivor.
- Stateful checks over sequences of operations, with the first differing step reported.
- Running Lean definitions as semantic models and judges (`lean/`), with proved examples.
- An agent skill for writing semantic models (`skills/semantic-modeling/`), installable with smh as a Claude Code plugin.
- Tracking source spans and detecting changes.
- A shared model that the units' Lean models import and refine (`Smh.Refinement`), and a report of units not tied to it, with their proofs checked for `sorry` (`smh model`).
- Recorded runs of the real system as cases (`"cases"`), checked against a shared Lean machine (`Smh.serveMachine`).
- Preconditions: invalid inputs left out, invalid sequences repaired step by step, shrinking kept valid.
- Baselines of known differences (`--baseline`), for CI and for mutation testing on code with known bugs.
- Doubles with boundary values and per-field tolerances; exact doubles in Lean (`Smh.F64`).
- Maps, and recursive types (trees) bounded by depth or random, with subtree shrinking.
- Seven examples, `gate`, `dispatch`, `approvals`, `preview`, `ringbuffer`, `variance` and `tree`, plus end-to-end tests.

**Limits**
- **No static extraction from source.** An agent (or a person) reads the code and writes the model, guided by the skill; the harness then checks it. Nothing parses the code under test.
- **Shrinking is greedy.** It changes one thing at a time, so it can stop at an input that is small but not the smallest (for example when two fields must shrink together).
- **Sequences are replayed one at a time from a fresh state.** Concurrency and interleavings are not explored.
- **macOS and Linux only.** Commands are split with POSIX shell rules, mutation testing links directories and forks workers, and the examples call `python3`; none of this is set up for Windows.

## License

MIT; see [LICENSE](LICENSE).

## Running the tests

```bash
python3 -m unittest discover -s tests
```

Tests that need `node`, a C compiler, `patch`, `cargo` or Lean skip themselves when the tool is missing (`cargo` is also found in `~/.cargo/bin`). Set `SMH_CI=1` to make a missing tool an error instead (`SMH_CI_SKIP=lake,cargo` exempts Lean and Rust).

CI (`.github/workflows/ci.yml`) runs on every push to `main` and every pull request:

- the tests on Python 3.12 and 3.14 on Linux, 3.12 on macOS, and 3.9 (the oldest supported) in the `python:3.9` container, with Node, a C compiler and (except in the container) Rust required, then a package install and an example check;
- a Lean job that installs the toolchain from `lean/lean-toolchain`, builds the library and every example's model, fails if any proof is left as `sorry`, and runs the Lean tests.
