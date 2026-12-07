import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import GATE, ROOT, smh, write_config

from smh import coverage


# The code under test: one branch per value of x, and a function never called.
LIB_PY = '''"""A unit with three branches."""


def f(x):
    if x == 0:
        return 10
    elif x == 1:
        return 11
    return 12


def unused():
    return 0
'''
PROBE_PY = '''import json, sys
from lib import f
for line in sys.stdin:
    c = json.loads(line)
    print(json.dumps({"id": c["id"], "output": {"y": f(c["input"]["x"])}}))
'''
SEMANTICS_PY = '''import json, sys
for line in sys.stdin:
    c = json.loads(line)
    print(json.dumps({"id": c["id"], "output": {"y": 10 + min(c["input"]["x"], 2)}}))
'''
LIB_JS = '''// A unit with three branches.
'use strict'

function f(x) {
  if (x === 0) {
    return 10
  }
  if (x === 1) return 11
  return 12
}

function unused() {
  return 0
}

module.exports = { f, unused }
'''
PROBE_JS = '''const { f } = require('./lib.js')
let text = ''
process.stdin.on('data', d => { text += d })
process.stdin.on('end', () => {
  for (const line of text.split('\\n')) {
    if (!line.trim()) continue
    const c = JSON.parse(line)
    console.log(JSON.stringify({ id: c.id, output: { y: f(c.input.x) } }))
  }
})
'''
LIB_C = '''int f(int x) {
    if (x == 0) {
        return 10;
    }
    if (x == 1) {
        return 11;
    }
    return 12;
}
'''
PROBE_C = '''import ctypes, json, os, sys
lib = ctypes.CDLL(os.path.join(os.path.dirname(os.path.abspath(__file__)), "liblib.so"))
for line in sys.stdin:
    c = json.loads(line)
    print(json.dumps({"id": c["id"], "output": {"y": lib.f(c["input"]["x"])}}))
'''


def unit(tmp, xs, files, impls):
    for name, text in files.items():
        with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
            f.write(text)
    with open(os.path.join(tmp, "semantics.py"), "w", encoding="utf-8") as f:
        f.write(SEMANTICS_PY)
    with open(os.path.join(tmp, "domain.json"), "w", encoding="utf-8") as f:
        json.dump({"fields": {"x": {"enum": xs}}, "observe": ["y"]}, f)
    return write_config(tmp, {"domain": "domain.json", "semantics": "python3 semantics.py",
                              "implementations": impls})


