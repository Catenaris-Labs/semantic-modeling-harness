"""Copies of a project for parallel mutation testing.

Run all tests with:  python3 -m unittest discover -s tests
"""
from helpers import *  # noqa: F401,F403

from smh import workspace  # noqa: E402


class WorkspaceTest(unittest.TestCase):
    def test_copies_link_heavy_directories_unless_they_hold_a_mutated_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(os.path.realpath(tmp), "proj")
            for rel in ("smh.json", "probe.py", "src/mod.py", "node_modules/dep/index.js",
                        "node_modules/lib/patched.js", ".git/HEAD", "__pycache__/x.pyc"):
                path = os.path.join(root, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(rel)
            keep = [os.path.join(root, "src/mod.py"), os.path.join(root, "node_modules/lib/patched.js")]
            self.assertEqual(workspace.root_for([root] + keep), root)
            with workspace.Copies(root, 2, keep) as copies:
                one = copies.dirs[1]
                self.assertNotEqual(one, root)
                self.assertFalse(os.path.islink(os.path.join(one, "src")))
                self.assertFalse(os.path.islink(os.path.join(one, "probe.py")))
                self.assertTrue(os.path.islink(os.path.join(one, ".git")))
                self.assertFalse(os.path.islink(os.path.join(one, "node_modules")))     # holds a mutated file
                self.assertTrue(os.path.islink(os.path.join(one, "node_modules", "dep")))
                self.assertFalse(os.path.islink(os.path.join(one, "node_modules", "lib", "patched.js")))
                self.assertFalse(os.path.exists(os.path.join(one, "__pycache__")))
                self.assertEqual(copies.path(1, keep[0]), os.path.join(one, "src", "mod.py"))
                made = copies.dir
            self.assertFalse(os.path.exists(made))                                       # removed afterwards
            with open(os.path.join(root, "src/mod.py"), encoding="utf-8") as f:
                self.assertEqual(f.read(), "src/mod.py")                                 # originals untouched

    def test_absolute_paths_are_noticed(self):
        self.assertTrue(workspace.mentions("python3 /p/proj/impl.py", "/p/proj"))
        self.assertFalse(workspace.mentions("python3 impl.py", "/p/proj"))
        self.assertFalse(workspace.mentions(None, "/p/proj"))


if __name__ == "__main__":
    unittest.main()
