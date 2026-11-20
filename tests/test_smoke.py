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
RING = os.path.join(ROOT, "examples", "ringbuffer")
LAKE = shutil.which("lake") or (os.path.expanduser("~/.elan/bin/lake")
                                if os.path.exists(os.path.expanduser("~/.elan/bin/lake")) else None)

# Tests that need node, a C compiler or Lean skip themselves when the tool is
# missing, which is convenient locally but would let CI pass while testing
# less. With SMH_CI=1 every tool is required, except those listed in
# SMH_CI_SKIP (comma-separated, e.g. "lake" for a job without Lean).
_TOOLS = {"node": shutil.which("node"), "cc": shutil.which("cc"), "patch": shutil.which("patch"), "lake": LAKE}
if os.environ.get("SMH_CI") == "1":
    _skip = set(filter(None, os.environ.get("SMH_CI_SKIP", "").split(",")))
    _missing = [t for t, found in _TOOLS.items() if not found and t not in _skip]
    if _missing:
        raise RuntimeError(f"SMH_CI=1 requires {', '.join(_missing)}, which is not installed "
                           "(or list it in SMH_CI_SKIP)")

sys.path.insert(0, ROOT)
import itertools  # noqa: E402

from smh.diff import diff, first_difference  # noqa: E402
from smh.domain import Domain, DomainError  # noqa: E402


def smh(*args, cwd=ROOT):
    env = {**os.environ, "PYTHONPATH": ROOT}
    return subprocess.run([sys.executable, "-m", "smh", *args], cwd=cwd, capture_output=True, text=True, env=env)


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

    def test_random_cases_are_distinct_and_still_grow(self):
        # Only 7 sequences have length <= 1, so repeats must push the size up.
        domain = Domain.load(os.path.join(APPROVALS, "domain.json"))
        cases = list(domain.sample(1000, seed=0))
        self.assertEqual(len(cases), 1000)
        self.assertEqual(len({json.dumps(c["input"], sort_keys=True) for c in cases}), 1000)
        self.assertGreater(max(len(c["input"]["steps"]) for c in cases), 10)

    def test_union_weights(self):
        spec = {"fields": {"s": {"list": {"of": {"union": {"tag": "op", "cases": {"a": {}, "b": {}},
                                                           "weights": {"b": 0}}}}}}}
        cases = list(Domain(spec).sample(200, seed=1))
        self.assertTrue(all(step["op"] == "a" for c in cases for step in c["input"]["s"]))
        spec["fields"]["s"]["list"]["maxLen"] = 1
        self.assertEqual(Domain(spec).size(), 3)    # enumeration ignores weights
        for bad in ({"c": 1}, {"a": -1}, {"a": 0, "b": 0}, {"a": True}):
            spec["fields"]["s"]["list"]["of"]["union"]["weights"] = bad
            with self.assertRaises(DomainError):
                Domain(spec)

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
                mismatches = json.load(f)["results"]["javascript-buggy"]["mismatches"]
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


# Each fake implementation reads the gate's cases and misbehaves in one way.
# `answer(c)` is the correct gate answer, so only the misbehavior is checked.
FAKE_PRELUDE = """import json, sys, time
def runs(i):
    d = i["decision"]
    if d == "ask":
        d = "allow" if i["approval"] == "granted" and i["hasAgent"] else "deny"
    return d == "allow" and not any(i["guards"])
def answer(c):
    return {"id": c["id"], "output": {"runs": runs(c["input"])}}
"""

FAKES = {
    "not_an_object": "for l in sys.stdin:\n    c = json.loads(l); print(json.dumps({'id': c['id'], 'output': True}))\n",
    "answers_twice": "for l in sys.stdin:\n    c = json.loads(l); print(json.dumps(answer(c))); print(json.dumps(answer(c)))\n",
    "unknown_id": "for l in sys.stdin:\n    c = json.loads(l); print(json.dumps(answer(c)))\nprint(json.dumps({'id': 999, 'output': {}}))\n",
    "string_id": "for l in sys.stdin:\n    c = json.loads(l); a = answer(c); a['id'] = str(c['id']); print(json.dumps(a))\n",
    # Crashes (like a segfault in C code) on exactly one input.
    "crashes_on_one": ("for l in sys.stdin:\n    c = json.loads(l)\n"
                       "    if c['input'] == {'decision': 'ask', 'approval': 'rejected', 'hasAgent': True, 'guards': [True, False]}:\n"
                       "        sys.stderr.write('Segmentation fault\\n'); sys.exit(139)\n"
                       "    print(json.dumps(answer(c)))\n"),
    # Keeps state across cases: fails once it has seen 40 of them, whatever they are.
    "leaks_state": ("seen = 0\nfor l in sys.stdin:\n    c = json.loads(l); seen += 1\n"
                    "    if seen > 40: sys.exit(1)\n    print(json.dumps(answer(c)), flush=True)\n"),
    # Hangs on one input after answering the cases before it.
    "hangs_on_one": ("for l in sys.stdin:\n    c = json.loads(l)\n"
                     "    if c['id'] == 50: time.sleep(60)\n"
                     "    print(json.dumps(answer(c)), flush=True)\n"),
}


