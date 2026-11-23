"""Recorded cases: checking a model against what the real system did.

Run all tests with:  python3 -m unittest discover -s tests
"""
from helpers import *  # noqa: F401,F403

# The shared machine: two counters; each step answers both counts after it.
COUNTERS = """import json, sys
for line in sys.stdin:
    c = json.loads(line); a = b = 0; out = []
    for e in c["input"]["steps"]:
        if e == "incA": a += 1
        elif e == "incB": b += 1
        else:
            print(json.dumps({"id": c["id"], "error": "unknown event"})); break
        out.append({"a": a, "b": b})
    else:
        print(json.dumps({"id": c["id"], "output": {"steps": out}}))
"""

# A live component given the same recorded inputs: counts A only, and always right.
COUNTS_A = """import json, sys
for line in sys.stdin:
    c = json.loads(line); a = 0; out = []
    for e in c["input"]["steps"]:
        a += e == "incA"; out.append({"a": a})
    print(json.dumps({"id": c["id"], "output": {"steps": out}}))
"""

RUNS = [
    {"name": "two A then B", "input": {"steps": ["incA", "incA", "incB"]},
     "output": {"steps": [{"a": 1, "b": 0}, {"a": 2, "b": 0}, {"a": 2, "b": 1}]}},
    {"name": "B counted twice", "input": {"steps": ["incB", "incA"]},
     "output": {"steps": [{"a": 0, "b": 2}, {"a": 1, "b": 2}], "extra": "ignored"}},
    {"input": {"steps": []}, "output": {"steps": []}},
]


def setup(tmp, runs=RUNS, **config):
    for name, code in (("counters.py", COUNTERS), ("counts_a.py", COUNTS_A)):
        with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
            f.write(code)
    with open(os.path.join(tmp, "runs.jsonl"), "w", encoding="utf-8") as f:
        for r in runs:
            f.write(json.dumps(r) + "\n")
        f.write("\n")                                   # blank lines are skipped
    base = {"cases": "runs.jsonl", "observe": ["steps"], "semantics": f"{sys.executable} counters.py"}
    base.update(config)
    return write_config(tmp, base)


class RecordedTest(unittest.TestCase):
    def test_the_model_against_recorded_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = setup(tmp, recorded="host")
            report = os.path.join(tmp, "report.json")
            result = smh("check", config, "--report", report)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("MISMATCH  host: 1 of 3 cases differ from the semantic model", result.stdout)
            self.assertIn("case           B counted twice", result.stdout)
            self.assertIn("differs at     steps[0].b", result.stdout)
            with open(report, encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data["run"]["mode"], "recorded")
            self.assertEqual(data["run"]["cases"], 3)
            self.assertEqual(data["results"]["host"]["command"], "<recorded>")
            self.assertEqual(data["results"]["host"]["mismatches"][0]["case"], "B counted twice")

            # A baseline of the classified difference makes the next run pass.
            again = smh("check", config, "--baseline", report)
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            self.assertIn("ok        host: no new differences from the semantic model on all 3 recorded cases "
                          "(1 known differences from the baseline)", again.stdout)

    def test_live_implementations_run_on_the_recorded_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = [RUNS[0], RUNS[2]]
            config = setup(tmp, runs, observe=["steps"],
                           implementations={"component": f"{sys.executable} counts_a.py"},
                           semantics=f"{sys.executable} counts_a.py")
            # The recording has b as well; the component and model only a.
            result = smh("check", config, "--only", "component")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("ok        component: agrees with the semantic model on all 2 recorded cases", result.stdout)
            sampled = smh("check", config, "--only", "component", "--sample", "1")
            self.assertIn("on 1 of 2 recorded cases", sampled.stdout)
            mutate = smh("mutate", config, "--impl", "recorded", "--source", "counts_a.py")
            self.assertEqual(mutate.returncode, 2)
            self.assertIn("there is no code to mutate", mutate.stderr)

    def test_a_judge_reads_the_recorded_answers(self):
        with tempfile.TemporaryDirectory() as tmp:
            judge = os.path.join(tmp, "judge.py")
            with open(judge, "w", encoding="utf-8") as f:
                f.write("import json, sys\nfor l in sys.stdin:\n    c = json.loads(l)\n"
                        "    ok = all(s['b'] <= 1 for s in c['output']['steps'])\n"
                        "    print(json.dumps({'id': c['id'], 'verdict': 'accept'} if ok else "
                        "{'id': c['id'], 'verdict': 'reject', 'reason': 'b jumped'}))\n")
            config = setup(tmp, judge=f"{sys.executable} judge.py")
            del_semantics = smh("check", config, "--semantics", "")
            self.assertEqual(del_semantics.returncode, 1, del_semantics.stdout + del_semantics.stderr)
            self.assertIn("REJECTED  recorded: the judge rejects 1 of 3 answers", del_semantics.stdout)
            self.assertIn("reason         b jumped", del_semantics.stdout)

    def test_bad_configs_and_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = setup(tmp, domain="domain.json")
            self.assertIn('either "domain"', smh("check", config).stderr)
            config = setup(tmp, precondition="true")
            self.assertIn('a "precondition" does not apply', smh("check", config).stderr)
            config = setup(tmp, implementations={"recorded": "x"})
            self.assertIn('"recorded" names the recorded answers', smh("check", config).stderr)
            config = setup(tmp, observe=[])
            self.assertIn("the config's \"observe\" list", smh("check", config).stderr)
            config = setup(tmp, tolerance={"steps": "x"})
            self.assertIn("tolerance for 'steps'", smh("check", config).stderr)
            config = setup(tmp, [{"input": {"steps": []}, "output": {}, "error": "x"}])
            self.assertIn("runs.jsonl:1: each line needs exactly one of", smh("check", config).stderr)
            with open(os.path.join(tmp, "runs.jsonl"), "w", encoding="utf-8") as f:
                f.write('{"input": {"steps": []}, "output": {"steps": []}}\nnot json\n')
            result = smh("check", config)
            self.assertEqual(result.returncode, 2)
            self.assertIn("runs.jsonl:2: not JSON", result.stderr)
            # Top-level comparison settings belong in the domain file when cases are generated.
            plain = write_config(tmp, {"domain": "d.json", "observe": ["x"], "semantics": "true",
                                       "implementations": {"a": "true"}})
            self.assertIn("belong in the domain file", smh("check", plain).stderr)


