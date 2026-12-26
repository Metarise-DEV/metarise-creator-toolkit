"""Test the tracking logic and real FFmpeg reframing with synthetic face detections."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from smart_crop import Face, main, plan_centers, read_gray_frame, write_motion


def face_at(x, y=0.5, size=0.1):
    return Face(x - size / 2, y - size / 2, size, size)


def plan(samples, *, smoothing=0, hold=1):
    return plan_centers(samples, source_aspect=16 / 9, output_aspect=9 / 16,
                        detect_fps=5, smoothing=smoothing, hold=hold)


class TrackingTests(unittest.TestCase):
    def test_center_fallback(self):
        centers, hits = plan([[], [], []])
        self.assertEqual(centers, [(0.5, 0.5)] * 3)
        self.assertEqual(hits, 0)

    def test_face_at_edge_is_clamped(self):
        centers, hits = plan([[face_at(0.01)]])
        self.assertAlmostEqual(centers[0][0], (9 / 16) / (16 / 9) / 2)
        self.assertEqual(centers[0][1], 0.5)
        self.assertEqual(hits, 1)

    def test_largest_face_initially(self):
        centers, _ = plan([[face_at(0.25), face_at(0.75, size=0.2)]])
        self.assertAlmostEqual(centers[0][0], 0.75)

    def test_stays_with_previous_face(self):
        centers, _ = plan([[face_at(0.25)], [face_at(0.75, size=0.3), face_at(0.3)]])
        self.assertAlmostEqual(centers[1][0], 0.3)

    def test_hold_then_center(self):
        centers, hits = plan([[face_at(0.25)]] + [[]] * 6)
        self.assertEqual(hits, 1)
        self.assertTrue(all(abs(x - 0.25) < 1e-9 for x, _ in centers[:6]))
        self.assertEqual(centers[-1], (0.5, 0.5))

    def test_motion_smoothing(self):
        centers, _ = plan([[face_at(0.3)], [face_at(0.48)], [face_at(0.5)]],
                          smoothing=0.4)
        self.assertTrue(0.3 < centers[1][0] < 0.48)
        self.assertTrue(centers[1][0] < centers[2][0] < 0.5)

    def test_vertical_headroom(self):
        centers, _ = plan_centers([[face_at(0.5, 0.3)]], source_aspect=0.4,
                                  output_aspect=9 / 16, detect_fps=5, smoothing=0, hold=1)
        self.assertGreater(centers[0][1], 0.3)
        self.assertEqual(centers[0][0], 0.5)

    def test_command_interpolates(self):
        with tempfile.TemporaryDirectory() as temp:
            motion = Path(temp) / "motion.txt"
            write_motion(motion, [(0.25, 0.5), (0.75, 0.5)], 2, 4)
            lines = motion.read_text().splitlines()
            self.assertEqual(len(lines), 4)
            self.assertIn("iw*0.5000000", lines[1])
            self.assertIn("iw*0.7500000", lines[2])

    def test_pgm_reader(self):
        stream = io.BytesIO(b"P5\n2 2\n255\n" + bytes([0, 255, 10, 20]))
        self.assertEqual(read_gray_frame(stream), (2, 2, bytes([0, 255, 10, 20])))
        self.assertIsNone(read_gray_frame(stream))

    def test_pgm_truncation(self):
        with self.assertRaises(ValueError):
            read_gray_frame(io.BytesIO(b"P5\n2 2\n255\n\x00"))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "FFmpeg and FFprobe are required for integration tests")
class RenderingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "two_colors.mp4"
        self.output = self.root / "vertical.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=160x180:r=10",
            "-f", "lavfi", "-i", "color=blue:s=160x180:r=10",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
            "-filter_complex", "[0:v][1:v]hstack[v]", "-map", "[v]", "-map", "2:a",
            "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(self.source)
        ], check=True)

    def test_actual_motion_and_audio(self):
        samples = [[face_at(0.20)]] * 3 + [[face_at(0.80)]] * 7
        # A zero hold permits immediate reacquisition; FFmpeg must actually move
        # the crop from the red half to the blue half, not just change metadata.
        with patch("smart_crop.detect_faces", return_value=(320 / 180, samples)):
            result = main([str(self.source), str(self.output), "--width", "100", "--height",
                           "180", "--fps", "10", "--detect-fps", "5",
                           "--smoothing", "0", "--hold", "0"])
        self.assertEqual(result, 0)
        streams = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(self.output)
        ]))["streams"]
        video = next(s for s in streams if s["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"], video["r_frame_rate"]),
                         (100, 180, "10/1"))
        self.assertEqual(video["sample_aspect_ratio"], "1:1")
        self.assertTrue(any(s["codec_type"] == "audio" for s in streams))

        def pixel_at(seconds):
            pixels = subprocess.check_output([
                "ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(self.output),
                "-frames:v", "1", "-vf", "scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"
            ])
            return tuple(pixels[:3])

        red = pixel_at(0.1)
        blue = pixel_at(1.5)
        self.assertGreater(red[0], red[2] + 100)
        self.assertGreater(blue[2], blue[0] + 100)

    def test_analysis_pipeline_with_mock_classifier(self):
        import sys
        from smart_crop import detect_faces
        classifier = Mock()
        classifier.empty.return_value = False
        classifier.detectMultiScale.return_value = [(64, 36, 32, 36)]
        cv2 = SimpleNamespace(data=SimpleNamespace(haarcascades="/fake/"),
                              CascadeClassifier=Mock(return_value=classifier),
                              equalizeHist=lambda gray: gray)
        array = Mock()
        numpy = SimpleNamespace(frombuffer=Mock(return_value=array), uint8="uint8")
        with patch.dict(sys.modules, {"cv2": cv2, "numpy": numpy}):
            aspect, samples = detect_faces(shutil.which("ffmpeg"), self.source, 5)
        self.assertAlmostEqual(aspect, 320 / 180, places=2)
        self.assertEqual(len(samples), 10)
        self.assertAlmostEqual(samples[0][0].x, 0.1)

    def test_existing_output_protected(self):
        self.output.write_bytes(b"existing")
        with patch("smart_crop.detect_faces") as detector, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main([str(self.source), str(self.output)]), 2)
            detector.assert_not_called()
        self.assertEqual(self.output.read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main()
