"""Read one post image locally. Uncertain results need a visual check."""

import json
import struct
import subprocess
import sys

_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
_MAX_PIXELS = 25_000_000
_MAX_BYTES = 24 * 1024 * 1024
_MIN_CONFIDENCE = 0.5
_TIMEOUT = 30

# JXA bridges to built-in Vision without a compiler or Python extensions.
# Only the supplied image goes to stdin. No Apple events or browser access.
_VISION = """
ObjC.import("Vision");
const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
const request = $.VNRecognizeTextRequest.alloc.init;
request.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US"];
request.recognitionLevel = $.VNRequestTextRecognitionLevelAccurate;
const handler = $.VNImageRequestHandler.alloc.initWithDataOptions(data, $.NSDictionary.dictionary);
if (!handler.performRequestsError($.NSArray.arrayWithObject(request), null)) throw Error("Vision failed");
const lines = [];
for (let i = 0; i < request.results.count; i++) {
    const best = request.results.objectAtIndex(i).topCandidates(1).firstObject;
    lines.push([ObjC.unwrap(best.string), best.confidence]);
}
JSON.stringify(lines);
"""


def _run(*command, data=b""):
    return subprocess.run(
        command,
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=_TIMEOUT,
        check=True,
    ).stdout.decode("utf-8")


def _checked(text, score):
    if not isinstance(text, str) or not text.strip() or not _MIN_CONFIDENCE <= score <= 1:
        raise ValueError
    return text.strip()


def _tesseract(data):
    languages = _run("tesseract", "--list-langs").splitlines()
    if not {"chi_sim", "eng"}.issubset(languages):
        raise ValueError("Missing OCR languages")
    rows = _run("tesseract", "stdin", "stdout", "-l", "chi_sim+eng", "tsv", data=data)
    lines = {}
    for row in rows.splitlines()[1:]:
        fields = row.split("\t", 11)
        if len(fields) != 12:
            raise ValueError("Invalid TSV")
        if fields[0] == "5":
            key = tuple(fields[1:5])
            lines.setdefault(key, []).append(_checked(fields[-1], float(fields[-2]) / 100))
    return [" ".join(words) for words in lines.values()]


def _jpeg_size(data):
    # Walk segment lengths so thumbnail headers in EXIF cannot stand in for the main frame.
    offset = 2
    while offset + 4 <= len(data) and data[offset] == 0xFF:
        marker = data[offset + 1]
        if marker == 0xFF:
            offset += 1
            continue
        length = struct.unpack_from(">H", data, offset + 2)[0]
        if length < 2 or offset + 2 + length > len(data) or marker in (0xDA, 0xD9):
            break
        if marker in (0xC0, 0xC1, 0xC2) and length >= 8:
            height, width = struct.unpack_from(">HH", data, offset + 5)
            return width, height
        offset += 2 + length
    raise ValueError("JPEG 配图不完整。")


def _webp_size(data):
    # Static VP8, lossless VP8L and extended VP8X with a matching frame.
    offset = 12
    canvas = None
    while offset + 8 <= len(data):
        kind, size = struct.unpack_from("<4sI", data, offset)
        offset += 8
        if offset + size > len(data) or kind in (b"ANIM", b"ANMF"):
            break
        frame = data[offset : offset + min(size, 10)]
        if kind == b"VP8X":
            if size != 10 or offset != 20 or frame[0] & 2:
                break
            canvas = (
                1 + int.from_bytes(frame[4:7], "little"),
                1 + int.from_bytes(frame[7:], "little"),
            )
        elif kind in (b"VP8L", b"VP8 "):
            if kind == b"VP8L" and size >= 5 and frame[0] == 0x2F:
                bits = struct.unpack_from("<I", frame, 1)[0]
                dimensions = (1 + (bits & 0x3FFF), 1 + ((bits >> 14) & 0x3FFF))
            elif kind == b"VP8 " and size >= 10 and frame[3:6] == b"\x9d\x01\x2a":
                width, height = struct.unpack_from("<HH", frame, 6)
                dimensions = (width & 0x3FFF, height & 0x3FFF)
            else:
                break
            if canvas is None or dimensions == canvas:
                return dimensions
            break
        offset += size + (size % 2)
    raise ValueError("配图不是完整的静态 WebP。")


def transcribe(png: bytes) -> str:
    """The browser screenshot interface accepts PNG only."""
    if not isinstance(png, bytes) or not png.startswith(_PNG):
        raise ValueError("需要完整的 PNG 配图。")
    return transcribe_image(png)


def image_format(data: bytes) -> str:
    """Validate static image headers and dimensions before either recognition path."""
    if not isinstance(data, bytes) or not 24 <= len(data) <= _MAX_BYTES:
        raise ValueError("配图文件缺失或过大。")
    if data.startswith(_PNG):
        first_frame = data.find(b"IDAT", 33)
        if (
            first_frame < 0
            or data.find(b"acTL", 33, first_frame) >= 0
            or not data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")
        ):
            raise ValueError("配图不是完整的静态 PNG。")
        width, height = struct.unpack_from(">II", data, 16)
        suffix = "png"
    elif data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
        width, height = _jpeg_size(data)
        suffix = "jpg"
    elif (
        data.startswith(b"RIFF")
        and data[8:12] == b"WEBP"
        and struct.unpack_from("<I", data, 4)[0] + 8 == len(data)
    ):
        width, height = _webp_size(data)
        suffix = "webp"
    else:
        raise ValueError("需要完整的 PNG、JPEG 或 WebP 配图。")
    if not 0 < width * height <= _MAX_PIXELS:
        raise ValueError("配图尺寸异常，需逐图核对。")
    return suffix


def transcribe_image(data: bytes) -> str:
    """Check dimensions before passing bounded image bytes to the local decoder."""
    image_format(data)
    try:
        if sys.platform == "darwin":
            rows = json.loads(
                _run("/usr/bin/osascript", "-l", "JavaScript", "-e", _VISION, data=data)
            )
            if not isinstance(rows, list):
                raise ValueError
            lines = [_checked(text, score) for text, score in rows]
        else:
            lines = _tesseract(data)
        if not lines:
            raise ValueError
        return "\n".join(lines)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, RecursionError):
        raise ValueError(
            "本地识字不可用或结果不清晰，请通过已授权的视觉工具核对这张配图。"
        ) from None
