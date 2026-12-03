"""The shared model: smh model init and smh model status.

Run all tests with:  python3 -m unittest discover -s tests
"""
from helpers import *  # noqa: F401,F403

from smh import model as model_mod  # noqa: E402

UNIT_LEAN = """import Lean.Data.Json
open Lean
namespace {ns}

inductive Phase | running | stopping | completed (value : String)
  deriving DecidableEq

structure Key where
  session : String
  callId : String  -- the provider's call ID
  turn : Nat
  deriving DecidableEq

structure Output where
  {field} : Bool

end {ns}
"""


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def make_unit(root, rel, ns, field="ok", lakefile="toml"):
    d = os.path.join(root, rel)
    if lakefile == "toml":
        write(os.path.join(d, "lakefile.toml"),
              f'name = "{ns.lower()}"\n\n[[require]]\nname = "smh"\npath = "../smh-lean"\n\n'
              f'[[lean_lib]]\nname = "{ns}"\n')
    else:
        write(os.path.join(d, "lakefile.lean"),
              f'import Lake\nopen Lake DSL\n\npackage {ns.lower()}\nrequire smh from "../smh-lean"\n'
              f'lean_lib {ns}\n')
    write(os.path.join(d, f"{ns}.lean"), UNIT_LEAN.format(ns=ns, field=field))
    write(os.path.join(d, ".lake", "build", "Junk.lean"), "structure Junk where\n  callId : String\n")
    return d


def make_project(root):
    write(os.path.join(root, "smh-lean", "lakefile.toml"), 'name = "smh"\n\n[[lean_lib]]\nname = "Smh"\n')
    write(os.path.join(root, "smh-lean", "lean-toolchain"), "leanprover/lean4:v4.36.0\n")
    write(os.path.join(root, "smh-lean", "Smh.lean"), "structure Key where\n  callId : String\n")
    return [make_unit(root, "u1", "U1", "a"), make_unit(root, "u2", "U2", "b"),
            make_unit(root, "u3", "U3", "c", lakefile="lean")]


def connect(unit, ns, shared_rel="../model"):
    lakefile = os.path.join(unit, "lakefile.toml")
    with open(lakefile, encoding="utf-8") as f:
        text = f.read()
    write(lakefile, text.replace("[[lean_lib]]", f'[[require]]\nname = "model"\npath = "{shared_rel}"\n\n[[lean_lib]]'))
    path = os.path.join(unit, f"{ns}.lean")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    write(path, "import Model\n" + text)


