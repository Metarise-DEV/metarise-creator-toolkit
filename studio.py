"""Local browser workspace for the Metarise Creator Toolkit.

Only loopback connections are accepted. Media and results are kept in a
temporary workspace; the browser never sends them to an external service.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit
import uuid
import webbrowser

from clip_generator import read_json, validate_selection, write_json
from silence_removal import selected_cuts
from broll_generator import ASSET_EXTENSIONS, MAX_ASSET_BYTES, validate_selection as validate_broll_selection

ROOT = Path(__file__).resolve().parent
MAX_UPLOAD = 2 * 1024**3
MAX_JSON = 32 * 1024
MAX_CAPTIONS = 5 * 1024**2
MEDIA_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mp3",
                    ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aiff"}
MODE_NAMES = {"reframe": "Vertical conversion", "smart": "Face-aware crop",
              "subtitles": "Automatic subtitles", "burn": "Animated captions",
              "clips": "Find clips", "clip_export": "Export reviewed clips",
              "production": "One-Click Production", "silence": "Find pauses",
              "silence_export": "Remove reviewed pauses", "broll": "Plan B-roll",
              "broll_export": "Render reviewed B-roll"}


def integer(data: dict, key: str, default: int, lo: int, hi: int,
            even: bool = False) -> int:
    value = data.get(key, default)
    if type(value) is not int or not lo <= value <= hi or (even and value % 2):
        raise ValueError(f"Invalid {key}: expected an integer from {lo} to {hi}"
                         + (" (even)." if even else "."))
    return value


def number(data: dict, key: str, default: float, lo: float, hi: float) -> float:
    value = data.get(key, default)
    if type(value) not in (int, float) or not lo <= value <= hi:
        raise ValueError(f"Invalid {key}: expected a number from {lo} to {hi}.")
    return float(value)


def choice(data: dict, key: str, default: str, options: set[str]) -> str:
    value = data.get(key, default)
    if not isinstance(value, str) or value not in options:
        raise ValueError(f"Invalid {key}.")
    return value


def build_job(mode: str, source: Path, output: Path, settings: dict,
              captions: Path | None = None, plan: Path | None = None,
              selection: Path | None = None) -> list[str]:
    """Validate settings and construct a subprocess argument list, never a shell command."""
    if mode not in MODE_NAMES or not isinstance(settings, dict):
        raise ValueError("Unknown processing mode or invalid settings.")
    if mode == "broll":
        command = [sys.executable, "-u", str(ROOT / "broll_generator.py"), "analyze",
                   str(source), str(output), "--count", str(integer(settings, "count", 6, 1, 12)),
                   "--seconds", str(number(settings, "seconds", 3, 1.5, 5)),
                   "--gap", str(number(settings, "gap", 5, 2, 30))]
        if captions:
            command += ["--transcript", str(captions)]
        else:
            command += ["--model", choice(settings, "model", "small", {"tiny","base","small","medium","large-v3"}),
                        "--language", choice(settings, "language", "auto", {"auto","ar","fr","en"})]
            offline = settings.get("offline", False)
            if type(offline) is not bool:
                raise ValueError("Invalid offline setting.")
            if offline:
                command.append("--offline")
        return command
    if mode == "broll_export":
        if not plan or not selection:
            raise ValueError("Review a B-roll plan first.")
        return [sys.executable, "-u", str(ROOT / "broll_generator.py"), "export",
                str(source), str(plan), str(selection), str(output),
                "--crf", str(integer(settings, "crf", 20, 0, 51))]
    if mode == "silence":
        command = [sys.executable, "-u", str(ROOT / "silence_removal.py"), "analyze",
                   str(source), str(output), "--threshold", str(number(settings, "threshold", -35, -60, -15)),
                   "--minimum", str(number(settings, "minimum", .8, .3, 5)),
                   "--padding", str(number(settings, "padding", .2, .05, .75))]
        if captions:
            command += ["--transcript", str(captions)]
        return command
    if mode == "silence_export":
        if not plan or not selection:
            raise ValueError("Review a pause detection plan first.")
        return [sys.executable, "-u", str(ROOT / "silence_removal.py"), "export",
                str(source), str(plan), str(selection), str(output),
                "--crf", str(integer(settings, "crf", 20, 0, 51))]
    if mode == "clips":
        minimum = integer(settings, "minimum", 20, 1, 180)
        maximum = integer(settings, "maximum", 60, 1, 180)
        if minimum > maximum:
            raise ValueError("Minimum duration must not exceed maximum duration.")
        command = [sys.executable, "-u", str(ROOT / "clip_generator.py"), "analyze",
                   str(source), str(output), "--minimum", str(minimum), "--maximum", str(maximum),
                   "--count", str(integer(settings, "count", 5, 1, 10))]
        if captions:
            command += ["--transcript", str(captions)]
        else:
            command += ["--model", choice(settings, "model", "small",
                        {"tiny", "base", "small", "medium", "large-v3"}),
                        "--language", choice(settings, "language", "auto", {"auto", "ar", "fr", "en"})]
            offline = settings.get("offline", False)
            if type(offline) is not bool:
                raise ValueError("Invalid offline setting.")
            if offline:
                command.append("--offline")
        return command
    if mode == "production":
        minimum = integer(settings, "minimum", 20, 1, 180)
        maximum = integer(settings, "maximum", 60, 1, 180)
        if minimum > maximum:
            raise ValueError("Minimum duration must not exceed maximum duration.")
        command = [sys.executable, "-u", str(ROOT / "production_workflow.py"),
                   str(source), str(output), "--minimum", str(minimum), "--maximum", str(maximum),
                   "--count", str(integer(settings, "count", 5, 1, 10)),
                   "--framing", choice(settings, "framing", "auto", {"auto", "smart", "crop", "pad"}),
                   "--width", str(integer(settings, "width", 1080, 2, 3840, True)),
                   "--height", str(integer(settings, "height", 1920, 2, 3840, True)),
                   "--fps", str(integer(settings, "fps", 30, 1, 60)),
                   "--crf", str(integer(settings, "crf", 20, 0, 51)),
                   "--detect-fps", str(integer(settings, "detect_fps", 5, 1, 30)),
                   "--smoothing", str(number(settings, "smoothing", 0.35, 0, 10)),
                   "--hold", str(number(settings, "hold", 1, 0, 10)),
                   "--style", choice(settings, "style", "pop", {"clean", "pop", "accent"}),
                   "--font", choice(settings, "font", "DejaVu Sans",
                                    {"DejaVu Sans", "Arial", "Noto Sans", "Noto Sans Arabic"}),
                   "--position", choice(settings, "position", "bottom", {"bottom", "center", "top"}),
                   "--size", str(integer(settings, "size", 42, 20, 80)),
                   "--margin", str(integer(settings, "margin", 15, 0, 35))]
        if captions:
            command += ["--transcript", str(captions)]
        else:
            command += ["--model", choice(settings, "model", "small",
                        {"tiny", "base", "small", "medium", "large-v3"}),
                        "--language", choice(settings, "language", "auto", {"auto", "ar", "fr", "en"})]
            offline = settings.get("offline", False)
            if type(offline) is not bool:
                raise ValueError("Invalid offline setting.")
            if offline:
                command.append("--offline")
        remove = settings.get("remove_silence", False)
        if type(remove) is not bool:
            raise ValueError("Invalid silence removal setting.")
        if remove:
            command += ["--remove-silence", "--silence-threshold", str(number(settings, "silence_threshold", -35, -60, -15)),
                        "--silence-minimum", str(number(settings, "silence_minimum", .8, .3, 5)),
                        "--silence-padding", str(number(settings, "silence_padding", .2, .05, .75))]
        return command
    if mode == "clip_export":
        if not plan or not selection:
            raise ValueError("Review a clip plan before exporting.")
        return [sys.executable, "-u", str(ROOT / "clip_generator.py"), "export",
                str(source), str(plan), str(selection), str(output),
                "--width", str(integer(settings, "width", 1080, 2, 3840, True)),
                "--height", str(integer(settings, "height", 1920, 2, 3840, True)),
                "--fps", str(integer(settings, "fps", 30, 1, 60)),
                "--crf", str(integer(settings, "crf", 20, 0, 51)),
                "--framing", choice(settings, "framing", "crop", {"crop", "pad"})]
    if mode == "burn":
        if captions is None:
            raise ValueError("Import a corrected SRT or reuse generated captions.")
        style = choice(settings, "style", "pop", {"clean", "pop", "accent"})
        font = choice(settings, "font", "DejaVu Sans",
                      {"DejaVu Sans", "Arial", "Noto Sans", "Noto Sans Arabic"})
        position = choice(settings, "position", "bottom", {"bottom", "center", "top"})
        return [sys.executable, "-u", str(ROOT / "burn_captions.py"), str(source),
                str(captions), str(output), "--style", style, "--font", font,
                "--position", position, "--size", str(integer(settings, "size", 42, 20, 80)),
                "--margin", str(integer(settings, "margin", 15, 0, 35)),
                "--crf", str(integer(settings, "crf", 20, 0, 51))]
    if mode == "subtitles":
        model = choice(settings, "model", "small",
                       {"tiny", "base", "small", "medium", "large-v3"})
        language = choice(settings, "language", "auto", {"auto", "ar", "fr", "en"})
        offline = settings.get("offline", False)
        if type(offline) is not bool:
            raise ValueError("Invalid offline setting.")
        command = [sys.executable, "-u", str(ROOT / "subtitles.py"), str(source),
                   str(output), "--model", model, "--language", language]
        if offline:
            command.append("--offline")
        return command
    width = integer(settings, "width", 1080, 2, 3840, True)
    height = integer(settings, "height", 1920, 2, 3840, True)
    fps = integer(settings, "fps", 30, 1, 60)
    crf = integer(settings, "crf", 20, 0, 51)
    script = "toolkit.py" if mode == "reframe" else "smart_crop.py"
    command = [sys.executable, "-u", str(ROOT / script), str(source), str(output),
               "--width", str(width), "--height", str(height), "--fps", str(fps),
               "--crf", str(crf)]
    if mode == "reframe":
        command += ["--mode", choice(settings, "framing", "crop", {"crop", "pad"})]
    else:
        command += ["--detect-fps", str(integer(settings, "detect_fps", 5, 1, 30)),
                    "--smoothing", str(number(settings, "smoothing", 0.35, 0, 10)),
                    "--hold", str(number(settings, "hold", 1, 0, 10))]
    return command


def capabilities() -> dict:
    ffmpeg = shutil.which("ffmpeg")
    burn = False
    if ffmpeg and shutil.which("ffprobe"):
        try:
            filters = subprocess.check_output([ffmpeg, "-hide_banner", "-filters"],
                                               stderr=subprocess.STDOUT, timeout=5)
            burn = b"Render ASS subtitles" in filters
        except (OSError, subprocess.SubprocessError):
            pass
    return {"ffmpeg": ffmpeg is not None, "burn": burn, "production": burn,
            "clips": bool(ffmpeg and shutil.which("ffprobe")),
            "silence": bool(ffmpeg and shutil.which("ffprobe")),
            "broll": bool(ffmpeg and shutil.which("ffprobe")),
            "smart": importlib.util.find_spec("cv2") is not None
                     and importlib.util.find_spec("numpy") is not None,
            "subtitles": importlib.util.find_spec("faster_whisper") is not None}


def safe_name(value: str, captions: bool = False, broll: bool = False) -> str:
    name = unquote(value).replace("\\", "/").split("/")[-1]
    if not name or len(name) > 240 or any(ord(c) < 32 for c in name):
        raise ValueError("Invalid filename.")
    if captions and Path(name).suffix.lower() != ".srt":
        raise ValueError("Choose a UTF-8 SRT subtitle file.")
    if broll and Path(name).suffix.lower() not in ASSET_EXTENSIONS:
        raise ValueError("Choose a supported B-roll image or video.")
    if not captions and not broll and Path(name).suffix.lower() not in MEDIA_EXTENSIONS:
        raise ValueError("Choose a supported video or audio file.")
    return name


class Workspace:
    def __init__(self, root: Path):
        self.root = root
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.sources: dict[str, dict] = {}
        self.jobs: dict[str, dict] = {}
        self.worker: threading.Thread | None = None

    def create_source(self, name: str, stream, length: int, broll: bool = False) -> dict:
        source_id = uuid.uuid4().hex
        file = self.root / (source_id + Path(name).suffix.lower())
        try:
            with file.open("xb") as output:
                remaining = length
                while remaining:
                    chunk = stream.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise ValueError("Incomplete upload.")
                    output.write(chunk)
                    remaining -= len(chunk)
        except BaseException:
            file.unlink(missing_ok=True)
            raise
        with self.lock:
            if broll and sum(bool(item.get("broll")) for item in self.sources.values()) >= 24:
                file.unlink(missing_ok=True)
                raise ValueError("Library limit: 24 B-roll assets per session.")
            self.sources[source_id] = {"id": source_id, "name": name, "size": length,
                                       "path": file, "broll": broll}
        return {"id": source_id, "name": name, "size": length}

    def start(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Invalid job request.")
        mode = data.get("mode")
        source_id = data.get("source_id")
        if not isinstance(mode, str) or mode not in MODE_NAMES or not isinstance(source_id, str):
            raise ValueError("Unknown processing mode or source.")
        with self.lock:
            if self.worker is not None and self.worker.is_alive():
                raise RuntimeError("Another job is running. Wait for it to finish.")
            source = self.sources.get(source_id)
            if not source or source.get("broll") or source["path"].suffix.lower() == ".srt":
                raise ValueError("Import a media source first.")
            caption_path = None
            if mode in ("burn", "clips", "production", "silence", "broll"):
                caption_id, caption_job_id = data.get("caption_id"), data.get("caption_job_id")
                if isinstance(caption_id, str):
                    caption_record = self.sources.get(caption_id)
                    if caption_record and caption_record["path"].suffix.lower() == ".srt":
                        caption_path = caption_record["path"]
                elif isinstance(caption_job_id, str):
                    caption_job = self.jobs.get(caption_job_id)
                    if caption_job and caption_job["mode"] == "subtitles" and caption_job["status"] == "done":
                        caption_path = caption_job["output"]
                if caption_path is None and (mode == "burn" or caption_id is not None or caption_job_id is not None):
                    raise ValueError("Import a corrected SRT or reuse generated captions.")
            available = capabilities()
            if mode in ("reframe", "smart", "burn", "clips", "clip_export", "production", "silence", "silence_export", "broll", "broll_export") and not available["ffmpeg"]:
                raise ValueError("FFmpeg is required for video processing.")
            capability = {"clip_export": "clips", "silence_export": "silence", "broll_export": "broll"}.get(mode, mode)
            if mode != "reframe" and not available.get(capability, False):
                raise ValueError("The optional " + capability + " dependencies are not installed.")
            if mode in ("clips", "production", "broll") and caption_path is None and not available["subtitles"]:
                raise ValueError("Import an SRT transcript or install the transcription dependencies.")
            settings = data.get("settings", {})
            if not isinstance(settings, dict):
                raise ValueError("Invalid processing settings.")
            if mode == "production" and settings.get("framing") == "smart" and not available["smart"]:
                raise ValueError("Install OpenCV for explicit smart framing or choose auto/crop/pad.")
            job_id = uuid.uuid4().hex
            suffix = {"subtitles": ".srt", "clips": ".json", "clip_export": ".zip",
                      "production": ".zip", "silence": ".json", "broll": ".json"}.get(mode, ".mp4")
            output = self.root / (job_id + suffix)
            download = Path(source["name"]).stem + ("-captions" if mode == "subtitles"
                       else "-smart" if mode == "smart" else "-captioned" if mode == "burn"
                       else "-clip-plan" if mode == "clips" else "-clips" if mode == "clip_export"
                       else "-production" if mode == "production" else "-pause-plan" if mode == "silence"
                       else "-clean" if mode == "silence_export" else "-broll-plan" if mode == "broll"
                       else "-broll" if mode == "broll_export" else "-vertical") + suffix
            plan_path = selection_path = None
            if mode in ("clip_export", "silence_export", "broll_export"):
                expected_mode = {"clip_export":"clips", "silence_export":"silence", "broll_export":"broll"}[mode]
                plan_id = data.get("plan_job_id")
                plan_job = self.jobs.get(plan_id) if isinstance(plan_id, str) else None
                if (not plan_job or plan_job["mode"] != expected_mode or plan_job["status"] != "done"
                        or plan_job["source_id"] != source_id):
                    raise ValueError("Analyze this video before exporting selected clips.")
                plan_path = plan_job["output"]
                plan_data = read_json(plan_path)
                if mode == "silence_export":
                    selected_cuts(plan_data, data.get("selection"))
                    checked = data["selection"]
                elif mode == "broll_export":
                    submitted = data.get("selection")
                    if not isinstance(submitted, list) or not 1 <= len(submitted) <= 12:
                        raise ValueError("Select media for 1–12 B-roll inserts.")
                    checked = []
                    for row in submitted:
                        if not isinstance(row, dict) or not isinstance(row.get("asset_id"),str):
                            raise ValueError("Choose an imported B-roll asset.")
                        asset = self.sources.get(row["asset_id"])
                        if not asset or not asset.get("broll"):
                            raise ValueError("Choose a B-roll image or video imported into this workspace.")
                        checked.append({"id": row.get("id"), "asset": str(asset["path"])})
                    validate_broll_selection(plan_data,checked)
                else:
                    checked = validate_selection(data.get("selection"), plan_data["duration_ms"])
                selection_path = self.root / (job_id + "-selection.json")
                write_json(selection_path, checked)
            command = build_job(mode, source["path"], output, settings,
                                caption_path, plan_path, selection_path)
            record = {"id": job_id, "mode": mode, "status": "queued", "name": download,
                      "source_id": source_id,
                      "output": output, "log": self.root / (job_id + ".log")}
            self.jobs[job_id] = record
            self.worker = threading.Thread(target=self.run, args=(record, command), daemon=False)
            self.worker.start()
            return self.public_job(record)

    def run(self, record: dict, command: list[str]) -> None:
        with self.lock:
            record["status"] = "running"
        try:
            with record["log"].open("wb") as log:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL, cwd=ROOT)
            success = result.returncode == 0 and record["output"].is_file()
            with self.lock:
                record["status"] = "done" if success else "failed"
        except OSError as exc:
            with self.lock:
                record["status"] = "failed"
                record["error"] = str(exc)

    @staticmethod
    def public_job(record: dict) -> dict:
        result = {key: record[key] for key in ("id", "mode", "status", "name")}
        if record.get("error"):
            result["error"] = record["error"]
        try:
            with record["log"].open("rb") as log:
                log.seek(max(0, record["log"].stat().st_size - 5000))
                result["log"] = log.read().decode("utf-8", errors="replace")
        except OSError:
            result["log"] = ""
        return result

    def get_job(self, job_id: str) -> dict | None:
        with self.lock:
            record = self.jobs.get(job_id)
            return self.public_job(record) if record else None


class Handler(BaseHTTPRequestHandler):
    server_version = "MetariseStudio/1.0"

    @property
    def workspace(self) -> Workspace:
        return self.server.workspace

    def log_message(self, format, *args):
        # Never log upload names, access tokens, or media URLs to the terminal.
        pass

    def send_headers(self, status: int, kind: str, length: int, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'self' 'unsafe-inline'; media-src 'self' blob:; "
                         "img-src 'self' blob: data:; connect-src 'self'; "
                         "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def respond(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_headers(status, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def authorized(self, *, token: bool = True) -> bool:
        expected = f"127.0.0.1:{self.server.server_port}"
        origin = self.headers.get("Origin")
        if self.headers.get("Host") != expected or (origin is not None and origin != "http://" + expected):
            self.respond(403, {"error": "Only the local Studio origin may access this workspace."})
            return False
        if token:
            supplied = self.headers.get("X-Studio-Token", "")
            if not supplied:
                supplied = parse_qs(urlsplit(self.path).query).get("token", [""])[0]
            # compare_digest works with ASCII strings; compare bytes to reject arbitrary Unicode safely.
            if not secrets.compare_digest(supplied.encode(), self.workspace.token.encode()):
                self.respond(403, {"error": "Invalid workspace token."})
                return False
        return True

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            if not self.authorized(token=False):
                return
            html = (ROOT / "studio.html").read_text(encoding="utf-8")
            body = html.replace("__STUDIO_TOKEN__", self.workspace.token).encode("utf-8")
            self.send_headers(200, "text/html; charset=utf-8", len(body))
            self.wfile.write(body)
            return
        if not self.authorized():
            return
        if path == "/api/status":
            self.respond(200, capabilities())
            return
        match = re.fullmatch(r"/api/jobs/([a-f0-9]{32})(/output)?", path)
        if match:
            job_id = match[1]
            if match[2]:
                return self.serve_output(job_id)
            job = self.workspace.get_job(job_id)
            self.respond(200 if job else 404, job or {"error": "Job not found."})
            return
        self.respond(404, {"error": "Not found."})

    def serve_output(self, job_id: str):
        with self.workspace.lock:
            job = self.workspace.jobs.get(job_id)
            if not job or job["status"] != "done":
                self.respond(404, {"error": "Output not available."})
                return
            output, name = job["output"], job["name"]
        try:
            size = output.stat().st_size
            start, end = 0, size - 1
            status = 200
            range_header = self.headers.get("Range")
            if range_header:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header)
                if not match or not (match[1] or match[2]):
                    self.send_headers(416, "text/plain", 0, {"Content-Range": f"bytes */{size}"})
                    return
                if match[1]:
                    start = int(match[1])
                    end = min(end, int(match[2])) if match[2] else end
                else:
                    start = max(0, size - int(match[2]))
                if start > end or start >= size:
                    self.send_headers(416, "text/plain", 0, {"Content-Range": f"bytes */{size}"})
                    return
                status = 206
            inline = parse_qs(urlsplit(self.path).query).get("inline") == ["1"]
            from urllib.parse import quote
            disposition = ("inline" if inline else "attachment") + "; filename*=UTF-8''" + quote(name)
            extra = {"Accept-Ranges": "bytes", "Content-Disposition": disposition}
            if status == 206:
                extra["Content-Range"] = f"bytes {start}-{end}/{size}"
            self.send_headers(status, {".mp4": "video/mp4", ".zip": "application/zip",
                                       ".json": "application/json; charset=utf-8"}.get(
                                           output.suffix, "text/plain; charset=utf-8"),
                              end - start + 1, extra)
            with output.open("rb") as media:
                media.seek(start)
                remaining = end - start + 1
                while remaining:
                    data = media.read(min(remaining, 1024 * 1024))
                    if not data:
                        break
                    self.wfile.write(data)
                    remaining -= len(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        if not self.authorized():
            return
        path = urlsplit(self.path).path
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if path in ("/api/upload", "/api/captions", "/api/broll-media"):
                captions = path == "/api/captions"
                broll = path == "/api/broll-media"
                limit = MAX_CAPTIONS if captions else MAX_ASSET_BYTES if broll else MAX_UPLOAD
                if not 0 < length <= limit:
                    raise ValueError("Choose a nonempty file no larger than " +
                                     ("5 MB." if captions else "100 MB." if broll else "2 GB."))
                name = safe_name(self.headers.get("X-Filename", ""), captions, broll)
                data = self.workspace.create_source(name, self.rfile, length, broll)
                self.respond(201, data)
                return
            if path == "/api/jobs":
                if not 0 < length <= MAX_JSON:
                    raise ValueError("Invalid job request size.")
                data = json.loads(self.rfile.read(length))
                result = self.workspace.start(data)
                self.respond(202, result)
                return
            self.respond(404, {"error": "Not found."})
        except RuntimeError as exc:
            self.respond(409, {"error": str(exc)})
        except (ValueError, UnicodeError) as exc:
            self.respond(400, {"error": str(exc)})
        except OSError as exc:
            self.respond(500, {"error": f"Local file operation failed: {exc}"})


def make_server(workspace: Workspace, port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.workspace = workspace
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch the local Metarise Studio interface.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser tab automatically.")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="metarise-studio-") as directory:
        workspace = Workspace(Path(directory))
        with make_server(workspace, args.port) as server:
            address = f"http://127.0.0.1:{server.server_port}"
            print(f"Metarise Studio: {address}\nDownload outputs before stopping Studio (Ctrl+C).", flush=True)
            if not args.no_browser:
                webbrowser.open(address)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nStopping Studio; waiting for any active export...", flush=True)
            finally:
                if workspace.worker is not None:
                    workspace.worker.join()


if __name__ == "__main__":
    main()
