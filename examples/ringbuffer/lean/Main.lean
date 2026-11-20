import Queue
import Smh

def main (args : List String) : IO Unit :=
  match args with
  | [] => Smh.serve Queue.semantics
  | ["precondition"] => Smh.servePrecondition Queue.precondition
  | _ => throw (IO.userError "usage: queue [precondition]")
