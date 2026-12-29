import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from siftmemo import gaps
from siftmemo.journal import Journal, initialize
from siftmemo.redact import redact

SHORT = "http://xhslink.com/o/demo?share_id=PRIVATE"
NOTE = "https://www.xiaohongshu.com/explore/sample"
STATUS = "https://x.com/example/status/123"


class GapTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        initialize(self.root)

    def test_legacy_listing_does_not_migrate_or_mutate(self):
        with Journal(self.root) as log:
            before = log.db.execute("PRAGMA schema_version").fetchone()[0]
            self.assertEqual(gaps.list_gaps(log), [])
            self.assertEqual(log.db.execute("PRAGMA schema_version").fetchone()[0], before)
        with Journal(self.root, readonly=True) as log:
            self.assertEqual(gaps.list_gaps(log), [])
            with self.assertRaises(ValueError):
                gaps.save(log, SHORT, "login")

    def test_preserves_links_and_coverage_with_no_events_or_export(self):
        with Journal(self.root) as log:
            uid = gaps.save(
                log,
                f"无关标题 {SHORT}，复制后打开小红书",
                "images",
                resolved_url=NOTE,
                posts=1,
                images=2,
                expected_posts=1,
                expected_images=4,
            )
            self.assertEqual(UUID(uid).version, 4)
            self.assertEqual(log.events(), [])
            self.assertEqual(redact(log.events()), [])
            self.assertEqual(log.memories(), [])
        with Journal(self.root, readonly=True) as log:
            (gap,) = gaps.list_gaps(log)
            self.assertEqual(datetime.fromisoformat(gap.pop("at")).tzinfo, timezone.utc)
            self.assertEqual(
                gap,
                {
                    "id": uid,
                    "origin": SHORT,
                    "resolved_url": NOTE,
                    "reason": "images",
                    "posts": 1,
                    "images": 2,
                    "expected_posts": 1,
                    "expected_images": 4,
                },
            )
            with self.assertRaises(ValueError):
                log.get(uid)

    def test_retry_order_unknown_totals_and_workspace_isolation(self):
        with Journal(self.root) as log:
            log.source("regular text")
            before = log.events()
            one = gaps.save(log, STATUS, "browser_required")
            two = gaps.save(log, STATUS, "thread", resolved_url="https://twitter.com/i/status/123")
            self.assertNotEqual(one, two)
            rows = gaps.list_gaps(log)
            self.assertEqual([r["id"] for r in rows], [one, two])
            self.assertEqual((rows[0]["posts"], rows[0]["images"]), (0, 0))
            for field in ("expected_posts", "expected_images", "resolved_url"):
                self.assertIsNone(rows[0][field])
            self.assertEqual(log.events(), before)
        other = self.root / "other"
        other.mkdir()
        initialize(other)
        with Journal(other) as log:
            self.assertEqual(gaps.list_gaps(log), [])

    def test_reject_invalid_or_unrelated_links_reasons_and_ranges(self):
        cases = [
            {"origin": "https://example.org/post"},
            {"origin": "https://x.com.evil.test/u/status/123"},
            {"origin": None},
            {"origin": f"{NOTE} {STATUS}"},
            {"resolved_url": SHORT},
            {"resolved_url": NOTE},
            {"resolved_url": STATUS + "4"},
            {"resolved_url": False},
            {"reason": "raw PRIVATE text"},
            {"reason": []},
            {"posts": -1},
            {"images": True},
            {"images": 1 << 63},
            {"expected_images": 2.5},
            {"expected_posts": "PRIVATE"},
            {"posts": 2, "expected_posts": 1},
            {"images": 3, "expected_images": 2},
        ]
        with Journal(self.root) as log:
            for fields in cases:
                with self.subTest(fields=fields), self.assertRaises(ValueError) as error:
                    gaps.save(log, **({"origin": STATUS, "reason": "unclear"} | fields))
                self.assertNotIn("PRIVATE", str(error.exception))
            self.assertEqual(gaps.list_gaps(log), [])
