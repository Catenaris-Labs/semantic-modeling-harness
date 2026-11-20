"""Baselines of known differences.

Run all tests with:  python3 -m unittest discover -s tests
"""
from helpers import *  # noqa: F401,F403


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class BaselineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.known = os.path.join(self.tmp, "known.json")
        result = smh("check", "examples/gate/smh.buggy.json", "--report", self.known)
        self.assertEqual(result.returncode, 1)

    def test_known_differences_do_not_fail(self):
        result = smh("check", "examples/gate/smh.buggy.json", "--baseline", self.known)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("no new differences from the semantic model on all 126 cases "
                      "(4 known differences from the baseline)", result.stdout)

    def test_a_name_missing_from_the_baseline_is_warned_about(self):
        config = write_config(self.tmp, {"domain": os.path.join(GATE, "domain.json"),
                                         "semantics": f"python3 {os.path.join(GATE, 'semantics.py')}",
                                         "implementations": {"renamed": f"python3 {os.path.join(GATE, 'impl_python.py')}"}})
        result = smh("check", config, "--baseline", self.known)
        self.assertIn("warning: the baseline has no results for 'renamed'", result.stderr)

    def test_new_differences_still_fail(self):
        # The same implementation name, now with a different bug: ask always runs.
        config = write_config(self.tmp, {"domain": os.path.join(GATE, "domain.json"),
                                         "semantics": f"python3 {os.path.join(GATE, 'semantics.py')}",
                                         "implementations": {"javascript-buggy": "python3 fake.py"}})
        with open(os.path.join(self.tmp, "fake.py"), "w", encoding="utf-8") as f:
            f.write(FAKE_PRELUDE + "for l in sys.stdin:\n    c = json.loads(l); a = answer(c)\n"
                    "    if c['input']['decision'] == 'ask': a['output']['runs'] = True\n    print(json.dumps(a))\n")
        result = smh("check", config, "--baseline", self.known, "--report", os.path.join(self.tmp, "r.json"))
        self.assertEqual(result.returncode, 1)
        with open(os.path.join(self.tmp, "r.json"), encoding="utf-8") as f:
            res = json.load(f)["results"]["javascript-buggy"]
        # The 4 known ones match the baseline exactly; every other ask-that-runs is new.
        self.assertEqual(res["knownCount"], 4)
        self.assertTrue(res["mismatches"])
        self.assertTrue(all(m["input"]["decision"] == "ask" for m in res["mismatches"]))

    def test_fixed_differences_are_noted(self):
        config = write_config(self.tmp, {"domain": os.path.join(GATE, "domain.json"),
                                         "semantics": f"python3 {os.path.join(GATE, 'semantics.py')}",
                                         "implementations": {"javascript-buggy":
                                                             f"node {os.path.join(GATE, 'impl_js', 'probe.js')}"}})
        result = smh("check", config, "--baseline", self.known)
        self.assertEqual(result.returncode, 0)
        self.assertIn("4 differences in the baseline did not occur this time", result.stdout)

    def test_report_from_a_baseline_run_is_the_next_baseline(self):
        second = os.path.join(self.tmp, "second.json")
        self.assertEqual(smh("check", "examples/gate/smh.buggy.json", "--baseline", self.known,
                             "--report", second).returncode, 0)
        with open(second, encoding="utf-8") as f:
            res = json.load(f)["results"]["javascript-buggy"]
        self.assertEqual((res["mismatches"], len(res["knownMismatches"])), ([], 4))
        result = smh("check", "examples/gate/smh.buggy.json", "--baseline", second)
        self.assertEqual(result.returncode, 0, result.stdout)
        # Writing the report over the baseline file keeps it usable too.
        smh("check", "examples/gate/smh.buggy.json", "--baseline", self.known, "--report", self.known)
        self.assertEqual(smh("check", "examples/gate/smh.buggy.json", "--baseline", self.known).returncode, 0)

    def test_truncated_report_cannot_be_a_baseline(self):
        with open(self.known, encoding="utf-8") as f:
            report = json.load(f)
        report["results"]["javascript-buggy"]["truncated"] = True
        with open(self.known, "w", encoding="utf-8") as f:
            json.dump(report, f)
        result = smh("check", "examples/gate/smh.buggy.json", "--baseline", self.known)
        self.assertEqual(result.returncode, 2)
        self.assertIn("truncated", result.stderr)

    def test_mutation_testing_with_known_bugs(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate = os.path.join(tmp, "gate")
            shutil.copytree(GATE, gate, ignore=shutil.ignore_patterns("lean", "__pycache__"))
            source = os.path.join(gate, "impl_js", "gate.js")
            without = smh("mutate", os.path.join(gate, "smh.buggy.json"), "--source", source + ":15-19")
            self.assertEqual(without.returncode, 2)
            self.assertIn("pass it as --baseline", without.stderr)
            result = smh("mutate", os.path.join(gate, "smh.buggy.json"), "--source", source + ":15-19",
                         "--baseline", self.known)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("the check kills 5 of 5 valid mutants", result.stdout)


if __name__ == "__main__":
    unittest.main()