class RobustnessTest(unittest.TestCase):
    """Anything that would let a case go unchecked is exit 2, and says which case."""

    def check(self, fake, *args, config_extra=None):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(GATE, "domain.json"), tmp)
            shutil.copy(os.path.join(GATE, "semantics.py"), tmp)
            with open(os.path.join(tmp, "fake.py"), "w", encoding="utf-8") as f:
                f.write(FAKE_PRELUDE + FAKES[fake])
            config = write_config(tmp, {"domain": "domain.json", "semantics": "python3 semantics.py",
                                        "implementations": {fake: "python3 fake.py"}, **(config_extra or {})})
            return smh("check", config, *args)

    def assertHarnessError(self, result, *fragments):
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stderr)

    def test_output_must_be_an_object(self):
        self.assertHarnessError(self.check("not_an_object"), '"output" must be a JSON object, got true')

    def test_answering_a_case_twice_is_an_error(self):
        self.assertHarnessError(self.check("answers_twice"), "answers case 0 a second time")

    def test_unknown_id_is_an_error(self):
        self.assertHarnessError(self.check("unknown_id"), "answers id 999, which is not one of the cases sent")

    def test_id_must_be_the_number_sent(self):
        self.assertHarnessError(self.check("string_id"), 'answers id "0"')

    def test_crash_is_narrowed_down_to_the_case(self):
        self.assertHarnessError(
            self.check("crashes_on_one"), "exited with 139",
            'it crashes on case 124: {"decision": "ask", "approval": "rejected", "hasAgent": true, "guards": [true, false]}',
            "Segmentation fault")

    def test_state_kept_between_cases_is_reported(self):
        self.assertHarnessError(self.check("leaks_state"), "the cases affect each other",
                                "keep state from one case to the next")

    def test_hang_names_the_first_unanswered_case(self):
        self.assertHarnessError(self.check("hangs_on_one", "--timeout", "2"),
                                "did not finish within 2s", "it answered 50 of 126 cases",
                                "the first unanswered is case 50:")

    def test_timeout_from_config(self):
        self.assertHarnessError(self.check("hangs_on_one", config_extra={"timeout": 2}), "did not finish within 2s")
        self.assertHarnessError(self.check("hangs_on_one", config_extra={"timeout": "soon"}),
                                '"timeout" must be a positive number')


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
                found = json.load(f)["results"]["ignores-reserved"]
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
            result = smh("check", write_config(tmp, {"domain": "domain.json", "implementations": {"x": "true"}}))
        self.assertEqual(result.returncode, 2)
        self.assertIn('needs a "semantics" command, a "judge" command, or both', result.stderr)

    def test_semantics_without_observe_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "domain.json"), "w", encoding="utf-8") as f:
                json.dump({"fields": {"x": {"bool": True}}}, f)
            result = smh("check", write_config(tmp, {
                "domain": "domain.json", "semantics": "python3 -c pass", "implementations": {"x": "true"}}))
        self.assertEqual(result.returncode, 2)
        self.assertIn('"observe" list', result.stderr)


class ReportTest(unittest.TestCase):
    def test_report_says_what_was_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = os.path.join(tmp, "report.json")
            smh("check", "examples/dispatch/smh.json", "--report", report)
            smh_random = os.path.join(tmp, "random.json")
            smh("check", "examples/approvals/smh.json", "--report", smh_random, "--seed", "3")
            with open(report, encoding="utf-8") as f:
                exhaustive = json.load(f)
            with open(smh_random, encoding="utf-8") as f:
                random_run = json.load(f)
        run = exhaustive["run"]
        self.assertEqual((run["mode"], run["cases"], run["domainSize"], run["seed"]), ("exhaustive", 60, 60, None))
        self.assertEqual(run["observe"], ["queued"])
        self.assertEqual(run["judge"], "python3 judge.py")
        self.assertEqual(exhaustive["results"]["lowest-first"],
                         {"command": "python3 probe.py lowest", "mismatchCount": 0, "rejectionCount": 0,
                          "knownCount": 0, "mismatches": [], "rejections": [], "truncated": False})
        run = random_run["run"]
        self.assertEqual((run["mode"], run["cases"], run["domainSize"], run["seed"]), ("random", 1000, None, 3))


