"""Stateful checks and preconditions.

Run all tests with:  python3 -m unittest discover -s tests
"""
from helpers import *  # noqa: F401,F403


class StatefulTest(unittest.TestCase):
    def test_correct_store_agrees_on_random_sequences(self):
        result = smh("check", "examples/approvals/smh.json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1000 random cases (seed 0)", result.stdout)

    def test_counting_bug_shrinks_to_grant_grant_revoke_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = os.path.join(tmp, "report.json")
            result = smh("check", "examples/approvals/smh.buggy.json", "--report", report)
            self.assertEqual(result.returncode, 1)
            self.assertIn("differs at     steps[3].runs", result.stdout)
            with open(report, encoding="utf-8") as f:
                mismatches = json.load(f)["results"]["counting"]["mismatches"]
        shrunk = [m["shrunk"] for m in mismatches if "shrunk" in m]
        self.assertTrue(shrunk)
        smallest = min(shrunk, key=lambda m: len(m["input"]["steps"]))
        self.assertEqual([s["op"] for s in smallest["input"]["steps"]], ["grant", "grant", "revoke", "call"])
        self.assertEqual(smallest["at"], "steps[3].runs")

    def test_fail_fast_skips_shrinking(self):
        result = smh("check", "examples/approvals/smh.buggy.json", "--fail-fast")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("shrunk from", result.stdout)

    def test_shrinking_avoids_known_differences(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = os.path.join(tmp, "first.json")
            smh("check", "examples/approvals/smh.buggy.json", "--report", first)
            with open(first, encoding="utf-8") as f:
                report = json.load(f)
            res = report["results"]["counting"]
            known = min((m["shrunk"] for m in res["mismatches"] if "shrunk" in m),
                        key=lambda m: len(json.dumps(m["input"])))
            # Only that smallest counterexample is known.
            res.update(mismatches=[known], mismatchCount=1, truncated=False)
            baseline = os.path.join(tmp, "known.json")
            with open(baseline, "w", encoding="utf-8") as f:
                json.dump(report, f)
            second = os.path.join(tmp, "second.json")
            result = smh("check", "examples/approvals/smh.buggy.json", "--baseline", baseline, "--report", second)
            self.assertEqual(result.returncode, 1)
            with open(second, encoding="utf-8") as f:
                shrunk = [m["shrunk"]["input"] for m in json.load(f)["results"]["counting"]["mismatches"]
                          if "shrunk" in m]
        self.assertTrue(shrunk)
        self.assertNotIn(known["input"], shrunk)

    def test_no_shrink(self):
        result = smh("check", "examples/approvals/smh.buggy.json", "--no-shrink")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("shrunk from", result.stdout)


class PreconditionTest(unittest.TestCase):
    def lookup(self, precondition="python3 semantics.py precondition", **domain_changes):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        domain = {"fields": {"items": {"list": {"of": {"int": [0, 2]}, "maxLen": 3}}, "index": {"int": [0, 3]}},
                  "observe": ["item"], **domain_changes}
        with open(os.path.join(tmp, "domain.json"), "w", encoding="utf-8") as f:
            json.dump(domain, f)
        with open(os.path.join(tmp, "semantics.py"), "w", encoding="utf-8") as f:
            f.write(LOOKUP_SEMANTICS)
        config = {"domain": "domain.json", "semantics": "python3 semantics.py",
                  "implementations": {"same": "python3 semantics.py"}}
        if precondition is not None:
            config["precondition"] = precondition
        return smh("check", write_config(tmp, config), "--report", os.path.join(tmp, "r.json")), tmp

    def test_invalid_inputs_are_left_out(self):
        result, tmp = self.lookup()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # 3^L lists of length L, each with L valid indexes: 3 + 18 + 81 = 102 of 160 inputs.
        self.assertIn("on all 102 valid cases (of 160)", result.stdout)
        self.assertIn("kept 102 of 160 inputs", result.stdout)
        self.assertIn("58 invalid (most often: index out of range, 58x)", result.stdout)
        with open(os.path.join(tmp, "r.json"), encoding="utf-8") as f:
            run = json.load(f)["run"]
        self.assertEqual(run["preconditionStats"]["valid"], 102)
        self.assertEqual(run["cases"], 102)

    def test_without_the_precondition_the_model_crashes(self):
        result, _ = self.lookup(precondition=None)
        self.assertEqual(result.returncode, 2)
        self.assertIn("IndexError", result.stderr)

    def test_random_cases_are_all_valid(self):
        _, tmp = self.lookup()
        # Same domain made infinite: unbounded lists and indexes.
        with open(os.path.join(tmp, "domain.json"), encoding="utf-8") as f:
            domain = json.load(f)
        domain["fields"] = {"items": {"list": {"of": {"int": [0, 2]}}}, "index": {"int": [0, None]}}
        with open(os.path.join(tmp, "domain.json"), "w", encoding="utf-8") as f:
            json.dump(domain, f)
        result = smh("check", os.path.join(tmp, "smh.json"), "--sample", "300")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("300 random valid cases (seed 0)", result.stdout)

    def test_precondition_must_answer_true_or_false(self):
        result, _ = self.lookup(precondition="python3 -c \"import json,sys; [print(json.dumps({'id': json.loads(l)['id'], 'valid': 'yes'})) for l in sys.stdin]\"")
        self.assertEqual(result.returncode, 2)
        self.assertIn('"valid": "yes"', result.stderr)

    def test_rejecting_everything_is_an_error(self):
        result, _ = self.lookup(precondition="python3 -c \"import json,sys; [print(json.dumps({'id': json.loads(l)['id'], 'valid': False})) for l in sys.stdin]\"")
        self.assertEqual(result.returncode, 2)
        self.assertIn("accepts none of the 160 inputs", result.stderr)

    def test_steps_must_name_a_list_field(self):
        with self.assertRaises(DomainError):
            Domain({"fields": {"n": {"int": [0, 1]}}, "steps": "n"})
        with self.assertRaises(DomainError):
            Domain({"fields": {"n": {"int": [0, 1]}}, "steps": "missing"})

    def test_repair_keeps_exactly_the_valid_sequences(self):
        with tempfile.TemporaryDirectory() as tmp:
            domain = os.path.join(tmp, "finite.json")
            with open(domain, "w", encoding="utf-8") as f:
                json.dump({"fields": {"steps": {"list": {"of": {"union": {"encoding": "external", "cases": {
                    "push": {"x": {"int": [0, 2]}}, "pop": {}}}}, "maxLen": 6}}},
                    "steps": "steps", "observe": ["steps"]}, f)
            result = smh("check", "examples/ringbuffer/smh.json", "--domain", domain)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Counted independently: valid push/pop sequences up to length 6 with capacity 3.
        self.assertIn("on all 1321 valid cases (of 5461)", result.stdout)
        self.assertIn("kept 1321 of 5461 inputs", result.stdout)

    def test_ring_buffer_bug_shrinks_to_a_valid_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = os.path.join(tmp, "r.json")
            result = smh("check", "examples/ringbuffer/smh.buggy.json", "--report", report)
            self.assertEqual(result.returncode, 1, result.stderr)
            with open(report, encoding="utf-8") as f:
                mismatches = json.load(f)["results"]["buggy"]["mismatches"]
        shrunk = min((m["shrunk"] for m in mismatches if "shrunk" in m), key=lambda m: len(m["input"]["steps"]))
        ops = [s if isinstance(s, str) else next(iter(s)) for s in shrunk["input"]["steps"]]
        self.assertEqual(ops, ["push", "pop", "push", "pop"])
        self.assertEqual(shrunk["at"], "steps[3].value")


if __name__ == "__main__":
    unittest.main()
