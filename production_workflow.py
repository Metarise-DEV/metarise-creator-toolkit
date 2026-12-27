"""Orchestrate the existing Metarise modules into a single local Reel workflow."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

import burn_captions
import clip_generator
import smart_crop
import silence_removal
from burn_captions import Cue, FONTS, STYLES, parse_srt
from clip_generator import (MAX_CLIPS, bounded, clip_command, publish, read_json,
                            retimed_srt, validate_target)
from toolkit import even_dimension, frame_rate, quality


def smart_available() -> bool:
    return importlib.util.find_spec("cv2") is not None and importlib.util.find_spec("numpy") is not None


def effective_framing(requested: str) -> str:
    if requested == "auto":
        return "smart" if smart_available() else "crop"
    if requested == "smart" and not smart_available():
        raise ValueError("Smart crop requires requirements-smart-crop.txt; choose auto, crop or pad instead.")
    return requested


def trim_command(ffmpeg: str, source: Path, target: Path, start: int, end: int) -> list[str]:
    """Preserve landscape composition for the face detector before vertical cropping."""
    return [ffmpeg, "-hide_banner", "-nostdin", "-n", "-ss", f"{start/1000:.3f}",
            "-i", str(source), "-t", f"{(end-start)/1000:.3f}",
            "-map", "0:V:0", "-map", "0:a:0?",
            "-vf", "scale=ceil(iw/2)*2:ceil(ih/2)*2",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(target)]


def require_success(code: int, step: str, output: Path) -> None:
    if code != 0 or not output.is_file():
        raise RuntimeError(f"{step} failed; no final archive was published.")


def render_clip(ffmpeg: str, source: Path, root: Path, cue: dict,
                index: int, cues: list[Cue], framing: str, args) -> tuple[Path, Path, dict]:
    """Cut, reframe, retime and burn captions for one ranked interval."""
    start, end = cue["start_ms"], cue["end_ms"]
    name = f"reel-{index:02d}"
    vertical = root / (name + "-vertical.mp4")
    final = root / (name + ".mp4")
    srt = root / (name + ".srt")
    text = retimed_srt(cues, start, end)
    if not text:
        raise ValueError("Selected interval has no captions; review the source transcript.")
    srt.write_text(text, encoding="utf-8", newline="\n")

    print(f"[{index}] Cutting {start/1000:.2f}–{end/1000:.2f}s; framing: {framing}", flush=True)
    if framing == "smart":
        trimmed = root / (name + "-source.mp4")
        subprocess.run(trim_command(ffmpeg, source, trimmed, start, end), check=True)
        try:
            result = smart_crop.main([str(trimmed), str(vertical), "--width", str(args.width),
                                      "--height", str(args.height), "--fps", str(args.fps),
                                      "--crf", "16", "--detect-fps", str(args.detect_fps),
                                      "--smoothing", str(args.smoothing), "--hold", str(args.hold)])
            require_success(result, "Face-aware crop", vertical)
        finally:
            trimmed.unlink(missing_ok=True)
    else:
        # Reuse the clip generator's FFmpeg cutting path and toolkit.video_filter.
        settings = argparse.Namespace(width=args.width, height=args.height, fps=args.fps,
                                      crf=16, framing=framing)
        subprocess.run(clip_command(ffmpeg, source, vertical, start, end, settings), check=True)

    cuts = []
    if args.remove_silence:
        # This optional pass only removes quiet gaps outside subtitle cues.
        # Never automatically remove spoken filler phrases from editorial drafts.
        local_cues = parse_srt(text)
        duration = clip_generator.probe_duration(shutil.which("ffprobe"), vertical)
        quiet = silence_removal.detect_silences(ffmpeg, vertical, duration,
                                               args.silence_threshold, args.silence_minimum)
        cuts, _ = silence_removal.propose_cuts(quiet, duration, args.silence_padding, local_cues)
        if cuts:
            clean = root / (name + "-clean.mp4")
            silence_removal.render(ffmpeg, vertical, clean, cuts, duration, 16)
            clean.replace(vertical)
            remapped = silence_removal.retime_cues(local_cues, cuts, duration)
            srt.write_text(retimed_srt(remapped, 0, duration), encoding="utf-8", newline="\n")
            print(f"[{index}] Removed {sum(c['end_ms']-c['start_ms'] for c in cuts)/1000:.2f}s of quiet gaps", flush=True)

    print(f"[{index}] Rendering animated captions ({args.style})", flush=True)
    try:
        result = burn_captions.main([str(vertical), str(srt), str(final), "--style", args.style,
                                    "--font", args.font, "--size", str(args.size),
                                    "--margin", str(args.margin), "--position", args.position,
                                    "--crf", str(args.crf)])
        require_success(result, "Caption rendering", final)
    finally:
        vertical.unlink(missing_ok=True)
    manifest = {"file": final.name, "captions": srt.name, "start_ms": start, "end_ms": end,
                "score": cue["score"], "reasons": cue["reasons"], "excerpt": cue["excerpt"],
                "removed_ranges": cuts, "removed_ms": sum(c["end_ms"]-c["start_ms"] for c in cuts)}
    return final, srt, manifest


def produce(args) -> int:
    source = args.input.resolve()
    target = args.output.parent.resolve() / args.output.name
    validate_target(source, target, ".zip", args.overwrite)
    if args.minimum > args.maximum:
        raise ValueError("Minimum duration must not exceed maximum duration.")
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise ValueError("FFmpeg and FFprobe are required (FFmpeg must include libass).")
    filters = subprocess.check_output([ffmpeg, "-hide_banner", "-filters"], stderr=subprocess.STDOUT)
    if b"Render ASS subtitles" not in filters:
        raise ValueError("FFmpeg must include the libass caption filter.")
    framing = effective_framing(args.framing)

    with tempfile.TemporaryDirectory(prefix=".metarise-production-", dir=target.parent) as temp:
        root = Path(temp)
        plan_path = root / "plan.json"
        analyze_args = ["analyze", str(source), str(plan_path), "--minimum", str(args.minimum),
                        "--maximum", str(args.maximum), "--count", str(args.count)]
        if args.transcript:
            analyze_args += ["--transcript", str(args.transcript.resolve())]
        else:
            analyze_args += ["--model", args.model, "--language", args.language]
            if args.offline:
                analyze_args.append("--offline")
        print("[1/3] Preparing transcript and ranking excerpts", flush=True)
        require_success(clip_generator.main(analyze_args), "Transcript analysis", plan_path)
        plan = read_json(plan_path)
        candidates = plan["candidates"]
        cues = [Cue(row["start_ms"], row["end_ms"], row["text"]) for row in plan["cues"]]
        print(f"[2/3] Rendering {len(candidates)} draft Reel(s); framing: {framing}", flush=True)
        staged = root / "production.zip"
        manifest = []
        with zipfile.ZipFile(staged, "w", compression=zipfile.ZIP_STORED) as bundle:
            for index, candidate in enumerate(candidates, 1):
                final, srt, entry = render_clip(ffmpeg, source, root, candidate, index, cues,
                                                 framing, args)
                bundle.write(final, final.name)
                bundle.write(srt, srt.name)
                manifest.append(entry)
                final.unlink()
                srt.unlink()
            bundle.writestr("manifest.json", json.dumps({
                "version": 1, "source_duration_ms": plan["duration_ms"],
                "transcript_source": plan["transcript_source"],
                "ranking": plan["ranking"], "requested_framing": args.framing,
                "effective_framing": framing, "caption_style": args.style,
                "width": args.width, "height": args.height, "fps": args.fps,
                "drafts_require_review": True, "silence_removal": args.remove_silence, "clips": manifest
            }, ensure_ascii=False, indent=2) + "\n")
        print("[3/3] Publishing completed archive", flush=True)
        publish(staged, target, args.overwrite)
    print(f"Saved {len(manifest)} captioned draft Reel(s): {target}", flush=True)
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Local video source")
    parser.add_argument("output", type=Path, help="ZIP containing captioned MP4s, SRTs and manifest")
    parser.add_argument("--transcript", type=Path, help="Matching SRT; omit for local Whisper")
    parser.add_argument("--model", default="small")
    parser.add_argument("--language", choices=("auto", "ar", "fr", "en"), default="auto")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--minimum", type=bounded(1, 180), default=20)
    parser.add_argument("--maximum", type=bounded(1, 180), default=60)
    parser.add_argument("--count", type=bounded(1, MAX_CLIPS), default=5)
    parser.add_argument("--framing", choices=("auto", "smart", "crop", "pad"), default="auto")
    parser.add_argument("--width", type=even_dimension, default=1080)
    parser.add_argument("--height", type=even_dimension, default=1920)
    parser.add_argument("--fps", type=frame_rate, default=30)
    parser.add_argument("--crf", type=quality, default=20)
    parser.add_argument("--detect-fps", type=smart_crop.detection_rate, default=5)
    parser.add_argument("--smoothing", type=smart_crop.bounded_seconds, default=0.35)
    parser.add_argument("--hold", type=smart_crop.bounded_seconds, default=1)
    parser.add_argument("--style", choices=STYLES, default="pop")
    parser.add_argument("--font", choices=FONTS, default="DejaVu Sans")
    parser.add_argument("--size", type=bounded(20, 80), default=42)
    parser.add_argument("--margin", type=bounded(0, 35), default=15)
    parser.add_argument("--position", choices=("bottom", "center", "top"), default="bottom")
    parser.add_argument("--remove-silence", action="store_true", help="Remove only quiet gaps outside transcript cues")
    parser.add_argument("--silence-threshold", type=silence_removal.bounded_float(-60,-15), default=-35)
    parser.add_argument("--silence-minimum", type=silence_removal.bounded_float(.3,5), default=.8)
    parser.add_argument("--silence-padding", type=silence_removal.bounded_float(.05,.75), default=.2)
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        return produce(args)
    except Exception as exc:
        print(f"Error: production workflow failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
