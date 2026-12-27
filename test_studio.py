"""Studio API and real local export integration tests."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from studio import Workspace, build_job, make_server, safe_name


class CommandTests(unittest.TestCase):
    def test_routes_all_three_engines(self):
        for mode, script, suffix in [("reframe", "toolkit.py", ".mp4"),
                                     ("smart", "smart_crop.py", ".mp4"),
                                     ("subtitles", "subtitles.py", ".srt")]:
            with self.subTest(mode=mode):
                command = build_job(mode, Path("input.mp4"), Path("out" + suffix), {})
                self.assertEqual(Path(command[2]).name, script)
                self.assertEqual(command[3:5], ["input.mp4", "out" + suffix])

    def test_settings_and_validation(self):
        command = build_job("smart", Path("in"), Path("out"),
                            {"width": 360, "height": 640, "detect_fps": 10})
        self.assertEqual(command[command.index("--detect-fps") + 1], "10")
        command = build_job("subtitles", Path("in"), Path("out"),
                            {"language": "ar", "offline": True})
        self.assertIn("--offline", command)
        self.assertEqual(command[command.index("--language") + 1], "ar")
        command = build_job("burn", Path("in"), Path("out"), {"style": "accent"}, Path("captions.srt"))
        self.assertEqual(Path(command[2]).name, "burn_captions.py")
        self.assertEqual(command[3:6], ["in", "captions.srt", "out"])
        self.assertEqual(command[command.index("--style") + 1], "accent")
        with self.assertRaises(ValueError):
            build_job("burn", Path("in"), Path("out"), {})
        with self.assertRaises(ValueError):
            build_job("reframe", Path("in"), Path("out"), {"width": 361})
        with self.assertRaises(ValueError):
            build_job("subtitles", Path("in"), Path("out"), {"model": "../unknown"})
        with self.assertRaises(ValueError):
            build_job("smart", Path("in"), Path("out"), {"smoothing": float("nan")})

    def test_clip_command_routes(self):
        command = build_job("clips", Path("in.mp4"), Path("plan.json"),
                            {"minimum": 10, "maximum": 20}, Path("captions.srt"))
        self.assertEqual(command[3], "analyze")
        self.assertEqual(command[command.index("--transcript") + 1], "captions.srt")
        command = build_job("clip_export", Path("in.mp4"), Path("clips.zip"),
                            {"width": 100, "height": 180},
                            plan=Path("plan.json"), selection=Path("selection.json"))
        self.assertEqual(command[3:8], ["export", "in.mp4", "plan.json", "selection.json", "clips.zip"])
        with self.assertRaises(ValueError):
            build_job("clips", Path("in.mp4"), Path("plan.json"), {"minimum": 30, "maximum": 10})

    def test_production_command_routes(self):
        command = build_job("production", Path("video.mp4"), Path("drafts.zip"),
                            {"framing": "smart", "style": "accent", "count": 3},
                            Path("captions.srt"))
        self.assertEqual(Path(command[2]).name, "production_workflow.py")
        self.assertEqual(command[command.index("--framing") + 1], "smart")
        self.assertEqual(command[command.index("--style") + 1], "accent")
        self.assertEqual(command[command.index("--transcript") + 1], "captions.srt")
        with self.assertRaises(ValueError):
            build_job("production", Path("video.mp4"), Path("drafts.zip"),
                      {"minimum": 60, "maximum": 20})

    def test_silence_command_routes(self):
        cmd = build_job("silence", Path("video.mp4"), Path("plan.json"),
                        {"threshold": -40, "minimum": 1.0, "padding": .3}, Path("source.srt"))
        self.assertEqual(Path(cmd[2]).name, "silence_removal.py")
        self.assertEqual(cmd[3], "analyze")
        self.assertEqual(cmd[cmd.index("--transcript")+1], "source.srt")
        with self.assertRaises(ValueError):
            build_job("silence", Path("video.mp4"), Path("plan.json"), {"threshold": 0})
        with self.assertRaises(ValueError):
            build_job("production", Path("video.mp4"), Path("drafts.zip"), {"remove_silence":"true"})
        cmd = build_job("production", Path("video.mp4"), Path("drafts.zip"),
                        {"remove_silence": True, "silence_minimum": 1.0})
        self.assertIn("--remove-silence", cmd)
        self.assertEqual(cmd[cmd.index("--silence-minimum")+1], "1.0")

    def test_broll_command_routes(self):
        cmd=build_job("broll",Path("video.mp4"),Path("plan.json"),{"count":3,"seconds":2},Path("source.srt"))
        self.assertEqual(Path(cmd[2]).name,"broll_generator.py")
        self.assertEqual(cmd[3],"analyze")
        self.assertEqual(cmd[cmd.index("--transcript")+1],"source.srt")
        with self.assertRaises(ValueError):
            build_job("broll",Path("video.mp4"),Path("plan.json"),{"count":100})
        self.assertEqual(safe_name("book.webp",broll=True),"book.webp")
        with self.assertRaises(ValueError):
            safe_name("private.pdf",broll=True)

    def test_filename_handling(self):
        self.assertEqual(safe_name("folder%2Fvideo%20test.mp4"), "video test.mp4")
        with self.assertRaises(ValueError):
            safe_name("private.txt")


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.workspace = Workspace(self.root)
        self.server = make_server(self.workspace)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        if self.workspace.worker:
            self.workspace.worker.join()
        self.temp.cleanup()

    def fetch(self, path, body=None, headers=None, token=True):
        headers = dict(headers or {})
        if token:
            headers["X-Studio-Token"] = self.workspace.token
        with urlopen(Request(self.base + path, data=body, headers=headers), timeout=10) as response:
            return response.status, response.read(), dict(response.headers)

    def json_request(self, path, payload=None):
        body = json.dumps(payload).encode() if payload is not None else None
        status, result, _ = self.fetch(path, body, {"Content-Type": "application/json"})
        return status, json.loads(result)

    def upload(self, content, name="source.mp4"):
        status, result, _ = self.fetch("/api/upload", content, {"X-Filename": name})
        self.assertEqual(status, 201)
        return json.loads(result)

    def wait_job(self, job_id):
        for _ in range(120):
            _, job = self.json_request("/api/jobs/" + job_id)
            if job["status"] in ("done", "failed"):
                return job
            time.sleep(0.1)
        self.fail("Job did not finish")

    def test_token_and_origin(self):
        status, body, _ = self.fetch("/", token=False)
        self.assertEqual(status, 200)
        self.assertIn(self.workspace.token.encode(), body)
        self.assertNotIn(b"__STUDIO_TOKEN__", body)
        with self.assertRaises(HTTPError) as unauthorized:
            self.fetch("/api/status", token=False)
        self.assertEqual(unauthorized.exception.code, 403)
        with self.assertRaises(HTTPError) as cross_origin:
            self.fetch("/api/status", headers={"Origin": "https://example.org"})
        self.assertEqual(cross_origin.exception.code, 403)

    def test_upload_validation(self):
        with self.assertRaises(HTTPError) as invalid:
            self.upload(b"data", "private.txt")
        self.assertEqual(invalid.exception.code, 400)
        source = self.upload(b"media", "folder%2Ftest%20file.mp4")
        self.assertEqual(source["name"], "test file.mp4")
        self.assertEqual(self.workspace.sources[source["id"]]["path"].read_bytes(), b"media")

    def test_backend_unavailable(self):
        source = self.upload(b"placeholder")
        with patch("studio.capabilities", return_value={"ffmpeg": True, "smart": False, "subtitles": False}):
            with self.assertRaises(HTTPError) as failure:
                self.json_request("/api/jobs", {"mode": "smart", "source_id": source["id"]})
            self.assertEqual(failure.exception.code, 400)

    def test_optional_engines_routed_and_downloaded(self):
        source = self.upload(b"placeholder")
        for mode in ("smart", "subtitles"):
            with self.subTest(mode=mode):
                def fake_run(command, **kwargs):
                    Path(command[4]).write_bytes(b"mocked output")
                    return subprocess.CompletedProcess(command, 0)
                with patch("studio.capabilities", return_value={"ffmpeg": True, "smart": True, "subtitles": True}), \
                        patch("studio.subprocess.run", side_effect=fake_run):
                    status, job = self.json_request("/api/jobs", {"mode": mode, "source_id": source["id"]})
                    self.assertEqual(status, 202)
                    final = self.wait_job(job["id"])
                    self.assertEqual(final["status"], "done")
                    self.workspace.worker.join()
                self.assertEqual(self.fetch("/api/jobs/" + job["id"] + "/output")[1], b"mocked output")

    def test_caption_upload_and_burn_reference(self):
        source = self.upload(b"placeholder")
        with self.assertRaises(HTTPError) as failure:
            self.fetch("/api/captions", b"x", {"X-Filename": "video.mp4"})
        self.assertEqual(failure.exception.code, 400)
        status, data, _ = self.fetch("/api/captions", b"1\n00:00:00,000 --> 00:00:01,000\nHello",
                                     {"X-Filename": "captions.srt"})
        self.assertEqual(status, 201)
        caption_id = json.loads(data)["id"]
        with patch("studio.capabilities", return_value={"ffmpeg": True, "burn": True}):
            with self.assertRaises(HTTPError) as missing:
                self.json_request("/api/jobs", {"mode": "burn", "source_id": source["id"]})
            self.assertEqual(missing.exception.code, 400)
            def fake_run(command, **kwargs):
                self.assertEqual(Path(command[4]).suffix, ".srt")
                Path(command[5]).write_bytes(b"mocked captioned video")
                return subprocess.CompletedProcess(command, 0)
            with patch("studio.subprocess.run", side_effect=fake_run):
                _, job = self.json_request("/api/jobs", {
                    "mode": "burn", "source_id": source["id"], "caption_id": caption_id,
                    "settings": {"style": "pop"}
                })
                self.assertEqual(self.wait_job(job["id"])["status"], "done")
                self.workspace.worker.join()
        self.assertEqual(self.fetch("/api/jobs/" + job["id"] + "/output")[1], b"mocked captioned video")

    def test_burn_reuses_completed_subtitle_job(self):
        source = self.upload(b"placeholder")
        def fake_run(command, **kwargs):
            is_burn = Path(command[2]).name == "burn_captions.py"
            if is_burn:
                self.assertEqual(Path(command[4]).suffix, ".srt")
                self.assertTrue(Path(command[4]).is_file())
            Path(command[5] if is_burn else command[4]).write_bytes(b"mocked output")
            return subprocess.CompletedProcess(command, 0)
        with patch("studio.capabilities", return_value={"ffmpeg": True, "subtitles": True, "burn": True}), \
                patch("studio.subprocess.run", side_effect=fake_run):
            _, captions = self.json_request("/api/jobs", {"mode": "subtitles", "source_id": source["id"]})
            self.assertEqual(self.wait_job(captions["id"])["status"], "done")
            self.workspace.worker.join()
            _, burned = self.json_request("/api/jobs", {
                "mode": "burn", "source_id": source["id"], "caption_job_id": captions["id"]
            })
            self.assertEqual(self.wait_job(burned["id"])["status"], "done")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "FFmpeg and FFprobe are required")
    def test_real_video_export_and_range(self):
        video = self.root / "sample.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x180:rate=10", "-f", "lavfi", "-i",
                        "sine=frequency=440", "-t", "0.6", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)], check=True)
        source = self.upload(video.read_bytes())
        status, job = self.json_request("/api/jobs", {
            "mode": "reframe", "source_id": source["id"],
            "settings": {"width": 180, "height": 320, "fps": 10, "framing": "pad"}
        })
        self.assertEqual(status, 202)
        job = self.wait_job(job["id"])
        self.assertEqual(job["status"], "done", job.get("log"))
        url = "/api/jobs/" + job["id"] + "/output"
        status, content, headers = self.fetch(url)
        self.assertEqual(status, 200)
        result = self.root / "downloaded.mp4"
        result.write_bytes(content)
        streams = json.loads(subprocess.check_output(["ffprobe", "-v", "error",
                             "-show_streams", "-of", "json", str(result)]))["streams"]
        clip = next(stream for stream in streams if stream["codec_type"] == "video")
        self.assertEqual((clip["width"], clip["height"]), (180, 320))
        self.assertTrue(any(stream["codec_type"] == "audio" for stream in streams))
        partial, fragment, _ = self.fetch(url, headers={"Range": "bytes=0-31"})
        self.assertEqual(partial, 206)
        self.assertEqual(fragment, content[:32])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_real_broll_review_workflow(self):
        from test_broll_generator import make_source,make_image
        video,image=self.root/"long-source.mp4",self.root/"book.png"
        make_source(video)
        make_image(image)
        source=self.upload(video.read_bytes())
        _, data, _ = self.fetch("/api/captions",b"1\n00:00:01,000 --> 00:00:04,000\nRead a book to learn.",
                                {"X-Filename":"captions.srt"})
        caption_id=json.loads(data)["id"]
        _, asset, _=self.fetch("/api/broll-media",image.read_bytes(),{"X-Filename":"book.png"})
        asset_id=json.loads(asset)["id"]
        _, job=self.json_request("/api/jobs",{"mode":"broll","source_id":source["id"],
                                "caption_id":caption_id,"settings":{"count":3}})
        result=self.wait_job(job["id"])
        self.assertEqual(result["status"],"done",result.get("log"))
        self.workspace.worker.join()
        _, data, _=self.fetch("/api/jobs/"+job["id"]+"/output")
        self.assertEqual(json.loads(data)["candidates"][0]["theme"],"Learning")
        payload={"mode":"broll_export","source_id":source["id"],"plan_job_id":job["id"],
                 "selection":[{"id":1,"asset_id":source["id"]}]}
        with self.assertRaises(HTTPError) as denied:
            self.json_request("/api/jobs",payload)
        self.assertEqual(denied.exception.code,400)
        payload["selection"]=[{"id":1,"asset_id":asset_id}]
        _, job=self.json_request("/api/jobs",payload)
        output=self.wait_job(job["id"])
        self.assertEqual(output["status"],"done",output.get("log"))
        _, mp4, headers=self.fetch("/api/jobs/"+job["id"]+"/output")
        self.assertEqual(headers["Content-Type"],"video/mp4")
        self.assertEqual(mp4[4:8],b"ftyp")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_real_pause_review_workflow(self):
        from test_silence_removal import make_video
        video = self.root / "pause.mp4"
        make_video(video)
        source = self.upload(video.read_bytes())
        _, result = self.json_request("/api/jobs", {"mode":"silence","source_id":source["id"],"settings":{}})
        plan = self.wait_job(result["id"])
        self.assertEqual(plan["status"], "done", plan.get("log"))
        self.workspace.worker.join()
        _, data, _ = self.fetch("/api/jobs/"+plan["id"]+"/output")
        self.assertEqual(len(json.loads(data)["cuts"]),1)
        request = {"mode":"silence_export","source_id":source["id"],
                   "plan_job_id":plan["id"],"selection":[99],"settings":{}}
        with self.assertRaises(HTTPError) as err:
            self.json_request("/api/jobs",request)
        self.assertEqual(err.exception.code,400)
        request["selection"]=[1]
        _, job = self.json_request("/api/jobs",request)
        output = self.wait_job(job["id"])
        self.assertEqual(output["status"],"done",output.get("log"))
        _, mp4, headers = self.fetch("/api/jobs/"+job["id"]+"/output")
        self.assertEqual(headers["Content-Type"],"video/mp4")
        self.assertEqual(mp4[4:8],b"ftyp")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_real_clip_workflow(self):
        import zipfile
        video = self.root / "long.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x180:rate=10", "-t", "3",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)], check=True)
        source = self.upload(video.read_bytes())
        _, data, _ = self.fetch("/api/captions", b"1\n00:00:00,000 --> 00:00:02,000\nWhy? Here is an example.",
                                {"X-Filename": "captions.srt"})
        caption_id = json.loads(data)["id"]
        _, job = self.json_request("/api/jobs", {"mode": "clips", "source_id": source["id"],
                                  "caption_id": caption_id,
                                  "settings": {"minimum": 1, "maximum": 2, "count": 2}})
        plan = self.wait_job(job["id"])
        self.assertEqual(plan["status"], "done", plan.get("log"))
        self.workspace.worker.join()
        _, plan_bytes, headers = self.fetch("/api/jobs/" + plan["id"] + "/output")
        self.assertIn("application/json", headers["Content-Type"])
        plan_data = json.loads(plan_bytes)
        self.assertEqual(len(plan_data["candidates"]), 1)
        other = self.upload(video.read_bytes(), "other.mp4")
        with self.assertRaises(HTTPError) as mismatch:
            self.json_request("/api/jobs", {"mode": "clip_export", "source_id": other["id"],
                                            "plan_job_id": plan["id"], "selection": []})
        self.assertEqual(mismatch.exception.code, 400)
        _, export = self.json_request("/api/jobs", {"mode": "clip_export", "source_id": source["id"],
                              "plan_job_id": plan["id"], "selection": [{"start_ms": 400, "end_ms": 1800}],
                              "settings": {"width": 100, "height": 180, "fps": 10}})
        result = self.wait_job(export["id"])
        self.assertEqual(result["status"], "done", result.get("log"))
        _, bundle, headers = self.fetch("/api/jobs/" + result["id"] + "/output")
        self.assertEqual(headers["Content-Type"], "application/zip")
        with zipfile.ZipFile(__import__("io").BytesIO(bundle)) as archive:
            self.assertIn("clip-01.mp4", archive.namelist())
            self.assertIn("clip-01.srt", archive.namelist())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe")
                         and b"Render ASS subtitles" in subprocess.check_output(
                             ["ffmpeg", "-hide_banner", "-filters"], stderr=subprocess.STDOUT),
                         "FFmpeg with libass and FFprobe required")
    def test_real_one_click_production(self):
        import zipfile
        video = self.root / "long-production.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=black:s=320x180:r=10", "-t", "3",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)], check=True)
        source = self.upload(video.read_bytes())
        _, data, _ = self.fetch("/api/captions", b"1\n00:00:00,000 --> 00:00:02,000\nWhy? Here is an example.",
                                {"X-Filename": "captions.srt"})
        caption_id = json.loads(data)["id"]
        _, job = self.json_request("/api/jobs", {"mode": "production", "source_id": source["id"],
                                  "caption_id": caption_id, "settings": {"minimum": 1, "maximum": 2,
                                  "count": 1, "width": 100, "height": 180, "fps": 10,
                                  "framing": "crop", "style": "pop"}})
        result = self.wait_job(job["id"])
        self.assertEqual(result["status"], "done", result.get("log"))
        _, bundle, headers = self.fetch("/api/jobs/" + result["id"] + "/output")
        self.assertEqual(headers["Content-Type"], "application/zip")
        with zipfile.ZipFile(__import__("io").BytesIO(bundle)) as archive:
            self.assertEqual(set(archive.namelist()), {"reel-01.mp4", "reel-01.srt", "manifest.json"})
            manifest = json.loads(archive.read("manifest.json"))
            self.assertTrue(manifest["drafts_require_review"])
            self.assertEqual(manifest["effective_framing"], "crop")


if __name__ == "__main__":
    unittest.main()
