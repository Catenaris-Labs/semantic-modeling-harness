/-
State machines, and serving one as an smh subject.

The shared model describes the parts of a system as machines: a start state
and a step function. `serveMachine m observe` answers each input
`{"steps": [e₁, e₂, ...]}` by replaying the events through `m` from its start
state, answering `{"steps": [o₁, o₂, ...]}` with `oᵢ = observe sᵢ₋₁ eᵢ`, the
observation of each event in the state it arrived in. Pointed at recorded
runs of the real system (a config with `"cases"`), it checks the shared
machine against what the system did.
-/
import Smh.Protocol

open Lean

namespace Smh

/-- A state machine: where it starts and how one event moves it. -/
structure Machine (State Event : Type) where
  init : State
  step : State → Event → State

/-- The state after `events`, starting from `s`. -/
def Machine.runFrom {σ ε : Type} (m : Machine σ ε) (s : σ) (events : List ε) : σ :=
  events.foldl m.step s

/-- The state after `events`, starting from `init`. -/
def Machine.run {σ ε : Type} (m : Machine σ ε) (events : List ε) : σ :=
  m.runFrom m.init events

/-- The states a machine passes through can be reached by some event sequence. -/
def Machine.Reachable {σ ε : Type} (m : Machine σ ε) (s : σ) : Prop :=
  ∃ events, m.run events = s

/-- What is observed of each event, in the state it arrived in, replaying
`events` from `s`. -/
def Machine.replayFrom {σ ε β : Type} (m : Machine σ ε) (observe : σ → ε → β) : σ → List ε → List β
  | _, [] => []
  | s, e :: rest => observe s e :: m.replayFrom observe (m.step s e) rest

/-- What is observed of each event, replaying `events` from `init`. -/
def Machine.replay {σ ε β : Type} (m : Machine σ ε) (observe : σ → ε → β) (events : List ε) : List β :=
  m.replayFrom observe m.init events

theorem Machine.replayFrom_length {σ ε β : Type} (m : Machine σ ε) (observe : σ → ε → β) (s : σ)
    (events : List ε) : (m.replayFrom observe s events).length = events.length := by
  induction events generalizing s with
  | nil => rfl
  | cons e rest ih => simp [Machine.replayFrom, ih]

/-- The observation of event `i` is made in the state after the events before it. -/
theorem Machine.replayFrom_getElem {σ ε β : Type} (m : Machine σ ε) (observe : σ → ε → β) (s : σ)
    (events : List ε) (i : Nat) (h : i < events.length) :
    (m.replayFrom observe s events)[i]'(by rw [replayFrom_length]; exact h) =
      observe (m.runFrom s (events.take i)) events[i] := by
  induction events generalizing s i with
  | nil => simp at h
  | cons e rest ih =>
    cases i with
    | zero => rfl
    | succ i =>
      simp only [Machine.replayFrom, List.getElem_cons_succ, List.take_succ_cons]
      rw [ih]
      rfl

/-- A sequence of steps, as smh sends and compares them: `{"steps": [...]}`. -/
structure Steps (α : Type) where
  steps : List α

instance {α : Type} [FromJson α] : FromJson (Steps α) :=
  ⟨fun j => return ⟨← j.getObjValAs? (List α) "steps"⟩⟩

instance {α : Type} [ToJson α] : ToJson (Steps α) :=
  ⟨fun s => Json.mkObj [("steps", toJson s.steps)]⟩

/-- Serve `m` as an smh subject: each input's `steps` are replayed from the
start state, and the answer is what `observe` sees of each step. -/
def serveMachine {σ ε β : Type} [FromJson ε] [ToJson β] (m : Machine σ ε) (observe : σ → ε → β) : IO Unit :=
  serve (fun (input : Steps ε) => (⟨m.replay observe input.steps⟩ : Steps β))

end Smh
