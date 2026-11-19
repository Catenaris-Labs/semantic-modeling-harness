# semantic-modeling-harness

English | [中文](README.zh-CN.md)

A tool that checks whether a semantic model and the real code agree. The code under test can be written in any language.

Here a "semantic model" means a formal description written from the code, not a machine-learning model.

The repository name and the command name `smh` are both provisional.

## The problem

Formal proofs about code usually start with semantic modeling: you write the code's logic down as a semantic model, then prove that the model has the properties you care about. What gets proved is the model, not the code. If the model and the code disagree, the proof says nothing about the code.

This tool covers the step in between. It gives the same inputs to the semantic model and to the real code and compares the results. Every input where they disagree is listed, and each one is a concrete counterexample.

## Why it is not tied to a language

The tool talks to everything it checks in a single format: one JSON object per line.

```
harness → subject   {"id": 7, "input": {...}}
subject → harness   {"id": 7, "output": {...}}
```

Anything that can read a line of JSON and write a line of JSON can be plugged in. The semantic model and the implementations in every language are connected the same way, and the tool never needs to know what language is on the other side. See [docs/protocol.md](docs/protocol.md) (currently in Chinese).

`examples/gate` contains the same permission gate written three times, in Python, JavaScript and C, all checked against one semantic model.

## Quick start

Requires Python 3.9 or later, with no third-party dependencies. The examples also use `node` and `cc`.

```bash
python3 -m smh check examples/gate/smh.json
```

Output:

```
ok        python: agrees with the semantic model on all 126 cases
ok        javascript: agrees with the semantic model on all 126 cases
ok        c: agrees with the semantic model on all 126 cases
```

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

Exit codes: `0` everything agrees, `1` something disagrees, `2` the tool itself failed (for example, a subject could not be started).

## Commands

| Command | What it does |
|---|---|
| `smh count <domain>` | How many cases the input domain has. |
| `smh enumerate <domain>` | Print every case, one per line. |
| `smh check <config>` | Check each implementation against the semantic model and/or the judge, and report disagreements. |
| `smh trace pin\|check <file> --root <dir>` | Record, or check for changes in, the source spans a semantic model was written from. |

`check` and `enumerate` both accept `--sample N --seed S`: when the domain is too large, check only N cases. The same seed always picks the same cases.

## Using it on your own project

You need three things:

1. **An input domain** (`domain.json`): which values each input field can take, and which output fields to compare. Supported types are `bool`, `enum`, `int` (a closed range), `optional`, `list` (with a maximum length) and `record`.
2. **A semantic model**: a command that reads inputs and writes outputs in the format above. It can be an executable exported from a Lean semantic model, or a reference version written in another language to start with. If an input has more than one correct answer, use a **judge** instead of it, or alongside it (see the next section).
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

Commands run in the directory that contains the config file.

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

## Tracking source changes

A semantic model is written from one version of the source. When the source changes, the model may be out of date. `trace.json` records which lines of which file each semantic model definition corresponds to:

```json
[{"semantics": "runs", "source": {"path": "impl_c/gate.c", "lines": [8, 20]}}]
```

```bash
python3 -m smh trace pin   examples/gate/trace.json --root examples/gate   # record a hash of those lines
python3 -m smh trace check examples/gate/trace.json --root examples/gate   # later, check whether they changed
```

Only file paths, line numbers and text hashes are used, so this works for any language.

## What exists and what does not

**What exists**
- Enumeration and sampling of input domains.
- Checking implementations against a semantic model (compute mode), with counterexample reports.
- Checking implementation answers with a judge (judge mode), with reasons for each rejection.
- Tracking source spans and detecting changes.
- Two examples, `gate` (one gate in three languages) and `dispatch` (judge mode), plus end-to-end tests.

**What does not exist yet**
- **Extracting structure from source automatically.** Semantic models are written by hand for now.
- **Exporting an executable reference version directly from a Lean semantic model.** The semantic models in the examples are reference versions written in Python.
- **Stateful scenarios.** Each input is one independent call; sequences such as "do A, then B" cannot be checked yet.
- **Infinite input domains.** Only finite, enumerable inputs are supported.

## Running the tests

```bash
python3 -m unittest discover -s tests
```
