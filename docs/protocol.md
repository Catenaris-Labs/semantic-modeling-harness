# Protocol

English | [中文](protocol.zh-CN.md)

smh treats the semantic model, the judge, the precondition and every implementation as a *subject*: a command it can start. They are all connected the same way; only what the judge and the precondition exchange differs (see their sections).

## Format

One JSON object per line, UTF-8, in both directions.

smh writes its lines with every non-ASCII character escaped (`"\u00e9"`, `"\u2028"`), so readers that also end lines at U+2028 or U+2029, such as Node's `readline`, see one object per line. Subjects may answer with raw UTF-8; only `\n` (or `\r\n`) ends an answer line.

**smh writes to the subject's standard input:**

```json
{"id": 7, "input": {"decision": "ask", "approval": "granted", "hasAgent": true, "guards": [false]}}
```

- `id`: the number of this case, an integer.
- `input`: the inputs, with fields as `domain.json` defines them.

**The subject writes to its standard output:**

```json
{"id": 7, "output": {"runs": true}}
```

- `id`: as received.
- `output`: what was observed. Only the fields listed in the domain's `observe` are compared; others may be included to help with debugging.

When the code under test fails on this input, the line is instead:

```json
{"id": 7, "error": "what happened"}
```

## Rules

- Every case gets exactly one answer, with the integer `id` it was sent. A missing answer, a repeated one, or an answer for an `id` that was never sent makes smh stop with an error (exit 2); it is never a pass.
- `output` must be a JSON object, and the output must be UTF-8; otherwise smh stops with an error (exit 2).
- Answers may come in any order.
- The process must exit 0. Otherwise smh reports an error with the last 20 lines of standard error, and finds the case that crashes it by running halves of the cases again until one is left. If neither half crashes on its own, the cases affect each other, usually because the subject keeps state between cases.
- If a run takes longer than the time limit (600 seconds by default; `"timeout"` in the config or `--timeout`), smh reports an error naming how many cases were answered and the first one that was not. For a subject that answers in order, that is usually the one it is stuck on.
- Standard error may contain anything; smh does not parse it.
- All the inputs of a run are written at once, then standard input is closed. The subject can exit when it reaches the end.
- The same subject may be started many times: cases are sent in batches (50,000 by default, `--batch`), and shrinking and mutation testing run it again. It must not rely on running once, or keep state between runs.
- Several copies may run at once: a run of 500 cases or more is split into contiguous parts, each sent to its own copy (up to 8 by default, fewer on machines with fewer CPUs; `"jobs"` in the config or `--jobs`, and 1 runs one copy at a time). Copies must not share files, ports or other state.

## Comparing outputs

Outputs are compared as JSON values, without any one language's loose equality:

- `true` differs from `1`, `false` from `0`.
- Numbers compare by value: `1` equals `1.0`; two `NaN`s are equal; a non-finite double equals its string form (`"NaN"`, `"Infinity"`, `"-Infinity"`).
- The domain file can give a field a tolerance: `"tolerance": {"variance": {"rel": 1e-9, "abs": 1e-12}}` (a single number is an absolute tolerance). Numbers in that field, also inside its lists and objects, need only be that close.
- `-0.0` equals `0` unless the field is listed in the domain's `"signedZero": ["field"]`; then the sign of zero counts, at any depth of the field.
- A missing `observe` field differs from one written as `null`.

## Comparing errors

An `error` on one side and an `output` on the other disagree. Two `error`s agree. So the semantic model can answer `error` to say that the code should fail on this input.

With `"compareErrors": true` in the domain file, two `error`s agree only when their texts are equal. Use it when the specification names the error (`ValueError`, not `OverflowError`): have the probes and the model write the error's class or kind, not a message.

## Judge

A judge is for inputs with more than one correct answer. smh runs the implementation first, then sends the judge one line per case with the implementation's answer:

```json
{"id": 7, "input": {"busy": [false, false], "reserved": 0}, "output": {"agent": 0, "queued": false}}
```

When the implementation reported an `error` for the input, the line carries `error` instead of `output`:

```json
{"id": 7, "input": {...}, "error": "the error the implementation reported"}
```

The judge answers each line with a verdict:

```json
{"id": 7, "verdict": "accept"}
{"id": 7, "verdict": "reject", "reason": "agent 0 is not free (free agents: [1])"}
```

- `verdict` is `accept` or `reject`; anything else makes smh stop with an error (exit 2).
- `reason` is optional, but it appears in the report and makes debugging much easier.
- Whether an implementation error is acceptable is the judge's decision: accept it if the specification allows the failure, reject it otherwise.
- The judge sees the implementation's whole `output`, not only the `observe` fields.
- The rules above apply too: one answer per line, any order, exit 0.

A judge that answers `error` instead of a `verdict` also makes smh stop with an error: a judge failing is not the implementation breaking the rules.

## Writing a probe

The part of a subject that translates is the *probe*. It does three things: read a line, call the real code, write a line. Keep logic out of it.

Three common shapes, all in `examples/gate`:

- **Calling in the same language.** The probe imports the code under test and calls it: `impl_js/probe.js`.
- **Calling through a shared library.** For compiled code such as C, build a shared library and call it from a probe in another language: `impl_c/probe.py`, with all the logic in `gate.c`.
- **The code speaks the protocol itself:** `impl_python.py`.

When the code under test depends on its environment (policy plugins, an approval service, the clock), the probe replaces those dependencies with fixed answers taken from `input`, so the same input always gives the same result.

## Stateful subjects

To check sequences of operations, put a list of operations in the input (see the `union` type below), and answer with one entry per step:

```json
{"id": 3, "input": {"steps": [{"op": "grant", "tool": "read"}, {"op": "call", "tool": "read"}]}}
{"id": 3, "output": {"steps": [{}, {"runs": true}]}}
```

