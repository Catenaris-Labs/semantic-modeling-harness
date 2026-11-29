"""Source tracing.

Run all tests with:  python3 -m unittest discover -s tests
"""
from helpers import *  # noqa: F401,F403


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

    def test_moved_spans_and_changed_spans_on_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "code.txt")
            trace = os.path.join(tmp, "trace.json")

            def write(text):
                with open(src, "w", encoding="utf-8") as f:
                    f.write(text)

            def lines():
                with open(trace, encoding="utf-8") as f:
                    return json.load(f)[0]["source"]["lines"]

            write("a\nstart\nend\nz\n")
            with open(trace, "w", encoding="utf-8") as f:
                json.dump([{"semantics": "m", "source": {"path": "code.txt", "lines": [2, 3]}}], f)
            self.assertEqual(smh("trace", "pin", trace, "--root", tmp).returncode, 0)

            write("new 1\nnew 2\na\nstart\nend\nz\n")      # two lines inserted above: moved, not changed
            result = smh("trace", "check", trace, "--root", tmp)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("MOVED", result.stdout)
            self.assertIn("lines 2-3 moved unchanged to 4-5", result.stdout)
            result = smh("trace", "pin", trace, "--root", tmp)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("moved   m  code.txt:4-5 (was 2-3)", result.stdout)
            self.assertEqual(lines(), [4, 5])

            write("new 1\nnew 2\na\nstart\nEND\nz\n")      # changed: pin refuses without --force
            with open(trace, encoding="utf-8") as f:
                before = f.read()
            result = smh("trace", "pin", trace, "--root", tmp)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("CHANGED m", result.stdout)
            self.assertIn("not pinned: 1 span(s) changed", result.stdout)
            with open(trace, encoding="utf-8") as f:
                self.assertEqual(f.read(), before)        # nothing written
            self.assertEqual(smh("trace", "pin", trace, "--root", tmp, "--force").returncode, 0)
            self.assertEqual(smh("trace", "check", trace, "--root", tmp).returncode, 0)

            # Lines added inside and above: the span changed, and its first and
            # last lines (indentation included) show where it went.
            write("x\nnew 1\nnew 2\na\nstart\n  }\nmore\nEND\nz\n")
            result = smh("trace", "check", trace, "--root", tmp)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("lines 4-5 changed; the pinned text's first and last lines are now at 5-8", result.stdout)
            result = smh("trace", "pin", trace, "--root", tmp)
            self.assertIn("(the pinned text is now at lines 5-8)", result.stdout)


if __name__ == "__main__":
    unittest.main()


