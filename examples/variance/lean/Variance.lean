/-
Semantic model of the population variance of a list of doubles, in Lean.

The doubles are read exactly (`Smh.F64`), turned into the rationals they stand
for, and the variance is computed exactly on those. Only the final answer is
rounded back to a double, so the model is a specification, not another
floating-point algorithm. Implementations are compared with a relative
tolerance (domain.json).
-/
import Lean.Data.Json
import Smh

open Lean

namespace Variance

structure Input where
  xs : List Smh.F64
  deriving FromJson

structure Output where
  variance : Smh.F64
  deriving ToJson

/-- The exact rational value of a double, and the nearest double to a
rational (rounded once): from the Smh library. -/
def toRat (x : Float) : Rat := Smh.floatToRat x
def ofRat (r : Rat) : Float := Smh.ratToFloat r

def sum (xs : List Rat) : Rat := xs.foldl (· + ·) 0

def mean (xs : List Rat) : Rat := sum xs / xs.length

/-- R1: the mean of the squared deviations from the mean, exactly. -/
def variance (xs : List Rat) : Rat :=
  let m := mean xs
  sum (xs.map fun x => (x - m) * (x - m)) / xs.length

/-- R2: an empty list has no variance. -/
def semantics (i : Input) : Except String Output :=
  match i.xs with
  | [] => .error "variance of an empty list"
  | xs => .ok ⟨ofRat (variance (xs.map fun x => toRat x.val))⟩

theorem empty_is_an_error : semantics ⟨[]⟩ = .error "variance of an empty list" := rfl

theorem nonempty_has_a_variance (x : Smh.F64) (xs : List Smh.F64) :
    ∃ o, semantics ⟨x :: xs⟩ = .ok o := ⟨_, rfl⟩

end Variance
