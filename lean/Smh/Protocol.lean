/-
Run a Lean semantic model as an smh subject.

The definitions you prove things about are the ones that run: `serve` only
wraps them in the line-by-line JSON protocol (docs/protocol.md).

  * `Smh.serve f`         compute mode: answer each input with `f input`.
  * `Smh.serveJudge j`    judge mode: `j input output` is none to accept,
                          or some reason to reject.
  * `Smh.serveSpec Spec`  judge mode for a decidable specification: accept
                          exactly when `Spec input output` holds.
  * `Smh.servePrecondition pre`  which inputs are valid: `pre input` is none,
                          or the reason it is not valid and, for a sequence of
                          steps, the first step that is not allowed.
-/
import Lean.Data.Json

open Lean

namespace Smh

private def field (msg : Json) (name : String) : Except String Json :=
  msg.getObjVal? name |>.mapError (fun _ => s!"the message has no \"{name}\" field: {msg.compress}")

private def decode (α : Type) [FromJson α] (what : String) (j : Json) : Except String α :=
  fromJson? j |>.mapError (fun e => s!"cannot read the {what} {j.compress}: {e}")

/-- Read one JSON message per line until end of input, write one answer per line. -/
partial def serveLines (handle : Json → Except String Json) : IO Unit := do
  let stdin ← IO.getStdin
  let stdout ← IO.getStdout
  let rec loop : IO Unit := do
    let line ← stdin.getLine
    if line.isEmpty then return
    if line.all Char.isWhitespace then loop else
    match Json.parse line >>= handle with
    | .ok answer =>
      stdout.putStrLn answer.compress
      loop
    | .error e => throw (IO.userError e)
  loop
  stdout.flush

/-- Compute mode: the semantic model is the function `f`. -/
def serve {α β : Type} [FromJson α] [ToJson β] (f : α → β) : IO Unit :=
  serveLines fun msg => do
    let id ← field msg "id"
    let input ← decode α "input" (← field msg "input")
    return Json.mkObj [("id", id), ("output", toJson (f input))]

/-- Judge mode. The implementation's output is decoded as `β`; an output that
does not decode, or an implementation error, is rejected with a reason. -/
def serveJudge {α β : Type} [FromJson α] [FromJson β] (judge : α → β → Option String) : IO Unit :=
  serveLines fun msg => do
    let id ← field msg "id"
    let input ← decode α "input" (← field msg "input")
    let verdict : Option String :=
      match msg.getObjVal? "output" with
      | .error _ => some s!"the implementation failed: {(msg.getObjValD "error").compress}"
      | .ok out =>
        match (fromJson? out : Except String β) with
        | .error e => some s!"the output does not fit the specification's type: {e}"
        | .ok o => judge input o
    return match verdict with
      | none => Json.mkObj [("id", id), ("verdict", "accept")]
      | some reason => Json.mkObj [("id", id), ("verdict", "reject"), ("reason", reason)]

/-- Judge mode for a decidable specification. `decide` returns true exactly
when `Spec input output` holds, so the judge needs no proof of its own. -/
def serveSpec {α β : Type} [FromJson α] [FromJson β]
    (Spec : α → β → Prop) [∀ a b, Decidable (Spec a b)] : IO Unit :=
  serveJudge fun (a : α) (b : β) =>
    if decide (Spec a b) then none else some "the output does not satisfy the specification"

/-- Why an input is not valid. `step` is the first step of the domain's
`"steps"` field that is not allowed; smh drops it and asks again. -/
structure Invalid where
  reason : String
  step : Option Nat := none

/-- The precondition: none for a valid input. -/
def servePrecondition {α : Type} [FromJson α] (pre : α → Option Invalid) : IO Unit :=
  serveLines fun msg => do
    let id ← field msg "id"
    let input ← decode α "input" (← field msg "input")
    return match pre input with
      | none => Json.mkObj [("id", id), ("valid", true)]
      | some inv => Json.mkObj ([("id", id), ("valid", false), ("reason", inv.reason)] ++
          match inv.step with
          | some k => [("step", toJson k)]
          | none => [])

/-- For a stateful precondition: run `steps` from `init`, and report the first
step `allowed` forbids in the state reached so far. -/
def firstForbidden {σ ω : Type} (init : σ) (allowed : σ → ω → Option String) (next : σ → ω → σ)
    (steps : List ω) : Option Invalid :=
  go init steps 0
where
  go (s : σ) : List ω → Nat → Option Invalid
    | [], _ => none
    | op :: rest, k =>
      match allowed s op with
      | some reason => some { reason, step := some k }
      | none => go (next s op) rest (k + 1)

end Smh
