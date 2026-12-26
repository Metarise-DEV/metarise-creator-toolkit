"""Unit and optional FFmpeg integration tests."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from toolkit import main, parse_args, video_filter


class UnitTests(unittest.TestCase):
    def test_crop_filter(self):
        value = video_filter(1080, 1920, "crop")
        self.assertIn("force_original_aspect_ratio=increase", value)
        self.assertIn("crop=1080:1920", value)

    def test_pad_filter(self):
        value = video_filter(1080, 1920, "pad")
        self.assertIn("force_original_aspect_ratio=decrease", value)
        self.assertIn("pad=1080:1920", value)

    def test_default_dimensions(self):
        args = parse_args(["input.mp4", "output.mp4"])
        self.assertEqual((args.width, args.height, args.fps), (1080, 1920, 30))

    def test_reject_odd_width(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse_args(["in.mp4", "out.mp4", "--width", "181"])

    def test_missing_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main([str(root / "missing.mp4"), str(root / "out.mp4")]), 2)

    def test_preserve_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / "input.mp4", root / "out.mp4"
            source.write_bytes(b"source")
            output.write_bytes(b"existing")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main([str(source), str(output)]), 2)
                self.assertEqual(main([str(source), str(source), "--overwrite"]), 2)
            self.assertEqual(output.read_bytes(), b"existing")
            self.assertEqual(source.read_bytes(), b"source")


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "FFmpeg and FFprobe are required for integration tests")
class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def create_source(self, with_audio):
        source = self.root / "source.mp4"
        command = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                   "-i", "testsrc2=size=320x180:rate=25"]
        if with_audio:
            command += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"]
        command += ["-t", "0.5", "-c:v", "libx264", "-pix_fmt", "yuv420p"]
        if with_audio:
            command += ["-c:a", "aac"]
        subprocess.run(command + [str(source)], check=True)
        return source

    def probe(self, path):
        return json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)
        ]))["streams"]

    def convert(self, mode, with_audio):
        source = self.create_source(with_audio)
        target = self.root / "vertical.mp4"
        rc = main([str(source), str(target), "--mode", mode,
                   "--width", "180", "--height", "320", "--fps", "30"])
        self.assertEqual(rc, 0)
        streams = self.probe(target)
        video = next(s for s in streams if s["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"]), (180, 320))
        self.assertEqual(video["sample_aspect_ratio"], "1:1")
        self.assertEqual(video["r_frame_rate"], "30/1")
        self.assertEqual(video["codec_name"], "h264")
        self.assertEqual(any(s["codec_type"] == "audio" for s in streams), with_audio)

    def test_crop_with_audio(self):
        self.convert("crop", True)

    def test_pad_silent_video(self):
        self.convert("pad", False)


if __name__ == "__main__":
    unittest.main()
