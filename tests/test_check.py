"""smh check: comparison, robustness, judges, reports, overrides, floats, large domains.

Run all tests with:  python3 -m unittest discover -s tests
"""
import math

from helpers import *  # noqa: F401,F403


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


class ParallelTest(unittest.TestCase):
    """Large runs go to several copies of a subject at once."""

    IMPL = ("import json, os, sys\n"
            "with open(sys.argv[1], 'a') as f: f.write(str(os.getpid()) + '\\n')\n"
            "for l in sys.stdin:\n"
            "    c = json.loads(l); x = c['input']['x']\n"
            "    if x == 777 and len(sys.argv) > 2: sys.exit(3)\n"
            "    print(json.dumps({'id': c['id'], 'output': {'y': x * 2}}))\n")

    def run_check(self, *args, crash=False):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "domain.json"), "w", encoding="utf-8") as f:
                json.dump({"fields": {"x": {"int": [0, 1999]}}, "observe": ["y"]}, f)
            with open(os.path.join(tmp, "impl.py"), "w", encoding="utf-8") as f:
                f.write(self.IMPL)
            crash_arg = " crash" if crash else ""
            config = write_config(tmp, {"domain": "domain.json", "semantics": "python3 impl.py model.pids",
                                        "implementations": {"impl": f"python3 impl.py impl.pids{crash_arg}"}})
            result = smh("check", config, *args)
            pids_file = os.path.join(tmp, "impl.pids")
            pids = set()
            if os.path.exists(pids_file):
                with open(pids_file, encoding="utf-8") as f:
                    pids = set(f.read().split())
        return result, pids

    def test_chunks(self):
        from smh.runner import MIN_CHUNK, chunks
        cases = list(range(10 * MIN_CHUNK + 3))
        parts = chunks(cases, 4)
        self.assertEqual(len(parts), 4)
        self.assertEqual(sum(parts, []), cases)
        self.assertEqual(len(chunks(cases[:2 * MIN_CHUNK - 1], 8)), 1)   # too few cases to split
        self.assertEqual(len(chunks(cases, 1)), 1)

    def test_runs_are_split_and_merged(self):
        result, pids = self.run_check("--jobs", "4")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("on all 2000 cases", result.stdout)
        self.assertEqual(len(pids), 4)
        result, pids = self.run_check("--jobs", "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(pids), 1)

    def test_crash_in_one_chunk_names_the_case(self):
        result, _ = self.run_check("--jobs", "4", crash=True)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('it crashes on case 777: {"x": 777}', result.stderr)

    def test_jobs_must_be_positive(self):
        result, _ = self.run_check("--jobs", "0")
        self.assertEqual(result.returncode, 2)
        self.assertIn('"jobs" must be a positive integer', result.stderr)


class ErrorComparisonTest(unittest.TestCase):
    def test_errors_agree_unless_compared(self):
        from smh.diff import diff
        cases = [{"id": 0, "input": {}}]
        model = {0: {"id": 0, "error": "ValueError"}}
        impl = {0: {"id": 0, "error": "OverflowError"}}
        self.assertEqual(diff(cases, model, impl, ["r"]), [])
        (m,) = diff(cases, model, impl, ["r"], compare_errors=True)
        self.assertEqual((m["semantics"], m["implementation"]), ({"error": "ValueError"}, {"error": "OverflowError"}))
        self.assertEqual(diff(cases, model, {0: {"id": 0, "error": "ValueError"}}, ["r"], compare_errors=True), [])
        self.assertTrue(Domain({"fields": {"n": {"bool": True}}, "compareErrors": True}).compare_errors)
        with self.assertRaises(DomainError):
            Domain({"fields": {"n": {"bool": True}}, "compareErrors": "yes"})

    def test_semantics_override_is_named_in_the_output(self):
        result = smh("check", "examples/gate/smh.json", "--only", "c", "--semantics", "python3 impl_python.py")
        self.assertIn("ok        c: agrees with the --semantics reference on all 126 cases", result.stdout)


class IntEdgesTest(unittest.TestCase):
    def test_own_edges_and_neighbors(self):
        d = Domain({"fields": {"n": {"int": {"min": 0, "max": None, "edges": [3652059]}}}})
        values = {c["input"]["n"] for c in d.sample(3000, seed=1)}
        self.assertTrue({3652058, 3652059, 3652060} & values)
        self.assertEqual(Domain({"fields": {"n": {"int": {"min": 0, "max": 3}}}}).size(), 4)
        for bad in ({"min": 0, "max": 3, "edges": [9]}, {"min": 0, "edges": ["x"]}, {"lo": 0}):
            with self.assertRaises(DomainError):
                Domain({"fields": {"n": {"int": bad}}})


class DigitSpreadTest(unittest.TestCase):
    def test_every_digit_count_is_drawn(self):
        d = Domain({"fields": {"n": {"int": {"min": -2 ** 127, "max": 2 ** 127 - 1, "spread": "digits"}}}})
        self.assertIsNone(d.size())                       # random-only
        values = [c["input"]["n"] for c in d.sample(4000, seed=1)]
        self.assertTrue(all(-2 ** 127 <= v < 2 ** 127 for v in values))
        self.assertEqual({len(str(abs(v))) for v in values}, set(range(1, 40)))
        self.assertTrue(any(v < 0 for v in values) and any(v > 0 for v in values))
        with self.assertRaises(DomainError):
            Domain({"fields": {"n": {"int": {"min": 0, "max": 9, "spread": "log"}}}})

    def test_shrunk_note_without_a_report(self):
        result = smh("check", "examples/preview/smh.buggy.json", "--show", "1")
        self.assertIn("--report keeps the original)", result.stdout)


class SubjectProcessTest(unittest.TestCase):
    def test_a_subject_that_cannot_run_is_a_start_error(self):
        from smh.runner import SubjectError, run_subject
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "probe.sh")
            with open(script, "w") as f:
                f.write("#!/bin/sh\n")                     # not executable
            with self.assertRaises(SubjectError) as caught:
                run_subject(script, [{"id": 0, "input": {}}])
        self.assertEqual(caught.exception.kind, "start")
        self.assertIn("cannot start subject", str(caught.exception))

    def test_a_timeout_stops_what_the_subject_started(self):
        from smh.runner import SubjectError, run_subject
        marker = f"smh-test-{os.getpid()}"
        with self.assertRaises(SubjectError) as caught:
            run_subject(f'sh -c "sleep 37 & exec sleep 37 # {marker}"', [{"id": 0, "input": {}}], timeout=1)
        self.assertEqual(caught.exception.kind, "timeout")
        left = subprocess.run(["pgrep", "-f", "sleep 37"], capture_output=True, text=True).stdout.split()
        self.assertEqual(left, [])


