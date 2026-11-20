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


if __name__ == "__main__":
    unittest.main()
