"""Backend-independent tests for subtitles, including a mocked Whisper adapter."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import subtitles


def segment(start, end, text):
    return SimpleNamespace(start=start, end=end, text=text)


class SubtitleTests(unittest.TestCase):
    def test_timestamp(self):
        self.assertEqual(subtitles.timestamp(3_661_234), "01:01:01,234")

    def test_multilingual_srt(self):
        actual, count = subtitles.build_srt([
            segment(0, 1.25, "Bonjour !"),
            segment(1.25, 2.5, "كيف داير؟"),
            segment(2.5, 3, "  "),
            segment(3, 4, "Hello\nworld"),
        ])
        self.assertEqual(count, 3)
        self.assertEqual(actual, "1\n00:00:00,000 --> 00:00:01,250\nBonjour !\n\n"
                         "2\n00:00:01,250 --> 00:00:02,500\nكيف داير؟\n\n"
                         "3\n00:00:03,000 --> 00:00:04,000\nHello world\n")

    def test_submillisecond_cue(self):
        actual, count = subtitles.build_srt([segment(0.0001, 0.0002, "Hi")])
        self.assertEqual(count, 1)
        self.assertIn("00:00:00,000 --> 00:00:00,001", actual)

    def test_invalid_range(self):
        for start, end in [(1, 0), (float("nan"), 1), (0, float("inf"))]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                subtitles.build_srt([segment(start, end, "bad")])

    def test_language(self):
        self.assertIsNone(subtitles.parse_args(["a", "b", "--language", "auto"]).language)
        self.assertEqual(subtitles.parse_args(["a", "b", "--language", "AR"]).language, "ar")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            subtitles.parse_args(["a", "b", "--language", "darija"])


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "video.mp4"
        self.source.write_bytes(b"synthetic placeholder")
        self.output = self.root / "captions.srt"

    def test_cli_whisper_adapter(self):
        model = Mock()
        model.transcribe.return_value = (
            iter([segment(0, 1, "السلام عليكم")]), SimpleNamespace(language="ar")
        )
        factory = Mock(return_value=model)
        package = SimpleNamespace(WhisperModel=factory)
        with patch.dict(sys.modules, {"faster_whisper": package}):
            result = subtitles.main([str(self.source), str(self.output),
                                     "--language", "ar", "--offline"])
        self.assertEqual(result, 0)
        factory.assert_called_once_with("small", device="cpu", compute_type="int8",
                                        local_files_only=True)
        model.transcribe.assert_called_once_with(str(self.source), language="ar",
                                                 task="transcribe", beam_size=5,
                                                 vad_filter=True)
        self.assertIn("السلام عليكم", self.output.read_text(encoding="utf-8"))
        self.assertEqual(self.source.read_bytes(), b"synthetic placeholder")

    def test_existing_output_protected(self):
        self.output.write_text("original", encoding="utf-8")
        with patch("subtitles.transcribe") as backend, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(subtitles.main([str(self.source), str(self.output)]), 2)
            backend.assert_not_called()
        self.assertEqual(self.output.read_text(encoding="utf-8"), "original")

    def test_backend_failure_preserves_existing_output(self):
        self.output.write_text("original", encoding="utf-8")
        with patch("subtitles.transcribe", side_effect=RuntimeError("failure")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(subtitles.main([str(self.source), str(self.output), "--overwrite"]), 1)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "original")

    def test_no_speech_creates_no_file(self):
        with patch("subtitles.transcribe", return_value=("", 0, "fr")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(subtitles.main([str(self.source), str(self.output)]), 1)
        self.assertFalse(self.output.exists())

    def test_overwrite_success(self):
        self.output.write_text("original", encoding="utf-8")
        with patch("subtitles.transcribe", return_value=("caption", 1, "fr")):
            self.assertEqual(subtitles.main([str(self.source), str(self.output), "--overwrite"]), 0)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "caption")

    def test_same_input_output_rejected(self):
        source = self.root / "input.srt"
        source.write_text("original", encoding="utf-8")
        with patch("subtitles.transcribe") as backend, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(subtitles.main([str(source), str(source), "--overwrite"]), 2)
            backend.assert_not_called()


if __name__ == "__main__":
    unittest.main()