- Replay every case from a **fresh state**. A case's result must not depend on the cases before it, or the same input gives different results and counterexamples cannot be reproduced.
- Give every step an entry, `{}` for steps with nothing to observe. Then smh can name the first step that went wrong, e.g. `differs at steps[3].runs`.

## Precondition

A config can name a `"precondition"` command that says which inputs are valid. It is a subject too, connected the same way:

```json
{"id": 7, "input": {"items": [1, 2], "index": 5}}
{"id": 7, "valid": false, "reason": "index out of range"}
```

- A valid input gets `{"id": 7, "valid": true}`. `valid` must be `true` or `false`; anything else makes smh stop with an error (exit 2).
- Invalid inputs go to no implementation. A finite domain keeps the valid cases with their ids; an infinite one is generated until enough cases are valid, numbered 0 to N-1.
- When the domain names its sequence field (`"steps": "field"`), the answer can carry `"step": k`: step k (from 0) is not allowed. smh drops that step and asks again until the sequence is valid. Repaired inputs that equal one already kept are dropped.
- A precondition that accepts nothing is an error. With fewer than 10% valid inputs, smh suggests reshaping the domain.
- Shrinking only proposes inputs the precondition accepts.
- A check starts with one line of statistics: inputs asked about, kept, repaired, repaired into duplicates, invalid, and the most common reason. The report has them in `run.preconditionStats`.

## Input domain

Each field of `domain.json` is an object with one key:

| Spec | Values |
|---|---|
| `{"bool": true}` | `false`, `true` |
| `{"enum": ["a", "b"]}` | the listed values |
| `{"int": [0, 3]}` | integers 0 to 3 inclusive; `null` for no bound. The form `{"int": {"min": 0, "max": null, "edges": [3652059]}}` also mixes the listed values and their neighbors into random cases; `"spread": "digits"` draws random values evenly by digit count, and makes the field random-only |
| `{"optional": T}` | `null`, or any value of T |
| `{"list": {"of": T, "maxLen": 2}}` | lists of values of T; `minLen` optional; no `maxLen` means unbounded length |
| `{"string": {"alphabet": "ab", "maxLen": 3}}` | strings; `minLen` optional. Without `alphabet`, common characters plus boundary characters; without `maxLen`, unbounded length. `"surrogates": true` adds the lone UTF-16 surrogates U+D800 and U+DFFF (JSON carries them as `"\ud800"`; Python cannot write them as UTF-8, JavaScript can hold them, Lean and Rust strings cannot) |
| `{"float": {"min": a, "max": b, "special": false, "edges": [1e21]}}` | doubles, random only (infinite), mixed with boundary values: ±0, subnormals, the largest double, 2^53, 0.1, ..., and the values listed in `edges`. For `min` and `max`, -0.0 counts as below 0.0, so `"min": 0` leaves it out. With `"special": true` also NaN and ±∞, sent as the strings `"NaN"`, `"Infinity"`, `"-Infinity"` (JSON has no such values; Python's `float()`, JavaScript's `Number()` and Lean read them) |
| `{"record": {"x": T1, "y": T2}}` | every combination of the fields' values |
| `{"map": {"keys": K, "values": V, "minLen": a, "maxLen": b}}` | JSON objects with distinct keys; K must be a `string` type or an `enum` of strings. Finite when K, V and `maxLen` are; shrinks by dropping entries and shrinking values |
| `{"ref": "Tree", "maxDepth": 3}` | a value of the named type `Tree`, defined under `"types"` at the top of the domain file; definitions may refer to themselves (`{"ref": "Tree"}` inside), for trees and other recursive data. Each reference crossed uses one level of `maxDepth`; out of depth, a union case needing it is left out (a tree becomes a leaf) and a list or map of it is empty. With `maxDepth` it is finite when its leaves are; without, values are random and grow deeper with the case size. Shrinking also tries replacing a node by one of its subtrees |
| `{"union": {"tag": "op", "cases": {"push": {"x": T}, "pop": {}}}}` | `{"op": "push", "x": ...}` or `{"op": "pop"}`; `tag` defaults to `"tag"`. With `"encoding": "external"`, `{"push": {"x": ...}}` and `"pop"`, the format of Lean's `deriving FromJson`. `"weights": {"pop": 0.2}` only changes how often each case is drawn in random cases |

**Finite domains**: every field has finitely many values (a `string` needs both `alphabet` and `maxLen`). They can be enumerated in full, and case n is always the same input. `smh count` gives the number.

**Infinite domains**: one unbounded field makes the whole domain infinite. So does a size beyond 10^100, as deep recursive types reach. `smh count` prints `infinite`, and `check` generates random cases from a seed (1000 by default), numbered 0 to N-1 and all distinct (a repeat is drawn again). Strings and lists grow from short to long, up to about 30; now and then a string takes one of the lengths where buffers often end (255–257, 1023–1024, 4095–4097, 65535–65536), when its bounds allow. Random values are mixed with boundary values:

- integers: 0, ±1, ±2, and 2^7, 2^8, 2^15, 2^16, 2^31, 2^32, 2^53, 2^63, 2^64 and their neighbors, where in range;
- characters: space, newline, tab, NUL, double quote, backslash, `é`, `e` with a combining accent, a zero-width space, `中`, `😀`.

When random cases disagree, smh shrinks the counterexample: it tries smaller inputs from the same domain and keeps any that still fail the same way. Shrinking starts the same subject many times, once per round, so subjects should have no side effects and give the same result every time.

`observe` lists the output fields compared with the semantic model. With only a judge and no semantic model, it may be left out. With a semantic model and no `observe`, smh stops with an error instead of passing on nothing compared.