class CoverageTest(unittest.TestCase):
    def test_python_lines_run_and_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = unit(tmp, [0, 2], {"lib.py": LIB_PY, "probe.py": PROBE_PY}, {"py": "python3 probe.py"})
            report = os.path.join(tmp, "report.json")
            lib = os.path.join(tmp, "lib.py")
            result = smh("check", config, "--coverage", lib, "--report", report)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("coverage  py: 7 of 9 lines with code ran (77.8%)", result.stdout)   # the docstring counts
            self.assertIn("lines 8, 13", result.stdout)          # x == 1 never sent; unused never called
            with open(report, encoding="utf-8") as f:
                data = json.load(f)
            cov = data["results"]["py"]["coverage"]
            self.assertEqual((cov["code"], cov["run"], cov["files"][0]["notRun"]), (9, 7, ["8", "13"]))
            self.assertEqual(data["run"]["coverage"], [lib])

            # Only some lines: the range is the denominator.
            result = smh("check", config, "--coverage", f"{lib}:4-9")
            self.assertIn("5 of 6 lines with code ran", result.stdout)

    def test_python_full_coverage_and_a_file_never_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = unit(tmp, [0, 1, 2], {"lib.py": LIB_PY, "probe.py": PROBE_PY, "other.py": "x = 1\n"},
                          {"py": "python3 probe.py"})
            result = smh("check", config, "--coverage", os.path.join(tmp, "lib.py") + ":4-9",
                         "--coverage", os.path.join(tmp, "other.py"))
            self.assertIn("coverage  py: 6 of 6 lines with code ran (100.0%)", result.stdout)
            self.assertNotIn("other.py", result.stdout)          # loaded by no implementation

            result = smh("check", config, "--coverage", os.path.join(tmp, "other.py"))
            self.assertIn("coverage  py: none of the --coverage files ran", result.stdout)

    def test_a_sitecustomize_of_the_environment_still_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = unit(tmp, [0], {"lib.py": LIB_PY, "probe.py": PROBE_PY}, {"py": "python3 probe.py"})
            site = os.path.join(tmp, "site")
            os.makedirs(site)
            with open(os.path.join(site, "sitecustomize.py"), "w", encoding="utf-8") as f:
                f.write("import os\nopen(os.path.join(os.path.dirname(__file__), 'ran'), 'w').close()\n")
            env = {**os.environ, "PYTHONPATH": ROOT + os.pathsep + site}
            result = subprocess.run([sys.executable, "-m", "smh", "check", config, "--coverage",
                                     os.path.join(tmp, "lib.py")], capture_output=True, text=True, env=env)
            self.assertIn("lines with code ran", result.stdout, result.stderr)
            self.assertTrue(os.path.exists(os.path.join(site, "ran")))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_javascript(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = unit(tmp, [0, 2], {"lib.js": LIB_JS, "probe.js": PROBE_JS}, {"js": "node probe.js"})
            result = smh("check", config, "--coverage", os.path.join(tmp, "lib.js"))
            self.assertEqual(result.returncode, 0, result.stderr)
            # Code lines: 2, 4, 5, 6, 8, 9, 12, 13, 16. unused() never runs; line 8 counts as run
            # (its condition runs), though its `return 11` does not: coverage is by line.
            self.assertIn("coverage  js: 7 of 9 lines with code ran", result.stdout)
            self.assertIn("lines 12-13", result.stdout)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_typescript_type_lines_do_not_count(self):
        result = smh("check", os.path.join(GATE, "smh.json"), "--only", "typescript",
                     "--coverage", os.path.join(GATE, "impl_ts", "gate.ts"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("coverage  typescript: 7 of 7 lines with code ran (100.0%)", result.stdout)

    def test_compiled_code_without_instrumentation_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = unit(tmp, [0], {"lib.py": LIB_PY, "probe.py": PROBE_PY, "lib.c": LIB_C},
                          {"py": "python3 probe.py"})
            result = smh("check", config, "--coverage", os.path.join(tmp, "lib.c"))
            self.assertIn("none of the --coverage files ran (no LLVM coverage profile was written", result.stdout)

    def test_bad_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = unit(tmp, [0], {"lib.py": LIB_PY, "probe.py": PROBE_PY, "notes.txt": "x"},
                          {"py": "python3 probe.py"})
            for args, text in ((["--coverage", os.path.join(tmp, "notes.txt")], "no way to measure"),
                               (["--coverage", os.path.join(tmp, "gone.py")], "not found"),
                               (["--coverage-object", os.path.join(tmp, "lib.py")], "needs --coverage")):
                result = smh("check", config, *args)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn(text, result.stderr)

    def test_helpers(self):
        self.assertEqual(coverage._ranges([1, 3, 4, 5, 9]), ["1", "3-5", "9"])
        self.assertEqual(coverage.python_lines(LIB_PY, "lib.py") - {1}, {4, 5, 6, 7, 8, 9, 12, 13})


def _clang_and_llvm():
    return shutil.which("clang") and coverage.llvm_tool("llvm-profdata") and coverage.llvm_tool("llvm-cov")


@unittest.skipUnless(_clang_and_llvm(), "clang with llvm-profdata and llvm-cov is not installed")
class LlvmCoverageTest(unittest.TestCase):
    def test_c_built_with_source_based_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = unit(tmp, [0, 2], {"lib.c": LIB_C, "probe.py": PROBE_C}, {"c": "python3 probe.py"})
            lib = os.path.join(tmp, "liblib.so")
            subprocess.run(["clang", "-shared", "-fPIC", "-O0", "-fprofile-instr-generate", "-fcoverage-mapping",
                            "-o", lib, os.path.join(tmp, "lib.c")], check=True)
            result = smh("check", config, "--coverage", os.path.join(tmp, "lib.c"), "--coverage-object", lib)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("coverage  c:", result.stdout)
            self.assertRegex(result.stdout, r"not run in .*lib\.c: lines 6(-7)?\n")

            result = smh("check", config, "--coverage", os.path.join(tmp, "lib.c"))
            self.assertIn("no --coverage-object", result.stdout)


if __name__ == "__main__":
    unittest.main()
