import unittest
from copy import deepcopy

from siftmemo.recall import match


def candidate(identifier="a", **changes):
    return {
        "id": identifier,
        "action": "Compare reported values",
        "when": "Both parts of a document are available",
        "requires": [["摘要", "abstract"], ["表格", "table"]],
        "exclude": ["仅翻译", "translation only"],
        "status": "trial",
        **changes,
    }


class RecallTests(unittest.TestCase):
    def test_one_term_per_group_and_no_topic_inference(self):
        item = candidate()
        for task in ["比较摘要和表格", "检查Abstract与表格", "ＡＢＳＴＲＡＣＴ and Table"]:
            with self.subTest(task=task):
                self.assertEqual(match(task, [item]), [item])
        for task in ["", "摘要", "修订文章和图表", "compare reported values", "table"]:
            with self.subTest(task=task):
                self.assertEqual(match(task, [item]), [])

    def test_english_terms_have_word_boundaries(self):
        for task in ["abstract stable", "abstract table2", "abstract_table", "abstraction table"]:
            with self.subTest(task=task):
                self.assertEqual(match(task, [candidate()]), [])

    def test_phrases_are_literal_and_normalize_whitespace(self):
        item = candidate(requires=[["cost (USD)"], ["C++  code"]])
        self.assertEqual(match("C++\nCode, cost (usd)", [item]), [item])
        self.assertEqual(match("C++ code cost USD", [item]), [])

    def test_any_exclusion_vetoes_a_match(self):
        item = candidate()
        for task in ["仅翻译摘要与表格", "Abstract, table. Translation\n ONLY"]:
            with self.subTest(task=task):
                self.assertEqual(match(task, [item]), [])
        self.assertEqual(match("Abstract table translation onlyB", [item]), [item])

    def test_empty_or_invalid_conditions_never_match(self):
        for groups in [
            [],
            [[]],
            [[""]],
            [["abstract", " "]],
            [["table"], []],
            ["table"],
            [["table", None]],
            None,
        ]:
            with self.subTest(groups=groups):
                self.assertEqual(match("abstract table", [candidate(requires=groups)]), [])
        for changes in [{"when": "  "}, {"exclude": "x"}, {"exclude": [""]}]:
            with self.subTest(changes=changes):
                self.assertEqual(match("abstract table", [candidate(**changes)]), [])

    def test_preserve_order_identity_and_inputs_after_filtering(self):
        items = [candidate(status=s) for s in ["defer", "reject", "retired", "other"]]
        eligible = [
            candidate("trial"),
            candidate("active", status="active", exclude=[]),
            candidate("third"),
            candidate("fourth"),
        ]
        items.extend(eligible)
        before = deepcopy(items)
        matches = match("abstract table", items)
        self.assertEqual(matches, eligible[:3])
        for actual, original in zip(matches, eligible[:3], strict=True):
            self.assertIs(actual, original)
        self.assertEqual(match("abstract table", items, limit=1), eligible[:1])
        for limit in [0, -1]:
            self.assertEqual(match("abstract table", items, limit=limit), [])
        self.assertEqual(items, before)
