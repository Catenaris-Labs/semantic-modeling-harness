"""End-to-end tests. Run with:  python3 -m unittest discover -s tests"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "examples", "gate")
DISPATCH = os.path.join(ROOT, "examples", "dispatch")

sys.path.insert(0, ROOT)
from smh.diff import diff  # noqa: E402
from smh.domain import Domain, DomainError  # noqa: E402


def smh(*args):
    return subprocess.run([sys.executable, "-m", "smh", *args], cwd=ROOT, capture_output=True, text=True)


class DomainTest(unittest.TestCase):
    def test_size_matches_enumeration(self):
        domain = Domain.load(os.path.join(GATE, "domain.json"))
        cases = list(domain.cases())
        self.assertEqual(len(cases), domain.size())
        self.assertEqual(len({json.dumps(c["input"], sort_keys=True) for c in cases}), domain.size())

    def test_sample_is_reproducible_and_drawn_from_the_domain(self):
        domain = Domain.load(os.path.join(GATE, "domain.json"))
        by_id = {c["id"]: c["input"] for c in domain.cases()}
        first = list(domain.sample(15, seed=3))
        self.assertEqual(first, list(domain.sample(15, seed=3)))
        self.assertEqual(len(first), 15)
        for case in first:
            self.assertEqual(case["input"], by_id[case["id"]])

    def test_unknown_type_is_rejected(self):
        with self.assertRaises(DomainError):
            Domain({"fields": {"x": {"float": [0, 1]}}, "observe": ["y"]})


class CheckTest(unittest.TestCase):
    def test_correct_implementations_agree(self):
        available = ["python"]
        if shutil.which("node"):
            available.append("javascript")
        if shutil.which("cc"):
            available.append("c")
        result = smh("check", "examples/gate/smh.json", "--only", *available)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in available:
            self.assertIn(f"ok        {name}", result.stdout)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_buggy_implementation_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = os.path.join(tmp, "report.json")
            result = smh("check", "examples/gate/smh.buggy.json", "--report", report)
            self.assertEqual(result.returncode, 1)
            with open(report, encoding="utf-8") as f:
                mismatches = json.load(f)["javascript-buggy"]["mismatches"]
        self.assertEqual(len(mismatches), 4)
        for m in mismatches:
            # The bug: an approved call runs even though a guard said no.
            self.assertEqual(m["input"]["decision"], "ask")
            self.assertTrue(any(m["input"]["guards"]))
            self.assertEqual((m["semantics"]["runs"], m["implementation"]["runs"]), (False, True))

    def test_subject_that_cannot_start_is_an_error_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(GATE, "domain.json"), tmp)
            shutil.copy(os.path.join(GATE, "semantics.py"), tmp)
            config = os.path.join(tmp, "smh.json")
            with open(config, "w", encoding="utf-8") as f:
                json.dump({"domain": "domain.json", "semantics": "python3 semantics.py",
                           "implementations": {"missing": "no-such-command-xyz"}}, f)
            result = smh("check", config)
        self.assertEqual(result.returncode, 2)
        self.assertIn("cannot start subject", result.stderr)


def write_config(tmp, config):
    path = os.path.join(tmp, "smh.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f)
    return path


class JudgeTest(unittest.TestCase):
    def test_different_correct_answers_are_all_accepted(self):
        # lowest-first and highest-first pick different agents; both follow the rules.
        result = smh("check", "examples/dispatch/smh.json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok        lowest-first", result.stdout)
        self.assertIn("ok        highest-first", result.stdout)

    def test_buggy_answers_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = os.path.join(tmp, "report.json")
            result = smh("check", "examples/dispatch/smh.buggy.json", "--report", report)
            self.assertEqual(result.returncode, 1)
            self.assertIn("REJECTED  ignores-reserved", result.stdout)
            with open(report, encoding="utf-8") as f:
                found = json.load(f)["ignores-reserved"]
        self.assertTrue(found["rejections"])
        for r in found["rejections"]:
            # The bug: the reserved agent gets the call.
            self.assertEqual(r["implementation"]["agent"], r["input"]["reserved"])
            self.assertTrue(r["reason"])
        self.assertTrue(found["mismatches"])
        for m in found["mismatches"]:
            self.assertEqual((m["semantics"]["queued"], m["implementation"]["queued"]), (True, False))

    def test_judge_alone_needs_no_observe(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(DISPATCH, "domain.json"), encoding="utf-8") as f:
                domain = json.load(f)
            del domain["observe"]
            with open(os.path.join(tmp, "domain.json"), "w", encoding="utf-8") as f:
                json.dump(domain, f)
            config = write_config(tmp, {
                "domain": "domain.json",
                "judge": f"python3 {os.path.join(DISPATCH, 'judge.py')}",
                "implementations": {"lowest": f"python3 {os.path.join(DISPATCH, 'probe.py')} lowest",
                                    "buggy": f"python3 {os.path.join(DISPATCH, 'probe.py')} buggy"},
            })
            result = smh("check", config)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("ok        lowest: the judge accepts every answer on all 60 cases", result.stdout)
        self.assertIn("REJECTED  buggy", result.stdout)
        self.assertNotIn("MISMATCH", result.stdout)

    def test_judge_sees_implementation_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(DISPATCH, "domain.json"), tmp)
            failing = os.path.join(tmp, "failing.py")
            with open(failing, "w", encoding="utf-8") as f:
                f.write("import json, sys\n"
                        "for line in sys.stdin:\n"
                        "    print(json.dumps({'id': json.loads(line)['id'], 'error': 'boom'}))\n")
            config = write_config(tmp, {
                "domain": "domain.json",
                "judge": f"python3 {os.path.join(DISPATCH, 'judge.py')}",
                "implementations": {"failing": "python3 failing.py"},
            })
            result = smh("check", config, "--show", "1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("the judge rejects 60 of 60 answers", result.stdout)
        self.assertIn("the dispatcher failed: boom", result.stdout)

    def test_bad_verdict_is_an_error_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(DISPATCH, "domain.json"), tmp)
            judge = os.path.join(tmp, "judge.py")
            with open(judge, "w", encoding="utf-8") as f:
                f.write("import json, sys\n"
                        "for line in sys.stdin:\n"
                        "    print(json.dumps({'id': json.loads(line)['id'], 'verdict': 'maybe'}))\n")
            config = write_config(tmp, {
                "domain": "domain.json",
                "judge": "python3 judge.py",
                "implementations": {"lowest": f"python3 {os.path.join(DISPATCH, 'probe.py')} lowest"},
            })
            result = smh("check", config)
        self.assertEqual(result.returncode, 2)
        self.assertIn("'maybe'", result.stderr)

    def test_config_needs_semantics_or_judge(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(DISPATCH, "domain.json"), tmp)
            result = smh("check", write_config(tmp, {"domain": "domain.json", "implementations": {}}))
        self.assertEqual(result.returncode, 2)
        self.assertIn('needs a "semantics" command, a "judge" command, or both', result.stderr)

    def test_semantics_without_observe_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "domain.json"), "w", encoding="utf-8") as f:
                json.dump({"fields": {"x": {"bool": True}}}, f)
            result = smh("check", write_config(tmp, {
                "domain": "domain.json", "semantics": "python3 -c pass", "implementations": {}}))
        self.assertEqual(result.returncode, 2)
        self.assertIn('"observe" list', result.stderr)


class DiffTest(unittest.TestCase):
    def check(self, semantics_out, impl_out):
        cases = [{"id": 0, "input": {}}]
        return diff(cases, {0: {"id": 0, "output": semantics_out}}, {0: {"id": 0, "output": impl_out}}, ["x"])

    def test_bool_and_number_differ(self):
        self.assertEqual(len(self.check({"x": True}, {"x": 1})), 1)
        self.assertEqual(len(self.check({"x": False}, {"x": 0})), 1)
        self.assertEqual(len(self.check({"x": [True]}, {"x": [1]})), 1)
        self.assertEqual(len(self.check({"x": {"y": False}}, {"x": {"y": 0}})), 1)

    def test_missing_field_differs_from_null(self):
        mismatches = self.check({"x": None}, {})
        self.assertEqual(len(mismatches), 1)
        self.assertEqual(mismatches[0]["implementation"], {})

    def test_equal_values_agree(self):
        self.assertEqual(self.check({"x": 1}, {"x": 1.0}), [])
        self.assertEqual(self.check({"x": None}, {"x": None}), [])
        self.assertEqual(self.check({"x": {"a": [True, "s"]}}, {"x": {"a": [True, "s"]}}), [])
        self.assertEqual(self.check({}, {}), [])

    def test_unobserved_fields_are_ignored(self):
        self.assertEqual(self.check({"x": True, "debug": 1}, {"x": True}), [])


class TraceTest(unittest.TestCase):
    def test_drift_is_detected_after_the_source_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "code.txt")
            with open(src, "w", encoding="utf-8") as f:
                f.write("line one\nline two\nline three\n")
            trace = os.path.join(tmp, "trace.json")
            with open(trace, "w", encoding="utf-8") as f:
                json.dump([{"semantics": "m", "source": {"path": "code.txt", "lines": [2, 3]}}], f)

            self.assertEqual(smh("trace", "check", trace, "--root", tmp).returncode, 1)  # not pinned yet
            self.assertEqual(smh("trace", "pin", trace, "--root", tmp).returncode, 0)
            self.assertEqual(smh("trace", "check", trace, "--root", tmp).returncode, 0)

            with open(src, "w", encoding="utf-8") as f:
                f.write("line one changed\nline two\nline three\n")  # outside the traced span
            self.assertEqual(smh("trace", "check", trace, "--root", tmp).returncode, 0)

            with open(src, "w", encoding="utf-8") as f:
                f.write("line one\nline 2\nline three\n")  # inside the traced span
            result = smh("trace", "check", trace, "--root", tmp)
            self.assertEqual(result.returncode, 1)
            self.assertIn("DRIFT", result.stdout)


if __name__ == "__main__":
    unittest.main()
