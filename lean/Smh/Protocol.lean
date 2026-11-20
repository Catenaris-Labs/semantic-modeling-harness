/-
Run a Lean semantic model as an smh subject.

The definitions you prove things about are the ones that run: `serve` only
wraps them in the line-by-line JSON protocol (docs/protocol.md).

  * `Smh.serve f`         compute mode: answer each input with `f input`.
  * `Smh.serveExcept f`   compute mode where `f input` may be a specified error.
  * `Smh.serveJudge j`    judge mode: `j input output` is none to accept,
                          or some reason to reject.
  * `Smh.serveSpec Spec`  judge mode for a decidable specification: accept
                          exactly when `Spec input output` holds.
  * `Smh.F64`             a double that travels through JSON exactly.
  * `Smh.servePrecondition pre`  which inputs are valid: `pre input` is none,
                          or the reason it is not valid and, for a sequence of
                          steps, the first step that is not allowed.
-/
import Lean.Data.Json

open Lean

namespace Smh

private def field (msg : Json) (name : String) : Except String Json :=
  msg.getObjVal? name |>.mapError (fun _ => s!"the message has no \"{name}\" field: {msg.compress}")

private def decode (α : Type) [FromJson α] (what : String) (j : Json) : Except String α :=
  fromJson? j |>.mapError (fun e => s!"cannot read the {what} {j.compress}: {e}")

/-- Read one JSON message per line until end of input, write one answer per line. -/
partial def serveLines (handle : Json → Except String Json) : IO Unit := do
  let stdin ← IO.getStdin
  let stdout ← IO.getStdout
  let rec loop : IO Unit := do
    let line ← stdin.getLine
    if line.isEmpty then return
    if line.all Char.isWhitespace then loop else
    match Json.parse line >>= handle with
    | .ok answer =>
      stdout.putStrLn answer.compress
      loop
    | .error e => throw (IO.userError e)
  loop
  stdout.flush

/-- Compute mode: the semantic model is the function `f`. -/
def serve {α β : Type} [FromJson α] [ToJson β] (f : α → β) : IO Unit :=
  serveLines fun msg => do
    let id ← field msg "id"
    let input ← decode α "input" (← field msg "input")
    return Json.mkObj [("id", id), ("output", toJson (f input))]

/-- Compute mode for a model with specified failures: `f input` is `.error msg`
when the specification says the code fails on that input. -/
def serveExcept {α β : Type} [FromJson α] [ToJson β] (f : α → Except String β) : IO Unit :=
  serveLines fun msg => do
    let id ← field msg "id"
    let input ← decode α "input" (← field msg "input")
    return match f input with
      | .ok out => Json.mkObj [("id", id), ("output", toJson out)]
      | .error e => Json.mkObj [("id", id), ("error", e)]

/-- Judge mode where the specification also says when the code must fail.
The judge sees `.ok output`, or `.error msg` with the implementation's error
message, and returns none to accept or a reason to reject. An output that does
not decode as `β` is rejected with a reason before the judge is called. -/
def serveJudgeExcept {α β : Type} [FromJson α] [FromJson β]
    (judge : α → Except String β → Option String) : IO Unit :=
  serveLines fun msg => do
    let id ← field msg "id"
    let input ← decode α "input" (← field msg "input")
    let verdict : Option String :=
      match msg.getObjVal? "output" with
      | .error _ =>
        let err := match msg.getObjValD "error" with
          | .str s => s
          | j => j.compress
        judge input (.error err)
      | .ok out =>
        match (fromJson? out : Except String β) with
        | .error e => some s!"the output does not fit the specification's type: {e}"
        | .ok o => judge input (.ok o)
    return match verdict with
      | none => Json.mkObj [("id", id), ("verdict", "accept")]
      | some reason => Json.mkObj [("id", id), ("verdict", "reject"), ("reason", reason)]

/-- Judge mode. The implementation's output is decoded as `β`; an output that
does not decode, or an implementation error, is rejected with a reason. Use
`serveJudgeExcept` when some inputs must make the code fail. -/
def serveJudge {α β : Type} [FromJson α] [FromJson β] (judge : α → β → Option String) : IO Unit :=
  serveJudgeExcept fun a r =>
    match r with
    | .ok b => judge a b
    | .error e => some s!"the implementation failed: {e}"

/-- Judge mode for a decidable specification. `decide` returns true exactly
when `Spec input output` holds, so the judge needs no proof of its own. -/
def serveSpec {α β : Type} [FromJson α] [FromJson β]
    (Spec : α → β → Prop) [∀ a b, Decidable (Spec a b)] : IO Unit :=
  serveJudge fun (a : α) (b : β) =>
    if decide (Spec a b) then none else some "the output does not satisfy the specification"

/-- Why an input is not valid. `step` is the first step of the domain's
`"steps"` field that is not allowed; smh drops it and asks again. -/
structure Invalid where
  reason : String
  step : Option Nat := none

/-- The precondition: none for a valid input. -/
def servePrecondition {α : Type} [FromJson α] (pre : α → Option Invalid) : IO Unit :=
  serveLines fun msg => do
    let id ← field msg "id"
    let input ← decode α "input" (← field msg "input")
    return match pre input with
      | none => Json.mkObj [("id", id), ("valid", true)]
      | some inv => Json.mkObj ([("id", id), ("valid", false), ("reason", inv.reason)] ++
          match inv.step with
          | some k => [("step", toJson k)]
          | none => [])

