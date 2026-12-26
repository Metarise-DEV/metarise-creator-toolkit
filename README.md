# Metarise Creator Toolkit

A small, open-source command-line toolkit for creators and digital agencies.
The first release converts local videos into vertical MP4 files for Reels,
Shorts, and TikTok using FFmpeg. It works locally without an API, account,
subscription, or model download.

## What it does

- Exports 1080 × 1920 video (9:16) at 30 fps by default.
- Offers **crop** for a full frame and **pad** for retaining the entire source image.
- Converts the first video and optional first audio stream to H.264/AAC MP4.
- Supports custom even output dimensions, frame rate, and compression quality.
- Protects existing output files unless explicitly asked to replace them.

Center crop is deterministic, not automatic subject tracking. Preview the
result before publishing, especially if the speaker is off-center.

## Requirements

- Python 3.10 or newer.
- FFmpeg (with the `libx264` encoder) on PATH.
- FFprobe on PATH to run the integration tests.

On macOS with Homebrew:

```sh
brew install ffmpeg
```

FFmpeg is also available through common Linux package managers and Windows
installation methods. See [FFmpeg downloads](https://ffmpeg.org/download.html).

No Python packages are required.

## Quick start

Clone the repository, then run the command from its root:

```sh
git clone https://github.com/Metarise-DEV/metarise-creator-toolkit.git
cd metarise-creator-toolkit
python3 toolkit.py input.mp4 reel.mp4
```

Keep the entire picture (black padding as needed):

```sh
python3 toolkit.py input.mp4 reel.mp4 --mode pad
```

Create a smaller preview before the final export:

```sh
python3 toolkit.py input.mp4 preview.mp4 --width 360 --height 640 --fps 30
```

Print the planned encoding command without creating a video:

```sh
python3 toolkit.py input.mp4 reel.mp4 --dry-run
```

Use `--crf 18` for higher quality or `--crf 24` for smaller files, depending
on source material. Use `--overwrite` only if you want to replace the output.
The input file is never modified. Output directories must already exist.

Without `--overwrite`, successful outputs use a same-directory hard link to
avoid clobbering a file created during conversion; use a filesystem that
supports hard links (e.g. APFS, NTFS, ext4). With `--overwrite`, the destination
is replaced only after encoding succeeds.

## Development and tests

```sh
python3 -m unittest -v
```

Unit tests use the standard library. Integration tests generate short synthetic
videos and verify both framing modes, output metadata, and audio handling
using FFmpeg and FFprobe. They are skipped when either tool is unavailable.

## Current scope

This is an initial utility, not a full video editor. Subtitles, speaker
tracking, scene selection, batch processing, and custom background styling
are not implemented. Contributions that solve a concrete problem, include
tests, and preserve source footage are welcome.

Please open an issue before making large changes. For bug reports, share
a reproducible command, OS, Python and FFmpeg versions, and a synthetic or
authorized sample instead of confidential client footage.

## License

MIT. See [LICENSE](LICENSE).
