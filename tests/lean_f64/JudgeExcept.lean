-- A judge whose specification says when the code must fail: negative x must
-- fail; otherwise y = 2 * x and s comes back unchanged. Tests
-- Smh.serveJudgeExcept, and strings with U+2028 and non-BMP characters.
import Smh
open Lean

structure In where
  x : Int
  s : String
  deriving FromJson

structure Out where
  y : Int
  s : String
  deriving FromJson

def judge (i : In) : Except String Out → Option String
  | .error e => if i.x < 0 then none else some s!"failed on a valid input: {e}"
  | .ok o =>
    if i.x < 0 then some "must fail for negative x"
    else if o.y ≠ 2 * i.x then some s!"y should be {2 * i.x}"
    else if o.s ≠ i.s then some s!"s changed: {(toJson o.s).compress}"
    else none

def main : IO Unit := Smh.serveJudgeExcept judge
