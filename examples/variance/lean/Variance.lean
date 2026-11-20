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

/-- The exact rational value of a finite double, from its bits. -/
def toRat (x : Float) : Rat :=
  let bits := x.toBits.toNat
  let negative := bits >>> 63 == 1
  let expField := (bits >>> 52) % 2048
  let frac := bits % 2 ^ 52
  let (m, e) : Nat × Int :=
    if expField == 0 then (frac, -1074) else (frac + 2 ^ 52, (expField : Int) - 1075)
  let r : Rat := if e ≥ 0 then ((m * 2 ^ e.toNat : Nat) : Rat) else mkRat m (2 ^ (-e).toNat)
  if negative then -r else r

/-- A double close to a rational: about 64 significant bits are kept before
the one rounding to a double, so the result is within an ulp or so. -/
def ofRat (r : Rat) : Float :=
  if r.num == 0 then 0 else
    let n := r.num.natAbs
    let d := r.den
    let s : Int := 64 - ((Nat.log2 n : Int) - (Nat.log2 d : Int))
    let q : Nat := if s ≥ 0 then (n * 2 ^ s.toNat) / d else n / (d * 2 ^ (-s).toNat)
    let v := Float.scaleB (Float.ofNat q) (-s)
    if r.num < 0 then -v else v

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
