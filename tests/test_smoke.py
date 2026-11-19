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
APPROVALS = os.path.join(ROOT, "examples", "approvals")
LAKE = shutil.which("lake") or (os.path.expanduser("~/.elan/bin/lake")
                                if os.path.exists(os.path.expanduser("~/.elan/bin/lake")) else None)

sys.path.insert(0, ROOT)
import itertools  # noqa: E402

from smh.diff import diff, first_difference  # noqa: E402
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

    def test_enumeration_order_is_the_cartesian_product(self):
        # Case ids must stay stable: the last field and the last list element vary fastest.
        domain = Domain({"fields": {"a": {"enum": ["x", "y"]},
                                    "b": {"list": {"of": {"int": [0, 2]}, "maxLen": 2}}}})
        lists = [list(c) for n in range(3) for c in itertools.product(range(3), repeat=n)]
        expected = [{"a": a, "b": b} for a in ["x", "y"] for b in lists]
        self.assertEqual([c["input"] for c in domain.cases()], expected)

    def test_union_values(self):
        domain = Domain({"fields": {"s": {"union": {"tag": "op", "cases": {
            "push": {"x": {"int": [0, 1]}}, "pop": {}}}}}})
        self.assertEqual([c["input"]["s"] for c in domain.cases()],
                         [{"op": "push", "x": 0}, {"op": "push", "x": 1}, {"op": "pop"}])

    def test_unbounded_domain_is_infinite_and_sampled_reproducibly(self):
        domain = Domain({"fields": {"n": {"int": [3, None]}, "s": {"string": {"minLen": 1}},
                                    "xs": {"list": {"of": {"bool": True}, "minLen": 2}}}})
        self.assertIsNone(domain.size())
        with self.assertRaises(DomainError):
            next(domain.cases())
        cases = list(domain.sample(300, seed=7))
        self.assertEqual(cases, list(domain.sample(300, seed=7)))
        self.assertEqual([c["id"] for c in cases], list(range(300)))
        for c in cases:
            i = c["input"]
            self.assertIsInstance(i["n"], int)
            self.assertGreaterEqual(i["n"], 3)
            self.assertGreaterEqual(len(i["s"]), 1)
            self.assertGreaterEqual(len(i["xs"]), 2)
        # Boundary values are mixed in.
        self.assertTrue(any(c["input"]["n"] == 2 ** 31 for c in cases) or
                        any(c["input"]["n"] > 2 ** 30 for c in cases))
        self.assertTrue(any(ch in "😀中é\u200b" for c in cases for ch in c["input"]["s"]))

    def test_shrinking_stays_in_the_domain_and_gets_smaller(self):
        domain = Domain({"fields": {"n": {"int": [3, None]},
                                    "xs": {"list": {"of": {"enum": ["a", "b"]}, "minLen": 1}}}})
        value = {"n": 1000, "xs": ["b", "b", "a"]}
        candidates = list(domain.shrink(value))
        self.assertTrue(candidates)
        self.assertNotIn(value, candidates)
        for c in candidates:
            self.assertGreaterEqual(c["n"], 3)
            self.assertGreaterEqual(len(c["xs"]), 1)
            self.assertTrue(c["n"] < value["n"] or len(c["xs"]) < 3 or c["xs"] < value["xs"])
        self.assertIn({"n": 3, "xs": ["b", "b", "a"]}, candidates)
        self.assertIn({"n": 1000, "xs": ["b"]}, candidates)

    def test_count_prints_infinite(self):
        result = smh("count", "examples/approvals/domain.json")
        self.assertEqual(result.stdout.strip(), "infinite")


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
                mismatches = json.load(f)["counting"]["mismatches"]
        shrunk = [m["shrunk"] for m in mismatches if "shrunk" in m]
        self.assertTrue(shrunk)
        smallest = min(shrunk, key=lambda m: len(m["input"]["steps"]))
        self.assertEqual([s["op"] for s in smallest["input"]["steps"]], ["grant", "grant", "revoke", "call"])
        self.assertEqual(smallest["at"], "steps[3].runs")

    def test_no_shrink(self):
        result = smh("check", "examples/approvals/smh.buggy.json", "--no-shrink")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("shrunk from", result.stdout)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class UnboundedStringTest(unittest.TestCase):
    def test_code_point_preview_agrees(self):
        result = smh("check", "examples/preview/smh.json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_utf16_bug_is_found_and_shrunk_to_one_emoji(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = os.path.join(tmp, "report.json")
            result = smh("check", "examples/preview/smh.buggy.json", "--report", report)
            self.assertEqual(result.returncode, 1, result.stderr)
            with open(report, encoding="utf-8") as f:
                mismatches = json.load(f)["javascript-utf16"]["mismatches"]
        self.assertIn('{"text": "😀", "limit": 1}', result.stdout)
        self.assertTrue(any(m.get("shrunk", {}).get("input") == {"text": "😀", "limit": 1} for m in mismatches))


@unittest.skipUnless(LAKE, "Lean (lake) is not installed")
class LeanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for example in ("gate", "dispatch"):
            build = subprocess.run([LAKE, "build"], cwd=os.path.join(ROOT, "examples", example, "lean"),
                                   capture_output=True, text=True)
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

    def test_lean_spec_judge_accepts_correct_and_rejects_buggy(self):
        self.assertEqual(smh("check", "examples/dispatch/smh.lean.json").returncode, 0)
        lean = smh("check", "examples/dispatch/smh.lean.buggy.json", "--report", os.devnull)
        python = smh("check", "examples/dispatch/smh.buggy.json")
        self.assertEqual(lean.returncode, 1)
        self.assertIn("the judge rejects 11 of 60 answers", lean.stdout)
        self.assertIn("the judge rejects 11 of 60 answers", python.stdout)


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

    def test_first_difference_names_the_step(self):
        a = {"steps": [{}, {"runs": False}, {"runs": True}]}
        self.assertIsNone(first_difference(a, a))
        self.assertEqual(first_difference(a, {"steps": [{}, {"runs": True}, {"runs": True}]}), "steps[1].runs")
        self.assertEqual(first_difference(a, {"steps": [{}, {"runs": False}]}), "steps[2]")
        self.assertEqual(first_difference({"x": True}, {"x": 1}), "x")
        self.assertEqual(first_difference({"x": None}, {}), "x")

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
