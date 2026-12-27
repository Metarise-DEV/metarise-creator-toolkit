"""End-to-end one-click production on local synthetic footage."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from production_workflow import effective_framing, main
from smart_crop import Face


def libass_available():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return False
    return b"Render ASS subtitles" in subprocess.check_output(
        ["ffmpeg", "-hide_banner", "-filters"], stderr=subprocess.STDOUT)


class FramingTests(unittest.TestCase):
    def test_auto_and_explicit_framing(self):
        with patch("production_workflow.smart_available", return_value=False):
            self.assertEqual(effective_framing("auto"), "crop")
            self.assertEqual(effective_framing("pad"), "pad")
            with self.assertRaises(ValueError):
                effective_framing("smart")
        with patch("production_workflow.smart_available", return_value=True):
            self.assertEqual(effective_framing("auto"), "smart")


@unittest.skipUnless(libass_available(), "FFmpeg with libass and FFprobe required")
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "long.mp4"
        self.srt = self.root / "long.srt"
        self.result = self.root / "production.zip"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=black:s=320x180:r=20", "-f", "lavfi", "-i",
                        "sine=frequency=440:sample_rate=48000", "-t", "5",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        str(self.source)], check=True)
        self.text = ("1\n00:00:00,200 --> 00:00:02,000\nPourquoi? Un exemple.\n\n"
                     "2\n00:00:03,000 --> 00:00:04,800\nعلاش؟ حيت هادي فكرة.\n")
        self.srt.write_text(self.text, encoding="utf-8")

    def args(self, *options, transcript=True):
        result = [str(self.source), str(self.result), "--minimum", "1", "--maximum", "2",
                  "--count", "2", "--width", "180", "--height", "320", "--fps", "20",
                  "--style", "pop", "--font", "DejaVu Sans"]
        if transcript:
            result += ["--transcript", str(self.srt)]
        return result + list(options)

    def inspect(self, framing, count):
        with zipfile.ZipFile(self.result) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(len(manifest["clips"]), count)
            self.assertEqual(manifest["effective_framing"], framing)
            self.assertTrue(manifest["drafts_require_review"])
            self.assertEqual(len(archive.namelist()), 2 * count + 1)
            entry = manifest["clips"][0]
            self.assertIn("00:00:00,000", archive.read(entry["captions"]).decode())
            clip = self.root / "rendered.mp4"
            clip.write_bytes(archive.read(entry["file"]))
        info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                   "-show_format", "-of", "json", str(clip)]))
        video = next(s for s in info["streams"] if s["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"]), (180, 320))
        self.assertTrue(any(s["codec_type"] == "audio" for s in info["streams"]))
        self.assertAlmostEqual(float(info["format"]["duration"]),
                               (entry["end_ms"] - entry["start_ms"]) / 1000, delta=0.15)
        pixels = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", "0.6",
                     "-i", str(clip), "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        self.assertGreater(sum(pixel > 100 for pixel in pixels), 40)
        return manifest

    def test_real_automatic_crop_captions(self):
        before = self.source.read_bytes()
        with patch("production_workflow.smart_available", return_value=False):
            self.assertEqual(main(self.args()), 0)
        manifest = self.inspect("crop", 2)
        self.assertEqual(manifest["requested_framing"], "auto")
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(self.srt.read_text(encoding="utf-8"), self.text)
        original = self.result.read_bytes()
        self.assertEqual(main(self.args("--framing", "crop")), 1)
        self.assertEqual(self.result.read_bytes(), original)

    def test_smart_branch_real_render_simulated_detector(self):
        samples = [[Face(0.15, 0.35, 0.10, 0.15)]] * 9
        with patch("production_workflow.smart_available", return_value=True), \
                patch("smart_crop.detect_faces", return_value=(16/9, samples)):
            self.assertEqual(main(self.args("--framing", "smart", "--count", "1")), 0)
        self.inspect("smart", 1)

    def test_automatic_transcription_adapter(self):
        with patch("clip_generator.transcribe", return_value=(self.text, 2, "ar")) as whisper:
            self.assertEqual(main(self.args("--framing", "pad", "--count", "1",
                                           "--language", "ar", "--offline", transcript=False)), 0)
        whisper.assert_called_once_with(self.source, model_name="small", language="ar", offline=True)
        manifest = self.inspect("pad", 1)
        self.assertEqual(manifest["transcript_source"], "ar")

    def test_failure_does_not_publish(self):
        with patch("burn_captions.main", return_value=1), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(self.args("--framing", "crop", "--count", "1")), 1)
        self.assertFalse(self.result.exists())


if __name__ == "__main__":
    unittest.main()
