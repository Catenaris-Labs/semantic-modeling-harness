/-
Run a Lean semantic model as an smh subject.

The definitions you prove things about are the ones that run: `serve` only
wraps them in the line-by-line JSON protocol (docs/protocol.md).

  * `Smh.serve f`         compute mode: answer each input with `f input`.
  * `Smh.serveJudge j`    judge mode: `j input output` is none to accept,
                          or some reason to reject.
  * `Smh.serveSpec Spec`  judge mode for a decidable specification: accept
                          exactly when `Spec input output` holds.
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

end Smh
