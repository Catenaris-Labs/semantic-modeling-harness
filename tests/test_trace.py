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