/-- For a stateful precondition: run `steps` from `init`, and report the first
step `allowed` forbids in the state reached so far. -/
def firstForbidden {σ ω : Type} (init : σ) (allowed : σ → ω → Option String) (next : σ → ω → σ)
    (steps : List ω) : Option Invalid :=
  go init steps 0
where
  go (s : σ) : List ω → Nat → Option Invalid
    | [], _ => none
    | op :: rest, k =>
      match allowed s op with
      | some reason => some { reason, step := some k }
      | none => go (next s op) rest (k + 1)

/-! Doubles that travel through JSON exactly.

Lean's own `ToJson Float` rounds to a few digits (0.30000000000000004 comes
out as 0.3, 5e-324 as 0), so a model computing with `Float` would differ from
any implementation. `Smh.F64` writes the exact value instead: every finite
double is m · 2^e, which is a finite decimal. Reading uses Lean's own
parser, which is exact. NaN and the infinities travel as the strings "NaN",
"Infinity" and "-Infinity". The sign of -0.0 is lost (it is written as 0).
-/

/-- The exact decimal of a finite double, from its bits. -/
def floatToJson (x : Float) : Json :=
  if x.isNaN then "NaN"
  else if x.isInf then (if x > 0 then "Infinity" else "-Infinity")
  else
    let bits := x.toBits.toNat
    let negative := bits >>> 63 == 1
    let expField := (bits >>> 52) % 2048
    let frac := bits % 2 ^ 52
    -- value = m * 2^e
    let (m, e) : Nat × Int :=
      if expField == 0 then (frac, -1074) else (frac + 2 ^ 52, (expField : Int) - 1075)
    let signed (n : Nat) : Int := if negative then -(n : Int) else n
    -- Lean prints a zero mantissa with an exponent as "0.e-k", which is not JSON.
    if m == 0 then Json.num ⟨0, 0⟩
    else if e ≥ 0 then
      Json.num ⟨signed (m * 2 ^ e.toNat), 0⟩
    else
      -- m * 2^-k = m * 5^k / 10^k
      let k := (-e).toNat
      Json.num ⟨signed (m * 5 ^ k), k⟩

/-- The exact rational value of a finite double, from its bits (NaN and the
infinities, which have none, give 0). -/
def floatToRat (x : Float) : Rat :=
  if x.isNaN || x.isInf then 0 else
    let bits := x.toBits.toNat
    let expField := (bits >>> 52) % 2048
    let frac := bits % 2 ^ 52
    let (m, e) : Nat × Int :=
      if expField == 0 then (frac, -1074) else (frac + 2 ^ 52, (expField : Int) - 1075)
    let r : Rat := if e ≥ 0 then ((m * 2 ^ e.toNat : Nat) : Rat) else mkRat m (2 ^ (-e).toNat)
    if bits >>> 63 == 1 then -r else r

/-- The double nearest a rational, rounding once (ties to even), as IEEE 754
and Python's `float(Fraction(...))` do: subnormals included, and values
beyond the largest double become an infinity. Compute exactly in `Rat`,
then convert with this at the end. -/
def ratToFloat (q : Rat) : Float :=
  if q.num == 0 then 0 else
    let n := q.num.natAbs
    let d := q.den
    -- n / (d * 2^e), as a fraction of naturals
    let parts (e : Int) : Nat × Nat :=
      if e ≥ 0 then (n, d * 2 ^ e.toNat) else (n * 2 ^ (-e).toNat, d)
    -- the exponent that puts the quotient in [2^52, 2^53), but not below
    -- the subnormal exponent
    let e0 : Int := (Nat.log2 n : Int) - (Nat.log2 d : Int) - 52
    let e1 : Int := if (parts e0).1 < 2 ^ 52 * (parts e0).2 then e0 - 1 else e0
    let e : Int := max e1 (-1074)
    let (a, b) := parts e
    let m0 := a / b
    let r := a % b
    let m := if 2 * r > b || (2 * r == b && m0 % 2 == 1) then m0 + 1 else m0
    let (m, e) : Nat × Int := if m == 2 ^ 53 then (2 ^ 52, e + 1) else (m, e)
    let magnitude : Nat :=
      if m < 2 ^ 52 then m                                     -- subnormal, or zero
      else if e + 1075 ≥ 2047 then 0x7FF0000000000000          -- infinity
      else ((e + 1075).toNat <<< 52) ||| (m - 2 ^ 52)
    let bits := if q.num < 0 then magnitude ||| (1 <<< 63) else magnitude
    Float.ofBits (UInt64.ofNat bits)

/-- A double whose JSON form is exact: use it for float fields of inputs and outputs.
The one exception is the sign of zero: Lean's JSON numbers have no -0, so -0.0
is read and written as 0. -/
structure F64 where
  val : Float
  deriving Inhabited, Repr

instance : ToJson F64 := ⟨fun f => floatToJson f.val⟩
instance : FromJson F64 := ⟨fun j => do
  let x : Float ← fromJson? j
  return ⟨x⟩⟩
instance : Coe Float F64 := ⟨fun x => ⟨x⟩⟩
instance : Coe F64 Float := ⟨fun f => f.val⟩

end Smh
