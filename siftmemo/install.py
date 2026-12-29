"""Install a portable, project-local copy without replacing existing files."""

import os
from importlib import resources
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZipInfo

_DEST = Path(".agents/skills/siftmemo")
_RUNNER = _DEST / "scripts/siftmemo.pyz"
_BEGIN = "<!-- siftmemo:auto-recall -->"
_END = "<!-- /siftmemo:auto-recall -->"
_RULE = f"""{_BEGIN}
在本工作区执行具体任务前，先从工作区根目录运行以下命令。

    python3 {_RUNNER.as_posix()} recall --task '脱敏后的任务简述'

用简短的任务关键词替换示例，勿粘贴密钥、隐私或未经转义的原文。
有候选时参考 $siftmemo 核对适用条件，允许全部不采用。试用后有实际反馈时，按该技能说明调用 outcome 记录结果。
{_END}"""


def _checked(root, relative: Path):
    """Walk trusted relative paths on disk or inside this package's zipapp."""
    path = root
    for index, part in enumerate(relative.parts):
        path /= part
        if isinstance(path, Path) and path.is_symlink():
            raise ValueError(f"安装路径不能包含符号链接：{path}")
        if index < len(relative.parts) - 1 and path.is_file():
            raise ValueError(f"安装路径不是目录：{path}")
    return path


def _payload() -> dict[Path, bytes]:
    package = resources.files("siftmemo")
    template = Path("skills/siftmemo")
    assets = {
        name: _checked(package, template / name).read_bytes()
        for name in ("SKILL.md", "agents/openai.yaml")
    }
    # Only bundle Python modules and the named templates. Never ingest a workspace or another pyz.
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        # Fixed ZIP metadata makes repeated installs byte-identical.
        entry = b'import runpy\nrunpy.run_module("siftmemo", run_name="__main__")\n'
        archive.writestr(ZipInfo("__main__.py"), entry)
        for module in sorted(package.iterdir(), key=lambda p: p.name):
            if module.name.endswith(".py") and module.is_file():
                code = _checked(package, Path(module.name)).read_bytes()
                archive.writestr(ZipInfo("siftmemo/" + module.name), code)
        for name, data in assets.items():
            archive.writestr(ZipInfo("siftmemo/skills/siftmemo/" + name), data)
    return {_DEST / name: data for name, data in assets.items()} | {_RUNNER: stream.getvalue()}


def _existing(root: Path, relative: Path) -> bytes | None:
    path = _checked(root, relative)
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f"安装目标必须是独立的普通文件：{path}")
    return path.read_bytes()


def _addition(existing: bytes) -> bytes:
    text = existing.decode("utf-8").replace("\r\n", "\n")
    if _BEGIN in text or _END in text:
        if _RULE not in text or text.count(_BEGIN) != 1 or text.count(_END) != 1:
            raise ValueError("AGENTS.md 中的 SiftMemo 指令已修改，请保留或手动合并。")
        return b""
    newline = "\r\n" if b"\r\n" in existing else "\n"
    prefix = "" if not existing else ("\n" if text.endswith("\n") else "\n\n")
    return (prefix + _RULE + "\n").replace("\n", newline).encode("utf-8")


def install(root: Path, *, auto_recall: bool = False) -> None:
    """Preflight every target, then create missing files and optionally append the rule."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("请指定已存在且非符号链接的工作区目录。")
    root = root.resolve()
    pending = {}
    for relative, data in _payload().items():
        previous = _existing(root, relative)
        if previous is None:
            pending[root / relative] = data
        elif previous != data:
            raise ValueError(f"已有文件内容不同，未覆盖：{relative}")

    guide = Path("AGENTS.md")
    addition = _addition(_existing(root, guide) or b"") if auto_recall else b""
    for path, data in pending.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as target:
            target.write(data)
    if addition:
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(root / guide, flags, 0o644), "ab") as target:
            target.write(addition)