class EmptyCommandTest(unittest.TestCase):
    def test_an_empty_override_removes_the_command(self):
        result = smh("check", "examples/gate/smh.json", "--judge", "", "--only", "python")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = smh("check", "examples/gate/smh.json", "--semantics", "")
        self.assertEqual(result.returncode, 2)
        self.assertIn('needs a "semantics" command, a "judge" command, or both', result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_empty_commands_in_a_config_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(GATE, "domain.json"), tmp)
            for config, message in (({"semantics": "python3 x.py", "implementations": {"a": ""}},
                                     "implementation 'a' needs a command"),
                                    ({"semantics": "python3 x.py", "precondition": " ", "implementations": {"a": "x"}},
                                     '"precondition" must be a command')):
                path = write_config(tmp, {"domain": "domain.json", **config})
                result = smh("check", path)
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)
                self.assertNotIn("Traceback", result.stderr)


class UnicodeLinesTest(unittest.TestCase):
    def test_line_separators_inside_strings(self):
        # U+2028 and U+0085 are line breaks for str.splitlines() and readline, not for the protocol.
        echo = ("python3 -c \"import json,sys\nfor l in sys.stdin:\n c=json.loads(l)\n"
                " print(json.dumps({'id':c['id'],'output':c['input']}, ensure_ascii=False))\"")
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "domain.json"), "w", encoding="utf-8") as f:
                json.dump({"fields": {"s": {"string": {"alphabet": "a\u2028\u0085\u2029\u007f", "maxLen": 2}}},
                           "observe": ["s"]}, f)
            impls = {"python": echo}
            if shutil.which("node"):
                impls["node"] = ("node -e \"require('readline').createInterface({input:process.stdin})"
                                 ".on('line',l=>{const c=JSON.parse(l);console.log(JSON.stringify({id:c.id,output:c.input}))})\"")
            config = write_config(tmp, {"domain": "domain.json", "semantics": echo, "implementations": impls})
            result = smh("check", config)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("on all 31 cases", result.stdout)

    def test_invisible_characters_are_escaped_on_the_console(self):
        from smh.cli import _json
        value = {"s": "a\u007f\u200b\u2028\ufeffé😀"}
        self.assertEqual(_json(value), '{"s": "a\\u007f\\u200b\\u2028\\ufeffé😀"}')
        self.assertEqual(json.loads(_json(value, indent=2)), value)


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

    def test_negative_zero_and_own_edges(self):
        def zeros(spec):
            xs = [c["input"]["x"] for c in Domain({"fields": {"x": {"float": spec}}}).sample(3000, seed=1)]
            return {math.copysign(1, x) for x in xs if x == 0}, xs
        self.assertEqual(zeros({})[0], {1.0, -1.0})
        self.assertEqual(zeros({"min": 0})[0], {1.0})          # -0.0 is below 0.0
        self.assertEqual(zeros({"max": -0.0})[0], {-1.0})
        self.assertIn(1e21, zeros({"edges": [1e21, 1e-7]})[1])
        for bad in ({"edges": [5], "max": 1}, {"edges": ["NaN"]}, {"edges": "1e21"}, {"edges": [True]}):
            with self.assertRaises(DomainError):
                Domain({"fields": {"x": {"float": bad}}})

    def test_signed_zero_is_opt_in_per_field(self):
        from smh.diff import diff
        cases = [{"id": 0, "input": {"n": 0}}]
        model = {0: {"id": 0, "output": {"a": -0.0, "b": [0.0, -0.0], "c": 1.0}}}
        impl = {0: {"id": 0, "output": {"a": 0, "b": [0.0, -0.0], "c": 1.0 + 1e-12}}}
        loose = Domain({"fields": {"n": {"int": [0, 0]}}, "observe": ["a", "b", "c"], "tolerance": {"c": 1e-9}})
        self.assertEqual(diff(cases, model, impl, loose.observe, loose.tolerance), [])
        strict = Domain({"fields": {"n": {"int": [0, 0]}}, "observe": ["a", "b", "c"],
                         "tolerance": {"c": 1e-9}, "signedZero": ["a", "b", "c"]})
        self.assertEqual([m["at"] for m in diff(cases, model, impl, strict.observe, strict.tolerance)], ["a"])
        impl[0]["output"]["b"] = [-0.0, -0.0]
        impl[0]["output"]["a"] = -0.0
        self.assertEqual(diff(cases, model, impl, strict.observe, strict.tolerance)[0]["at"], "b[0]")
        with self.assertRaises(DomainError):
            Domain({"fields": {"n": {"int": [0, 0]}}, "signedZero": "a"})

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



@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TreeExampleTest(unittest.TestCase):
    def test_iterative_summary_agrees_on_all_small_trees(self):
        result = smh("check", "examples/tree/smh.json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("on all 7204 cases", result.stdout)

    def test_preorder_bug_shrinks_to_a_two_node_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = os.path.join(tmp, "r.json")
            result = smh("check", "examples/tree/smh.buggy.json", "--domain", "examples/tree/domain.random.json",
                         "--report", report)
            self.assertEqual(result.returncode, 1)
            with open(report, encoding="utf-8") as f:
                mismatches = json.load(f)["results"]["javascript-preorder"]["mismatches"]
        smallest = min((m["shrunk"]["input"]["tree"] for m in mismatches if "shrunk" in m),
                       key=lambda t: len(json.dumps(t)))
        self.assertEqual(json.dumps(smallest).count("node"), 2)


if __name__ == "__main__":
    unittest.main()
