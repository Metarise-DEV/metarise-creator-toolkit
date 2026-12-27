"""Ranking, timing and actual FFmpeg MP4/SRT ZIP export tests."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile

from burn_captions import Cue
from clip_generator import main, normalize_cues, propose, retimed_srt, validate_selection


class RankingTests(unittest.TestCase):
    def test_nonoverlap_and_duration_bounds(self):
        cues = [Cue(i*5000, (i+1)*5000, "Pourquoi? Voici un exemple.") for i in range(20)]
        clips = propose(cues, 100000, 15, 30, 4)
        self.assertGreaterEqual(len(clips), 2)
        self.assertLessEqual(len(clips), 4)
        for clip in clips:
            self.assertTrue(15000 <= clip["end_ms"] - clip["start_ms"] <= 30000)
            self.assertIn("question or opening cue", clip["reasons"])
        ordered = sorted(clips, key=lambda clip: clip["start_ms"])
        for previous, following in zip(ordered, ordered[1:]):
            self.assertLessEqual(previous["end_ms"], following["start_ms"])

    def test_language_cues_and_ranking(self):
        cues = [Cue(0, 5000, "bonjour le monde."), Cue(6000, 11000, "علاش؟ حيت هادي فكرة.")]
        result = propose(cues, 11000, 4, 5, 1)
        self.assertEqual(result[0]["start_ms"], 6000)
        self.assertIn("explanation or contrast cue", result[0]["reasons"])

    def test_no_valid_windows(self):
        self.assertEqual(propose([Cue(0, 1000, "short")], 1000, 5, 10, 2), [])

    def test_normalizes_overlaps_and_bounds(self):
        actual = normalize_cues([Cue(0, 1500, "A"), Cue(1000, 2200, "B"),
                                 Cue(4000, 5000, "C")], 3000)
        self.assertEqual(actual, [Cue(0, 2200, "A B")])

    def test_retime_intersections(self):
        actual = retimed_srt([Cue(100, 1200, "one"), Cue(2000, 5000, "مرحبا")], 1000, 3000)
        self.assertEqual(actual, "1\n00:00:00,000 --> 00:00:00,200\none\n\n"
                                 "2\n00:00:01,000 --> 00:00:02,000\nمرحبا\n")

    def test_invalid_selections(self):
        for selection in ([], [{"start_ms": 0, "end_ms": 100}], [{"start_ms": 0, "end_ms": 9999}],
                          [{"start_ms": True, "end_ms": 2000}], [{"start_ms": 1000, "end_ms": float("nan")}]):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                validate_selection(selection, 4000)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class ExportTests(unittest.TestCase):
    def test_real_analysis_and_export_two_clips(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            video, captions = root / "long.mp4", root / "long.srt"
            plan, selection, bundle = root / "plan.json", root / "selection.json", root / "clips.zip"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=320x180:rate=10", "-f", "lavfi", "-i",
                            "sine=frequency=440", "-t", "5", "-c:v", "libx264",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)], check=True)
            captions.write_text("1\n00:00:00,000 --> 00:00:02,000\nPourquoi? Un exemple.\n\n"
                                "2\n00:00:03,000 --> 00:00:05,000\nعلاش؟ حيت هادي فكرة.\n",
                                encoding="utf-8")
            self.assertEqual(main(["analyze", str(video), str(plan), "--transcript", str(captions),
                                   "--minimum", "1", "--maximum", "2", "--count", "2"]), 0)
            data = json.loads(plan.read_text())
            self.assertEqual(len(data["candidates"]), 2)
            selection.write_text(json.dumps([{"start_ms": 500, "end_ms": 2000},
                                             {"start_ms": 3000, "end_ms": 4500}]))
            self.assertEqual(main(["export", str(video), str(plan), str(selection), str(bundle),
                                   "--width", "100", "--height", "180", "--fps", "10"]), 0)
            with zipfile.ZipFile(bundle) as archive:
                self.assertEqual(set(archive.namelist()), {"clip-01.mp4", "clip-01.srt",
                                 "clip-02.mp4", "clip-02.srt", "manifest.json"})
                self.assertIn("00:00:01,500", archive.read("clip-01.srt").decode())
                self.assertIn("علاش", archive.read("clip-02.srt").decode())
                clip = root / "result.mp4"
                clip.write_bytes(archive.read("clip-01.mp4"))
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(manifest["clips"][0]["start_ms"], 500)
            info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                      "-show_format", "-of", "json", str(clip)]))
            stream = next(s for s in info["streams"] if s["codec_type"] == "video")
            self.assertEqual((stream["width"], stream["height"]), (100, 180))
            self.assertTrue(any(s["codec_type"] == "audio" for s in info["streams"]))
            self.assertAlmostEqual(float(info["format"]["duration"]), 1.5, delta=0.15)
            self.assertEqual(main(["export", str(video), str(plan), str(selection), str(bundle)]), 1)


if __name__ == "__main__":
    unittest.main()