class OverrideTest(unittest.TestCase):
    def test_semantics_and_domain_can_be_overridden(self):
        # One config, used with another semantic model (here, another correct
        # gate) and with another domain (a 4-case slice of the gate's).
        result = smh("check", "examples/gate/smh.json", "--only", "python",
                     "--semantics", "python3 impl_python.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            small = os.path.join(tmp, "small.json")
            with open(small, "w", encoding="utf-8") as f:
                json.dump({"fields": {"decision": {"enum": ["deny"]}, "approval": {"optional": {"enum": ["granted"]}},
                                      "hasAgent": {"bool": True}, "guards": {"list": {"of": {"bool": True}, "maxLen": 0}}},
                           "observe": ["runs"]}, f)
            result = smh("check", "examples/gate/smh.json", "--only", "python", "--domain", small)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("on all 4 cases", result.stdout)

    def test_observe_can_be_overridden(self):
        # dispatch observes only "queued"; comparing "agent" too shows the two dispatchers differ.
        result = smh("check", "examples/dispatch/smh.json", "--only", "highest-first",
                     "--semantics", "python3 probe.py lowest", "--observe", "queued,agent")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("MISMATCH  highest-first", result.stdout)
        same = smh("check", "examples/dispatch/smh.json", "--only", "highest-first",
                   "--semantics", "python3 probe.py lowest", "--observe", "queued")
        self.assertIn("ok        highest-first", same.stdout)

    def test_judge_can_be_overridden(self):
        result = smh("check", "examples/dispatch/smh.buggy.json", "--judge", "python3 -c pass")
        self.assertEqual(result.returncode, 2)
        self.assertIn("did not answer", result.stderr)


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
        self.assertIn("on all 126 cases (4 known differences from the baseline)", result.stdout)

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


class FloatTest(unittest.TestCase):
    def test_float_domain(self):
        plain = list(Domain({"fields": {"x": {"float": {}}}}).sample(500, seed=1))
        xs = [c["input"]["x"] for c in plain]
        self.assertTrue(all(isinstance(x, float) for x in xs))            # no specials unless asked
        self.assertIn(5e-324, xs)                                           # boundary values mixed in
        special = [c["input"]["x"] for c in Domain({"fields": {"x": {"float": {"special": True}}}}).sample(500, seed=1)]
        self.assertTrue({"NaN", "Infinity", "-Infinity"} & set(x for x in special if isinstance(x, str)))
        bounded = Domain({"fields": {"x": {"float": {"min": 1.5, "max": 2.5}}}})
        self.assertTrue(all(1.5 <= c["input"]["x"] <= 2.5 for c in bounded.sample(300, seed=2)))
        self.assertIsNone(bounded.size())
        for c in bounded.shrink({"x": 2.25}):
            self.assertTrue(1.5 <= c["x"] <= 2.25)
        with self.assertRaises(DomainError):
            Domain({"fields": {"x": {"float": {"min": 2, "max": 1}}}})

    def test_tolerance(self):
        from smh.diff import diff
        d = Domain({"fields": {"n": {"int": [0, 1]}}, "observe": ["v", "k"],
                    "tolerance": {"v": {"rel": 1e-9}}})
        cases = [{"id": 0, "input": {"n": 0}}]
        model = {0: {"id": 0, "output": {"v": [1.0, 3.0], "k": 1.0}}}
        close = {0: {"id": 0, "output": {"v": [1.0 + 1e-12, 3.0], "k": 1.0}}}
        far = {0: {"id": 0, "output": {"v": [1.0, 3.1], "k": 1.0}}}
        untolerated = {0: {"id": 0, "output": {"v": [1.0, 3.0], "k": 1.0 + 1e-12}}}
        self.assertEqual(diff(cases, model, close, d.observe, d.tolerance), [])
        self.assertEqual(diff(cases, model, far, d.observe, d.tolerance)[0]["at"], "v[1]")
        self.assertEqual(diff(cases, model, untolerated, d.observe, d.tolerance)[0]["at"], "k")
        for bad in ({"v": -1}, {"v": {"rel": "x"}}, {"v": {"ulp": 1}}):
            with self.assertRaises(DomainError):
                Domain({"fields": {"n": {"int": [0, 1]}}, "observe": ["v"], "tolerance": bad})

    def test_non_finite_floats_match_their_string_form(self):
        self.assertTrue(DiffTest.same_values(float("nan"), "NaN"))
        self.assertTrue(DiffTest.same_values(float("-inf"), "-Infinity"))
        self.assertFalse(DiffTest.same_values(float("inf"), "-Infinity"))
        self.assertFalse(DiffTest.same_values(float("nan"), 0.0))

    def test_external_union_encoding(self):
        d = Domain({"fields": {"s": {"union": {"encoding": "external", "cases": {
            "push": {"x": {"int": [0, 1]}}, "pop": {}}}}}})
        self.assertEqual([c["input"]["s"] for c in d.cases()], [{"push": {"x": 0}}, {"push": {"x": 1}}, "pop"])
        self.assertIn({"s": {"push": {"x": 0}}}, list(d.shrink({"s": {"push": {"x": 1}}})))
        with self.assertRaises(DomainError):
            Domain({"fields": {"s": {"union": {"encoding": "sideways", "cases": {"a": {}}}}}})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_variance_needs_the_tolerance_and_catches_one_pass(self):
        ok = smh("check", "examples/variance/smh.json")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(ROOT, "examples", "variance", "domain.json"), encoding="utf-8") as f:
                strict = json.load(f)
            del strict["tolerance"]
            path = os.path.join(tmp, "strict.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(strict, f)
            no_tol = smh("check", "examples/variance/smh.json", "--domain", path)
        self.assertEqual(no_tol.returncode, 1)     # last-bit rounding differences
        buggy = smh("check", "examples/variance/smh.buggy.json", "--show", "1")
        self.assertEqual(buggy.returncode, 1)
        self.assertIn("ok        javascript-two-pass", buggy.stdout)
        self.assertIn("MISMATCH  javascript-one-pass: 324 of 341", buggy.stdout)


class ReviewFixesTest(unittest.TestCase):
    """Regressions for the code review's findings."""

    def test_zero_or_negative_sample_is_an_error(self):
        for n in ("0", "-3"):
            result = smh("check", "examples/gate/smh.json", "--sample", n)
            self.assertEqual(result.returncode, 2)
            self.assertIn("--sample must be at least 1", result.stderr)

    def test_missing_config_keys_are_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = smh("check", write_config(tmp, {"domain": "d.json", "semantics": "x"}))
            self.assertEqual(result.returncode, 2)
            self.assertIn('needs "implementations"', result.stderr)
            result = smh("check", write_config(tmp, {"semantics": "x", "implementations": {"a": "b"}}))
            self.assertIn('needs a "domain"', result.stderr)

    def test_non_utf8_output_is_a_protocol_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(GATE, "domain.json"), tmp)
            shutil.copy(os.path.join(GATE, "semantics.py"), tmp)
            with open(os.path.join(tmp, "bad.py"), "w", encoding="utf-8") as f:
                f.write("import sys\nfor l in sys.stdin:\n    sys.stdout.buffer.write(b'\\xff\\n')\n")
            config = write_config(tmp, {"domain": "domain.json", "semantics": "python3 semantics.py",
                                        "implementations": {"bad": "python3 bad.py"}})
            result = smh("check", config)
        self.assertEqual(result.returncode, 2)
        self.assertIn("subject 'python3 bad.py' wrote output that is not UTF-8", result.stderr)

    def test_nan_answers_agree(self):
        self.assertTrue(DiffTest.same_values(float("nan"), float("nan")))
        self.assertFalse(DiffTest.same_values(float("nan"), 0.0))

    def test_reach_is_unknown_for_lines_that_run_at_load_time(self):
        from smh.mutate import reach_probe
        src = "X = 1\n\ndef f(x, n=1):\n    if x:\n        return n\n    return 0\n\nclass C:\n    k = 2\n"
        self.assertIsNone(reach_probe("m.py", src, 1))      # module level
        self.assertIsNone(reach_probe("m.py", src, 3))      # def header (default argument)
        self.assertIsNone(reach_probe("m.py", src, 9))      # class attribute
        self.assertIsNotNone(reach_probe("m.py", src, 4))   # inside the function
        self.assertIsNone(reach_probe("g.c", "int k = 1;\nint f(void) {\n    return k;\n}\n", 1))

    def test_mutants_under_preprocessor_conditionals_are_not_called_equivalent(self):
        from smh.mutate import in_preprocessor_conditional
        c = "int f(int x) {\n#ifdef FAST\n    return x + 1;\n#endif\n    return x;\n}\n"
        self.assertEqual([in_preprocessor_conditional(c, n) for n in (1, 3, 5)], [False, True, False])

    def test_out_of_domain_repairs_are_deduplicated_across_batches(self):
        # minLen 2: a repaired sequence shorter than that is outside the domain and must still be unique.
        with tempfile.TemporaryDirectory() as tmp:
            domain = os.path.join(tmp, "d.json")
            with open(domain, "w", encoding="utf-8") as f:
                json.dump({"fields": {"steps": {"list": {"of": {"union": {"encoding": "external", "cases": {
                    "push": {"x": {"int": [0, 0]}}, "pop": {}}}}, "minLen": 2, "maxLen": 3}}},
                    "steps": "steps", "observe": ["steps"]}, f)
            small = smh("check", "examples/ringbuffer/smh.json", "--domain", domain, "--batch", "1")
            large = smh("check", "examples/ringbuffer/smh.json", "--domain", domain)
        self.assertEqual(small.returncode, 0, small.stdout + small.stderr)
        line = lambda r: [l for l in r.stdout.splitlines() if l.startswith("ok")]
        self.assertEqual(line(small), line(large))


