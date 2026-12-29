import json
import unittest

from siftmemo.signals import review


class SignalTests(unittest.TestCase):
    def test_no_public_clues_is_not_an_author_assessment(self):
        self.assertEqual(review([], {}), {"comments": [], "author": {}})
        self.assertEqual(review([], {"labels": ["verified", "not automated"]})["author"], {})

    def test_keep_only_limited_corrections_with_roles(self):
        comments = [
            {"role": "reader", "text": "太牛了，支持！"},
            {"role": "author", "text": "更正：分母应为 120 人。"},
            {"role": "reader", "text": "更正：分母应为 120 人。"},
            {"role": "unknown", "text": "This only works on version 2.3."},
            {"role": "author", "text": "再补充：请私信我领取安装包。"},
            {"role": "reader", "text": "Correction: " + "x" * 1000},
            {"role": "reader", "text": "补充：还有一个条件…"},
            {"role": "author", "text": "补充："},
            {"role": "creator", "text": "勘误：第 4 页有错。"},
            {"role": "reader", "text": "太好了！仅适用于内测版本。关注节日动向。"},
        ]
        result = review(comments, {})["comments"]
        self.assertEqual([r["role"] for r in result], ["author", "unknown", "reader"])
        self.assertIn("120", result[0]["text"])
        self.assertIn("2.3", result[1]["text"])
        self.assertNotIn("节日", result[2]["text"])

    def test_contact_details_are_not_stored_or_used_as_sample_text(self):
        notes = [
            "＠PRIVATE_001，更正：分母是 120。",
            "Correction: use two rows instead of three. user+PRIVATE@example.org",
            "补充：该步骤仅适用于旧版 https://example.org/PRIVATE?id=abc",
            "勘误：应改为按列求和 +86 138-0000-0000",
            "纠正：改为按列求和 www.example.org/PRIVATE",
            "更正：测试版才支持该功能。微信 PRIVATE",
            "Correction: sample code uses placeholders. api_key=PRIVATE",
            "补充：表格不可直接合并，电话 555-1234",
        ]
        comments = [{"role": "reader", "text": n} for n in notes]
        for note in comments:
            rendered = json.dumps(review([note], {"samples": [note["text"]]}), ensure_ascii=False)
            self.assertNotRegex(rendered, r"PRIVATE|example|138|0000|555|@|＠|https:")
        self.assertTrue(review(comments, {})["comments"])

    def test_author_features_are_small_numeric_summaries_only(self):
        info = review(
            [],
            {
                "labels": ["作者声明：内容由AI生成", "Automated by @PRIVATE"],
                "samples": [
                    "Check PRIVaTE report",
                    "check PRIVATE report!",
                    "Step 1: compute totals",
                    "Step 2: compute totals",
                    "How to align your chart title",
                    "How to align your chart titles",
                ],
            },
        )["author"]
        self.assertEqual(
            info,
            {
                "sample_count": 6,
                "limited_sample": False,
                "duplicate_pairs": 1,
                "similar_pairs": 1,
                "template_pairs": 1,
                "self_declared_synthetic": True,
                "platform_automation_label": True,
            },
        )

    def test_repetition_does_not_infer_automation(self):
        info = review([], {"samples": ["Automated by @PRIVATE"] * 2})["author"]
        self.assertTrue(info["limited_sample"])
        self.assertEqual(info["duplicate_pairs"], 1)
        self.assertFalse(info["platform_automation_label"])
        self.assertFalse(info["self_declared_synthetic"])
        self.assertNotIn("PRIVATE", json.dumps(info))

    def test_contact_only_samples_are_not_analysis_material(self):
        info = review([], {"samples": ["@PRIVATE", "https://example.org/PRIVATE", "555-1234"]})
        self.assertEqual(info["author"], {})

    def test_malformed_and_unbounded_optional_fields(self):
        invalid = [{"role": [], "text": "补充：不应保留。"}, None, {"role": "reader", "text": 1}]
        self.assertEqual(
            review(invalid, {"samples": [None, [], "  "], "x": "PRIVATE"}),
            {"comments": [], "author": {}},
        )
        notes = [
            {"role": "reader", "text": f"Correction: the count should be {i}"} for i in range(100)
        ]
        result = review(notes, {"samples": ["check data"] * 100})
        self.assertLessEqual(len(result["comments"]), 5)
        self.assertLessEqual(result["author"]["sample_count"], 10)