class TraceViewTest(unittest.TestCase):
    LEAN = """namespace M

/-- Index of the first denying guard (R5a). -/
def firstDeny : List Bool → Option Nat
  | [] => none
  | true :: _ => some 0
  | false :: t => (firstDeny t).map (· + 1)

def decision (n : Nat) : Bool :=
  if n = 0 then true   -- R1
  else false           -- R4b

theorem firstDeny_none (gs : List Bool) : firstDeny gs = none ↔ gs.any id = false := by
  induction gs <;> simp [firstDeny, *]

end M
"""

    def test_declarations_and_rules(self):
        from smh import view
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "M.lean")
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.LEAN)
            decls = {d["name"]: d for d in view.declarations(path)}
        self.assertEqual(set(decls), {"firstDeny", "decision", "firstDeny_none"})
        self.assertEqual((decls["firstDeny"]["first"], decls["firstDeny"]["last"]), (3, 7))   # with its doc comment
        self.assertEqual((decls["decision"]["first"], decls["decision"]["last"]), (9, 11))
        self.assertEqual(decls["firstDeny_none"]["last"], 14)                                  # not `end M`
        self.assertEqual(decls["decision"]["full"], "M.decision")
        self.assertEqual(view.rules("decision (rules R1-R3, V9b) and Q4"), ["R1", "R2", "R3", "V9b", "Q4"])

    def test_view_links_entries_to_declarations_and_theorems(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "code"))
            os.makedirs(os.path.join(tmp, "unit", "lean"))
            with open(os.path.join(tmp, "unit", "lean", "M.lean"), "w", encoding="utf-8") as f:
                f.write(self.LEAN)
            with open(os.path.join(tmp, "code", "gate.ts"), "w", encoding="utf-8") as f:
                f.write("".join(f"const x{i} = {i}\n" for i in range(40)))
            trace = os.path.join(tmp, "unit", "trace.json")
            entries = [
                {"semantics": "firstDeny", "source": {"path": "gate.ts", "lines": [10, 12]}},
                {"semantics": "R4 rules", "source": {"path": "gate.ts", "lines": [20, 21]}},
                {"semantics": "the guard loop", "model": ["M.decision"], "source": {"path": "gate.ts", "lines": [1, 2]}},
            ]
            with open(trace, "w", encoding="utf-8") as f:
                json.dump(entries, f)
            self.assertEqual(smh("trace", "pin", trace, "--root", os.path.join(tmp, "code")).returncode, 0)
            with open(trace, encoding="utf-8") as f:
                entries = json.load(f)
            entries.append({"semantics": "nothing", "source": {"path": "gone.ts", "lines": [1, 2]}})
            with open(trace, "w", encoding="utf-8") as f:
                json.dump(entries, f)
            with open(os.path.join(tmp, "code", "gate.ts"), "w", encoding="utf-8") as f:
                f.write("// moved\n" + "".join(f"const x{i} = {i}\n" for i in range(40)))
            out = os.path.join(tmp, "view.html")
            result = smh("trace", "view", trace, "--root", os.path.join(tmp, "code"), "--out", out)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("1 entries have no Lean declaration", result.stdout)
            with open(out, encoding="utf-8") as f:
                page = f.read()
            raw = page.split('<script id="data" type="application/json">')[1].split("</script>")[0]
            data = json.loads(raw.replace("<\\/", "</"))
        names = lambda e: [data["decls"][k]["name"] for k in e["decls"]]
        first, rules_only, named, missing = data["entries"]
        self.assertEqual(names(first), ["firstDeny"])
        self.assertEqual([data["decls"][k]["name"] for k in first["theorems"]], ["firstDeny_none"])
        self.assertEqual((first["source"]["status"], first["source"]["span"]), ("moved", [11, 13]))
        self.assertEqual((names(rules_only), rules_only["how"]), (["decision"], "rules"))
        self.assertEqual(names(named), ["decision"])
        self.assertEqual(missing["source"]["status"], "missing")
        self.assertEqual(missing["decls"], [])

    def test_rules_file(self):
        from smh import view
        rules_md = ("# Rules\n\n## Rules\n\n**R1　Default.** next() allows. [SUB 831]\n\n"
                    "**R4　Ask.** Only `allowed-once` proceeds:\n  - R4a　no service: unavailable.\n"
                    "  - R4b　no agent: unavailable.\n\n**R5　Guards.** first denial wins.\n\n"
                    "  - a note that belongs to R5\n\nA closing paragraph.\n\n"
                    "- **A1 One-shot.** Only this call's answer counts.\n")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "RULES.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write(rules_md)
            found = view.rule_texts(path)
            self.assertEqual(list(found), ["R1", "R4", "R4a", "R4b", "R5", "A1"])
            self.assertEqual(found["R4a"]["text"], "R4a　no service: unavailable.")
            self.assertIn("a note that belongs to R5", found["R5"]["text"])
            self.assertNotIn("closing", found["R5"]["text"])
            self.assertTrue(found["A1"]["text"].startswith("**A1 One-shot.**"))
            self.assertEqual(view._expand(["R4", "R1"], found), ["R4", "R4a", "R4b", "R1"])

            # In a view: rules named by the entry, then those its Lean declaration cites.
            os.makedirs(os.path.join(tmp, "lean"))
            with open(os.path.join(tmp, "lean", "M.lean"), "w", encoding="utf-8") as f:
                f.write(self.LEAN)
            with open(os.path.join(tmp, "code.ts"), "w", encoding="utf-8") as f:
                f.write("a\nb\nc\n")
            trace = os.path.join(tmp, "trace.json")
            with open(trace, "w", encoding="utf-8") as f:
                json.dump([{"semantics": "decision (A1)", "source": {"path": "code.ts", "lines": [1, 2]}}], f)
            data = view.build(trace, tmp, [os.path.join(tmp, "lean")], path)
        self.assertEqual(data["entries"][0]["ruleTexts"], ["A1", "R1", "R4b"])     # R1, R4b: cited in comments