@unittest.skipUnless(shutil.which("node") and shutil.which("patch"), "node or patch is not installed")
class MutateShrinkTest(unittest.TestCase):
    """smh mutate shrinks the input that kills a hand-written bug among random cases."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        shutil.copytree(os.path.join(ROOT, "examples", "preview"), os.path.join(self.tmp, "preview"))
        src_path = os.path.join(self.tmp, "preview", "preview.js")
        with open(src_path, encoding="utf-8") as f:
            src = f.read()
        old = "  const chars = Array.from(text)\n  return chars.length <= limit ? text : chars.slice(0, limit).join('') + '\u2026'"
        new = "  return text.length <= limit ? text : text.slice(0, limit) + '\u2026'"
        self.assertIn(old, src)
        import difflib
        diff = difflib.unified_diff(src.splitlines(True), src.replace(old, new).splitlines(True),
                                    "a/preview/preview.js", "b/preview/preview.js")
        with open(os.path.join(self.tmp, "utf16.diff"), "w", encoding="utf-8") as f:
            f.write("# counts UTF-16 units instead of characters\n" + "".join(diff))

    def mutate(self, *args):
        return smh("mutate", "preview/smh.json", "--patch", "utf16.diff", *args, cwd=self.tmp)

    def test_killing_input_is_shrunk(self):
        result = self.mutate("--report", "r.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("KILLED    utf16.diff: counts UTF-16 units instead of characters", result.stdout)
        self.assertIn('e.g. {"text": "\U0001f600", "limit": 1} (shrunk)', result.stdout)
        with open(os.path.join(self.tmp, "r.json"), encoding="utf-8") as f:
            bug = json.load(f)["mutants"][0]
        self.assertEqual((bug["example"], bug["exampleShrunk"], bug["patch"]),
                         ({"text": "\U0001f600", "limit": 1}, True, True))

    def test_no_shrink(self):
        result = self.mutate("--no-shrink")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("KILLED    utf16.diff", result.stdout)
        self.assertNotIn("(shrunk)", result.stdout)


class LargeDomainTest(unittest.TestCase):
    def counter(self, size, impl_offset):
        """A domain of `size` ints; the implementation adds `impl_offset` to the right answer."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        with open(os.path.join(tmp, "domain.json"), "w", encoding="utf-8") as f:
            json.dump({"fields": {"n": {"int": [0, size - 1]}}, "observe": ["x"]}, f)
        with open(os.path.join(tmp, "sub.py"), "w", encoding="utf-8") as f:
            f.write("import json, sys\nk = int(sys.argv[1])\nfor l in sys.stdin:\n"
                    "    c = json.loads(l); print(json.dumps({'id': c['id'], 'output': {'x': c['input']['n'] + k}}))\n")
        return write_config(tmp, {"domain": "domain.json", "semantics": "python3 sub.py 0",
                                  "implementations": {"impl": f"python3 sub.py {impl_offset}"}}), tmp

    def test_batches_give_the_same_result(self):
        config, tmp = self.counter(1000, 0)
        for batch in ("1000", "97"):
            result = smh("check", config, "--batch", batch, "--report", os.path.join(tmp, "r.json"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("on all 1000 cases", result.stdout)
            with open(os.path.join(tmp, "r.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["run"]["batch"], int(batch))

    def test_stored_failures_are_capped_but_counted(self):
        config, tmp = self.counter(12000, 1)
        report = os.path.join(tmp, "r.json")
        result = smh("check", config, "--batch", "5000", "--report", report)
        self.assertEqual(result.returncode, 1)
        self.assertIn("12000 of 12000 cases differ", result.stdout)
        self.assertIn("the report keeps the first 10000", result.stdout)
        with open(report, encoding="utf-8") as f:
            res = json.load(f)["results"]["impl"]
        self.assertEqual((res["mismatchCount"], len(res["mismatches"]), res["truncated"]), (12000, 10000, True))

    def test_large_exhaustive_run_gets_a_note(self):
        config, _ = self.counter(1_500_000, 0)
        result = smh("check", config, "--semantics", "python3 -c 'import sys; sys.exit(3)'", "--batch", "64")
        self.assertEqual(result.returncode, 2)
        self.assertIn("note: checking all 1500000 cases in batches of 64", result.stderr)

    def test_repair_across_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            domain = os.path.join(tmp, "finite.json")
            with open(domain, "w", encoding="utf-8") as f:
                json.dump({"fields": {"steps": {"list": {"of": {"union": {"encoding": "external", "cases": {
                    "push": {"x": {"int": [0, 2]}}, "pop": {}}}}, "maxLen": 6}}},
                    "steps": "steps", "observe": ["steps"]}, f)
            result = smh("check", "examples/ringbuffer/smh.json", "--domain", domain, "--batch", "1000")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("on all 1321 valid cases (of 5461)", result.stdout)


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
                mismatches = json.load(f)["results"]["javascript-utf16"]["mismatches"]
        self.assertIn('{"text": "😀", "limit": 1}', result.stdout)
        self.assertTrue(any(m.get("shrunk", {}).get("input") == {"text": "😀", "limit": 1} for m in mismatches))


@unittest.skipUnless(LAKE, "Lean (lake) is not installed")
class LeanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for folder in ("examples/gate/lean", "examples/dispatch/lean", "examples/ringbuffer/lean",
                       "examples/variance/lean", "tests/lean_f64"):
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


class MutantGenerationTest(unittest.TestCase):
    def test_comments_and_strings_are_not_mutated(self):
        from smh.mutate import mutants
        js = "// a < b\nconst s = 'x && y' + \"1 == 2\"\nif (a < b && c) f(1)\n/* true */\n"
        found = {(m.line, m.operator) for m in mutants("x.js", js)}
        self.assertNotIn((1, "< to <="), found)          # in a comment
        self.assertNotIn((2, "&& to ||"), found)          # in a string
        self.assertNotIn((2, "== to !="), found)          # in a string
        self.assertIn((2, "+ to -"), found)               # between the strings: code
        self.assertFalse([f for f in found if f[0] == 4], found)  # block comment
        self.assertIn((3, "< to <="), found)
        self.assertIn((3, "&& to ||"), found)
        self.assertIn((3, "constant + 1"), found)
        py = '"""a doc with and, or, not, True"""\n# x < y\nif a < b and not c:\n    total += 1\n'
        found = {(m.line, m.operator) for m in mutants("x.py", py)}
        self.assertTrue(all(line >= 3 for line, _ in found), found)
        self.assertIn((3, "and to or"), found)
        self.assertIn((3, "not dropped"), found)
        self.assertIn((4, "statement deleted"), found)

    def test_equivalence_ignores_positions_but_not_behavior(self):
        # Python 3.11+ records column positions in code objects; they must not
        # make an equivalent mutant look different.
        from smh.mutate import compiled_form
        base = "def f(x):\n    def g():\n        return x\n    return True\n"
        same = "def f(x):\n    def g():\n        return (x)\n    return (True)\n"
        other = "def f(x):\n    def g():\n        return x\n    return False\n"
        nested = "def f(x):\n    def g():\n        return x + 1\n    return True\n"
        self.assertEqual(compiled_form("m.py", base), compiled_form("m.py", same))
        self.assertNotEqual(compiled_form("m.py", base), compiled_form("m.py", other))
        self.assertNotEqual(compiled_form("m.py", base), compiled_form("m.py", nested))

    def test_line_range_limits_the_mutants(self):
        from smh.mutate import mutants
        text = open(os.path.join(GATE, "impl_python.py"), encoding="utf-8").read()
        self.assertTrue(all(10 <= m.line <= 15 for m in mutants("impl_python.py", text, (10, 15))))


@unittest.skipUnless(shutil.which("patch"), "patch is not installed")
class MutateTest(unittest.TestCase):
    """smh mutate, run on a copy of the gate example so the repository is never touched."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.gate = os.path.join(self.tmp, "gate")
        shutil.copytree(GATE, self.gate, ignore=shutil.ignore_patterns("lean", "__pycache__"))
        self.source = os.path.join(self.gate, "impl_python.py")
        with open(self.source, encoding="utf-8") as f:
            self.original = f.read()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def mutate(self, *args):
        return smh("mutate", os.path.join(self.gate, "smh.json"), "--impl", "python",
                   "--source", self.source + ":10-23", *args)

    def assertRestored(self):
        with open(self.source, encoding="utf-8") as f:
            self.assertEqual(f.read(), self.original)
        self.assertFalse(os.path.exists(self.source + ".smh-mutate-backup"))

    def test_strong_check_kills_every_mutant(self):
        report = os.path.join(self.tmp, "mutants.json")
        result = self.mutate("--report", report, "--min-score", "100")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the check kills 8 of 8 valid mutants (100%) on all 126 cases", result.stdout)
        self.assertRestored()
        with open(report, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["score"], {"killed": 8, "crashed": 0, "timeout": 0, "survived": 0, "invalid": 0,
                                         "equivalent": 0, "valid": 8, "detected": 8, "percent": 100.0})
        self.assertEqual(data["run"]["implementation"], "python")
        self.assertTrue(all(m["status"] == "killed" and m["detail"] for m in data["mutants"]))

    def test_blind_domain_lets_a_mutant_survive(self):
        # hasAgent is always true here, so the check cannot see the hasAgent test change.
        with open(os.path.join(self.gate, "domain.json"), encoding="utf-8") as f:
            domain = json.load(f)
        domain["fields"]["hasAgent"] = {"enum": [True]}
        blind = os.path.join(self.tmp, "blind.json")
        with open(blind, "w", encoding="utf-8") as f:
            json.dump(domain, f)
        result = self.mutate("--domain", blind, "--min-score", "100")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("SURVIVED", result.stdout)
        self.assertIn("+ if approval is None and not has_agent:", result.stdout)
        # The line runs (hasAgent is read), but no case shows the change.
        self.assertIn("cases run this line", result.stdout)
        self.assertRestored()

    def test_unreached_lines_are_diagnosed(self):
        # Without "ask", the lines that handle approvals never run.
        with open(os.path.join(self.gate, "domain.json"), encoding="utf-8") as f:
            domain = json.load(f)
        domain["fields"]["decision"] = {"enum": ["allow", "deny"]}
        blind = os.path.join(self.tmp, "no-ask.json")
        with open(blind, "w", encoding="utf-8") as f:
            json.dump(domain, f)
        report = os.path.join(self.tmp, "mutants.json")
        result = self.mutate("--domain", blind, "--report", report)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no case runs this line: widen the domain", result.stdout)
        with open(report, encoding="utf-8") as f:
            survivors = [m for m in json.load(f)["mutants"] if m["status"] == "survived"]
        self.assertTrue(survivors)
        self.assertTrue(all(m["reach"]["reached"] is False and m["line"] in (13, 15) for m in survivors))
        self.assertRestored()

    def write_patch(self, name, description, old, new):
        """A unified diff of impl_python.py, relative to the copy's parent directory."""
        import difflib
        mutated = self.original.replace(old, new)
        self.assertNotEqual(mutated, self.original)
        diff = difflib.unified_diff(self.original.splitlines(True), mutated.splitlines(True),
                                    "a/gate/impl_python.py", "b/gate/impl_python.py")
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"# {description}\n" + "".join(diff))
        return name

    def mutate_patches(self, *args):
        return smh("mutate", "gate/smh.json", "--impl", "python", *args, cwd=self.tmp)

    def test_hand_written_bugs(self):
        caught = self.write_patch("ignores-agent.diff", "An ask runs without an agent.",
                                  "if approval is None or not has_agent:", "if approval is None:")
        missed = self.write_patch("two-guards.diff", "Only the first two guards are consulted.",
                                  "for denies in self.guards:", "for denies in self.guards[:2]:")
        report = os.path.join(self.tmp, "bugs.json")
        result = self.mutate_patches("--patch", caught, "--patch", missed, "--report", report)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SURVIVED  gate/impl_python.py:20:1  two-guards.diff: Only the first two guards are consulted.",
                      result.stdout)
        self.assertIn("the check kills 1 of 2 valid mutants", result.stdout)
        with open(report, encoding="utf-8") as f:
            statuses = {m["label"].split(":")[0]: m["status"] for m in json.load(f)["mutants"]}
        self.assertEqual(statuses, {"ignores-agent.diff": "killed", "two-guards.diff": "survived"})
        self.assertRestored()

        # Lists of three guards show the bug.
        with open(os.path.join(self.gate, "domain.json"), encoding="utf-8") as f:
            domain = json.load(f)
        domain["fields"]["guards"]["list"]["maxLen"] = 3
        with open(os.path.join(self.tmp, "three.json"), "w", encoding="utf-8") as f:
            json.dump(domain, f)
        result = self.mutate_patches("--patch", missed, "--domain", "three.json")
        self.assertIn("the check kills 1 of 1 valid mutants (100%)", result.stdout)
        self.assertRestored()

    def test_inserted_lines_are_shown_as_inserted(self):
        added = self.write_patch("added.diff", "A harmless extra line.",
                                 "    def execute(self, decision, approval, has_agent):\n",
                                 "    def execute(self, decision, approval, has_agent):\n        has_agent = has_agent\n")
        result = self.mutate_patches("--patch", added)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("(lines inserted here)", result.stdout)
        self.assertIn("+ has_agent = has_agent", result.stdout)
        self.assertRestored()

    def test_invalid_and_equivalent_patches_do_not_count(self):
        broken = self.write_patch("broken.diff", "Does not parse.", "def execute(self,", "def execute(self,,")
        same = self.write_patch("same.diff", "Same bytecode.", "return True\n", "return (True)\n")
        result = self.mutate_patches("--patch", broken, "--patch", same)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("the check kills 0 of 0 valid mutants", result.stdout)
        self.assertIn("invalid 1, equivalent 1", result.stdout)
        self.assertRestored()

    def test_patch_paths_must_be_relative(self):
        path = os.path.join(self.tmp, "abs.diff")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"--- {self.source}\n+++ {self.source}\n@@ -1 +1 @@\n-x\n+y\n")
        result = self.mutate_patches("--patch", "abs.diff")
        self.assertEqual(result.returncode, 2)
        self.assertIn("must be relative", result.stderr)
        self.assertRestored()

    def test_check_must_pass_before_mutating(self):
        result = smh("mutate", os.path.join(self.gate, "smh.json"), "--impl", "python", "--source", self.source,
                     "--semantics", "python3 impl_js/probe.js")
        self.assertEqual(result.returncode, 2)
        result = smh("mutate", os.path.join(self.gate, "smh.buggy.json"),
                     "--source", os.path.join(self.gate, "impl_js", "gate.js"))
        if shutil.which("node"):
            self.assertEqual(result.returncode, 2)
            self.assertIn("does not pass on the unmutated", result.stderr)
        self.assertRestored()

    def test_interrupted_run_is_detected(self):
        with open(self.source + ".smh-mutate-backup", "w", encoding="utf-8") as f:
            f.write(self.original)
        result = self.mutate()
        self.assertEqual(result.returncode, 2)
        self.assertIn("an earlier `smh mutate` run was interrupted", result.stderr)

    def test_unexecuted_code_is_flagged(self):
        # semantics.py is not part of the python implementation: no mutant there can be killed.
        result = smh("mutate", os.path.join(self.gate, "smh.json"), "--impl", "python",
                     "--source", os.path.join(self.gate, "semantics.py"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no case runs this line", result.stdout)
        self.assertNotIn("cases run this line", result.stdout)


# An item lookup: index must be inside the list.
LOOKUP_SEMANTICS = """import json, sys
pre = sys.argv[1:] == ["precondition"]
for line in sys.stdin:
    c = json.loads(line); i = c["input"]
    if pre:
        ok = i["index"] < len(i["items"])
        a = {"id": c["id"], "valid": ok} if ok else {"id": c["id"], "valid": False, "reason": "index out of range"}
    else:
        a = {"id": c["id"], "output": {"item": i["items"][i["index"]]}}   # crashes on an invalid input
    print(json.dumps(a))
"""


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


class DiffTest(unittest.TestCase):
    @staticmethod
    def same_values(a, b):
        from smh.diff import same
        return same(a, b)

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

    def test_error_against_value_points_at_the_step(self):
        a = {"steps": [{"value": 1}]}
        self.assertEqual(first_difference(a, {"steps": [{"error": "IndexError"}]}), "steps[0]")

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
            pinned = smh("trace", "pin", trace, "--root", tmp)
            self.assertEqual(pinned.returncode, 0)
            # The pinned span is shown, so an off-by-one is visible.
            self.assertIn("first: line two", pinned.stdout)
            self.assertIn("last:  line three", pinned.stdout)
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
