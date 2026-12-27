"""Pause detection, conservative review, timeline retiming and real MP4 export."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile

from burn_captions import Cue, parse_srt
from silence_removal import main, parse_events, propose_cuts, retime_cues, selected_cuts
from production_workflow import main as produce


def make_video(path):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=160x90:rate=25", "-f", "lavfi", "-i",
                    "aevalsrc=if(between(t\\,1.2\\,3.0)\\,0\\,0.15*sin(2*PI*440*t)):s=48000",
                    "-t", "5", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(path)], check=True)


class PauseTests(unittest.TestCase):
    def test_event_parser_and_padding(self):
        quiet = parse_events("silence_start: 1.2\nsilence_end: 3\nsilence_start: 4.2", 5000)
        self.assertEqual(quiet, [(1200, 3000)])
        cuts, truncated = propose_cuts(quiet, 5000, .2)
        self.assertEqual([(c["start_ms"], c["end_ms"]) for c in cuts], [(1400, 2800)])
        self.assertFalse(truncated)

    def test_protect_speech_and_isolated_fillers(self):
        cues = [Cue(1600,2200,"Speech"), Cue(3200,3600,"Euh..."),
                Cue(4000,4500,"um, an idea")]
        cuts, _ = propose_cuts([(1000,3000)], 5000, .2, cues, True)
        self.assertEqual([(c["start_ms"],c["end_ms"],c["kind"]) for c in cuts],
                         [(1200,1520,"silence"),(2280,2800,"silence"),(3200,3600,"filler")])
        self.assertNotIn("filler", [c["kind"] for c in propose_cuts([],5000,.2,cues,False)[0]])

    def test_all_silence_and_invalid_selection(self):
        self.assertEqual(propose_cuts([(0,5000)],5000,.2)[0], [])
        plan = {"duration_ms": 5000, "cuts": [{"id": 1, "start_ms": 1000, "end_ms": 2000}]}
        for ids in [[], [2], [True], [1,1], "1"]:
            with self.assertRaises(ValueError):
                selected_cuts(plan, ids)
        self.assertEqual(selected_cuts(plan,[1]), plan["cuts"])

    def test_retime_after_cuts(self):
        cuts = [{"start_ms":1000,"end_ms":2000}]
        self.assertEqual(retime_cues([Cue(100,900,"Before"), Cue(2100,3000,"After"),
                                      Cue(1200,1400,"Removed")], cuts, 5000),
                         [Cue(100,900,"Before"),Cue(1100,2000,"After")])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.video = self.root/"source.mp4"
        make_video(self.video)
        self.plan, self.selection, self.out = [self.root/name for name in ("plan.json","selection.json","clean.mp4")]

    def test_real_reviewed_export_and_source_integrity(self):
        before = self.video.read_bytes()
        self.assertEqual(main(["analyze",str(self.video),str(self.plan)]),0)
        plan = json.loads(self.plan.read_text())
        self.assertEqual(len(plan["cuts"]),1)
        cut = plan["cuts"][0]
        self.assertAlmostEqual(cut["start_ms"],1400,delta=70)
        self.assertAlmostEqual(cut["end_ms"],2800,delta=70)
        self.selection.write_text("[1]")
        args = ["export",str(self.video),str(self.plan),str(self.selection),str(self.out)]
        self.assertEqual(main(args),0)
        info = json.loads(subprocess.check_output(["ffprobe","-v","error","-show_format","-show_streams","-of","json",str(self.out)]))
        self.assertAlmostEqual(float(info["format"]["duration"]),3.6,delta=.16)
        self.assertEqual({s["codec_type"] for s in info["streams"]},{"video","audio"})
        video = next(s for s in info["streams"] if s["codec_type"]=="video")
        audio = next(s for s in info["streams"] if s["codec_type"]=="audio")
        self.assertLess(abs(float(video["duration"])-float(audio["duration"])),.15)
        self.assertEqual((video["width"],video["height"]),(160,90))
        self.assertEqual(before,self.video.read_bytes())
        self.assertEqual(main(args),1)
        plan["sha256"] = "incorrect"
        self.plan.write_text(json.dumps(plan))
        self.assertEqual(main(args+["--overwrite"]),1)
        self.assertTrue(self.out.exists())

    @unittest.skipUnless(b"Render ASS subtitles" in subprocess.check_output(["ffmpeg","-hide_banner","-filters"],stderr=subprocess.STDOUT) if shutil.which("ffmpeg") else False,"libass required")
    def test_production_retimes_real_gap(self):
        srt = self.root/"source.srt"
        srt.write_text("1\n00:00:00,100 --> 00:00:01,100\nWhy?\n\n2\n00:00:03,100 --> 00:00:04,900\nAn example.\n")
        output = self.root/"drafts.zip"
        self.assertEqual(produce([str(self.video),str(output),"--transcript",str(srt),
                                 "--minimum","4","--maximum","5","--count","1","--width","100",
                                 "--height","180","--fps","25","--framing","crop","--remove-silence"]),0)
        with zipfile.ZipFile(output) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            clip = manifest["clips"][0]
            self.assertTrue(manifest["silence_removal"])
            self.assertGreater(clip["removed_ms"],1000)
            cues = parse_srt(archive.read(clip["captions"]).decode())
            self.assertAlmostEqual(cues[1].start,3000-clip["removed_ms"],delta=10)
            result = self.root/"result.mp4"
            result.write_bytes(archive.read(clip["file"]))
        duration = float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(result)]))
        self.assertAlmostEqual(duration,(4800-clip["removed_ms"])/1000,delta=.18)
