"""Mutation testing: generated mutants, patches, reach, shrinking.

Run all tests with:  python3 -m unittest discover -s tests
"""
from helpers import *  # noqa: F401,F403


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

    def test_statements_deleted_in_javascript_without_semicolons(self):
        from smh.mutate import mutants
        js = "x = 1\nf(x)\ny = a +\n  b\nz = q\n(foo)()\nw = 2;\n"
        deleted = {m.line for m in mutants("x.js", js) if m.operator == "statement deleted"}
        # Not y (it goes on), not z (the next line starts with "(": a call on q).
        self.assertEqual(deleted, {1, 2, 7})
        self.assertFalse([m for m in mutants("x.c", "x = 1\n") if m.operator == "statement deleted"])

    def test_mutants_in_assertions_are_labeled(self):
        from smh.mutate import mutants
        py = "def f(x):\n    assert x < 3\n    return x < 3\n"
        labels = {(m.line, m.operator) for m in mutants("x.py", py)}
        self.assertIn((2, "< to <= (in an assert)"), labels)
        self.assertIn((3, "< to <="), labels)

    def test_raise_and_throw_are_deleted(self):
        from smh.mutate import mutants
        py = "def f(x):\n    if x < 0:\n        raise ValueError('negative')\n    return x\n"
        deleted = {(m.line, m.after) for m in mutants("x.py", py) if m.operator == "statement deleted"}
        self.assertEqual(deleted, {(3, "        pass")})
        js = "function f(x) {\n  if (x > 9) {\n    throw new Error('big')\n  }\n  return x\n}\n"
        deleted = {(m.line, m.after) for m in mutants("x.js", js) if m.operator == "statement deleted"}
        self.assertEqual(deleted, {(3, "    ;")})

    def test_reach_explains_load_time_lines(self):
        from smh import mutate
        src = "import json\nALIAS = json.dumps\n\ndef f(x):\n    return x + 1\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.py")
            with open(path, "w", encoding="utf-8") as f:
                f.write(src)
            cand = mutate.Candidate("statement deleted", path, 2, 1, "ALIAS = json.dumps", "pass", {path: src})
            with mutate.SourceGuard(path) as guard:
                never = lambda locate, shrink: mutate.Outcome("survived", "", None)
                reach = mutate._reach(cand, {path: guard}, never)
        self.assertIsNone(reach["reached"])
        self.assertIn("runs when the module loads", reach["detail"])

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
        with open(os.path.join(GATE, "impl_python.py"), encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(all(10 <= m.line <= 15 for m in mutants("impl_python.py", text, (10, 15))))


@unittest.skipUnless(shutil.which("patch"), "patch is not installed")
class MutateTest(unittest.TestCase):
    """smh mutate, run on a copy of the gate example so the repository is never touched."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.gate = os.path.join(self.tmp, "gate")
        shutil.copytree(GATE, self.gate, ignore=shutil.ignore_patterns("lean", "__pycache__", "target"))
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
        self.assertEqual(data["score"], {"killed": 8, "crashed": 0, "timeout": 0, "fixes-known": 0, "survived": 0, "invalid": 0,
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
        self.assertIn("cases run these lines", result.stdout)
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
        self.assertIn("no case runs these lines: widen the domain", result.stdout)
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

    def test_a_mutant_that_removes_known_differences(self):
        # The implementation has a known bug, in the baseline; a patch fixing it
        # adds no new failure, but the known ones disappear: detected, not a survivor.
        buggy = self.original.replace("if approval is None or not has_agent:", "if approval is None:")
        with open(self.source, "w", encoding="utf-8") as f:
            f.write(buggy)
        self.original = buggy
        base = os.path.join(self.tmp, "known.json")
        self.assertEqual(smh("check", "gate/smh.json", "--only", "python", "--report", base, cwd=self.tmp).returncode, 1)
        fix = self.write_patch("fix.diff", "The fix.", "if approval is None:", "if approval is None or not has_agent:")
        report = os.path.join(self.tmp, "m.json")
        result = self.mutate_patches("--patch", fix, "--baseline", base, "--report", report)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("FIXES-KNOWN fix.diff: The fix.", result.stdout)
        self.assertIn("removed known differences 1", result.stdout)
        with open(report, encoding="utf-8") as f:
            (m,) = json.load(f)["mutants"]
        self.assertEqual(m["status"], "fixes-known")
        self.assertRegex(m["detail"], r"^\d+ known differences no longer occur$")
        self.assertRestored()

    def test_hand_written_bugs(self):
        caught = self.write_patch("ignores-agent.diff", "An ask runs without an agent.",
                                  "if approval is None or not has_agent:", "if approval is None:")
        missed = self.write_patch("two-guards.diff", "Only the first two guards are consulted.",
                                  "for denies in self.guards:", "for denies in self.guards[:2]:")
        report = os.path.join(self.tmp, "bugs.json")
        result = self.mutate_patches("--patch", caught, "--patch", missed, "--report", report)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SURVIVED  1 reached: cases run these lines", result.stdout)
        self.assertIn("  gate/impl_python.py:20:1  two-guards.diff: Only the first two guards are consulted.",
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

    def test_parallel_workers_match_one_at_a_time(self):
        reports = []
        for jobs in ("1", "4"):
            report = os.path.join(self.tmp, f"m{jobs}.json")
            result = self.mutate("--jobs", jobs, "--report", report)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("one at a time", result.stderr)
            with open(report, encoding="utf-8") as f:
                reports.append([(m["line"], m["label"], m["status"], m.get("reach")) for m in json.load(f)["mutants"]])
        self.assertEqual(reports[0], reports[1])
        self.assertRestored()

    def test_absolute_implementation_path_runs_one_at_a_time(self):
        # In a copy, an absolute path would still run the original file.
        with open(os.path.join(self.gate, "smh.json"), encoding="utf-8") as f:
            config = json.load(f)
        config["implementations"]["python"] = f"python3 {self.source}"
        with open(os.path.join(self.gate, "smh.json"), "w", encoding="utf-8") as f:
            json.dump(config, f)
        result = self.mutate("--jobs", "4")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("note: trying mutants one at a time", result.stderr)
        self.assertIn("which a copy of", result.stderr)
        self.assertRestored()

    def test_copies_that_still_run_the_original_are_noticed(self):
        # The command names only a relative file, but that file runs the
        # original by its absolute path: a copy would test unmutated code.
        with open(os.path.join(self.gate, "run.py"), "w", encoding="utf-8") as f:
            f.write(f"import runpy\nrunpy.run_path({self.source!r}, run_name='__main__')\n")
        with open(os.path.join(self.gate, "smh.json"), encoding="utf-8") as f:
            config = json.load(f)
        config["implementations"]["python"] = "python3 run.py"
        with open(os.path.join(self.gate, "smh.json"), "w", encoding="utf-8") as f:
            json.dump(config, f)
        reports = []
        for jobs in ("1", "4"):
            report = os.path.join(self.tmp, f"m{jobs}.json")
            result = self.mutate("--jobs", jobs, "--report", report)
            self.assertEqual(result.returncode, 0, result.stderr)
            with open(report, encoding="utf-8") as f:
                reports.append([(m["line"], m["label"], m["status"]) for m in json.load(f)["mutants"]])
        self.assertIn("the check still runs the original", result.stderr)
        self.assertEqual(reports[0], reports[1])
        self.assertTrue(any(status == "killed" for _, _, status in reports[1]))
        self.assertRestored()

    def test_subjects_do_not_write_bytecode(self):
        # Same-size mutants written within a second would otherwise share a
        # stale .pyc; smh turns bytecode writing off for its subjects.
        with open(os.path.join(self.gate, "smh.json"), encoding="utf-8") as f:
            config = json.load(f)
        config["implementations"]["python"] = (
            "python3 -c \"import os,runpy,sys; sys.exit(3) if os.environ.get('PYTHONDONTWRITEBYTECODE') != '1' "
            "else runpy.run_path('impl_python.py', run_name='__main__')\"")
        with open(os.path.join(self.gate, "smh.json"), "w", encoding="utf-8") as f:
            json.dump(config, f)
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        result = subprocess.run([sys.executable, "-m", "smh", "mutate", os.path.join(self.gate, "smh.json"),
                                 "--impl", "python", "--source", self.source + ":10-23", "--max", "2"],
                                capture_output=True, text=True, env={**env, "PYTHONPATH": ROOT})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_crash_detail_keeps_the_reason_and_report_records_workers(self):
        # A mutant that breaks the module at import: its detail ends with the error.
        patch = self.write_patch("import.diff", "Breaks at import.", "class Gate", "raise RuntimeError('boom at import')\nclass Gate")
        report = os.path.join(self.tmp, "c.json")
        result = self.mutate_patches("--patch", patch, "--report", report, "--jobs", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(report, encoding="utf-8") as f:
            data = json.load(f)
        (m,) = data["mutants"]
        self.assertEqual(m["status"], "crashed")
        self.assertIn("RuntimeError: boom at import", m["detail"])
        self.assertEqual((data["run"]["jobs"], data["run"]["workers"]), (2, 1))

    def test_a_crashing_bug_names_its_input(self):
        patch = self.write_patch("crash.diff", "Crashes on two denying guards.",
                                 "        for denies in self.guards:",
                                 "        if self.guards == [True, True]:\n            sys.exit(3)\n        for denies in self.guards:")
        report = os.path.join(self.tmp, "crash.json")
        result = self.mutate_patches("--patch", patch, "--report", report)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(report, encoding="utf-8") as f:
            (m,) = json.load(f)["mutants"]
        self.assertEqual(m["status"], "crashed")
        self.assertEqual(m["example"]["guards"], [True, True])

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
        self.assertIn("no case runs these lines", result.stdout)
        self.assertNotIn("cases run these lines", result.stdout)


# An item lookup: index must be inside the list.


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


class LanguageTest(unittest.TestCase):
    """TypeScript and Rust in mutation testing."""

    def test_typescript_and_rust_generics_and_macros_are_not_operators(self):
        from smh.mutate import mutants
        ts = "function f(xs: Array<number>): Map<string, number> {\n  return xs.length < 3 ? new Map() : m\n}\n"
        ops = {(m.line, m.operator) for m in mutants("x.ts", ts)}
        self.assertEqual([o for o in ops if o[1] in ("< to <=", "> to >=")], [(2, "< to <=")])
        self.assertIn((2, "statement deleted"), {(m.line, m.operator) for m in mutants("x.ts", "x = 1\ny = 2\n")})
        rs = ("fn f<'a>(xs: &'a Vec<u8>) -> bool {\n    let c = '<';\n    println!(\"{}\", xs.len() > 2);\n"
              "    !xs.is_empty() && xs.len() < 9\n}\n")
        found = {(m.line, m.operator) for m in mutants("x.rs", rs)}
        self.assertIn((3, "> to >="), found)
        self.assertIn((4, "< to <="), found)
        self.assertIn((4, "! dropped"), found)
        self.assertNotIn((1, "< to <="), found)      # generics and a lifetime
        self.assertNotIn((2, "< to <="), found)      # a character literal
        self.assertNotIn((3, "! dropped"), found)    # a macro call

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_typescript_syntax_check(self):
        from smh.mutate import syntax_error
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.ts")
            for text, ok in (("export const f = (x: number): number => x + 1\n", True),
                             ("export const f = (x: number): number => x +\n", False)):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                self.assertEqual(syntax_error(path, text) is None, ok, text)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_javascript_and_typescript_equivalence_compares_bytecode(self):
        from smh.mutate import compiled_form
        js = ("function f(x) {\n  return x + 1\n  x = x * x\n}\n"
              "function g(x) {\n  return { ok: true, n: [x, 2] }\n}\nmodule.exports = { f, g }\n")
        variants = {
            "same": js.replace("x + 1", "x  +  1"),             # spacing only
            "dead": js.replace("  x = x * x\n", "  ;\n"),       # a statement after return
            "other": js.replace("x + 1", "x - 1"),
            "literal": js.replace("ok: true", "ok: false"),     # held in a constant the dump does not show
            "element": js.replace("[x, 2]", "[x, 3]"),
        }
        ts = "export function f(x: number): number {\n  return x < 3 ? 1 : 2\n}\n"
        with tempfile.TemporaryDirectory() as tmp:
            def form(name, text):
                path = os.path.join(tmp, name)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                return compiled_form(path, text)
            base = form("a.js", js)
            self.assertIsNotNone(base)
            self.assertEqual(form("b.js", variants["same"]), base)
            self.assertEqual(form("c.js", variants["dead"]), base)
            self.assertNotEqual(form("d.js", variants["other"]), base)
            self.assertNotEqual(form("e.js", variants["literal"]), base)
            self.assertNotEqual(form("f.js", variants["element"]), base)
            ts_base = form("a.ts", ts)                           # an ES module, types stripped
            self.assertIsNotNone(ts_base)
            self.assertEqual(form("b.ts", ts.replace(": number", ":  number")), ts_base)
            self.assertNotEqual(form("c.ts", ts.replace("x < 3", "x <= 3")), ts_base)

    def test_typescript_non_null_assertions_are_not_negations(self):
        from smh.mutate import mutants
        ts = "export function f(a?: { b: number }[]): boolean {\n  return !a![0]!.b\n}\n"
        dropped = [(m.line, m.column) for m in mutants("x.ts", ts) if m.operator == "! dropped"]
        self.assertEqual(dropped, [(2, 10)])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_typescript_type_only_changes_are_equivalent(self):
        # `true` to `false` in a type shifts the positions of all later code.
        from smh.mutate import compiled_form
        ts = ("type R = { ok: true }\nexport function f(x: number): R | number {\n"
              "  return x < 3 ? { ok: true } : x.toString().length\n}\n")
        with tempfile.TemporaryDirectory() as tmp:
            def form(name, text):
                path = os.path.join(tmp, name)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                return compiled_form(path, text)
            base = form("a.ts", ts)
            self.assertIsNotNone(base)
            self.assertEqual(form("b.ts", ts.replace("{ ok: true }\n", "{ ok: false }\n", 1)), base)
            self.assertNotEqual(form("c.ts", ts.replace("? { ok: true }", "? { ok: false }")), base)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_typescript_node_cannot_strip_uses_the_projects_compiler(self):
        # Parameter properties need a real compiler; a stand-in `typescript`
        # package next to the file shows that it is found and used.
        from smh.mutate import compiled_form, syntax_error
        src = ("export class A {\n  constructor(private readonly x: number) {}\n"
               "  get(): number { return this.x + 1 }\n}\n")
        fake = (
            "exports.ScriptTarget = { ESNext: 99 }; exports.ModuleKind = { ESNext: 99 };\n"
            "exports.flattenDiagnosticMessageText = m => String(m);\n"
            "exports.transpileModule = src => src.includes('@@')\n"
            "  ? { diagnostics: [{ messageText: 'stand-in error' }], outputText: '' }\n"
            "  : { diagnostics: [], outputText: src.replace('private readonly x: number) {}', 'x) { this.x = x }')\n"
            "      .replace('get(): number', 'get()') };\n")
        with tempfile.TemporaryDirectory() as tmp:
            bare = os.path.join(tmp, "bare", "a.ts")
            proj = os.path.join(tmp, "proj", "src", "a.ts")
            ts_dir = os.path.join(tmp, "proj", "node_modules", "typescript")
            for path, text in ((bare, src), (proj, src), (os.path.join(ts_dir, "index.js"), fake)):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            self.assertIn("parameter property", syntax_error(bare, src) or "")
            self.assertIsNone(compiled_form(bare, src))
            self.assertIsNone(syntax_error(proj, src))
            base = compiled_form(proj, src)
            self.assertIsNotNone(base)
            for text, same in ((src.replace("this.x + 1", "this.x  +  1"), True),
                               (src.replace("this.x + 1", "this.x - 1"), False)):
                with open(proj, "w", encoding="utf-8") as f:
                    f.write(text)
                self.assertEqual(compiled_form(proj, text) == base, same)
            with open(proj, "w", encoding="utf-8") as f:
                f.write(src + "// @@\n")
            self.assertEqual(syntax_error(proj, src + "// @@\n"), "stand-in error")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_reach_inside_an_expression_crashes_before_its_statement(self):
        from smh import mutate
        src = "function f(a) {\n  const o = {\n    k: a !== undefined ? 1 : 2,\n  }\n  return o\n}\nmodule.exports = { f }\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(src)
            cand = mutate.Candidate("!== to ===", path, 3, 10, "    k: a !== undefined ? 1 : 2,",
                                    "    k: a === undefined ? 1 : 2,", {path: src})

            def check(locate, shrink):
                with open(path, encoding="utf-8") as f:
                    crashed = "process.exit(97)" in f.read()
                return mutate.Outcome("crashed" if crashed else "survived", "", None)
            with mutate.SourceGuard(path) as guard:
                reach = mutate._reach(cand, {path: guard}, check, None, checkable={path})
        self.assertTrue(reach["reached"])
        self.assertEqual(reach["detail"], "some case runs the statement starting at line 2")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_reach_works_in_files_the_syntax_check_cannot_read(self):
        # Node's type stripping rejects enums: such a file is not syntax-checked,
        # and the reach probe must not be refused for that reason either.
        from smh import mutate
        src = "enum Color { Red }\nexport function f(x: number): number {\n  return x + 1\n}\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.ts")
            with open(path, "w", encoding="utf-8") as f:
                f.write(src)
            self.assertIsNotNone(mutate.syntax_error(path, src))
            cand = mutate.Candidate("+ to -", path, 3, 12, "  return x + 1", "  return x - 1", {path: src})
            with mutate.SourceGuard(path) as guard:
                survived = lambda locate, shrink: mutate.Outcome("survived", "", None)
                unchecked = mutate._reach(cand, {path: guard}, survived, None, checkable=set())
                checked = mutate._reach(cand, {path: guard}, survived, None, checkable={path})
        self.assertEqual(unchecked["reached"], False)
        self.assertIsNone(checked["reached"])

    @unittest.skipUnless(shutil.which("rustc"), "rustc is not installed")
    def test_rust_reach_probe_builds_in_no_std_crates(self):
        from smh.mutate import reach_probe
        src = "#![no_std]\npub fn f(x: u32) -> u32 {\n    if x > 3 {\n        return 1;\n    }\n    x\n}\n"
        probe = reach_probe("lib.rs", src, 4)
        self.assertIn("extern crate std", probe)
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "lib.rs"), "w", encoding="utf-8") as f:
                f.write(probe)
            build = subprocess.run(["rustc", "--edition", "2021", "--crate-type", "lib", "lib.rs"],
                                   cwd=tmp, capture_output=True, text=True)
        self.assertEqual(build.returncode, 0, build.stderr)

    def test_build_errors_show_the_error_line(self):
        from smh.cli import _build_error
        proc = subprocess.CompletedProcess([], 101, "", "   Compiling proc-macro2 v1.0\nBlocking waiting for file lock\n"
                                           "error[E0080]: attempt to compute `19_usize - 20_usize`\n --> src/lib.rs:3\n")
        self.assertEqual(_build_error(proc), "error[E0080]: attempt to compute `19_usize - 20_usize`")
        self.assertEqual(_build_error(subprocess.CompletedProcess([], 1, "", "make: *** [all] Error 1\n")),
                         "make: *** [all] Error 1")

    @unittest.skipUnless(shutil.which("rustc"), "rustc is not installed")
    def test_rust_equivalence_compares_assembly(self):
        from smh.mutate import compiled_form
        base = "pub fn f(x: u32) -> bool {\n    x < 3\n}\n"
        spaced = "pub fn f(x: u32) -> bool {\n    x <  3\n}\n"
        other = "pub fn f(x: u32) -> bool {\n    x <= 3\n}\n"
        forms = []
        with tempfile.TemporaryDirectory() as tmp:
            for i, text in enumerate((base, spaced, other)):
                d = os.path.join(tmp, str(i))          # different paths, as in the workers' copies
                os.makedirs(d)
                with open(os.path.join(d, "lib.rs"), "w", encoding="utf-8") as f:
                    f.write(text)
                forms.append(compiled_form(os.path.join(d, "lib.rs"), text))
        self.assertIsNotNone(forms[0])
        self.assertEqual(forms[0], forms[1])
        self.assertNotEqual(forms[0], forms[2])


@unittest.skipUnless(shutil.which("patch"), "patch is not installed")
class LanguageMutateTest(unittest.TestCase):
    """smh mutate on the gate's TypeScript and Rust versions, in a copy."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.gate = os.path.join(self.tmp, "gate")
        shutil.copytree(GATE, self.gate, ignore=shutil.ignore_patterns("lean", "__pycache__", "target"))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_typescript(self):
        source = os.path.join(self.gate, "impl_ts", "gate.ts")
        result = smh("mutate", os.path.join(self.gate, "smh.json"), "--impl", "typescript", "--source", source)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the check kills 8 of 8 valid mutants", result.stdout)

    @unittest.skipUnless(CARGO, "cargo is not installed")
    def test_rust_with_a_build_in_each_copy(self):
        # No binary yet: --build makes it before the unmutated check, and each
        # worker builds into its own empty target/.
        source = os.path.join(self.gate, "impl_rust", "src", "lib.rs")
        report = os.path.join(self.tmp, "rs.json")
        result = smh("mutate", os.path.join(self.gate, "smh.rust.json"), "--impl", "rust", "--source", source,
                     "--build", "cargo build --release --quiet --manifest-path impl_rust/Cargo.toml",
                     "--jobs", "2", "--report", report)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with open(report, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["score"]["invalid"], 0)
        self.assertEqual(data["score"]["detected"], data["score"]["valid"])
        self.assertTrue(data["score"]["valid"] >= 4)
        self.assertEqual(data["run"]["workers"], 2)


if __name__ == "__main__":
    unittest.main()
