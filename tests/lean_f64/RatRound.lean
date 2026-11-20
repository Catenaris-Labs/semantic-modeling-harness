-- Rounds num * 2^shift / den to a double with Smh.ratToFloat, to test it
-- against Python's correctly rounded float(Fraction(...)).
import Smh
open Lean

structure In where
  num : Int
  den : Nat
  shift : Int
  deriving FromJson

structure Out where
  x : Smh.F64
  back : Bool      -- floatToRat gives back the rational when it is a double
  deriving ToJson

def round (i : In) : Out :=
  let q : Rat :=
    if i.shift ≥ 0 then mkRat (i.num * 2 ^ i.shift.toNat) i.den
    else mkRat i.num (i.den * 2 ^ (-i.shift).toNat)
  let x := Smh.ratToFloat q
  ⟨⟨x⟩, x.isInf || Smh.floatToRat (Smh.ratToFloat (Smh.floatToRat x)) == Smh.floatToRat x⟩

def main : IO Unit := Smh.serve round
