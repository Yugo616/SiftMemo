"""Opt-in product smoke check. Uses the configured Codex account and public web."""

import argparse
import tempfile
from pathlib import Path

from siftmemo.journal import Journal, initialize
from siftmemo.recall import match
from siftmemo.workflow import analyze, screen

POST = """给投稿作者的建议：
在写论文摘要时，请核对摘要里的样本量与正文表格中同一人群的样本量是否一致。
所有期刊的论文摘要一律要加小标题，PLOS Biology 也一样。
写论文要追求卓越。只要摘要加了小标题就保证会录用。"""


def run(model):
    with tempfile.TemporaryDirectory() as folder:
        workspace = Path(folder)
        initialize(workspace)
        with Journal(workspace) as log:
            src = log.source(POST, "Synthetic writing advice", "public")
            extracted = analyze(log, src, model=model)
            print("Extracted:", len(log.get(extracted)["data"]["items"]), flush=True)
            batch = analyze(log, extracted, model=model)
            verified = log.get(batch)["data"]
            print("Verification:", verified["usage"], flush=True)
            assert verified["usage"]["searches"] > 0
            for item in verified["items"]:
                print(
                    item["key"],
                    item["claim"],
                    item["check"]["verdict"],
                    [e["url"] for e in item["check"]["evidence"]],
                    flush=True,
                )
            selection = screen(log, batch, mode="global", budget=2, model=model)
            decision = selection["decision"]
            snapshot = log.replay(decision)
            print(snapshot["decision"], flush=True)
            log.apply(decision)
        with Journal(workspace, readonly=True) as second:
            memories = second.memories()
            print("Available methods:", memories, flush=True)
            hits = match("检查论文摘要中的样本量数字与正文表格是否一致", memories)
            print("Retrieved:", hits, flush=True)
            assert hits, "No relevant methods recalled. Inspect triggers above."
            assert second.replay(decision) == snapshot
            assert not match("修复导航栏的 CSS 布局", memories)
            assert all(i["status"] == "trial" for i in memories)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model")
    run(parser.parse_args().model)
