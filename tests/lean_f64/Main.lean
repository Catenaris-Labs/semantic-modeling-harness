-- Echoes a double through Smh.F64, to test that it travels through JSON exactly.
import Smh
open Lean

structure Doubles where
  x : Smh.F64
  deriving FromJson, ToJson

def main : IO Unit := Smh.serve (fun (d : Doubles) => d)
