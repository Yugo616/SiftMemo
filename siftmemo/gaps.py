"""Local coverage records for incomplete reads, kept outside the learning event log."""

from datetime import datetime, timezone
from uuid import uuid4

from .journal import Journal
from .selection import require
from .share import platform, post_id, share_url

REASONS = (
    "browser_required",
    "login",
    "verification",
    "permission",
    "unavailable",
    "truncated",
    "images",
    "thread",
    "comments",
    "video",
    "unclear",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS gaps (
    id TEXT PRIMARY KEY, at TEXT NOT NULL, origin TEXT NOT NULL, resolved_url TEXT,
    reason TEXT NOT NULL, posts INTEGER NOT NULL, images INTEGER NOT NULL,
    expected_posts INTEGER, expected_images INTEGER
)
"""


def _link(value):
    try:
        if isinstance(value, str):
            url = share_url(value)
            if platform(url):
                return url
    except ValueError:
        pass
    raise ValueError("缺页记录需要单个小红书或 X 帖子链接。")


def _count(value):
    # SQLite INTEGER is signed 64-bit. A boolean is not a measured count.
    return type(value) is int and 0 <= value < 1 << 63


def save(
    log: Journal,
    origin: str,
    reason: str,
    *,
    resolved_url=None,
    posts=0,
    images=0,
    expected_posts=None,
    expected_images=None,
) -> str:
    require(not log.readonly, "Read-only journal")
    require(reason in REASONS, "未知的缺页原因。")
    origin = _link(origin)
    if resolved_url is not None:
        resolved_url = _link(resolved_url)
        target = post_id(resolved_url)
        require(
            target
            and platform(origin) == platform(resolved_url)
            and post_id(origin) in (None, target),
            "跳转结果与原帖不符。",
        )
    for actual, total in ((posts, expected_posts), (images, expected_images)):
        require(
            _count(actual) and (total is None or (_count(total) and total >= actual)),
            "读取数量或预期总数不正确。",
        )

    uid = uuid4().hex
    at = datetime.now(timezone.utc).isoformat()
    log.db.execute(_SCHEMA)
    log.db.execute(
        """INSERT INTO gaps
           (id, at, origin, resolved_url, reason, posts, images, expected_posts, expected_images)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (uid, at, origin, resolved_url, reason, posts, images, expected_posts, expected_images),
    )
    return uid


def list_gaps(log: Journal) -> list[dict]:
    """Listing also works on read-only databases created before gap tracking."""
    exists = log.db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='gaps'"
    ).fetchone()
    if not exists:
        return []
    return [dict(row) for row in log.db.execute("SELECT * FROM gaps ORDER BY rowid")]
