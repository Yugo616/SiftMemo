"""One ephemeral Codex turn, with optional built-in search and JSONL accounting."""

import json
import math
import os
import subprocess
import tempfile
import time
from pathlib import Path

from .ocr import image_format

# Let the CLI use its own saved login. Do not forward project secrets, parent
# sessions, MCP bindings or application pipes to the child.
_ENV = (
    "PATH",
    "HOME",
    "USERPROFILE",
    "SYSTEMROOT",
    "CODEX_HOME",
    "LANG",
    "TMPDIR",
    "TEMP",
    "TMP",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
)
_DISABLED = (
    "shell_tool",
    "unified_exec",
    "shell_snapshot",
    "apps",
    "plugins",
    "hooks",
    "memories",
    "multi_agent_v2",
    "computer_use",
    "browser_use",
    "in_app_browser",
    "image_generation",
    "view_image",
    "skill_mcp_dependency_install",
    "goals",
    "sleep_tool",
    "send_message_to_user_async",
    "default_mode_request_user_input",
)


def _command(model, search):
    args = [
        "codex",
        "exec",
        "--ephemeral",
        "--skip-git-repo-check",
        "--json",
        "--sandbox",
        "read-only",
        "--ignore-user-config",
        "--ignore-rules",
        "--no-read-memories",
        "--no-subagents",
        "--enable",
        "skip_host_skill_discovery",
        "--web-search",
        "live" if search else "disabled",
        "-c",
        'approval_policy="never"',
        "-c",
        "mcp_servers={}",
        "-c",
        "project_doc_max_bytes=0",
        "-c",
        "skills.include_instructions=false",
        "-c",
        "skills.bundled.enabled=false",
        "-c",
        "tools.update_plan.enabled=false",
    ]
    for feature in _DISABLED:
        args.extend(["--disable", feature])
    # Some Codex models dispatch native web searches through the code-mode
    # wrapper ('exec' in JSONL). This is separate from the shell tools above.
    if not search:
        args.extend(["--disable", "code_mode_host"])
    if model is not None:
        if not isinstance(model, str) or not model.strip() or model.startswith("-"):
            raise ValueError("Invalid Codex model.")
        args.extend(["--model", model])
    return [*args, "-"]


def _reject_constant(_):
    raise ValueError("Invalid JSON number.")


def _decode(output, model, search):
    answer = usage = None
    searches = 0
    for line in output.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        kind = event["type"]
        if kind in ("error", "turn.failed"):
            raise ValueError("Codex turn failed.")
        if kind == "turn.completed":
            usage = event.get("usage") or {}
            model = event.get("model") or model
        elif kind.startswith("item."):
            item = event["item"]
            name = item["type"]
            if name == "web_search" and search:
                searches += int(kind == "item.completed")
            elif name == "tool_call" and search and item.get("tool") in ("exec", "wait"):
                continue
            elif name == "agent_message":
                if kind == "item.completed" and item.get("phase") in (None, "final_answer"):
                    answer = item["text"]
            elif name not in ("reasoning", "todo_list", "error"):
                raise ValueError("Unexpected Codex tool event.")
    if not isinstance(usage, dict) or not isinstance(answer, str):
        raise ValueError("Incomplete Codex turn.")
    data = json.loads(answer, parse_constant=_reject_constant)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object.")

    def tokens(key):
        value = usage.get(key)
        return value if type(value) is int and value >= 0 else None

    return data, {
        "model": model if isinstance(model, str) and model else "unknown",
        "input_tokens": tokens("input_tokens"),
        "output_tokens": tokens("output_tokens"),
        "cached_tokens": tokens("cached_input_tokens"),
        "cost_usd": None,
        "searches": searches,
    }


def ask(
    prompt: str,
    *,
    model: str | None = None,
    search: bool = False,
    images: list[bytes] | None = None,
) -> tuple[dict, dict]:
    """Pass prompt via stdin and optional public images via an isolated temporary directory."""
    if not isinstance(prompt, str) or not prompt.strip() or type(search) is not bool:
        raise ValueError("Expected a nonempty prompt and a boolean search flag.")
    if images is not None and (search or not isinstance(images, list) or not images):
        raise ValueError("Image reading requires nonempty image data and disabled search.")
    formats = [image_format(data) for data in images or []]
    try:
        timeout = float(os.environ.get("SIFTMEMO_TIMEOUT", "600" if search else "300"))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError
    except ValueError:
        raise ValueError("SIFTMEMO_TIMEOUT must be a positive number of seconds.") from None

    args = _command(model, search)
    start = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as cwd:
            attachments = []
            for index, suffix in enumerate(formats):
                path = Path(cwd) / f"image-{index + 1}.{suffix}"
                path.write_bytes(images[index])
                attachments.extend(["--image", str(path)])
            args[2:2] = attachments
            result = subprocess.run(
                args,
                input=prompt,
                cwd=cwd,
                timeout=timeout,
                encoding="utf-8",
                env={k: os.environ[k] for k in _ENV if k in os.environ},
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
    except subprocess.TimeoutExpired:
        raise ValueError("Codex timed out. Check SIFTMEMO_TIMEOUT.") from None
    except (OSError, UnicodeError, ValueError, OverflowError):
        raise ValueError("Could not run Codex. Check CLI installation and permissions.") from None
    if result.returncode:
        raise ValueError("Codex failed. Check CLI version, login and connectivity.")
    try:
        data, metrics = _decode(result.stdout, model, search)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise ValueError("Invalid or incomplete Codex JSON response or unexpected tool.") from None
    metrics["seconds"] = time.monotonic() - start
    return data, metrics
