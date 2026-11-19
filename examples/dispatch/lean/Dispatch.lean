/-
Specification of the dispatcher, in Lean, used as a judge.

The specification says which answers are allowed, not how to pick one, so it
cannot be run to compute an answer. It is decidable, though, so `decide`
turns it into a judge: `smh check` sends each implementation's answer and
the judge accepts it exactly when `Spec` holds.
-/
import Lean.Data.Json

open Lean

namespace Dispatch

structure Input where
  busy : List Bool
  reserved : Option Nat
  deriving FromJson

structure Output where
  agent : Option Nat
  deriving FromJson

/-- Agent `k` exists, is not busy, and is not the reserved one. -/
def Free (i : Input) (k : Nat) : Prop :=
  i.busy[k]? = some false ∧ i.reserved ≠ some k

instance (i : Input) (k : Nat) : Decidable (Free i k) := by
  unfold Free; infer_instance

/-- The call goes to a free agent; it waits (no agent) only when none is free. -/
def Spec (i : Input) (o : Output) : Prop :=
  match o.agent with
  | some k => Free i k
  | none => ∀ k, k < i.busy.length → ¬ Free i k

instance (i : Input) (o : Output) : Decidable (Spec i o) := by
  unfold Spec; split <;> infer_instance

/-- The reserved agent never gets the call. -/
theorem reserved_never_picked (i : Input) (o : Output) (k : Nat)
    (hs : Spec i o) (ha : o.agent = some k) : i.reserved ≠ some k := by
  simp only [Spec, ha] at hs
  exact hs.2

/-- A busy agent never gets the call. -/
theorem busy_never_picked (i : Input) (o : Output) (k : Nat)
    (hs : Spec i o) (ha : o.agent = some k) : i.busy[k]? = some false := by
  simp only [Spec, ha] at hs
  exact hs.1

end Dispatch
