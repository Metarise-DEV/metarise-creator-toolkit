"""Suggest and export short clips from a local video and its timed transcript.

Selection is a transparent, deterministic editorial heuristic, not a model
that predicts virality. Optional faster-whisper transcription runs locally.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from burn_captions import Cue, MAX_SRT, parse_srt
from subtitles import timestamp, transcribe
from toolkit import even_dimension, frame_rate, quality, video_filter

MAX_CLIPS = 10
MAX_CUES = 50_000
MAX_PLAN_BYTES = 16 * 1024**2
HOOK = re.compile(r"\b(?:why|how|what|imagine|pourquoi|comment|imaginez|savez|علاش|كيفاش|شنو|واش|لماذا|كيف)\b|[?؟]", re.I)
INSIGHT = re.compile(r"\b(?:because|however|therefore|example|instead|parce que|pourtant|donc|exemple|mais|حيت|حيث|مثلا|مثلاً|ولكن|لأن|مثال|إذن)\b", re.I)
SENTENCE_END = re.compile(r"[.?!؟。！…][\s\"'»”)]*$")
WORDS = re.compile(r"\w+", re.UNICODE)


def probe_duration(ffprobe: str, source: Path) -> int:
    info = json.loads(subprocess.check_output([ffprobe, "-v", "error", "-select_streams",
                      "V:0", "-show_streams", "-show_format", "-of", "json", str(source)]))
    if not info.get("streams"):
        raise ValueError("Input does not contain video.")
    for value in (info["streams"][0].get("duration"), info.get("format", {}).get("duration")):
        try:
            duration = float(value)
            if math.isfinite(duration) and duration > 0:
                return round(duration * 1000)
        except (TypeError, ValueError):
            pass
    raise ValueError("Could not determine the source video duration.")


def normalize_cues(cues: list[Cue], duration: int) -> list[Cue]:
    if len(cues) > MAX_CUES:
        raise ValueError("Transcript has too many cues (maximum 50,000).")
    # Merge overlapping cues to ensure monotonically ordered candidate boundaries.
    output: list[Cue] = []
    for cue in sorted(cues, key=lambda c: (c.start, c.end)):
        start, end = max(0, cue.start), min(duration, cue.end)
        if end <= start or not cue.text.strip():
            continue
        if output and start < output[-1].end:
            previous = output.pop()
            output.append(Cue(previous.start, max(previous.end, end),
                              previous.text + " " + cue.text))
        else:
            output.append(Cue(start, end, cue.text))
    return output


def propose(cues: list[Cue], duration: int, minimum: int, maximum: int,
            count: int) -> list[dict]:
    """Rank bounded, non-overlapping passages at transcript cue boundaries."""
    if not 1 <= count <= MAX_CLIPS or not 1 <= minimum <= maximum <= 180:
        raise ValueError("Use 1–10 clips and valid durations from 1–180 seconds.")
    cues = normalize_cues(cues, duration)
    if not cues:
        return []
    starts = [cue.start for cue in cues]
    ends = [cue.end for cue in cues]
    words, speech, insights = [0], [0], [0]
    for cue in cues:
        words.append(words[-1] + len(WORDS.findall(cue.text)))
        speech.append(speech[-1] + cue.end - cue.start)
        insights.append(insights[-1] + bool(INSIGHT.search(cue.text)))

    target = (minimum + maximum) * 500
    candidates: list[tuple[float, int, int, list[str]]] = []
    for i, cue in enumerate(cues):
        lo = bisect_left(ends, cue.start + minimum * 1000, i)
        hi = bisect_right(ends, cue.start + maximum * 1000, lo) - 1
        if lo > hi:
            continue
        middle = min(hi, bisect_left(ends, cue.start + target, lo, hi + 1))
        # Examine a bounded set near target duration and both feasible edges.
        indices = {lo, hi, middle, min(hi, middle + 1), max(lo, middle - 1)}
        for j in indices:
            length = ends[j] - cue.start
            coverage = min(1.0, (speech[j + 1] - speech[i]) / length)
            rate = (words[j + 1] - words[i]) / (length / 1000)
            start_boundary = i == 0 or cue.start - ends[i - 1] >= 450 or bool(
                SENTENCE_END.search(cues[i - 1].text))
            end_boundary = j == len(cues) - 1 or starts[j + 1] - ends[j] >= 450 or bool(
                SENTENCE_END.search(cues[j].text))
            hook = bool(HOOK.search(cue.text[:180]))
            insight = insights[j + 1] > insights[i]
            reasons = []
            score = 20 + 25 * coverage + 10 * max(0, 1 - abs(length - target) / max(target, 1))
            score += 10 * max(0, 1 - abs(rate - 2.4) / 2.4)
            if start_boundary:
                score += 9
                reasons.append("clear opening boundary")
            if end_boundary:
                score += 10
                reasons.append("clear ending boundary")
            if hook:
                score += 9
                reasons.append("question or opening cue")
            if insight:
                score += 7
                reasons.append("explanation or contrast cue")
            if coverage >= 0.75:
                reasons.append("continuous speech")
            candidates.append((score, i, j, reasons or ["within requested duration"]))

    # Highest-scoring disjoint clips first; stable ties are earlier in the video.
    candidates.sort(key=lambda c: (-c[0], starts[c[1]], ends[c[2]]))
    chosen = []
    for score, i, j, reasons in candidates:
        start, end = starts[i], ends[j]
        if any(start < item["end_ms"] and end > item["start_ms"] for item in chosen):
            continue
        text = " ".join(c.text.replace("\n", " ") for c in cues[i:j + 1])
        chosen.append({"id": len(chosen) + 1, "start_ms": start, "end_ms": end,
                       "score": min(100, round(score)), "reasons": reasons,
                       "excerpt": text[:400] + ("…" if len(text) > 400 else "")})
        if len(chosen) == count:
            break
    return chosen


def read_transcript(path: Path) -> list[Cue]:
    if not path.is_file() or path.suffix.lower() != ".srt" or path.stat().st_size > MAX_SRT:
        raise ValueError("Choose a UTF-8 SRT transcript no larger than 5 MB.")
    return parse_srt(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def publish(staged: Path, target: Path, overwrite: bool) -> None:
    if overwrite:
        staged.replace(target)
    else:
        target.hardlink_to(staged)


def validate_target(source: Path, target: Path, extension: str, overwrite: bool) -> None:
    if not source.is_file():
        raise ValueError("Input video does not exist.")
    if (target.suffix.lower() != extension or target.resolve() == source or target.is_symlink()
            or (target.exists() and not target.is_file())):
        raise ValueError(f"Output must be a separate regular {extension} file.")
    if not target.parent.is_dir():
        raise ValueError("Output directory does not exist.")
    if target.exists() and not overwrite:
        raise ValueError("Output already exists; use --overwrite to replace it.")


def analyze(args) -> int:
    source = args.input.resolve()
    target = args.output.parent.resolve() / args.output.name
    validate_target(source, target, ".json", args.overwrite)
    if args.minimum > args.maximum:
        raise ValueError("Minimum clip duration must not exceed maximum duration.")
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise ValueError("FFprobe is required.")
    duration = probe_duration(ffprobe, source)
    if args.transcript:
        cues = read_transcript(args.transcript.resolve())
        language = "provided SRT"
    else:
        text, _, language = transcribe(source, model_name=args.model,
                                       language=None if args.language == "auto" else args.language,
                                       offline=args.offline)
        cues = parse_srt(text)
    normalized = normalize_cues(cues, duration)
    clips = propose(normalized, duration, args.minimum, args.maximum, args.count)
    if not clips:
        raise ValueError("No transcript passages match this duration range. Try a shorter minimum.")
    plan = {"version": 1, "duration_ms": duration, "transcript_source": language,
            "ranking": "editorial heuristic, not a prediction of engagement",
            "candidates": clips, "cues": [{"start_ms": c.start, "end_ms": c.end, "text": c.text}
                                           for c in normalized]}
    with tempfile.TemporaryDirectory(prefix=".metarise-", dir=target.parent) as temp:
        staged = Path(temp) / "plan.json"
        write_json(staged, plan)
        if staged.stat().st_size > MAX_PLAN_BYTES:
            raise ValueError("Generated transcript plan is too large.")
        publish(staged, target, args.overwrite)
    print(f"Saved {len(clips)} candidate(s): {target}")
    return 0


def read_json(path: Path):
    if not path.is_file() or path.stat().st_size > MAX_PLAN_BYTES:
        raise ValueError("Missing or oversized JSON file.")
    return json.loads(path.read_text(encoding="utf-8"))


def valid_ms(value) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Clip timestamps must be nonnegative integer milliseconds.")
    return value


def validate_selection(selection, duration: int) -> list[dict]:
    if not isinstance(selection, list) or not 1 <= len(selection) <= MAX_CLIPS:
        raise ValueError("Select between 1 and 10 clips.")
    output = []
    for item in selection:
        if not isinstance(item, dict):
            raise ValueError("Invalid clip selection.")
        start, end = valid_ms(item.get("start_ms")), valid_ms(item.get("end_ms"))
        if not 1000 <= end - start <= 180_000 or end > duration:
            raise ValueError("Each clip must be 1–180 seconds, within the source duration.")
        output.append({"start_ms": start, "end_ms": end})
    return output


def retimed_srt(cues: list[Cue], start: int, end: int) -> str:
    blocks = []
    for cue in cues:
        lower, upper = max(cue.start, start), min(cue.end, end)
        if upper <= lower:
            continue
        blocks.append(f"{len(blocks)+1}\n{timestamp(lower-start)} --> "
                      f"{timestamp(upper-start)}\n{cue.text}\n")
    return "\n".join(blocks)


def clip_command(ffmpeg: str, source: Path, output: Path, start: int, end: int, args):
    return [ffmpeg, "-hide_banner", "-nostdin", "-n", "-ss", f"{start/1000:.3f}",
            "-i", str(source), "-t", f"{(end-start)/1000:.3f}",
            "-map", "0:V:0", "-map", "0:a:0?",
            "-vf", video_filter(args.width, args.height, args.framing),
            "-r", str(args.fps), "-c:v", "libx264", "-preset", "medium",
            "-crf", str(args.crf), "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-b:a", "192k", "-movflags", "+faststart", str(output)]


def export(args) -> int:
    source = args.input.resolve()
    target = args.output.parent.resolve() / args.output.name
    validate_target(source, target, ".zip", args.overwrite)
    if target.resolve() in (args.plan.resolve(), args.selection.resolve()):
        raise ValueError("Output must not replace the plan or selection.")
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise ValueError("FFmpeg and FFprobe are required.")
    duration = probe_duration(ffprobe, source)
    plan = read_json(args.plan)
    if not isinstance(plan, dict) or plan.get("version") != 1:
        raise ValueError("Invalid clip plan.")
    if type(plan.get("duration_ms")) is not int or abs(plan["duration_ms"] - duration) > 500:
        raise ValueError("Plan duration does not match this video.")
    selection = validate_selection(read_json(args.selection), duration)
    raw_cues = plan.get("cues")
    if not isinstance(raw_cues, list) or len(raw_cues) > MAX_CUES:
        raise ValueError("Invalid transcript cues in plan.")
    cues = []
    for row in raw_cues:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            raise ValueError("Invalid transcript cue.")
        cues.append(Cue(valid_ms(row.get("start_ms")), valid_ms(row.get("end_ms")), row["text"]))
    cues = normalize_cues(cues, duration)
    with tempfile.TemporaryDirectory(prefix=".metarise-", dir=target.parent) as temp:
        root = Path(temp)
        staged = root / "clips.zip"
        manifest = []
        with zipfile.ZipFile(staged, "w", compression=zipfile.ZIP_STORED) as bundle:
            for index, item in enumerate(selection, 1):
                start, end = item["start_ms"], item["end_ms"]
                print(f"Rendering clip {index}/{len(selection)} ({start/1000:.2f}–{end/1000:.2f}s)", flush=True)
                name = f"clip-{index:02d}"
                clip = root / (name + ".mp4")
                subprocess.run(clip_command(ffmpeg, source, clip, start, end, args), check=True)
                bundle.write(clip, clip.name)
                clip.unlink()
                srt = retimed_srt(cues, start, end)
                if srt:
                    bundle.writestr(name + ".srt", srt.encode("utf-8"))
                manifest.append({"file": name + ".mp4", **item,
                                 "captions": name + ".srt" if srt else None})
            bundle.writestr("manifest.json", json.dumps({"clips": manifest}, indent=2))
        publish(staged, target, args.overwrite)
    print(f"Saved {len(selection)} clip(s): {target}")
    return 0


def bounded(lo, hi):
    def parse(value):
        number = int(value)
        if not lo <= number <= hi:
            raise argparse.ArgumentTypeError(f"must be between {lo} and {hi}")
        return number
    return parse


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    analysis = sub.add_parser("analyze", help="Suggest excerpts from a timed transcript.")
    analysis.add_argument("input", type=Path)
    analysis.add_argument("output", type=Path)
    analysis.add_argument("--transcript", type=Path, help="Existing SRT; omit to transcribe locally")
    analysis.add_argument("--minimum", type=bounded(1, 180), default=20)
    analysis.add_argument("--maximum", type=bounded(1, 180), default=60)
    analysis.add_argument("--count", type=bounded(1, MAX_CLIPS), default=5)
    analysis.add_argument("--model", default="small")
    analysis.add_argument("--language", choices=("auto", "ar", "fr", "en"), default="auto")
    analysis.add_argument("--offline", action="store_true")
    analysis.add_argument("--overwrite", action="store_true")
    render = sub.add_parser("export", help="Render reviewed ranges into a ZIP of MP4/SRT files.")
    render.add_argument("input", type=Path)
    render.add_argument("plan", type=Path)
    render.add_argument("selection", type=Path)
    render.add_argument("output", type=Path)
    render.add_argument("--width", type=even_dimension, default=1080)
    render.add_argument("--height", type=even_dimension, default=1920)
    render.add_argument("--fps", type=frame_rate, default=30)
    render.add_argument("--crf", type=quality, default=20)
    render.add_argument("--framing", choices=("crop", "pad"), default="crop")
    render.add_argument("--overwrite", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        return analyze(args) if args.action == "analyze" else export(args)
    except ImportError:
        print("Error: install requirements-subtitles.txt for automatic transcription, "
              "or provide an existing SRT with --transcript.", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Error: clip generation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
