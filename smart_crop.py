"""Local, smoothed face-aware reframing using OpenCV and FFmpeg."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import BinaryIO, Iterable

from toolkit import even_dimension, frame_rate, quality

NORMALIZE = "scale=ceil(iw*sar/2)*2:ih,setsar=1"
Point = tuple[float, float]


@dataclass(frozen=True)
class Face:
    """Normalized face rectangle (relative to the full frame)."""
    x: float
    y: float
    width: float
    height: float

    @property
    def center(self) -> Point:
        return self.x + self.width / 2, self.y + self.height / 2

    @property
    def area(self) -> float:
        return self.width * self.height


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def crop_fractions(source_aspect: float, output_aspect: float) -> Point:
    return min(1.0, output_aspect / source_aspect), min(1.0, source_aspect / output_aspect)


def plan_centers(samples: Iterable[list[Face]], *, source_aspect: float,
                 output_aspect: float, detect_fps: int, smoothing: float,
                 hold: float) -> tuple[list[Point], int]:
    """Choose one face, hold temporary misses, and smooth crop centers."""
    fraction_x, fraction_y = crop_fractions(source_aspect, output_aspect)
    center = (0.5, 0.5)
    desired = center
    last_face: Face | None = None
    missed = 0
    hits = 0
    output = []
    alpha = 1.0 if smoothing == 0 else -math.expm1(-1 / (detect_fps * smoothing))
    hold_samples = math.ceil(hold * detect_fps)

    for faces in samples:
        chosen = None
        if faces:
            if last_face is None:
                chosen = max(faces, key=lambda f: f.area)
            else:
                # Prefer the same spatial target over a larger newcomer.
                nearest = min(faces, key=lambda f: math.dist(f.center, last_face.center))
                if math.dist(nearest.center, last_face.center) <= 0.22:
                    chosen = nearest
                elif missed >= hold_samples:
                    chosen = max(faces, key=lambda f: f.area)

        if chosen is not None:
            last_face = chosen
            missed = 0
            hits += 1
            x, y = chosen.center
            desired = (
                clamp(x, fraction_x / 2, 1 - fraction_x / 2),
                # Put the face slightly above the center when vertical room permits.
                clamp(y + 0.10 * fraction_y, fraction_y / 2, 1 - fraction_y / 2)
            )
        else:
            missed += 1
            if missed > hold_samples:
                last_face = None
                desired = (0.5, 0.5)

        if not output:
            center = desired
        else:
            center = tuple(a + alpha * (b - a) for a, b in zip(center, desired))
        output.append(center)

    return output, hits


def write_motion(path: Path, centers: list[Point], detect_fps: int, fps: int) -> None:
    """Interpolate analysis samples into FFmpeg crop commands at output FPS."""
    if not centers:
        raise ValueError("No video frames were available for analysis.")
    frame_count = max(1, math.ceil(len(centers) * fps / detect_fps))
    with path.open("w", encoding="ascii", newline="\n") as stream:
        for frame in range(frame_count):
            index = frame * detect_fps / fps
            left = min(int(index), len(centers) - 1)
            right = min(left + 1, len(centers) - 1)
            weight = index - int(index)
            x, y = (a + weight * (b - a)
                    for a, b in zip(centers[left], centers[right]))
            # Enter very slightly before the intended frame to avoid decimal rounding
            # moving a crop command to the next frame. Frame zero remains at t=0.
            timestamp = max(0, (frame - 0.1) / fps)
            stream.write(f"{timestamp:.6f} crop@smart x iw*{x:.7f}-ow/2, "
                         f"crop@smart y ih*{y:.7f}-oh/2;\n")


def read_gray_frame(stream: BinaryIO) -> tuple[int, int, bytes] | None:
    """Read one binary PGM image emitted by FFmpeg image2pipe."""
    magic = stream.readline()
    if not magic:
        return None
    if magic.strip() != b"P5":
        raise ValueError("Unexpected analysis-frame format (expected PGM/P5).")
    # FFmpeg's PGM uses one dimensions line and one max-value line.
    width, height = map(int, stream.readline().split())
    if not 0 < width <= 640 or not 0 < height <= 640 or stream.readline().strip() != b"255":
        raise ValueError("Unexpected analysis-frame dimensions or bit depth.")
    size = width * height
    pixels = stream.read(size)
    if len(pixels) != size:
        raise ValueError("Incomplete analysis frame.")
    return width, height, pixels


def detect_faces(ffmpeg: str, source: Path, detect_fps: int) -> tuple[float, list[list[Face]]]:
    # Optional dependency, imported only when smart cropping is requested.
    import cv2
    import numpy as np

    classifier = cv2.CascadeClassifier(
        str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    )
    if classifier.empty():
        raise RuntimeError("OpenCV frontal-face cascade could not be loaded.")
    graph = (f"{NORMALIZE},fps={detect_fps}:start_time=0,"
             "scale=640:640:force_original_aspect_ratio=decrease:force_divisible_by=2,"
             "format=gray")
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
               "-i", str(source), "-map", "0:V:0", "-an", "-vf", graph,
               "-c:v", "pgm", "-f", "image2pipe", "pipe:1"]
    samples = []
    aspect = None
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        try:
            while (frame := read_gray_frame(process.stdout)) is not None:
                width, height, pixels = frame
                if aspect is None:
                    aspect = width / height
                elif not math.isclose(aspect, width / height, rel_tol=0.01):
                    raise ValueError("Video resolution/aspect changes during analysis.")
                gray = np.frombuffer(pixels, dtype=np.uint8).reshape((height, width))
                rects = classifier.detectMultiScale(cv2.equalizeHist(gray), scaleFactor=1.1,
                                                    minNeighbors=5, minSize=(24, 24))
                samples.append([Face(x / width, y / height, w / width, h / height)
                                for x, y, w, h in rects])
            if process.wait() != 0:
                raise RuntimeError("FFmpeg failed while analyzing video.")
        except BaseException:
            process.kill()
            process.wait()
            raise
    if aspect is None:
        raise ValueError("No video frames were available for analysis.")
    return aspect, samples


def render_command(ffmpeg: str, source: Path, target: Path, *,
                   width: int, height: int, fps: int, crf: int) -> list[str]:
    # Run in the staging folder: a constant command filename avoids filter-path escaping.
    graph = (f"{NORMALIZE},fps={fps}:start_time=0,"
             f"scale={width}:{height}:force_original_aspect_ratio=increase:force_divisible_by=2,"
             "sendcmd=f=motion.txt,"
             f"crop@smart={width}:{height}:(iw-ow)/2:(ih-oh)/2,setsar=1")
    return [ffmpeg, "-hide_banner", "-nostdin", "-n", "-i", str(source),
            "-map", "0:V:0", "-map", "0:a:0?", "-vf", graph,
            "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(target)]


def bounded_seconds(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or not 0 <= number <= 10:
        raise argparse.ArgumentTypeError("must be between 0 and 10 seconds")
    return number


def detection_rate(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 30:
        raise argparse.ArgumentTypeError("must be between 1 and 30")
    return number


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Reframe video around a detected face.")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--width", type=even_dimension, default=1080)
    parser.add_argument("--height", type=even_dimension, default=1920)
    parser.add_argument("--fps", type=frame_rate, default=30)
    parser.add_argument("--crf", type=quality, default=20)
    parser.add_argument("--detect-fps", type=detection_rate, default=5,
                        help="Face detection samples per second (default 5)")
    parser.add_argument("--smoothing", type=bounded_seconds, default=0.35,
                        help="Motion smoothing time constant in seconds (default 0.35)")
    parser.add_argument("--hold", type=bounded_seconds, default=1.0,
                        help="Seconds to hold position after a missed face (default 1)")
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    source = args.input.resolve()
    target = args.output.parent.resolve() / args.output.name
    if not source.is_file():
        print("Error: input file does not exist.", file=sys.stderr)
        return 2
    if target.suffix.lower() != ".mp4" or target.resolve() == source or target.is_symlink() or (
        target.exists() and not target.is_file()
    ):
        print("Error: output must be a separate regular .mp4 file.", file=sys.stderr)
        return 2
    if not target.parent.is_dir() or (target.exists() and not args.overwrite):
        print("Error: output directory missing or file already exists; see --overwrite.",
              file=sys.stderr)
        return 2
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("Error: FFmpeg was not found on PATH.", file=sys.stderr)
        return 2

    try:
        aspect, samples = detect_faces(ffmpeg, source, args.detect_fps)
        centers, hits = plan_centers(samples, source_aspect=aspect,
                                     output_aspect=args.width / args.height,
                                     detect_fps=args.detect_fps,
                                     smoothing=args.smoothing, hold=args.hold)
        if hits == 0:
            print("No face detected; using a center crop.", file=sys.stderr)
        with tempfile.TemporaryDirectory(prefix=".metarise-", dir=target.parent) as temp:
            root = Path(temp)
            write_motion(root / "motion.txt", centers, args.detect_fps, args.fps)
            staged = root / "output.mp4"
            subprocess.run(render_command(ffmpeg, source, staged, width=args.width,
                           height=args.height, fps=args.fps, crf=args.crf),
                           cwd=root, check=True)
            if args.overwrite:
                staged.replace(target)
            else:
                target.hardlink_to(staged)
        print(f"Saved: {target} (face detected in {hits}/{len(samples)} samples)")
        return 0
    except ImportError as exc:
        print("Error: install optional dependencies with "
              "python3 -m pip install -r requirements-smart-crop.txt.", file=sys.stderr)
        print(f"Details: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Error: smart crop failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
