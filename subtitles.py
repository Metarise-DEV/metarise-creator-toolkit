"""Produce editable UTF-8 SRT captions using faster-whisper locally."""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import re
import sys
import tempfile
from typing import Iterable, Protocol


class Segment(Protocol):
    start: float
    end: float
    text: str


def timestamp(milliseconds: int) -> str:
    hours, rest = divmod(milliseconds, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, milliseconds = divmod(rest, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milliseconds:03d}"


def build_srt(segments: Iterable[Segment]) -> tuple[str, int]:
    """Format nonempty, valid cues; normalize embedded line breaks."""
    cues = []
    for segment in segments:
        text = " ".join(segment.text.split())
        if not text:
            continue
        start, end = segment.start, segment.end
        if not (math.isfinite(start) and math.isfinite(end)) or end <= start or end <= 0:
            raise ValueError("Transcription returned an invalid time range.")
        start_ms = max(0, round(start * 1000))
        end_ms = max(start_ms + 1, round(end * 1000))
        cues.append(
            f"{len(cues) + 1}\n{timestamp(start_ms)} --> {timestamp(end_ms)}\n{text}\n"
        )
    return "\n".join(cues), len(cues)


def language_code(value: str) -> str | None:
    value = value.strip().lower()
    if value == "auto":
        return None
    if not re.fullmatch(r"[a-z]{2}", value):
        raise argparse.ArgumentTypeError("use auto or a two-letter code, e.g. fr, ar, en")
    return value


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Transcribe local audio or video into an editable SRT subtitle file."
    )
    parser.add_argument("input", type=Path, help="Local audio or video file")
    parser.add_argument("output", type=Path, help="Destination .srt file")
    parser.add_argument("--model", default="small",
                        help="Multilingual faster-whisper model name or local model directory")
    parser.add_argument("--language", type=language_code, default=None,
                        help="auto (default), fr, ar, en, or another supported code")
    parser.add_argument("--offline", action="store_true",
                        help="Use cached or local model files only; disable model downloads")
    parser.add_argument("--overwrite", action="store_true",
                        help="Replace an existing SRT only after transcription succeeds")
    return parser.parse_args(argv)


def transcribe(source: Path, *, model_name: str, language: str | None,
               offline: bool) -> tuple[str, int, str]:
    # Optional dependency: the video converter remains usable without it.
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device="cpu", compute_type="int8",
                         local_files_only=offline)
    segments, info = model.transcribe(str(source), language=language,
                                     task="transcribe", beam_size=5, vad_filter=True)
    content, count = build_srt(segments)
    return content, count, info.language


def save_srt(target: Path, content: str, overwrite: bool) -> None:
    # Stage a complete UTF-8 file before publishing. Never alter the source.
    with tempfile.TemporaryDirectory(prefix=".metarise-", dir=target.parent) as temp:
        staged = Path(temp) / "captions.srt"
        staged.write_text(content, encoding="utf-8", newline="\n")
        if overwrite:
            staged.replace(target)
        else:
            target.hardlink_to(staged)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    source = args.input.resolve()
    target = args.output.parent.resolve() / args.output.name

    if not source.is_file():
        print(f"Error: input file does not exist: {source}", file=sys.stderr)
        return 2
    if target.suffix.lower() != ".srt":
        print("Error: output must have an .srt extension.", file=sys.stderr)
        return 2
    if target.resolve() == source or target.is_symlink() or (
        target.exists() and not target.is_file()
    ):
        print("Error: output must be a separate regular file.", file=sys.stderr)
        return 2
    if not target.parent.is_dir():
        print("Error: output directory does not exist.", file=sys.stderr)
        return 2
    if target.exists() and not args.overwrite:
        print("Error: output already exists; use --overwrite to replace it.", file=sys.stderr)
        return 2

    try:
        content, count, detected = transcribe(
            source, model_name=args.model, language=args.language, offline=args.offline
        )
        if count == 0:
            print("No speech detected; no subtitle file was written.", file=sys.stderr)
            return 1
        save_srt(target, content, args.overwrite)
    except ImportError as exc:
        print("Error: install the subtitle dependencies with "
              "python3 -m pip install -r requirements-subtitles.txt.", file=sys.stderr)
        print(f"Details: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        # A dependency, decoding, model, or filesystem failure must not publish partial captions.
        print(f"Error: transcription failed: {exc}", file=sys.stderr)
        return 1

    print(f"Saved: {target} ({count} cues; language: {detected})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
