"""Review and remove quiet pauses and isolated filler cues from local video.

Acoustic quietness is not speech recognition. A matching SRT can protect
speech intervals and propose isolated filler cues for manual review.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from burn_captions import Cue
from clip_generator import probe_duration, read_json, read_transcript, validate_target, publish, write_json
from toolkit import quality

MAX_CUTS = 120
FILLER = re.compile(r"(?:u+h+|u+m+|e+u+h+|h+e+u+|h+m+m+|آ+ه*|أ+ه+|امم+|ممم+)", re.I)
EVENT = re.compile(r"silence_(start|end):\s*(-?\d+(?:\.\d+)?)")


def bounded_float(lo, hi):
    def parse(value):
        number = float(value)
        if not math.isfinite(number) or not lo <= number <= hi:
            raise argparse.ArgumentTypeError(f"Expected {lo}–{hi}.")
        return number
    return parse


def fingerprint(source: Path) -> str:
    # A full content digest prevents accidental reuse of a plan for different footage.
    digest = hashlib.sha256()
    with source.open("rb") as media:
        for block in iter(lambda: media.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_events(log: str, duration: int) -> list[tuple[int, int]]:
    ranges = []
    start = None
    for kind, seconds in EVENT.findall(log):
        point = max(0, min(duration, round(float(seconds) * 1000)))
        if kind == "start":
            start = point
        elif start is not None:
            if point > start:
                ranges.append((start, point))
            start = None
    # FFmpeg normally reports silence_end on EOF. Unclosed intervals are ignored.
    return ranges


def detect_silences(ffmpeg: str, source: Path, duration: int, threshold: float, minimum: float):
    result = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", str(source),
                             "-map", "0:a:0", "-vn", "-af",
                             f"silencedetect=noise={threshold}dB:d={minimum}",
                             "-f", "null", "-"], capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise ValueError("Audio analysis failed. Choose a video with a decodable audio stream.")
    return parse_events(result.stderr, duration)


def propose_cuts(quiet, duration: int, padding: float, cues=(), fillers=False):
    """Protect ordinary subtitle cues; propose only isolated, non-overlapping filler cues."""
    quiet = list(quiet)
    pad = round(padding * 1000)
    # Cues are protected even when a filler is proposed (no overlapping quiet cut).
    protected = sorted((max(0, c.start - 80), min(duration, c.end + 80)) for c in cues)
    merged = []
    for a, b in protected:
        if b <= a:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    candidates = []
    for a, b in quiet:
        a, b = max(0, a + pad), min(duration, b - pad)
        if b-a < 150:
            continue
        for lo, hi in merged:
            if hi <= a:
                continue
            if lo >= b:
                break
            if lo-a >= 150:
                candidates.append((a, lo, "silence", "Quiet audio"))
            a = max(a, hi)
            if a >= b:
                break
        if b-a >= 150:
            candidates.append((a, b, "silence", "Quiet audio"))
    if fillers:
        for cue in cues:
            text = cue.text.strip().strip(".,!?؟…،؛:").strip()
            if not 150 <= cue.end-cue.start <= 1000 or not FILLER.fullmatch(text):
                continue
            if cue.start < 0 or cue.end > duration:
                continue
            if any(other is not cue and other.start < cue.end+80 and other.end > cue.start-80
                   for other in cues):
                continue
            candidates.append((cue.start, cue.end, "filler", cue.text[:80]))
    candidates.sort()
    safe = []
    for start, end, kind, label in candidates:
        if start < 0 or end > duration or end <= start or (safe and start < safe[-1]["end_ms"]):
            continue
        safe.append({"id": len(safe)+1, "start_ms": start, "end_ms": end,
                     "kind": kind, "label": label})
    # A nearly silent recording is not meaningfully editable; don't offer a destructive cut.
    if (sum(b-a for a,b in quiet) >= duration * .98 or
            sum(c["end_ms"]-c["start_ms"] for c in safe if c["kind"] == "silence") >= duration * .9):
        safe = [c for c in safe if c["kind"] == "filler"]
    truncated = len(safe) > MAX_CUTS
    safe = safe[:MAX_CUTS]
    for index, cut in enumerate(safe, 1):
        cut["id"] = index
    return safe, truncated


def validate_cuts(cuts, duration):
    if not isinstance(cuts, list) or len(cuts) > MAX_CUTS:
        raise ValueError("Invalid cut list.")
    previous = 0
    removed = 0
    for cut in cuts:
        if not isinstance(cut, dict):
            raise ValueError("Invalid cut.")
        start, end = cut.get("start_ms"), cut.get("end_ms")
        if type(start) is not int or type(end) is not int or not previous <= start < end <= duration:
            raise ValueError("Cuts must be ordered, disjoint and inside the media.")
        removed += end-start
        previous = end
    if removed >= duration or (cuts and duration-removed < 250):
        raise ValueError("At least 250 ms of the video must remain.")
    return cuts


def selected_cuts(plan, ids):
    if not isinstance(plan, dict) or type(plan.get("duration_ms")) is not int or plan["duration_ms"] <= 0:
        raise ValueError("Invalid pause plan.")
    cuts = validate_cuts(plan.get("cuts"), plan["duration_ms"])
    if not isinstance(ids, list) or not ids or len(ids) > MAX_CUTS or any(type(i) is not int for i in ids):
        raise ValueError("Select at least one valid proposed cut.")
    known = {c.get("id") for c in cuts}
    if len(set(ids)) != len(ids) or not set(ids) <= known or len(known) != len(cuts):
        raise ValueError("Select unique cuts from the analyzed plan.")
    return validate_cuts([c for c in cuts if c["id"] in ids], plan["duration_ms"])


def kept_ranges(cuts, duration):
    start = 0
    kept = []
    for cut in validate_cuts(cuts, duration):
        if start < cut["start_ms"]:
            kept.append((start, cut["start_ms"]))
        start = cut["end_ms"]
    if start < duration:
        kept.append((start, duration))
    return kept


def retime_cues(cues, cuts, duration):
    kept = kept_ranges(cuts, duration)
    output = []
    for cue in cues:
        offset = 0
        pieces = []
        for a, b in kept:
            lo, hi = max(a, cue.start), min(b, cue.end)
            if hi > lo:
                pieces.append((offset+lo-a, offset+hi-a))
            offset += b-a
        if pieces:
            output.append(Cue(pieces[0][0], pieces[-1][1], cue.text))
    return output


def render(ffmpeg, source, target, cuts, duration, crf=20):
    kept = kept_ranges(cuts, duration)
    if not kept:
        raise ValueError("No video remains.")
    # Every retained segment uses matching video/audio time bounds; re-encode to
    # avoid keyframe-only cutting. Preserve composition, encode browser-friendly MP4.
    graph = []
    labels = []
    for i, (start, end) in enumerate(kept):
        a, b = start/1000, end/1000
        graph.append(f"[0:V:0]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,"
                     f"scale=ceil(iw/2)*2:ceil(ih/2)*2[v{i}]")
        graph.append(f"[0:a:0]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    graph.append("".join(labels)+f"concat=n={len(kept)}:v=1:a=1[v][a]")
    with tempfile.TemporaryDirectory(prefix="metarise-cuts-") as temp:
        script = Path(temp)/"cut.ffscript"
        script.write_text(";\n".join(graph), encoding="utf-8")
        subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-n", "-i", str(source),
                        "-filter_complex_threads", "1", "-filter_complex_script", str(script),
                        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", str(crf), "-pix_fmt", "yuv420p", "-fps_mode", "vfr",
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(target)], check=True)


def analyze(args, ffmpeg, ffprobe):
    source, target = args.input.resolve(), args.output.absolute()
    validate_target(source, target, ".json", args.overwrite)
    duration = probe_duration(ffprobe, source)
    cues = read_transcript(args.transcript) if args.transcript else []
    quiet = detect_silences(ffmpeg, source, duration, args.threshold, args.minimum)
    cuts, truncated = propose_cuts(quiet, duration, args.padding, cues, bool(args.transcript))
    plan = {"version": 1, "duration_ms": duration, "sha256": fingerprint(source),
            "cuts": cuts, "truncated": truncated, "transcript_used": bool(args.transcript)}
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staged = Path(temp)/"plan.json"
        write_json(staged, plan)
        publish(staged, target, args.overwrite)
    print(f"Proposed {len(cuts)} cuts. Review every interval before exporting.", flush=True)
    return 0


def export(args, ffmpeg, ffprobe):
    source, target = args.input.resolve(), args.output.absolute()
    validate_target(source, target, ".mp4", args.overwrite)
    plan = read_json(args.plan)
    ids = read_json(args.selection)
    duration = probe_duration(ffprobe, source)
    if plan.get("duration_ms") != duration or plan.get("sha256") != fingerprint(source):
        raise ValueError("Analyze this exact video before exporting.")
    cuts = selected_cuts(plan, ids)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staged = Path(temp)/"clean.mp4"
        render(ffmpeg, source, staged, cuts, duration, args.crf)
        publish(staged, target, args.overwrite)
    print(f"Saved reviewed video: {target}", flush=True)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    a = sub.add_parser("analyze")
    a.add_argument("input", type=Path)
    a.add_argument("output", type=Path)
    a.add_argument("--transcript", type=Path)
    a.add_argument("--threshold", type=bounded_float(-60,-15), default=-35)
    a.add_argument("--minimum", type=bounded_float(.3,5), default=.8)
    a.add_argument("--padding", type=bounded_float(.05,.75), default=.2)
    a.add_argument("--overwrite", action="store_true")
    e = sub.add_parser("export")
    e.add_argument("input", type=Path)
    e.add_argument("plan", type=Path)
    e.add_argument("selection", type=Path)
    e.add_argument("output", type=Path)
    e.add_argument("--crf", type=quality, default=20)
    e.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    try:
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            raise ValueError("FFmpeg and FFprobe are required.")
        return (analyze if args.action == "analyze" else export)(args, ffmpeg, ffprobe)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
