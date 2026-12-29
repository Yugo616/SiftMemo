"""Run the local journal and matcher with synthetic responses, without any model or network."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from siftmemo.journal import Journal, dump, initialize
from siftmemo.recall import match
from siftmemo.redact import redact

HERE = Path(__file__).resolve().parent
USAGE = {
    "model": "offline-fixture",
    "input_tokens": 0,
    "output_tokens": 0,
    "cached_tokens": 0,
    "searches": 0,
    "cost_usd": 0,
}
TASK = "核对新稿的摘要数字和正文表格"
FOLLOW_UP = "比较还书提醒试点报告的数据表和摘要比例是否一致"
OTHER = "起草一份图书馆闭馆通知"


def _load(filename):
    return json.loads((HERE / filename).read_text(encoding="utf-8"))


def _apply(log, batch, task, choices):
    request = log.prepare(batch, "task", log.settings["budget"], task, version="fixture-select-v1")
    decision = log.decide(request, {"choices": choices}, USAGE, driver="fixture")
    log.apply(decision)
    return decision


def run(root: Path) -> list[dict]:
    """Use a fresh directory. Return only the redacted replay."""
    print("离线合成演示，未联网、未调用模型。核查、选择与作答均来自预设样例。")
    initialize(root, facts=["只标记可复查的差异，保留原稿。"], reference=_load("reference.json"))
    with Journal(root) as log:
        post = (HERE / "post.txt").read_text(encoding="utf-8")
        source = log.source(post, "https://example.org/fixture/post", "public")
        extracted = log.extract(source, _load("extract.json"), USAGE, version="fixture-extract-v1")
        batch = log.verify(extracted, _load("verify.json"), USAGE, version="fixture-verify-v1")
        choices = _load("choices.json")["choices"]
        decision = _apply(log, batch, TASK, choices)
        original = log.replay(decision)
        items = {i["key"]: i for i in original["request"]["input"]["items"]}
        for choice in choices:
            item = items[choice["key"]]
            label = "备选" if item["alternative_to"] else "原帖"
            print(f"  [{label} · {choice['decision']}] {item['claim']} {choice['reason']}")

    # Reopen persistent state. This is a fresh reader, not an actual Codex conversation.
    with Journal(root, readonly=True) as log:
        (method,) = match(FOLLOW_UP, log.memories())
        print(f"\n重新打开工作区，召回 {method['status']} 方法。{method['action']}")
        print(f"无关任务召回 {len(match(OTHER, log.memories()))} 条。")
    print(
        "脚本只操作临时库。实际核稿需在启用技能并导入示例的工作区另开 Codex 对话，"
        "用 $siftmemo 核对 examples/draft.md 的摘要数字与正文表格。完成后可对照 examples/answer.md。"
    )

    with Journal(root) as log:
        key = method["key"]
        log.outcome(decision, key, "win", "模拟自评，尚无独立判定。")
        print(f"\n模拟自评为 win，状态仍为 {log.memories()[0]['status']}。")
        scored = log.compare(decision, key, _load("submission.json"))
        result = log.get(scored)["data"]
        print(
            f"固定答案核对模拟提交，改善 {result['gains']} 项，新增错误 {result['regressions']} 项。"
            f"状态为 {log.memories()[0]['status']}。这只演示状态变化。"
        )

        rejected = [
            dict(c, decision="reject", reason="本任务不涉及论文核稿。", change="") for c in choices
        ]
        before = log.memories()
        _apply(log, batch, OTHER, rejected)
        print(f"无关任务全部拒绝，新增 {len(log.memories()) - len(before)} 条记忆。")

        # Intentionally choose the weaker rule to exercise a targeted rollback.
        raw = items[key]["alternative_to"]
        mistake = [
            dict(c, decision="adopt", reason="模拟漏看舍入反例。", change=items[raw]["action"])
            if c["key"] == raw
            else dict(c, decision="reject", reason="模拟误选。", change="")
            for c in choices
        ]
        wrong = _apply(log, batch, TASK, mistake)
        log.revoke(wrong, raw, "会把舍入差异误报为错误。")
        if log.memories() != before:
            raise RuntimeError("撤销后未恢复原有记忆。")
        print("撤销一次故意误采的字面比较方法，原有记忆保持不变。")

    with Journal(root, readonly=True) as log:
        if log.replay(decision) != original:
            raise RuntimeError("后续事件改写了先前决策。")
        print("只读回放与初始快照一致，后续成绩未进入初始决策。")
        return redact(log.events())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, help="另存脱敏 JSONL，不覆盖已有文件")
    args = parser.parse_args()
    with TemporaryDirectory(dir=Path.cwd()) as workspace:
        events = run(Path(workspace))
    if args.export:
        try:
            with args.export.open("x", encoding="utf-8", newline="\n") as target:
                for event in events:
                    target.write(dump(event) + "\n")
        except FileExistsError:
            parser.error("导出文件已存在，请指定新文件。")
        except OSError:
            parser.error("无法写入导出文件，请检查目录及权限。")
        print("已导出脱敏回放。")


if __name__ == "__main__":
    main()
