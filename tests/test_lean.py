"""Lean semantic models, judges, preconditions and exact doubles.

Run all tests with:  python3 -m unittest discover -s tests
"""
from helpers import *  # noqa: F401,F403


@unittest.skipUnless(LAKE, "Lean (lake) is not installed")
class LeanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for folder in ("examples/gate/lean", "examples/dispatch/lean", "examples/ringbuffer/lean",
                       "examples/variance/lean", "examples/tree/lean", "tests/lean_f64"):
            build = subprocess.run([LAKE, "build"], cwd=os.path.join(ROOT, folder),
                                   capture_output=True, text=True)
            example = folder
            if build.returncode != 0:
                raise AssertionError(f"lake build failed for {example}:\n{build.stdout}{build.stderr}")

    def test_lean_semantic_model_agrees_with_the_reference_and_implementations(self):
        result = smh("check", "examples/gate/smh.lean.json", "--only", "python-reference-model", "python")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok        python-reference-model", result.stdout)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_lean_semantic_model_finds_the_gate_bug(self):
        result = smh("check", "examples/gate/smh.lean.buggy.json")
        self.assertEqual(result.returncode, 1)
        self.assertIn("4 of 126 cases differ", result.stdout)

    def test_lean_precondition_matches_the_python_one(self):
        lean = smh("check", "examples/ringbuffer/smh.lean.json", "--show", "0")
        self.assertEqual(lean.returncode, 1)
        self.assertIn("ok        python-reference-model", lean.stdout)
        self.assertIn("ok        ring", lean.stdout)
        self.assertIn("MISMATCH  buggy: 700 of 1000", lean.stdout)
        python = smh("check", "examples/ringbuffer/smh.json")
        stats = [line for line in lean.stdout.splitlines() if line.startswith("precondition:")]
        self.assertEqual(stats, [line for line in python.stdout.splitlines() if line.startswith("precondition:")])

    def test_f64_travels_exactly(self):
        # Strict comparison, no tolerance: every double must come back bit for bit.
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "domain.json"), "w", encoding="utf-8") as f:
                json.dump({"fields": {"x": {"float": {"special": True}}}, "observe": ["x"]}, f)
            echo = os.path.join(ROOT, "tests", "lean_f64", ".lake", "build", "bin", "f64-echo")
            config = write_config(tmp, {"domain": "domain.json", "semantics": echo, "implementations": {
                "python": "python3 -c \"import json,sys\nfor l in sys.stdin:\n c=json.loads(l); print(json.dumps({'id': c['id'], 'output': c['input']}))\""}})
            result = smh("check", config, "--sample", "3000")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_lean_recursive_tree(self):
        result = smh("check", "examples/tree/smh.lean.json", "--only", "python-reference-model", "javascript")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("on all 7204 cases", result.stdout)

    def test_lean_variance_with_exact_rationals(self):
        result = smh("check", "examples/variance/smh.lean.json", "--sample", "2000", "--seed", "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok        python-reference-model", result.stdout)

    def test_lean_spec_judge_accepts_correct_and_rejects_buggy(self):
        self.assertEqual(smh("check", "examples/dispatch/smh.lean.json").returncode, 0)
        lean = smh("check", "examples/dispatch/smh.lean.buggy.json", "--report", os.devnull)
        python = smh("check", "examples/dispatch/smh.buggy.json")
        self.assertEqual(lean.returncode, 1)
        self.assertIn("the judge rejects 11 of 60 answers", lean.stdout)
        self.assertIn("the judge rejects 11 of 60 answers", python.stdout)


if __name__ == "__main__":
    unittest.main()
