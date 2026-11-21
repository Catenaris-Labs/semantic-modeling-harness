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

    def test_workspace_packages_in_node_modules_lead_into_the_copy(self):
        # npm, yarn and pnpm link workspace packages from node_modules with
        # relative links; in a copy they must reach the copied package.
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(os.path.realpath(tmp), "proj")
            for rel in ("smh.json", "packages/core/src/mod.ts", "packages/app/index.ts",
                        "node_modules/dep/index.js", "node_modules/.bin/.keep", "node_modules/.modules.yaml"):
                path = os.path.join(root, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(rel)
            os.makedirs(os.path.join(root, "node_modules", "@ws"))
            os.symlink("../../packages/core", os.path.join(root, "node_modules", "@ws", "core"))
            os.makedirs(os.path.join(root, "packages", "app", "node_modules", "@ws"))
            os.symlink("../../../core", os.path.join(root, "packages", "app", "node_modules", "@ws", "core"))
            keep = [os.path.join(root, "packages/core/src/mod.ts")]
            with workspace.Copies(root, 1, keep) as copies:
                one = os.path.realpath(copies.dirs[0])
                copied_core = os.path.join(one, "packages", "core")
                for link in ("node_modules/@ws/core", "packages/app/node_modules/@ws/core"):
                    self.assertEqual(os.path.realpath(os.path.join(one, link)), copied_core, link)
                self.assertTrue(os.path.islink(os.path.join(one, "node_modules", "dep")))
                self.assertTrue(os.path.islink(os.path.join(one, "node_modules", ".bin")))
                self.assertFalse(os.path.islink(os.path.join(one, "node_modules", ".modules.yaml")))

    def test_paths_a_copy_would_not_redirect(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            root = os.path.join(tmp, "proj")
            base = os.path.join(root, "configs")
            os.makedirs(base)
            for rel in ("proj/impl.py", "proj/configs/probe.py", "shared.py"):
                open(os.path.join(tmp, rel), "w").close()
            self.assertEqual(workspace.bypasses(f"python3 {root}/impl.py", base, root), f"{root}/impl.py")
            self.assertEqual(workspace.bypasses("python3 ../../shared.py", base, root), "../../shared.py")
            self.assertEqual(workspace.bypasses("tool --file=../../shared.py", base, root), "../../shared.py")
            self.assertIsNone(workspace.bypasses("python3 ../impl.py", base, root))
            self.assertIsNone(workspace.bypasses("python3 probe.py --jobs 2", base, root))
            self.assertIsNone(workspace.bypasses("python3 /usr/bin/env", base, root))
            self.assertIsNone(workspace.bypasses(None, base, root))

    def test_links_out_of_the_copy_keep_their_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            root = os.path.join(tmp, "proj")
            os.makedirs(root)
            with open(os.path.join(tmp, "data.txt"), "w") as f:
                f.write("outside")
            with open(os.path.join(root, "inner.txt"), "w") as f:
                f.write("inside")
            os.symlink("../data.txt", os.path.join(root, "out"))
            os.symlink("inner.txt", os.path.join(root, "in"))
            with workspace.Copies(root, 1, []) as copies:
                with open(os.path.join(copies.dirs[0], "out")) as f:
                    self.assertEqual(f.read(), "outside")
                self.assertEqual(os.readlink(os.path.join(copies.dirs[0], "in")), "inner.txt")


if __name__ == "__main__":
    unittest.main()
