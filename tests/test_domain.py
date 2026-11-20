"""Input domains: enumeration, random generation, shrinking, unions.

Run all tests with:  python3 -m unittest discover -s tests
"""
from helpers import *  # noqa: F401,F403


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

    def test_long_strings_and_surrogates(self):
        d = Domain({"fields": {"s": {"string": {}}}})
        lengths = {len(c["input"]["s"]) for c in d.sample(1000, seed=1)}
        self.assertTrue(lengths & {255, 256, 257, 1023, 1024, 4095, 4096, 4097, 65535, 65536})
        bounded = Domain({"fields": {"s": {"string": {"maxLen": 300}}}})
        self.assertTrue(all(len(c["input"]["s"]) <= 300 for c in bounded.sample(1000, seed=1)))
        self.assertFalse(any("\ud800" in c["input"]["s"] for c in d.sample(1000, seed=1)))
        withs = Domain({"fields": {"s": {"string": {"surrogates": True}}}})
        self.assertTrue(any("\ud800" in c["input"]["s"] for c in withs.sample(1000, seed=1)))
        alpha = Domain({"fields": {"s": {"string": {"alphabet": "a", "maxLen": 1, "surrogates": True}}}})
        self.assertEqual([c["input"]["s"] for c in alpha.cases()], ["", "a", "\ud800", "\udfff"])

    def test_count_prints_infinite(self):
        result = smh("count", "examples/approvals/domain.json")
        self.assertEqual(result.stdout.strip(), "infinite")



TREE = {"Tree": {"union": {"encoding": "external", "cases": {
    "leaf": {}, "node": {"value": {"int": [0, 1]}, "left": {"ref": "Tree"}, "right": {"ref": "Tree"}}}}}}


class StructureTest(unittest.TestCase):
    """Maps and recursive types."""

    def test_map_enumerates_distinct_key_sets(self):
        d = Domain({"fields": {"m": {"map": {"keys": {"enum": ["a", "b", "c"]}, "values": {"bool": True},
                                             "maxLen": 2}}}})
        maps = [c["input"]["m"] for c in d.cases()]
        self.assertEqual(d.size(), 1 + 3 * 2 + 3 * 4)
        self.assertEqual(len({json.dumps(m, sort_keys=True) for m in maps}), d.size())
        self.assertEqual(maps[:3], [{}, {"a": False}, {"a": True}])
        self.assertTrue(all(len(m) <= 2 for m in maps))

    def test_map_random_and_shrink(self):
        d = Domain({"fields": {"m": {"map": {"keys": {"string": {"alphabet": "xyz"}}, "values": {"int": [0, None]},
                                             "minLen": 1}}}})
        self.assertIsNone(d.size())
        for c in d.sample(200, seed=1):
            self.assertGreaterEqual(len(c["input"]["m"]), 1)
        shrunk = list(d.shrink({"m": {"x": 5, "y": 7}}))
        self.assertIn({"m": {"y": 7}}, shrunk)          # an entry dropped
        self.assertIn({"m": {"x": 0, "y": 7}}, shrunk)  # a value shrunk
        self.assertTrue(all(len(c["m"]) >= 1 for c in shrunk))

    def test_map_keys_must_be_strings(self):
        with self.assertRaises(DomainError):
            Domain({"fields": {"m": {"map": {"keys": {"int": [0, 3]}, "values": {"bool": True}}}}})

    def test_bounded_recursion_is_finite(self):
        sizes = [Domain({"types": TREE, "fields": {"t": {"ref": "Tree", "maxDepth": d}}}).size() for d in (1, 2, 3)]
        self.assertEqual(sizes, [1, 3, 19])   # leaf; + 2 nodes of leaves; + 2 * 3 * 3
        d = Domain({"types": TREE, "fields": {"t": {"ref": "Tree", "maxDepth": 3}}})
        trees = [c["input"]["t"] for c in d.cases()]
        self.assertEqual(len({json.dumps(t) for t in trees}), 19)
        self.assertEqual(trees[0], "leaf")

    def test_unbounded_recursion_is_random_and_shrinks_to_subtrees(self):
        d = Domain({"types": TREE, "fields": {"t": {"ref": "Tree"}}})
        self.assertIsNone(d.size())
        self.assertTrue(any(json.dumps(c["input"]).count("node") >= 5 for c in d.sample(300, seed=1)))
        inner = {"node": {"value": 0, "left": "leaf", "right": "leaf"}}
        outer = {"node": {"value": 1, "left": inner, "right": "leaf"}}
        self.assertEqual(next(iter(d.shrink({"t": outer}))), {"t": inner})   # the subtree comes first

    # A JSON-like value: the recursion goes through lists and maps, not record fields.
    VALUE = {"Value": {"union": {"encoding": "external", "cases": {
        "num": {"n": {"int": [0, 3]}},
        "arr": {"items": {"list": {"of": {"ref": "Value"}, "maxLen": 3}}},
        "obj": {"members": {"map": {"keys": {"enum": ["a", "b"]}, "values": {"ref": "Value"}, "maxLen": 2}}}}}}}

    def test_recursion_through_lists_and_maps(self):
        for spec in ({"ref": "Value"}, {"ref": "Value", "maxDepth": 3}):
            d = Domain({"types": self.VALUE, "fields": {"v": spec}})
            values = [json.dumps(c["input"]["v"]) for c in d.sample(300, seed=1)]
            self.assertTrue(any('"items": []' in v for v in values), spec)    # empty containers too
            self.assertTrue(any('"arr": {"items": [{"arr"' in v for v in values), spec)
            deepest = max(values, key=len)
            self.assertTrue(list(d.shrink({"v": json.loads(deepest)})), spec)
        self.assertEqual(Domain({"types": self.VALUE, "fields": {"v": {"ref": "Value", "maxDepth": 1}}}).size(), 4 + 1 + 1)

    def test_deep_max_depth_builds(self):
        # Each level of a deep maxDepth nests Python calls when the type is built.
        d = Domain({"types": self.VALUE, "fields": {"v": {"ref": "Value", "maxDepth": 200}}})
        self.assertIsNone(d.size())        # beyond 10^100 values: sampled like an infinite domain
        cases = [c["input"] for c in d.sample(50, seed=3)]
        self.assertTrue(any(list(d.shrink(c)) for c in cases))

    def test_bad_references(self):
        for bad in ({"fields": {"t": {"ref": "Nope"}}},
                    {"types": {"X": {"ref": "Y"}}, "fields": {"a": {"bool": True}}},
                    {"types": TREE, "fields": {"t": {"ref": "Tree", "maxDepth": 0}}}):
            with self.assertRaises(DomainError):
                Domain(bad)


if __name__ == "__main__":
    unittest.main()
