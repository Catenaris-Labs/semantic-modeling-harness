/-
Tie a unit's model to the shared model.

A unit's model is a view of part of the shared model. A refinement says how:
it projects the shared state onto the unit's state and each shared event onto
the unit's event (or onto nothing, for events the unit does not see), and
proves that the two machines agree step by step. From that one proof:

  * `Refinement.run`        replaying any shared event sequence and projecting
                            gives the unit's replay of the projected events;
  * `Refinement.invariant`  a property the unit proves of all its states holds
                            of the projection of every shared state;
  * `Refinement.trans`      refinements compose: unit → part → system.

`FnRefinement` is the same for a unit that is a function: the unit's function
is the shared one, read through an input and an output map.

`smh model status` lists, per unit, the refinements it declares (a definition
whose type is `Smh.Refinement ...` or `Smh.FnRefinement ...`), and with
`--check` builds the unit and reports any of them that rest on `sorry`.
-/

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

/-- `unit` is a view of `sys`: projecting the shared state after an event
gives the unit's state after the projected event; an event the unit does not
see (`event e = none`) leaves its view unchanged. -/
structure Refinement {S E s e : Type} (sys : Machine S E) (unit : Machine s e) where
  state : S → s
  event : E → Option e
  init : state sys.init = unit.init
  step : ∀ x ev, state (sys.step x ev) =
    match event ev with
    | some u => unit.step (state x) u
    | none => state x

namespace Refinement

variable {S E s e : Type} {sys : Machine S E} {unit : Machine s e}

theorem runFrom (r : Refinement sys unit) (events : List E) (x : S) :
    r.state (sys.runFrom x events) = unit.runFrom (r.state x) (events.filterMap r.event) := by
  induction events generalizing x with
  | nil => rfl
  | cons ev rest ih =>
    have h := r.step x ev
    simp only [Machine.runFrom, List.foldl_cons, List.filterMap_cons] at ih ⊢
    rw [ih]
    cases hev : r.event ev with
    | none => simp only [hev] at h; rw [h]
    | some u => simp only [hev] at h; rw [h]; rfl

/-- Replaying shared events and projecting is replaying the projected events. -/
theorem run (r : Refinement sys unit) (events : List E) :
    r.state (sys.run events) = unit.run (events.filterMap r.event) := by
  simp only [Machine.run]
  rw [runFrom, r.init]

/-- Every reachable shared state projects onto a reachable unit state. -/
theorem reachable (r : Refinement sys unit) {x : S} (hx : sys.Reachable x) :
    unit.Reachable (r.state x) := by
  obtain ⟨events, rfl⟩ := hx
  exact ⟨events.filterMap r.event, (r.run events).symm⟩

/-- What the unit proves of its reachable states holds of the projection of
every reachable shared state. -/
theorem invariant (r : Refinement sys unit) (P : s → Prop)
    (hP : ∀ u, unit.Reachable u → P u) {x : S} (hx : sys.Reachable x) : P (r.state x) :=
  hP _ (r.reachable hx)

/-- Refinements compose: a view of a view is a view. -/
def trans {M m : Type} {mid : Machine M m} (outer : Refinement sys mid) (inner : Refinement mid unit) :
    Refinement sys unit where
  state x := inner.state (outer.state x)
  event ev := (outer.event ev).bind inner.event
  init := by rw [outer.init, inner.init]
  step x ev := by
    have h := outer.step x ev
    cases hev : outer.event ev with
    | none => simp only [hev] at h; simp only [h, Option.bind]
    | some u =>
      simp only [hev] at h
      have h' := inner.step (outer.state x) u
      simp only [h, Option.bind]
      exact h'

end Refinement

/-- A unit that is a function, as a view of a shared function: the unit's
answer is the shared answer for the mapped input, read through `output`. -/
structure FnRefinement {X Y A B : Type} (shared : X → Y) (unit : A → B) where
  input : A → X
  output : Y → B
  agrees : ∀ a, unit a = output (shared (input a))

end Smh
