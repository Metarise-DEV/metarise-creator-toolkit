"""Render editable SRT cues as readable, optionally animated captions in an MP4."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import html
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from toolkit import quality

MAX_SRT = 5 * 1024**2
STYLES = ("clean", "pop", "accent")
FONTS = ("DejaVu Sans", "Arial", "Noto Sans", "Noto Sans Arabic")
TIME = re.compile(r"(\d{2,}):([0-5]\d):([0-5]\d)[,.](\d{3})")
TIMING = re.compile(r"^\s*(\d{2,}:[0-5]\d:[0-5]\d[,.]\d{3})\s*-->\s*"
                    r"(\d{2,}:[0-5]\d:[0-5]\d[,.]\d{3})(?:\s+.*)?$")
SRT_TAGS = re.compile(r"</?(?:b|i|u|font)(?:\s+[^<>]*)?>", re.IGNORECASE)


@dataclass(frozen=True)
class Cue:
    start: int
    end: int
    text: str


def parse_time(value: str) -> int:
    match = TIME.fullmatch(value)
    if not match:
        raise ValueError("Invalid SRT timestamp.")
    h, m, s, ms = map(int, match.groups())
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def parse_srt(content: str) -> list[Cue]:
    content = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    cues = []
    for block in re.split(r"\n[ \t]*\n+", content):
        if not block.strip():
            continue
        lines = block.splitlines()
        if lines[0].strip().isdigit():
            lines = lines[1:]
        match = TIMING.fullmatch(lines[0]) if lines else None
        if not match:
            raise ValueError(f"Invalid SRT timing at cue {len(cues) + 1}.")
        start, end = map(parse_time, match.groups())
        if end <= start:
            raise ValueError(f"Cue {len(cues) + 1} must end after it starts.")
        text = html.unescape(SRT_TAGS.sub("", "\n".join(lines[1:]))).strip()
        if text:
            cues.append(Cue(start, end, text))
    if not cues:
        raise ValueError("No nonempty SRT cues found.")
    return sorted(cues, key=lambda cue: cue.start)


def ass_time(ms: int, *, ceil: bool = False) -> str:
    centis = (ms + 9) // 10 if ceil else ms // 10
    hours, rest = divmod(centis, 360000)
    minutes, rest = divmod(rest, 6000)
    secs, centis = divmod(rest, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def safe_ass_text(value: str) -> str:
    # ASS control braces and backslashes are not interpreted from arbitrary SRT input.
    # Use visible full-width counterparts instead of letting a cue inject override tags.
    return (value.replace("\\", "＼").replace("{", "｛").replace("}", "｝")
            .replace("\n", r"\N"))


def make_ass(cues: list[Cue], *, aspect: float, style: str, font: str,
             size: int, margin: int, position: str) -> str:
    if style not in STYLES or font not in FONTS or position not in ("bottom", "center", "top"):
        raise ValueError("Invalid caption style, font, or position.")
    if not math.isfinite(aspect) or not 0.1 <= aspect <= 10:
        raise ValueError("Unsupported video aspect ratio.")
    if not 20 <= size <= 80 or not 0 <= margin <= 35:
        raise ValueError("Caption size or safe margin is outside the supported range.")
    play_x = round(1000 * aspect)
    alignment = {"bottom": 2, "center": 5, "top": 8}[position]
    color = "&H00FFFFFF" if style != "accent" else "&H007BF4C4"
    outline = 3 if style == "clean" else 5
    # PlayResY=1000 keeps type and safe margin proportional across resolutions.
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_x}
PlayResY: 1000
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{size},{color},&H00FFFFFF,&H000B0B0B,&H90000000,-1,0,0,0,100,100,0,0,1,{outline},1,{alignment},{max(10,round(play_x*0.07))},{max(10,round(play_x*0.07))},{margin*10},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for cue in cues:
        duration = cue.end - cue.start
        fade = min(90, duration // 5)
        if style == "pop":
            motion = min(180, duration // 2)
            animation = rf"{{\fscx82\fscy82\t(0,{motion},\fscx100\fscy100)\fad({fade},{fade})}}"
        elif style == "accent":
            motion = min(220, duration // 2)
            animation = rf"{{\1c&HFFFFFF&\t(0,{motion},\1c&H7BF4C4&)\fad({fade},{fade})}}"
        else:
            animation = rf"{{\fad({fade},{fade})}}"
        events.append(f"Dialogue: 0,{ass_time(cue.start)},{ass_time(cue.end, ceil=True)},"
                      f"Caption,,0,0,0,,{animation}{safe_ass_text(cue.text)}")
    return header + "\n".join(events) + "\n"


def video_aspect(ffprobe: str, source: Path) -> float:
    result = subprocess.check_output([ffprobe, "-v", "error", "-select_streams", "V:0",
                                     "-show_streams", "-of", "json", str(source)])
    streams = json.loads(result)["streams"]
    if not streams:
        raise ValueError("Input does not contain a video stream.")
    stream = streams[0]
    aspect = stream["width"] / stream["height"]
    sar = stream.get("sample_aspect_ratio", "1:1")
    try:
        num, den = map(int, sar.split(":"))
        if num > 0 and den > 0:
            aspect *= num / den
    except (ValueError, AttributeError):
        pass
    rotation = next((side["rotation"] for side in stream.get("side_data_list", [])
                     if "rotation" in side), stream.get("tags", {}).get("rotate", 0))
    if round(float(rotation)) % 180 == 90:
        aspect = 1 / aspect
    return aspect


def render_command(ffmpeg: str, source: Path, target: Path, crf: int) -> list[str]:
    # Run in the staging directory; no user paths are inserted into the filter syntax.
    graph = "scale=ceil(iw*sar/2)*2:ceil(ih/2)*2,setsar=1,ass=caption.ass"
    return [ffmpeg, "-hide_banner", "-nostdin", "-n", "-i", str(source),
            "-map", "0:V:0", "-map", "0:a:0?", "-vf", graph,
            "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(target)]


def integer_range(low: int, high: int):
    def parse(value: str) -> int:
        number = int(value)
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"must be between {low} and {high}")
        return number
    return parse


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Burn styled SRT captions into a local MP4.")
    parser.add_argument("input", type=Path, help="Source video")
    parser.add_argument("captions", type=Path, help="Editable UTF-8 SRT")
    parser.add_argument("output", type=Path, help="Captioned MP4")
    parser.add_argument("--style", choices=STYLES, default="pop")
    parser.add_argument("--font", choices=FONTS, default="DejaVu Sans")
    parser.add_argument("--size", type=integer_range(20, 80), default=42,
                        help="Caption size as thousandths of video height (default 42)")
    parser.add_argument("--margin", type=integer_range(0, 35), default=15,
                        help="Vertical safe margin as percent of height (default 15)")
    parser.add_argument("--position", choices=("bottom", "center", "top"), default="bottom")
    parser.add_argument("--crf", type=quality, default=20)
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    source, caption = args.input.resolve(), args.captions.resolve()
    target = args.output.parent.resolve() / args.output.name
    if not source.is_file() or not caption.is_file() or caption.suffix.lower() != ".srt":
        print("Error: a local video and an SRT file are required.", file=sys.stderr)
        return 2
    if (target.suffix.lower() != ".mp4" or target.resolve() in (source, caption)
            or target.is_symlink() or (target.exists() and not target.is_file())):
        print("Error: output must be a separate regular MP4 file.", file=sys.stderr)
        return 2
    if not target.parent.is_dir() or (target.exists() and not args.overwrite):
        print("Error: output directory missing or file already exists; see --overwrite.",
              file=sys.stderr)
        return 2
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        print("Error: FFmpeg and FFprobe are required (FFmpeg must include libass).",
              file=sys.stderr)
        return 2
    try:
        if caption.stat().st_size > MAX_SRT:
            raise ValueError("SRT files must be no larger than 5 MB.")
        cues = parse_srt(caption.read_text(encoding="utf-8-sig"))
        aspect = video_aspect(ffprobe, source)
        with tempfile.TemporaryDirectory(prefix=".metarise-", dir=target.parent) as temp:
            root = Path(temp)
            (root / "caption.ass").write_text(make_ass(
                cues, aspect=aspect, style=args.style, font=args.font, size=args.size,
                margin=args.margin, position=args.position), encoding="utf-8", newline="\n")
            staged = root / "output.mp4"
            subprocess.run(render_command(ffmpeg, source, staged, args.crf),
                           cwd=root, check=True)
            if args.overwrite:
                staged.replace(target)
            else:
                target.hardlink_to(staged)
        print(f"Saved: {target} ({len(cues)} caption cues)")
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Error: caption rendering failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