SHARED_LEAN = """import Smh
open Lean

namespace Model

inductive Event | incA | incB
  deriving DecidableEq, Repr

instance : FromJson Event := ⟨fun j => do
  match ← j.getStr? with
  | "incA" => pure .incA
  | "incB" => pure .incB
  | s => throw s!"unknown event {s}"⟩

structure State where
  a : Nat
  b : Nat

structure Counts where
  a : Nat
  b : Nat
  deriving ToJson

def counters : Smh.Machine State Event where
  init := ⟨0, 0⟩
  step s
    | .incA => { s with a := s.a + 1 }
    | .incB => { s with b := s.b + 1 }

/-- Both counts after the event. -/
def observe (s : State) (e : Event) : Counts :=
  let t := counters.step s e
  ⟨t.a, t.b⟩

end Model

def main : IO Unit := Smh.serveMachine Model.counters Model.observe
"""


@unittest.skipUnless(LAKE, "Lean (lake) is not installed")
class RecordedLeanTest(unittest.TestCase):
    def test_a_shared_lean_machine_against_recorded_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            lean = os.path.join(tmp, "model")
            os.makedirs(lean)
            rel = os.path.relpath(os.path.join(ROOT, "lean"), os.path.realpath(lean))
            with open(os.path.join(lean, "lakefile.toml"), "w", encoding="utf-8") as f:
                f.write(f'name = "model"\ndefaultTargets = ["model"]\n\n[[require]]\nname = "smh"\npath = "{rel}"\n\n'
                        '[[lean_exe]]\nname = "model"\nroot = "Main"\n')
            with open(os.path.join(ROOT, "lean", "lean-toolchain"), encoding="utf-8") as f:
                toolchain = f.read()
            with open(os.path.join(lean, "lean-toolchain"), "w", encoding="utf-8") as f:
                f.write(toolchain)
            with open(os.path.join(lean, "Main.lean"), "w", encoding="utf-8") as f:
                f.write(SHARED_LEAN)
            build = subprocess.run([LAKE, "build"], cwd=lean, capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            config = setup(tmp, semantics="model/.lake/build/bin/model")
            result = smh("check", config)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("MISMATCH  recorded: 1 of 3 cases differ from the semantic model", result.stdout)
            self.assertIn("case           B counted twice", result.stdout)
            self.assertIn('semantics      {"steps": [{"a": 0, "b": 1}, {"a": 1, "b": 1}]}', result.stdout)
