import unittest
from copy import deepcopy

from siftmemo.reference import compare, validate_reference


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.reference = {"suite": "test", "expected": {"a": None, "b": "字", "c": [3]}}
        self.submission = {
            "suite": "test",
            "baseline": {"a": "missing", "b": "", "c": [3]},
            "trial": {"c": [3], "a": None, "b": "字"},
        }

    def test_reports_only_aggregate_results_and_leaves_inputs_unchanged(self):
        before = deepcopy((self.reference, self.submission))
        self.assertIsNone(validate_reference(self.reference))
        self.assertEqual(
            compare(self.reference, self.submission),
            {
                "suite": "test",
                "result": "win",
                "gains": 2,
                "regressions": 0,
                "total": 3,
            },
        )
        self.assertEqual((self.reference, self.submission), before)

    def test_one_regression_outweighs_multiple_gains(self):
        self.submission["trial"]["c"] = []
        self.assertEqual(
            compare(self.reference, self.submission),
            {
                "suite": "test",
                "result": "loss",
                "gains": 2,
                "regressions": 1,
                "total": 3,
            },
        )

    def test_different_incorrect_answers_are_a_tie(self):
        self.submission["trial"] = {"a": False, "b": "wrong", "c": [3]}
        self.assertEqual(
            compare(self.reference, self.submission),
            {
                "suite": "test",
                "result": "tie",
                "gains": 0,
                "regressions": 0,
                "total": 3,
            },
        )

    def test_json_object_order_is_irrelevant_but_array_order_and_booleans_matter(self):
        self.reference["expected"] = {"a": {"x": [True, False], "y": 1}, "b": [1, 2]}
        self.submission["baseline"] = {"a": {"x": [1, 0], "y": 1}, "b": [2, 1]}
        self.submission["trial"] = {"a": {"y": 1.0, "x": [True, False]}, "b": [1, 2]}
        self.assertEqual(compare(self.reference, self.submission)["gains"], 2)

    def test_rejects_malformed_or_empty_reference(self):
        for invalid in [
            None,
            [],
            {},
            {"suite": "test"},
            self.reference | {"extra": 1},
            self.reference | {"suite": "  "},
            self.reference | {"suite": 1},
            *(
                {"suite": "test", "expected": cases}
                for cases in ([], {}, None, {"": True}, {" ": 0}, {1: 1})
            ),
        ]:
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    validate_reference(invalid)
                with self.assertRaises(ValueError):
                    compare(invalid, self.submission)

    def test_suites_and_case_ids_must_match_exactly(self):
        for invalid in [
            None,
            [],
            {},
            self.submission | {"suite": "TEST"},
            self.submission | {"extra": 1},
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                compare(self.reference, invalid)
        for side in ["baseline", "trial"]:
            for cases in (
                {},
                [],
                {"a": 1},
                {"a": 1, "b": 2, "C": 3},
                self.submission[side] | {"extra": None},
            ):
                with self.subTest(side=side, cases=cases), self.assertRaises(ValueError):
                    compare(self.reference, self.submission | {side: cases})

    def test_rejects_invalid_json_at_any_depth_in_each_input(self):
        cycle = []
        cycle.append(cycle)
        for value in (float("nan"), float("inf"), float("-inf"), {1: 2}, (1,), b"x", {1}, cycle):
            bad = {"a": [{"x": value}], "b": None, "c": 2}
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_reference(self.reference | {"expected": bad})
            for side in ("baseline", "trial"):
                with self.subTest(side=side, value=value), self.assertRaises(ValueError):
                    compare(self.reference, self.submission | {side: bad})
