/-
Semantic model of a bounded FIFO queue (capacity 3) and its precondition, in Lean.

`replay` is what `smh check` runs and what the theorems are about;
`precondition` decides which step sequences are valid.
-/
import Lean.Data.Json
import Smh

open Lean

namespace Queue

def capacity : Nat := 3

inductive Op where
  | push (x : Nat)
  | pop
  deriving DecidableEq, Repr

instance : FromJson Op where
  fromJson? j := do
    match ← j.getObjValAs? String "op" with
    | "push" => return .push (← j.getObjValAs? Nat "x")
    | "pop" => return .pop
    | other => throw s!"unknown op {other}"

structure Input where
  steps : List Op
  deriving FromJson

/-- One output per step: nothing for a push, the value for a pop. -/
def stepJson : Option Nat → Json
  | none => Json.mkObj []
  | some v => Json.mkObj [("value", toJson v)]

/-- Replay from an empty queue. A pop returns the oldest item. -/
def replay : List Nat → List Op → List (Option Nat)
  | _, [] => []
  | q, .push x :: rest => none :: replay (q ++ [x]) rest
  | [], .pop :: rest => none :: replay [] rest          -- forbidden by the precondition
  | v :: q, .pop :: rest => some v :: replay q rest

structure Output where
  steps : List (Option Nat)

instance : ToJson Output where
  toJson o := Json.mkObj [("steps", Json.arr (o.steps.map stepJson).toArray)]

def semantics (i : Input) : Output := ⟨replay [] i.steps⟩

/-- push needs room, pop needs an item. The state is the number of items. -/
def allowed (size : Nat) : Op → Option String
  | .push _ => if size < capacity then none else some "push on a full queue"
  | .pop => if size > 0 then none else some "pop on an empty queue"

def next (size : Nat) : Op → Nat
  | .push _ => size + 1
  | .pop => size - 1

def precondition (i : Input) : Option Smh.Invalid :=
  Smh.firstForbidden 0 allowed next i.steps

/-- Every step gets exactly one output. -/
theorem replay_length (q : List Nat) (steps : List Op) : (replay q steps).length = steps.length := by
  induction steps generalizing q with
  | nil => rfl
  | cons op rest ih =>
    cases op with
    | push x => simp [replay, ih]
    | pop => cases q <;> simp [replay, ih]

/-- First in, first out: two pushes then two pops return them in order. -/
theorem fifo (a b : Nat) : replay [] [.push a, .push b, .pop, .pop] = [none, none, some a, some b] := by
  simp [replay]

end Queue