class ModelStatusTest(unittest.TestCase):
    def test_units_without_a_shared_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_project(tmp)
            result = smh("model", "status", tmp)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("no shared model", result.stdout)
            self.assertIn("units: 3 Lean packages", result.stdout)   # not the Smh copy
            # The same concept in every unit, with its members.
            self.assertIn("Key  (structure) in 3 units", result.stdout)
            self.assertIn("common members: callId, session, turn", result.stdout)
            self.assertIn("Phase  (inductive) in 3 units", result.stdout)
            self.assertIn("completed", result.stdout)                  # a constructor with arguments
            self.assertIn("callId : String  in 3 units", result.stdout)
            # A field each unit names differently is not recurring, nor is anything under .lake.
            self.assertNotIn("a : Bool", result.stdout)
            self.assertNotIn("Junk", result.stdout)

    def test_types_from_both_lakefile_kinds(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_project(tmp)
            pkg = model_mod.package(os.path.join(tmp, "u3"))
            self.assertEqual((pkg["name"], pkg["libs"], pkg["requires"]), ("u3", ["U3"], {"smh": "../smh-lean"}))
            pkg = model_mod.package(os.path.join(tmp, "u1"))
            self.assertEqual((pkg["name"], pkg["libs"], pkg["requires"]), ("u1", ["U1"], {"smh": "../smh-lean"}))
            kinds = {t["name"]: t for t in model_mod.types(os.path.join(tmp, "u1", "U1.lean"))}
            self.assertEqual(kinds["Phase"]["ctors"], ["running", "stopping", "completed"])
            self.assertEqual(kinds["Key"]["fields"], [("session", "String"), ("callId", "String"), ("turn", "Nat")])

    def test_init_then_connect_every_unit(self):
        with tempfile.TemporaryDirectory() as tmp:
            u1, u2, u3 = make_project(tmp)
            made = smh("model", "init", cwd=tmp)
            self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
            self.assertIn("Smh library: smh-lean", made.stdout)
            with open(os.path.join(tmp, "model", "lakefile.toml"), encoding="utf-8") as f:
                lakefile = f.read()
            self.assertIn('path = "../smh-lean"', lakefile)
            self.assertIn('name = "Model"', lakefile)
            with open(os.path.join(tmp, "model", "Model.lean"), encoding="utf-8") as f:
                self.assertTrue(f.read().startswith("import Smh\n"))
            again = smh("model", "init", cwd=tmp)
            self.assertEqual(again.returncode, 2)
            self.assertIn("already holds a Lean package", again.stderr)

            # The shared model gets the concept; one unit is connected.
            with open(os.path.join(tmp, "model", "Model.lean"), encoding="utf-8") as f:
                text = f.read()
            write(os.path.join(tmp, "model", "Model.lean"),
                  text.replace("end Model", "structure CallId where\n  value : String\n\n"
                                            "structure Key where\n  session : String\n  callId : CallId\n\n"
                                            "def keys : Smh.Machine Nat Unit := sorry\n\nend Model"))
            connect(u1, "U1")
            result = smh("model", "status", tmp)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("shared model: model (package model, library Model): 2 types", result.stdout)
            self.assertIn("units: 3 Lean packages, 1 import the shared model", result.stdout)
            self.assertIn("NOT CONNECTED (2)", result.stdout)
            self.assertIn('  u2\n      [[require]]\n      name = "model"\n      path = "../model"', result.stdout)
            self.assertIn('  u3\n      require model from "../model"', result.stdout)
            self.assertIn("lake update model", result.stdout)
            # Every unit still defines its own Key, connected or not.
            self.assertIn("REDEFINES A SHARED TYPE (3)", result.stdout)
            self.assertRegex(result.stdout, r"u1/U1.lean:9  structure Key  \(shared: model/Model.lean:\d+ Key\)")
            self.assertNotIn("Key  (structure) in 3 units", result.stdout)

            # Connected, using the shared Key: nothing left but the per-unit types.
            for unit, ns in ((u1, "U1"), (u2, "U2")):
                if unit != u1:
                    connect(unit, ns)
                path = os.path.join(unit, f"{ns}.lean")
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                write(path, text.replace("structure Key where\n  session : String\n  callId : String  "
                                         "-- the provider's call ID\n  turn : Nat\n  deriving DecidableEq\n", ""))
            result = smh("model", "status", tmp)
            self.assertIn("2 import the shared model, 0 refine it", result.stdout)
            self.assertIn("REDEFINES A SHARED TYPE (1)", result.stdout)        # u3 still has its own
            self.assertIn("NO REFINEMENT (2)", result.stdout)

            shutil.rmtree(u3)
            result = smh("model", "status", tmp)
            self.assertEqual(result.returncode, 1, result.stdout)            # types shared, behavior not
            # A refinement of something that is not the shared model's does not count.
            with open(os.path.join(u1, "U1.lean"), "a", encoding="utf-8") as f:
                f.write("\ndef U1.selfView : Smh.Refinement machine machine := sorry\n")
            self.assertIn("its refinements name nothing in the shared model: U1.selfView",
                          smh("model", "status", tmp).stdout)
            for unit, ns in ((u1, "U1"), (u2, "U2")):
                with open(os.path.join(unit, f"{ns}.lean"), "a", encoding="utf-8") as f:
                    f.write(f"\nnamespace {ns}\nopen Smh\ndef view : Refinement Model.keys machine := sorry\nend {ns}\n")
            result = smh("model", "status", tmp)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("2 import the shared model, 2 refine it", result.stdout)
            self.assertIn("u2/U2.lean:17  U2.view : Refinement Model.keys machine", result.stdout)
            self.assertIn("ok     every unit imports the shared model and refines it (proofs not checked", result.stdout)

    def test_finding_refinements(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Sub", "U.lean")
            write(path, "import Model\n\nnamespace A\nnamespace B\n\n/-- doc -/\n"
                        "def r : Smh.Refinement Model.sys m where\n  state := id\n\n"
                        "def notOne : Refinement Model.sys m := x\n"
                        "end B\n\ndef _root_.top : Smh.FnRefinement Model.f g := x\n"
                        "private def hidden : Smh.Refinement Model.sys m := x\n"
                        "section S\ndef inSection (x : Nat) : Smh.Refinement Model.sys (m x) := x\nend S\nend A\n")
            found = {r["full"]: r for r in model_mod.refinements(path, tmp)}
            # `Refinement` without `Smh.` only counts after `open Smh`.
            self.assertEqual(sorted(found), ["A.B.r", "A.hidden", "A.inSection", "top"])
            self.assertEqual(found["A.B.r"]["line"], 7)
            self.assertEqual(found["A.B.r"]["module"], "Sub.U")
            self.assertEqual(found["A.B.r"]["type"], "Smh.Refinement Model.sys m")
            self.assertTrue(found["top"]["fn"])
            self.assertTrue(found["A.hidden"]["private"])
            self.assertFalse(found["A.B.r"]["private"])

    def test_init_without_a_local_smh_uses_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            made = model_mod.init(os.path.join(tmp, "shared-domain"))
            self.assertIsNone(made["smh"])
            self.assertEqual(made["lib"], "SharedDomain")
            with open(os.path.join(tmp, "shared-domain", "lakefile.toml"), encoding="utf-8") as f:
                self.assertIn('git = "https://github.com/Catenaris-Labs/semantic-modeling-harness"', f.read())
            with open(os.path.join(tmp, "shared-domain", "lean-toolchain"), encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), model_mod.LEAN_TOOLCHAIN)

    def test_the_fallback_toolchain_is_the_libraries(self):
        with open(os.path.join(ROOT, "lean", "lean-toolchain"), encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), model_mod.LEAN_TOOLCHAIN)

    def test_no_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = smh("model", "status", tmp)
            self.assertEqual(result.returncode, 2)


