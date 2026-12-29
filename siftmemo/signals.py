"""Small, optional clues from public text. Never infer authorship or factual accuracy."""

import re
import unicodedata
from itertools import combinations, pairwise

_SCAN_COMMENTS = 24
_KEEP_COMMENTS = 5
_SAMPLE_LIMIT = 8
_SHORT_TEXT = 240
_MIN_SAMPLE = 3
_MIN_SIMILAR_LENGTH = 10
_MIN_OVERLAP = 0.75

# Only explicit labels count. A topic, a profile name, or a repetitive writing
# style does not establish how the author works.
_AUTOMATED = re.compile(
    r"automated(?: by @?[\w.-]+)?|平台标注(?:为)?自动化(?:账号)?|自动化账号|由\s*@?[\w.-]+\s*自动发布",
    re.I,
)
_SYNTHETIC = re.compile(
    r"(?:作者声明[: ]*)?(?:本?内容由\s*AI\s*生成|含(?:有)?\s*AI\s*生成(?:内容)?|AI\s*生成(?:内容)?)"
    r"|(?:creator disclosure[: ]*)?AI[ -]generated(?: content)?",
    re.I,
)
_CORRECTION = re.compile(
    r"更正|补充|勘误|纠正|纠错|修正|写错|应为|应该是|改为|仅适用|只适用|不适用|仅限|"
    r"\b(?:correction|erratum|addendum|typo|should (?:be|read)|only works|doesn't work|"
    r"not applicable|requires version|to clarify)\b",
    re.I,
)
_SKIP = re.compile(
    r"私信|加群|微信|小红书号|账号[: ]|联系|电话|手机号|领取|关注我|密码|地址[: ]|"
    r"\b(?:wechat|vx|dm me|password|token|api[_ -]?key|secret)\b|"
    r"(?:\.{3}|展开(?:全文)?|show more|read more)\s*$",
    re.I,
)
_CONTACT = re.compile(
    r"[\w.+-]+@[\w.-]+|@[^\s,。:;!?、()\[\]]+|"
    r"(?:https?://|www\.|(?:[a-z0-9-]+\.)+[a-z]{2,})[^\s。；、]*|"
    r"\+?(?:\d[ .()-]*){6,}\d",
    re.I,
)


def _short(value):
    if not isinstance(value, str) or len(value) > _SHORT_TEXT:
        return ""
    text = unicodedata.normalize("NFKC", value)
    return " ".join("".join(ch for ch in text if ch.isprintable() or ch.isspace()).split())


def _comments(items):
    if not isinstance(items, list):
        return []
    seen = set()
    output = []
    for item in items[:_SCAN_COMMENTS]:
        if not isinstance(item, dict) or item.get("role") not in ("author", "reader", "unknown"):
            continue
        text = _short(item.get("text"))
        if _SKIP.search(text):
            continue
        clean = _CONTACT.sub(" ", text)
        for sentence in re.split(r"(?<=[。!?])|(?<=\.)\s+", clean):
            part = " ".join(sentence.split()).strip(" ,:")
            key = part.casefold()
            if key in seen or not _CORRECTION.search(part):
                continue
            if sum(c.isalnum() for c in _CORRECTION.sub("", part)) < 3:
                continue
            output.append({"role": item["role"], "text": part})
            seen.add(key)
            if len(output) == _KEEP_COMMENTS:
                return output
            break
    return output


def _author(info):
    if not isinstance(info, dict):
        return {}

    def entries(key):
        items = info.get(key)
        return map(_short, items[:_SAMPLE_LIMIT]) if isinstance(items, list) else ()

    labels = list(entries("labels"))
    declared = any(_SYNTHETIC.fullmatch(s) for s in labels)
    automated = any(_AUTOMATED.fullmatch(s) for s in labels)
    samples = [
        "".join(c for c in _CONTACT.sub(" ", s).casefold() if c.isalnum())
        for s in entries("samples")
        if s and not _SKIP.search(s)
    ]
    samples = [s for s in samples if s]
    if not (declared or automated or samples):
        return {}
    duplicates = similar = templates = 0
    # Disjoint pair counts: exact, varying only in numbers, then similar by
    # Jaccard overlap of adjacent character pairs. No chronological inference.
    for a, b in combinations(samples, 2):
        if a == b:
            duplicates += 1
        elif re.sub(r"\d+", "#", a) == re.sub(r"\d+", "#", b):
            templates += 1
        elif min(len(a), len(b)) >= _MIN_SIMILAR_LENGTH:
            x, y = set(pairwise(a)), set(pairwise(b))
            if len(x & y) / len(x | y) >= _MIN_OVERLAP:
                similar += 1
    return {
        "sample_count": len(samples),
        "limited_sample": len(samples) < _MIN_SAMPLE,
        "duplicate_pairs": duplicates,
        "similar_pairs": similar,
        "template_pairs": templates,
        "self_declared_synthetic": declared,
        "platform_automation_label": automated,
    }


def review(comments: list, author: dict) -> dict:
    """Filter directly related, public replies and summarize visible labels and samples."""
    return {"comments": _comments(comments), "author": _author(author)}


def author_steps(items):
    """For a required follow-up, never substitute the one-sentence verification leads."""
    if not isinstance(items, list):
        return []
    result = []
    for item in items[:_SCAN_COMMENTS]:
        if not isinstance(item, dict) or item.get("role") != "author":
            continue
        raw = item.get("text")
        if not isinstance(raw, str) or not (
            item.get("follow_up") is True or _CORRECTION.search(raw)
        ):
            continue
        body = _short(raw)
        if not body or _SKIP.search(body) or _CONTACT.search(body) or len(result) >= _KEEP_COMMENTS:
            return []
        if sum(c.isalnum() for c in _CORRECTION.sub("", body)) < 3:
            return []
        result.append(raw.strip())
    return result
