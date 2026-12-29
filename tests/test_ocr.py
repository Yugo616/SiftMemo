import json
import struct
import subprocess
import unittest
from unittest.mock import patch

from siftmemo import ocr

# Test only the header checks. Mock engines do not decode image pixels.
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    + struct.pack(">II", 100, 80)
    + b"\x00" * 13
    + b"IDAT"
    + b"\x00" * 8
    + b"IEND\xaeB`\x82"
)
TSV = (
    b"level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    b"1\t1\t0\t0\t0\t0\t0\t0\t100\t80\t-1\t\n"
    b"5\t1\t1\t1\t1\t1\t1\t2\t35\t40\t98.1\tCheck\n"
    b"5\t1\t1\t1\t1\t2\t50\t2\t35\t40\t91.3\tgraphs\n"
    b"5\t1\t1\t1\t2\t1\t1\t50\t35\t20\t92.2\t123\n"
)


def reply(data):
    return subprocess.CompletedProcess([], 0, data, b"")


def jpeg(width=100, height=80, marker=b"\xc0"):
    app = b"\xff\xe0\x00\x07JFIF\x00"
    dimensions = struct.pack(">H BHH B", 11, 8, height, width, 1)
    return b"\xff\xd8" + app + b"\xff" + marker + dimensions + b"\x01\x11\x00\xff\xd9"


def chunk(kind, payload):
    return kind + struct.pack("<I", len(payload)) + payload + b"\x00" * (len(payload) % 2)


def webp(width=100, height=80, *, lossless=False, extended=b""):
    if lossless:
        frame = chunk(b"VP8L", b"/" + struct.pack("<I", (width - 1) | (height - 1) << 14))
    else:
        frame = chunk(b"VP8 ", b"\x00\x00\x00\x9d\x01\x2a" + struct.pack("<HH", width, height))
    body = b"WEBP" + extended + frame
    return b"RIFF" + struct.pack("<I", len(body)) + body


@patch("siftmemo.ocr.subprocess.run")
class OcrTests(unittest.TestCase):
    @patch("siftmemo.ocr.sys.platform", "darwin")
    def test_direct_image_keeps_bytes_intact_and_screenshot_entry_is_png_only(self, run):
        run.return_value = reply(b'[["text",1]]')
        extended = chunk(b"VP8X", b"\x00" * 4 + b"c\x00\x00O\x00\x00")
        for data in [
            PNG,
            jpeg(),
            jpeg(marker=b"\xc2"),
            webp(),
            webp(lossless=True),
            webp(extended=extended),
        ]:
            with self.subTest(data=data[:22]):
                self.assertEqual(ocr.transcribe_image(data), "text")
                self.assertEqual(run.call_args.kwargs["input"], data)
        with self.assertRaises(ValueError):
            ocr.transcribe(jpeg())

    @patch("siftmemo.ocr.sys.platform", "linux")
    def test_direct_image_uses_local_tesseract_when_available(self, run):
        run.side_effect = [reply(b"chi_sim\neng\n"), reply(TSV)]
        self.assertEqual(ocr.transcribe_image(webp()), "Check graphs\n123")
        self.assertEqual(run.call_args.kwargs["input"], webp())

    def test_invalid_and_oversized_input_never_reaches_ocr(self, run):
        for data in [
            b"",
            b"<html>",
            PNG[:-1],
            PNG.replace(b"IDAT", b"acTL....IDAT"),
            jpeg()[:-1],
            jpeg(0, 1),
            jpeg(65535, 65535),
            jpeg().replace(b"\x00\x07", b"\x00\x00"),
            webp()[:-1],
            webp(16000, 16000),
            webp(16000, 16000, lossless=True),
            webp(extended=chunk(b"VP8X", b"\x02" + b"\x00" * 9)),
            webp(extended=chunk(b"VP8X", b"\x00" * 4 + b"\xff" * 6)),
            webp().replace(b"VP8 ", b"TEXT"),
            webp().replace(b"\x9d\x01\x2a", b"???"),
        ]:
            with self.subTest(data=data[:22]), self.assertRaises(ValueError):
                ocr.transcribe_image(data)
        with patch("siftmemo.ocr._MAX_BYTES", 8), self.assertRaises(ValueError):
            ocr.transcribe_image(jpeg())
        run.assert_not_called()

    @patch("siftmemo.ocr.sys.platform", "darwin")
    def test_mac_vision_gets_only_image_bytes_on_stdin(self, run):
        run.return_value = reply(json.dumps([["看图", 0.99], ["Check", 1]]).encode())
        self.assertEqual(ocr.transcribe(PNG), "看图\nCheck")
        args = run.call_args.args[0]
        self.assertIn("osascript", args[0])
        self.assertNotIn("Check", str(args))
        self.assertEqual(run.call_args.kwargs["input"], PNG)
        self.assertFalse(run.call_args.kwargs.get("shell"))
        self.assertGreater(run.call_args.kwargs["timeout"], 0)

    @patch("siftmemo.ocr.sys.platform", "darwin")
    def test_unclear_line_invalidates_the_whole_image(self, run):
        for data in [[], [[" ", 1]], [["visible", 1], ["unknown", 0.1]], [["?", "NaN"]]]:
            run.return_value = reply(json.dumps(data).encode())
            with self.subTest(data=data), self.assertRaises(ValueError):
                ocr.transcribe(PNG)

    @patch("siftmemo.ocr.sys.platform", "linux")
    def test_tesseract_groups_words_and_lines_and_checks_confidence(self, run):
        languages = reply(b"chi_sim\neng\n")
        run.side_effect = [languages, reply(TSV)]
        self.assertEqual(ocr.transcribe(PNG), "Check graphs\n123")
        self.assertIn("chi_sim+eng", run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs["input"], PNG)
        for bad in [
            b"",
            b"garbage",
            TSV.replace(b"91.3", b"0.05"),
            TSV.replace(b"91.3", b"9999"),
            TSV.replace(b"98.1", b"nan"),
            TSV.replace(b"Check", b" "),
        ]:
            run.side_effect = [languages, reply(bad)]
            with self.assertRaises(ValueError):
                ocr.transcribe(PNG)

    @patch("siftmemo.ocr.sys.platform", "linux")
    def test_missing_language_or_executable_never_claims_success(self, run):
        run.return_value = reply(b"eng\n")
        with self.assertRaises(ValueError):
            ocr.transcribe(PNG)
        self.assertEqual(run.call_count, 1)
        for error in [FileNotFoundError("PRIVATE"), subprocess.TimeoutExpired("PRIVATE", 1)]:
            run.side_effect = error
            with self.assertRaises(ValueError) as caught:
                ocr.transcribe(PNG)
            self.assertNotIn("PRIVATE", str(caught.exception))

    def test_non_image_or_large_image_is_not_passed_to_decoder(self, run):
        for data in [b"", b"<html>", PNG[:12], PNG[:16] + struct.pack(">II", 100000, 100000)]:
            with self.assertRaises(ValueError):
                ocr.transcribe(data)
        run.assert_not_called()
