"""SRT parsing, styling, safety and actual FFmpeg/libass integration tests."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from burn_captions import Cue, ass_time, main, make_ass, parse_srt, safe_ass_text


def libass_available():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return False
    return b"Render ASS subtitles" in subprocess.check_output(
        ["ffmpeg", "-hide_banner", "-filters"], stderr=subprocess.STDOUT)


class CaptionTests(unittest.TestCase):
    def test_srt_unicode_and_crlf(self):
        cues = parse_srt("\ufeff1\r\n00:00:00,100 --> 00:00:01,500\r\nBonjour\r\nمرحبا\r\n\r\n"
                         "2\r\n00:00:01,500 --> 00:00:02,000\r\n<i>hello</i>")
        self.assertEqual(cues, [Cue(100, 1500, "Bonjour\nمرحبا"), Cue(1500, 2000, "hello")])

    def test_invalid_cue(self):
        for content in ("", "1\n00:00:01,000 --> 00:00:00,000\nbad", "no timestamps"):
            with self.subTest(content=content), self.assertRaises(ValueError):
                parse_srt(content)

    def test_ass_timestamp_rounding(self):
        self.assertEqual(ass_time(3_661_234), "1:01:01.23")
        self.assertEqual(ass_time(3_661_234, ceil=True), "1:01:01.24")

    def test_ass_injection_prevented(self):
        text = safe_ass_text(r"{\pos(1,1)}" + "\nمرحبا")
        self.assertNotIn("{", text)
        self.assertIn(r"\N", text)
        self.assertIn("مرحبا", text)

    def test_style_presets(self):
        for style, pattern in (("clean", r"\fad("), ("pop", r"\fscx82"),
                               ("accent", r"\1c&H7BF4C4&")):
            result = make_ass([Cue(0, 1000, "مرحبا")], aspect=9/16, style=style,
                              font="DejaVu Sans", size=42, margin=15, position="bottom")
            self.assertIn(pattern, result)
            self.assertIn("مرحبا", result)
            self.assertIn("PlayResY: 1000", result)
            self.assertIn("Dialogue: 0,0:00:00.00,0:00:01.00", result)

    def test_protect_existing_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.mp4"
            source.write_bytes(b"source")
            srt = root / "source.srt"
            srt.write_text("captions")
            target = root / "out.mp4"
            target.write_bytes(b"original")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main([str(source), str(srt), str(target)]), 2)
            self.assertEqual(target.read_bytes(), b"original")


@unittest.skipUnless(libass_available(), "FFmpeg with libass is required")
class RenderingTests(unittest.TestCase):
    def test_pixels_render_and_audio_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, captions, target = root / "source.mp4", root / "source.srt", root / "out.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=black:s=360x640:r=30", "-f", "lavfi", "-i",
                            "sine=frequency=440:sample_rate=48000", "-t", "2",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                            str(source)], check=True)
            captions.write_text("1\n00:00:00,200 --> 00:00:01,500\nBonjour\nمرحبا\n",
                                encoding="utf-8")
            self.assertEqual(main([str(source), str(captions), str(target),
                                   "--style", "pop", "--font", "DejaVu Sans"]), 0)
            streams = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(target)
            ]))["streams"]
            self.assertTrue(any(s["codec_type"] == "audio" for s in streams))
            video = next(s for s in streams if s["codec_type"] == "video")
            self.assertEqual((video["width"], video["height"]), (360, 640))

            def bright_pixels(second):
                pixels = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(second),
                         "-i", str(target), "-frames:v", "1", "-pix_fmt", "gray",
                         "-f", "rawvideo", "-"])
                return sum(value > 100 for value in pixels)

            early = bright_pixels(0.23)
            full = bright_pixels(0.6)
            self.assertEqual(bright_pixels(0.0), 0)
            self.assertGreater(full, 500)
            self.assertGreater(full, early)
            self.assertEqual(bright_pixels(1.8), 0)


if __name__ == "__main__":
    unittest.main()
