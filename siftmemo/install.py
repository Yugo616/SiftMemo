"""Install a project-local copy, backing up recognized files on explicit upgrades."""

import os
import tempfile
from importlib import resources
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

_DEST = Path(".agents/skills/siftmemo")
_RUNNER = _DEST / "scripts/siftmemo.pyz"
_ENTRY = b'import runpy\nrunpy.run_module("siftmemo", run_name="__main__")\n'
_BEGIN = "<!-- siftmemo:auto-recall -->"
_END = "<!-- /siftmemo:auto-recall -->"
_ORIGINAL = f"""{_BEGIN}
在本工作区执行具体任务前，先从工作区根目录运行以下命令。

    python3 {_RUNNER.as_posix()} recall --task '脱敏后的任务简述'

用简短的任务关键词替换示例，勿粘贴密钥、隐私或未经转义的原文。
有候选时参考 $siftmemo 核对适用条件，允许全部不采用。试用后有实际反馈时，按该技能说明调用 outcome 记录结果。
{_END}"""
_SHARE = (
    "本工作区用户单独粘贴小红书或 X 分享链接（包含平台分享文案）时，使用 $siftmemo 学习，"
    "先公开读取，不全时自动尝试已授权浏览器。若明确要求翻译、总结或仅查看链接，则不记录。"
)
_RULE = _ORIGINAL.replace(_END, _SHARE + "\n" + _END)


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
        archive.writestr(ZipInfo("__main__.py"), _ENTRY)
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


def _guidance(existing: bytes, auto_recall: bool, upgrade: bool) -> bytes:
    begin, end = _BEGIN.encode(), _END.encode()
    if begin in existing or end in existing:
        if existing.count(begin) == existing.count(end) == 1:
            for sep in ("\n", "\r\n"):
                current = _RULE.replace("\n", sep).encode()
                old = _ORIGINAL.replace("\n", sep).encode()
                if current in existing:
                    return existing
                if upgrade and old in existing:
                    return existing.replace(old, current)
        raise ValueError("AGENTS.md 中的 SiftMemo 指令已修改，请保留或手动合并。")
    if not auto_recall:
        return existing
    newline = "\r\n" if b"\r\n" in existing else "\n"
    prefix = "" if not existing else ("\n" if existing.endswith(b"\n") else "\n\n")
    return existing + (prefix + _RULE + "\n").replace("\n", newline).encode()


def _recognized(previous, runner):
    """Compare the installed templates to the old runner without executing it."""
    if None in previous.values():
        return False
    try:
        with ZipFile(BytesIO(runner)) as package, ZipFile(BytesIO(previous[_RUNNER])) as archive:
            names = archive.namelist()
            required = {"siftmemo/__main__.py", "siftmemo/cli.py"}
            if len(names) != len(set(names)) or not required <= set(names) <= set(
                package.namelist()
            ):
                return False
            if any(item.compress_type != ZIP_STORED for item in archive.infolist()):
                return False
            if archive.read("__main__.py") != _ENTRY:
                return False
            # ZipFile alone accepts arbitrary bytes before or after an archive.
            stream = BytesIO()
            with ZipFile(stream, "w") as standard:
                for name in names:
                    standard.writestr(ZipInfo(name), archive.read(name))
            return stream.getvalue() == previous[_RUNNER] and all(
                archive.read("siftmemo/skills/siftmemo/" + path.relative_to(_DEST).as_posix())
                == data
                for path, data in previous.items()
                if path != _RUNNER
            )
    except (BadZipFile, KeyError, RuntimeError, ValueError):
        return False


def _backup(root, previous):
    from .journal import Journal, _check_ignore

    private = root / ".siftmemo"
    with Journal(root, readonly=True):
        _check_ignore(private)
    backup = Path(tempfile.mkdtemp(prefix="backup-", dir=private))
    for relative, data in previous.items():
        if data is not None:
            path = backup / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)


def install(root: Path, *, auto_recall: bool = False, upgrade: bool = False) -> None:
    """Preflight all changes and preserve a complete backup before any replacement."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("请指定已存在且非符号链接的工作区目录。")
    root = root.resolve()
    desired = _payload()
    previous = {rel: _existing(root, rel) for rel in desired}
    if upgrade and not _recognized(previous, desired[_RUNNER]):
        raise ValueError("无法确认旧版 SiftMemo 安装，或模板已被修改，未覆盖。")
    guide = Path("AGENTS.md")
    if auto_recall or upgrade:
        existing = _existing(root, guide)
        updated = _guidance(existing or b"", auto_recall, upgrade)
        if updated != (existing or b""):
            previous[guide], desired[guide] = existing, updated
    pending = {rel: data for rel, data in desired.items() if previous[rel] != data}
    if upgrade and pending:
        _backup(root, previous)
    elif not upgrade:
        for rel in pending:
            if previous[rel] is not None and rel != guide:
                raise ValueError(f"已有文件内容不同，未覆盖：{rel}")
    for rel, data in pending.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if previous[rel] is None:
            with path.open("xb") as target:
                target.write(data)
        elif rel == guide and data.startswith(previous[rel]):
            flags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(path, flags), "ab") as target:
                target.write(data[len(previous[rel]) :])
        else:
            with tempfile.TemporaryDirectory(dir=path.parent) as folder:
                staged = Path(folder) / path.name
                staged.write_bytes(data)
                staged.chmod(path.stat().st_mode & 0o777)
                if _existing(root, rel) != previous[rel]:
                    raise ValueError(f"安装期间文件已更改，未覆盖：{rel}")
                os.replace(staged, path)
