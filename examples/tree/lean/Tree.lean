/-
Semantic model of a binary tree summary, in Lean.

The domain's recursive `Tree` type uses "encoding": "external", which is the
JSON `deriving FromJson` reads for this inductive: "leaf" and
{"node": {"value": 1, "left": ..., "right": ...}}.
-/
import Lean.Data.Json
import Smh

open Lean

namespace TreeModel

inductive Tree where
  | leaf
  | node (value : Nat) (left right : Tree)
  deriving FromJson, Repr

structure Input where
  tree : Tree
  deriving FromJson

structure Output where
  size : Nat
  height : Nat
  inorder : List Nat
  deriving ToJson

def size : Tree → Nat
  | .leaf => 0
  | .node _ l r => size l + 1 + size r

def height : Tree → Nat
  | .leaf => 0
  | .node _ l r => 1 + max (height l) (height r)

def inorder : Tree → List Nat
  | .leaf => []
  | .node v l r => inorder l ++ [v] ++ inorder r

def semantics (i : Input) : Output := ⟨size i.tree, height i.tree, inorder i.tree⟩

/-- The in-order list has one value per node. -/
theorem inorder_length (t : Tree) : (inorder t).length = size t := by
  induction t with
  | leaf => rfl
  | node v l r ihl ihr => simp [inorder, size, ihl, ihr]; omega

/-- A tree is never taller than it has nodes. -/
theorem height_le_size (t : Tree) : height t ≤ size t := by
  induction t with
  | leaf => simp [height, size]
  | node v l r ihl ihr => simp only [height, size]; omega

end TreeModel
