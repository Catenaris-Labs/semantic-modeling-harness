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
                                            "structure Key where\n  session : String\n  callId : CallId\n\nend Model"))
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
            self.assertIn("u1/U1.lean:9  structure Key  (shared: model/Model.lean:27 Key)", result.stdout)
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
            self.assertIn("2 import the shared model", result.stdout)
            self.assertIn("REDEFINES A SHARED TYPE (1)", result.stdout)        # u3 still has its own

            shutil.rmtree(u3)
            result = smh("model", "status", tmp)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("ok     every unit imports the shared model", result.stdout)

    def test_init_without_a_local_smh_uses_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            made = model_mod.init(os.path.join(tmp, "shared-domain"))
            self.assertIsNone(made["smh"])
            self.assertEqual(made["lib"], "SharedDomain")
            with open(os.path.join(tmp, "shared-domain", "lakefile.toml"), encoding="utf-8") as f:
                self.assertIn('git = "https://github.com/VeriInfra-Lab/semantic-modeling-harness"', f.read())
            with open(os.path.join(tmp, "shared-domain", "lean-toolchain"), encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), model_mod.LEAN_TOOLCHAIN)

    def test_the_fallback_toolchain_is_the_libraries(self):
        with open(os.path.join(ROOT, "lean", "lean-toolchain"), encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), model_mod.LEAN_TOOLCHAIN)

    def test_no_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = smh("model", "status", tmp)
            self.assertEqual(result.returncode, 2)


@unittest.skipUnless(LAKE, "Lean (lake) is not installed")
class ModelBuildTest(unittest.TestCase):
    def test_the_new_shared_model_builds_and_a_unit_imports_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            made = model_mod.init(os.path.join(tmp, "model"), smh_path=os.path.join(ROOT, "lean"))
            with open(os.path.join(made["dir"], "Model.lean"), encoding="utf-8") as f:
                text = f.read()
            write(os.path.join(made["dir"], "Model.lean"),
                  text.replace("end Model", "structure CallId where\n  value : String\n"
                                            "  deriving DecidableEq, Repr, Lean.ToJson, Lean.FromJson\n\nend Model"))
            unit = os.path.join(tmp, "u1")
            write(os.path.join(unit, "lakefile.toml"),
                  'name = "u1"\n\n[[require]]\nname = "model"\npath = "../model"\n\n[[lean_lib]]\nname = "U1"\n')
            write(os.path.join(unit, "lean-toolchain"), model_mod.LEAN_TOOLCHAIN + "\n")
            write(os.path.join(unit, "U1.lean"),
                  "import Model\n\ndef first (c : Model.CallId) : String := c.value\n")
            build = subprocess.run([LAKE, "build"], cwd=unit, capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            result = smh("model", "status", tmp)
            self.assertEqual(result.returncode, 0, result.stdout)
