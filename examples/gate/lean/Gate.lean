/-
Semantic model of the permission gate, in Lean.

`runs` is both what the theorems below are about and what `smh check`
executes (see Main.lean), so the checked behavior is the proved behavior.
-/
import Lean.Data.Json

open Lean

namespace Gate

inductive Decision where
  | allow | deny | ask
  deriving DecidableEq, Repr

inductive Approval where
  | granted | rejected
  deriving DecidableEq, Repr

instance : FromJson Decision where
  fromJson?
    | "allow" => .ok .allow
    | "deny" => .ok .deny
    | "ask" => .ok .ask
    | j => .error s!"not a decision: {j.compress}"

instance : FromJson Approval where
  fromJson?
    | "granted" => .ok .granted
    | "rejected" => .ok .rejected
    | j => .error s!"not an approval: {j.compress}"

structure Input where
  decision : Decision
  approval : Option Approval
  hasAgent : Bool
  guards : List Bool
  deriving FromJson

structure Output where
  runs : Bool
  deriving ToJson

/-- An "ask" becomes "allow" only with an agent and a granted approval. -/
def resolve (i : Input) : Decision :=
  match i.decision with
  | .ask => if i.approval = some .granted ∧ i.hasAgent = true then .allow else .deny
  | d => d

/-- The call runs when the resolved decision is "allow" and no guard says no. -/
def runs (i : Input) : Bool :=
  resolve i = .allow && !i.guards.any id

def semantics (i : Input) : Output := ⟨runs i⟩

/-- A guard that says no stops the call, even after approval. -/
theorem guard_blocks (i : Input) (h : true ∈ i.guards) : runs i = false := by
  have : i.guards.any id = true := List.any_eq_true.mpr ⟨true, h, rfl⟩
  simp [runs, this]

/-- "deny" never runs. -/
theorem deny_never_runs (i : Input) (h : i.decision = .deny) : runs i = false := by
  simp [runs, resolve, h]

/-- Without an agent, "ask" never runs. -/
theorem ask_needs_agent (i : Input) (h : i.decision = .ask) (hn : i.hasAgent = false) :
    runs i = false := by
  simp [runs, resolve, h, hn]

end Gate
