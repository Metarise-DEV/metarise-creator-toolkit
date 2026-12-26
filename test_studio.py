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


if __name__ == "__main__":
    unittest.main()
