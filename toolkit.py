"""Metarise Creator Toolkit: local video reframing for vertical content."""
from __future__ import annotations

import argparse
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


def even_dimension(value: str) -> int:
    number = int(value)
    if number <= 0 or number % 2:
        raise argparse.ArgumentTypeError("must be a positive even number")
    return number


def frame_rate(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 120:
        raise argparse.ArgumentTypeError("must be between 1 and 120")
    return number


def quality(value: str) -> int:
    number = int(value)
    if not 0 <= number <= 51:
        raise argparse.ArgumentTypeError("must be between 0 and 51")
    return number


def video_filter(width: int, height: int, mode: str) -> str:
    # Normalize sample aspect ratio first to avoid stretching anamorphic footage.
    normalize = "scale=ceil(iw*sar/2)*2:ih,setsar=1"
    if mode == "crop":
        framing = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase:force_divisible_by=2,"
            f"crop={width}:{height}:(iw-ow)/2:(ih-oh)/2"
        )
    elif mode == "pad":
        framing = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black"
        )
    else:
        raise ValueError(f"Unknown framing mode: {mode}")
    return f"{normalize},{framing},setsar=1"


def build_command(ffmpeg: str, source: Path, target: Path, *,
                  width: int, height: int, mode: str, fps: int,
                  crf: int) -> list[str]:
    return [
        ffmpeg, "-hide_banner", "-nostdin", "-n", "-i", str(source),
        "-map", "0:V:0", "-map", "0:a:0?",
        "-vf", video_filter(width, height, mode),
        "-r", str(fps), "-c:v", "libx264", "-preset", "medium",
        "-crf", str(crf), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(target),
    ]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reframe a local video into a vertical, social-ready MP4."
    )
    parser.add_argument("input", type=Path, help="Local source video")
    parser.add_argument("output", type=Path, help="Destination .mp4 file")
    parser.add_argument("--mode", choices=("crop", "pad"), default="crop",
                        help="crop fills the frame; pad preserves the full picture")
    parser.add_argument("--width", type=even_dimension, default=1080)
    parser.add_argument("--height", type=even_dimension, default=1920)
    parser.add_argument("--fps", type=frame_rate, default=30)
    parser.add_argument("--crf", type=quality, default=20,
                        help="H.264 quality: lower is higher quality (default: 20)")
    parser.add_argument("--overwrite", action="store_true",
                        help="Replace an existing output only after conversion succeeds")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the equivalent FFmpeg command without encoding")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    source = args.input.resolve()
    # Resolve the parent but don't follow a final output symlink.
    target = args.output.parent.resolve() / args.output.name

    if not source.is_file():
        print(f"Error: input file does not exist: {source}", file=sys.stderr)
        return 2
    if target.suffix.lower() != ".mp4":
        print("Error: output must have an .mp4 extension.", file=sys.stderr)
        return 2
    if target.resolve() == source:
        print("Error: input and output must be different files.", file=sys.stderr)
        return 2
    if target.is_symlink() or (target.exists() and not target.is_file()):
        print("Error: output must be a regular file, not a link or directory.", file=sys.stderr)
        return 2
    if target.exists() and not args.overwrite:
        print("Error: output already exists; use --overwrite to replace it.", file=sys.stderr)
        return 2
    if not target.parent.is_dir():
        print("Error: output directory does not exist.", file=sys.stderr)
        return 2
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        print("Error: FFmpeg was not found on PATH.", file=sys.stderr)
        return 2

    options = dict(width=args.width, height=args.height, mode=args.mode,
                   fps=args.fps, crf=args.crf)
    if args.dry_run:
        # Display the planned encoding command; the real run uses a temporary file.
        print(shlex.join(build_command(ffmpeg, source, target, **options)))
        return 0

    try:
        with tempfile.TemporaryDirectory(prefix=".metarise-", dir=target.parent) as temp:
            staged = Path(temp) / "output.mp4"
            result = subprocess.run(build_command(ffmpeg, source, staged, **options))
            if result.returncode:
                print("Error: FFmpeg failed; no completed output was published.", file=sys.stderr)
                return result.returncode if result.returncode > 0 else 1

            if args.overwrite:
                staged.replace(target)
            else:
                # Same-directory staging allows an atomic no-clobber publication.
                # Hard links are supported on common local filesystems.
                target.hardlink_to(staged)
        print(f"Saved: {target}")
        return 0
    except OSError as exc:
        print(f"Error: could not save output: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
