# Metarise Creator Toolkit

A small, open-source command-line toolkit for creators and digital agencies.
Convert local videos into vertical MP4 files for Reels, Shorts, and TikTok
using FFmpeg, or produce editable SRT subtitles with the optional
faster-whisper module. Both tools process media locally without a paid API.

## What it does

- Exports 1080 × 1920 video (9:16) at 30 fps by default.
- Offers **crop** for a full frame and **pad** for retaining the entire source image.
- Converts the first video and optional first audio stream to H.264/AAC MP4.
- Supports custom even output dimensions, frame rate, and compression quality.
- Protects existing output files unless explicitly asked to replace them.
- Generates UTF-8 SRT captions in the original spoken language with the optional subtitle tool.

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

No Python packages are required for video conversion. Automatic subtitles
require the optional dependencies and a speech model (see below).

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

## Automatic subtitles (optional)

Create a virtual environment and install the optional subtitle dependencies:

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements-subtitles.txt
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`.

Generate an editable SRT from a local video or audio file:

```sh
python3 subtitles.py reel.mp4 reel.srt
```

Specify the main spoken language (e.g. Arabic, French, or English):

```sh
python3 subtitles.py reel.mp4 reel.srt --language ar
python3 subtitles.py reel.mp4 reel.srt --language fr
```

The default model is multilingual `small` running on CPU in INT8 mode.
The first run may download model weights from Hugging Face; afterward the
model can be reused from cache using `--offline`. You can also pass a local
model directory with `--model /path/to/model`. No media upload is performed
by this tool. Model and dependency downloads require internet access.

For mixed Arabic/Darija, French and English speech, try automatic language
detection first. Darija and code-switching accuracy are not guaranteed;
review and correct the SRT before import into your editing software.
The model transcribes rather than translates. The current output uses
speech segments, not animated word-by-word captions. If no speech is
detected, no file is written. Existing SRT files are protected; use
`--overwrite` only when you intend to replace them.

See [faster-whisper](https://github.com/SYSTRAN/faster-whisper) for model
options and requirements.

## Development and tests

```sh
python3 -m unittest -v
```

Unit tests use the standard library. Integration tests generate short synthetic
videos and verify both framing modes, output metadata, and audio handling
using FFmpeg and FFprobe. They are skipped when either tool is unavailable.
Subtitle tests check SRT formatting, Unicode text, file protection, and the
Whisper adapter using a mocked backend. Actual speech recognition requires
a separate test with a downloaded model and an authorized speech sample.

## Current scope

This is an initial utility, not a full video editor. Burned-in or animated
subtitles, speaker tracking, scene selection, batch processing, and custom
background styling are not implemented. Contributions that solve a concrete problem, include
tests, and preserve source footage are welcome.

Please open an issue before making large changes. For bug reports, share
a reproducible command, OS, Python and FFmpeg versions, and a synthetic or
authorized sample instead of confidential client footage.

## License

MIT. See [LICENSE](LICENSE).
