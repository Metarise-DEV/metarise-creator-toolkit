"""Transcript-based B-roll planning and real reviewed composition exports."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from burn_captions import Cue
from broll_generator import main, propose, topic_for, validate_selection


def make_source(path):
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=red:s=160x90:r=20",
                    "-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","12",
                    "-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac",str(path)],check=True)


def make_image(path):
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=120x120",
                    "-frames:v","1","-threads","1",str(path)],check=True)


def make_video(path,seconds=4):
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=green:s=100x180:r=25",
                    "-f","lavfi","-i","sine=frequency=1000:sample_rate=48000","-t",str(seconds),
                    "-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac",str(path)],check=True)


class PlanTests(unittest.TestCase):
    def test_multilingual_themes_and_fallback(self):
        self.assertEqual(topic_for("La créativité et les idées")[1],"Creativity")
        self.assertEqual(topic_for("نقرأ كتاب ونتعلم من الدراسة")[1],"Learning")
        self.assertEqual(topic_for("A computer and software")[1],"Technology")
        self.assertEqual(topic_for("A curious unusual mountain")[1],"Contextual detail")

    def test_spacing_and_bounds(self):
        cues = [Cue(0,3500,"Creative drawing ideas"),Cue(4000,7500,"Business team planning"),
                Cue(10000,13000,"Reading a book")]
        candidates=propose(cues,14000,12,3,2)
        self.assertEqual(len(candidates),2)
        self.assertGreaterEqual(candidates[0]["start_ms"],1000)
        self.assertGreaterEqual(candidates[1]["start_ms"]-candidates[0]["end_ms"],2000)
        self.assertEqual([c["id"] for c in candidates],[1,2])

    def test_selection_validation(self):
        plan={"duration_ms":12000,"candidates":[{"id":1,"start_ms":2000,"end_ms":4000}]}
        for input in [[],[{"id":9,"asset":"test.mp4"}],[{"id":True,"asset":"test.mp4"}],
                      [{"id":1,"asset":123}],[{"id":1,"asset":"x"},{"id":1,"asset":"y"}]]:
            with self.assertRaises(ValueError):
                validate_selection(plan,input)
        self.assertEqual(validate_selection(plan,[{"id":1,"asset":"x"}]),
                         [{"id":1,"start_ms":2000,"end_ms":4000,"asset":"x"}])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
class RenderTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.source=self.root/"source.mp4"
        self.image=self.root/"learning-book.png"
        self.video=self.root/"workspace.mp4"
        make_source(self.source)
        make_image(self.image)
        make_video(self.video)
        self.srt=self.root/"source.srt"
        self.srt.write_text("1\n00:00:01,000 --> 00:00:04,000\nRead a good book to learn.\n\n2\n00:00:07,000 --> 00:00:10,000\nBuild a business project with a team.\n")
        self.plan=self.root/"plan.json"
        self.selection=self.root/"selection.json"
        self.out=self.root/"result.mp4"

    def color(self,path,seconds):
        # Average central patch; chroma may vary slightly due to YUV conversion.
        raw=subprocess.check_output(["ffmpeg","-v","error","-ss",str(seconds),"-i",str(path),
                                      "-vf","crop=32:32:64:28,scale=1:1","-frames:v","1",
                                      "-pix_fmt","rgb24","-f","rawvideo","-"])
        self.assertEqual(len(raw),3)
        return list(raw).index(max(raw))

    def test_real_still_and_video_insert_audio_preserved(self):
        original=self.source.read_bytes()
        self.assertEqual(main(["analyze",str(self.source),str(self.plan),"--transcript",str(self.srt),"--gap","2"]),0)
        plan=json.loads(self.plan.read_text())
        self.assertEqual(len(plan["candidates"]),2)
        self.selection.write_text(json.dumps([{"id":1,"asset":str(self.image)},{"id":2,"asset":str(self.video)}]))
        args=["export",str(self.source),str(self.plan),str(self.selection),str(self.out)]
        self.assertEqual(main(args),0)
        for time,color in [(0.5,0),(2.0,2),(5,0),(8,1),(11,0)]:
            self.assertEqual(self.color(self.out,time),color,(time,color))
        info=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(self.out)]))
        self.assertAlmostEqual(float(info["format"]["duration"]),12,delta=.15)
        self.assertEqual({s["codec_type"] for s in info["streams"]},{"audio","video"})
        # The insert contains a 1000 Hz test tone. Measure zero crossings to
        # demonstrate that its audio is not mixed into the 440 Hz source.
        import array
        pcm=subprocess.check_output(["ffmpeg","-v","error","-ss","8","-i",str(self.out),
                                     "-t","0.2","-map","0:a:0","-ac","1","-ar","48000",
                                     "-f","s16le","-"])
        samples=array.array("h",pcm)
        crossings=sum(a<0<=b for a,b in zip(samples,samples[1:]))
        self.assertAlmostEqual(crossings,88,delta=5)
        self.assertEqual(self.source.read_bytes(),original)
        self.assertEqual(main(args),1)
        plan["sha256"]="wrong"
        self.plan.write_text(json.dumps(plan))
        self.assertEqual(main(args+["--overwrite"]),1)

    def test_reject_short_asset(self):
        self.assertEqual(main(["analyze",str(self.source),str(self.plan),"--transcript",str(self.srt)]),0)
        short=self.root/"short.mp4"
        make_video(short,1)
        self.selection.write_text(json.dumps([{"id":1,"asset":str(short)}]))
        self.assertEqual(main(["export",str(self.source),str(self.plan),str(self.selection),str(self.out)]),1)
        self.assertFalse(self.out.exists())