SHARED = """
inductive Event | incA | incB
  deriving DecidableEq, Repr

structure State where
  a : Nat
  b : Nat

/-- Two counters; each event bumps one. -/
def counters : Smh.Machine State Event where
  init := ⟨0, 0⟩
  step s
    | .incA => { s with a := s.a + 1 }
    | .incB => { s with b := s.b + 1 }

end Model"""

PROVED = """import Model
open Smh

namespace UA

/-- The unit sees only counter A, as a tick count. -/
def machine : Machine Nat Unit where
  init := 0
  step n _ := n + 1

def refinement : Refinement Model.counters machine where
  state s := s.a
  event | .incA => some () | .incB => none
  init := rfl
  step s ev := by cases ev <;> rfl

/-- What the unit's view gives: counter A is the number of `incA` events. -/
theorem countsA (events : List Model.Event) :
    (Model.counters.run events).a = machine.run (events.filterMap refinement.event) :=
  refinement.run events

end UA
"""

SORRY = """import Model

namespace UB

def machine : Smh.Machine Nat Unit where
  init := 0
  step n _ := n + 2

def refines : Smh.Refinement Model.counters machine where
  state s := 2 * s.b
  event | .incA => none | .incB => some ()
  init := rfl
  step s ev := sorry

end UB
"""


@unittest.skipUnless(LAKE, "Lean (lake) is not installed")
class ModelBuildTest(unittest.TestCase):
    def test_refinements_are_built_and_checked_for_sorry(self):
        with tempfile.TemporaryDirectory() as tmp:
            made = model_mod.init(os.path.join(tmp, "model"), smh_path=os.path.join(ROOT, "lean"))
            with open(os.path.join(made["dir"], "Model.lean"), encoding="utf-8") as f:
                text = f.read()
            write(os.path.join(made["dir"], "Model.lean"), text.replace("end Model", SHARED.strip()))
            for name, lib, source in (("ua", "UA", PROVED), ("ub", "UB", SORRY)):
                unit = os.path.join(tmp, name)
                write(os.path.join(unit, "lakefile.toml"),   # no defaultTargets: --check builds the modules
                      f'name = "{name}"\n\n[[require]]\nname = "model"\npath = "../model"\n\n'
                      f'[[lean_lib]]\nname = "{lib}"\n')
                write(os.path.join(unit, "lean-toolchain"), model_mod.LEAN_TOOLCHAIN + "\n")
                write(os.path.join(unit, f"{lib}.lean"), source)

            unchecked = smh("model", "status", tmp)
            self.assertEqual(unchecked.returncode, 0, unchecked.stdout)       # both declare a refinement
            result = smh("model", "status", tmp, "--check")
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("UA.refinement : Refinement Model.counters machine  proved", result.stdout)
            self.assertIn("NOT PROVED (1):\n  ub/UB.lean:9  UB.refines: rests on sorry", result.stdout)

            path = os.path.join(tmp, "ub", "UB.lean")
            with open(path, encoding="utf-8") as f:
                text = f.read()
            write(path, text.replace("step s ev := sorry",
                                     "step s ev := by cases ev <;> simp [Model.counters, machine]; omega"))
            result = smh("model", "status", tmp, "--check")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("every refinement is proved without sorry", result.stdout)
