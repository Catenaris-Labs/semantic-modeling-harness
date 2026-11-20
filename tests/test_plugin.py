"""The repository as a Claude Code plugin: manifests, the skill, and bin/smh.

Run all tests with:  python3 -m unittest discover -s tests
"""
from helpers import *  # noqa: F401,F403


class PluginTest(unittest.TestCase):
    def load(self, name):
        with open(os.path.join(ROOT, ".claude-plugin", name), encoding="utf-8") as f:
            return json.load(f)

    def test_manifests_agree(self):
        plugin = self.load("plugin.json")
        market = self.load("marketplace.json")
        self.assertRegex(plugin["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertNotIn("version", plugin)        # no versions before a release
        (entry,) = market["plugins"]
        self.assertEqual(entry["name"], plugin["name"])
        self.assertEqual(entry["source"], "./")
        self.assertTrue(market["owner"]["name"])

    def test_skill_is_where_the_plugin_finds_it(self):
        with open(os.path.join(ROOT, "skills", "semantic-modeling", "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("---\nname: semantic-modeling\ndescription: "))
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/lean", text)
        self.assertLess(text.count("\n"), 500)

    def test_bin_smh_runs_from_anywhere_and_through_a_link(self):
        smh_bin = os.path.join(ROOT, "bin", "smh")
        self.assertTrue(os.access(smh_bin, os.X_OK))
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)          # a relative link is resolved from the real directory
            link = os.path.join(tmp, "smh")
            os.symlink(os.path.relpath(smh_bin, tmp), link)
            for command in (smh_bin, link):
                result = subprocess.run([command, "count", os.path.join(GATE, "domain.json")], cwd=tmp,
                                        capture_output=True, text=True, env=env)
                self.assertEqual((result.returncode, result.stdout.strip()), (0, "126"), result.stderr)


if __name__ == "__main__":
    unittest.main()
