# Metarise Creator Toolkit

A small, open-source command-line toolkit for creators and digital agencies.
Convert local videos into vertical MP4 files for Reels, Shorts, and TikTok
using FFmpeg, produce editable SRT subtitles with the optional
faster-whisper module, or automatically reframe around a detected face with
OpenCV, and render stylized animated SRT captions into MP4. All tools
process media locally without a paid API. The optional browser-based
**Metarise Studio** interface brings the four tools into one workspace.

## Metarise Studio (graphical interface)

Launch the Studio after cloning this repository:

```sh
python3 studio.py
```

The app opens in your default browser at `http://127.0.0.1:8765` (loopback
only). Python's standard library handles the local server; there is no web
framework, frontend build step, online account, or subscription to install.
For basic vertical conversions, install FFmpeg as described below. To enable
smart crop and automatic subtitles, install their optional dependencies:

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements-smart-crop.txt -r requirements-subtitles.txt
python3 studio.py
```

On Windows PowerShell, use `.venv\Scripts\Activate.ps1` to activate the
environment. The first subtitle transcription can download model weights.

- Import a local video or audio file (up to 2 GB).
- Select **Vertical video**, **Smart crop**, **Subtitles**, or **Animated captions** in the sidebar.
- For animated captions, import a corrected SRT or select the last generated SRT, then choose a style.
- Adjust settings and start the export. Watch real job status and engine logs.
- Preview the exported MP4 or SRT, then download the result.

If a dependency is missing, the app shows its installation instructions.
The source preview depends on browser codec support; a file may be usable
by FFmpeg even if the browser cannot preview it. One export can run at a
time. Uploaded copies, job logs, and outputs are kept in a temporary local
directory while Studio is running. Download results before stopping the
server (Ctrl+C); temporary files and in-memory job history are not intended
for persistent storage. Never treat the local HTTP interface as a public
web server.

For headless launch, use `python3 studio.py --no-browser`. If the default
port is occupied, use `python3 studio.py --port 8766`.

## What it does

- Exports 1080 × 1920 video (9:16) at 30 fps by default.
- Offers **crop** for a full frame and **pad** for retaining the entire source image.
- Converts the first video and optional first audio stream to H.264/AAC MP4.
- Supports custom even output dimensions, frame rate, and compression quality.
- Protects existing output files unless explicitly asked to replace them.
- Generates UTF-8 SRT captions in the original spoken language with the optional subtitle tool.
- Dynamically reframes around a dominant face, with optional local face detection and smoothed camera motion.
- Burns editable SRT cues into the video with pop, fade, or accent-color animation and adjustable placement.

The basic converter uses a deterministic center crop. Use the optional
smart crop tool below for face-aware camera motion. Preview any output
before publishing.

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

No Python packages are required for basic video conversion. Automatic subtitles
and smart crop have separate optional dependencies (see below).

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

## Face-aware smart crop (optional)

Install the optional OpenCV backend in a virtual environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements-smart-crop.txt
```

If you already created this virtual environment for subtitles, simply activate
it and install the additional requirements. Run:

```sh
python3 smart_crop.py input.mp4 smart-reel.mp4
```

The default output is 1080 × 1920 at 30 fps with the original first audio
stream, if present. The tool analyzes five frames per second using OpenCV's
bundled frontal-face cascade, prefers the largest face at first, then follows
a nearby face. It smooths camera motion and interpolates crop positions on each
output frame with FFmpeg. If the face disappears, the crop briefly holds its
last target before gradually returning to center. If no face is found at all,
it uses an ordinary center crop.

Tune responsiveness and preview a lower-resolution render:

```sh
python3 smart_crop.py input.mp4 smart-preview.mp4 --width 360 --height 640 --detect-fps 10 --smoothing 0.5 --hold 1.5
```

`--smoothing` is a time constant in seconds; larger values reduce abrupt
movement but may lag behind the subject. `--hold` controls how long to wait
after a missed detection. Higher `--detect-fps` increases analysis work.
Use `--overwrite` only when you intend to replace an existing MP4.
Source footage is not modified and is not sent to a remote service.

Best suited to single-person talking-head footage. Frontal-face detection
can miss profiles, occlusions, dark or very small faces. The spatial tracker
does not identify people, track speakers by audio, or guarantee identity
continuity in crowds or across scene cuts. Review the crop before publishing.

## Animated captions

Burn a reviewed, UTF-8 SRT subtitle file directly into your video:

```sh
python3 burn_captions.py reel.mp4 reel.srt captioned-reel.mp4 --style pop
```

The renderer uses FFmpeg and FFprobe with the `ass`/libass filter; no extra
Python package or transcription model is needed when you already have an SRT.
Install a suitable font locally (such as DejaVu Sans or Noto Sans Arabic);
font substitutions, line wrapping, and glyph coverage vary by system.

Three presets are available:

- `clean`: white text with a subtle fade.
- `pop`: heavier outlined white text that scales in at each cue.
- `accent`: animated white-to-lime color transition.

Choose a different font, size, or placement:

```sh
python3 burn_captions.py reel.mp4 reel.srt styled.mp4 --style accent --font "Noto Sans Arabic" --size 42 --margin 15 --position bottom
```

Text size is expressed in thousandths of video height (42 = 4.2%), while
margin is a percentage of video height. Layout adapts to video aspect
ratio, including landscape or vertical media. The original video and SRT
stay unchanged; audio is preserved when available. Only use
`--overwrite` when you want to replace an existing exported MP4.

These are cue-based animations using the SRT's existing start/end timing,
not word-by-word karaoke alignment. The renderer preserves Unicode and
line breaks, neutralizes ASS override-control characters, and strips
basic SRT styling markup so the chosen preset applies consistently.
Review long lines, Arabic shaping, and safe-area placement before sharing.
SRT files are limited to 5 MB.

In Studio, use **Animated captions**, choose the same video that was used
for transcription, and import its corrected SRT (or reuse the most recent
generated SRT from this session). Choose style, font, size, position,
safe margin and export quality. Studio does not automatically identify
whether the SRT matches the selected video.

## Development and tests

```sh
python3 -m unittest -v
# Optional Node.js 18+ DOM-adapter smoke test:
node --test test_studio_ui.js
```

Unit tests use the standard library. Integration tests generate short synthetic
videos and verify both framing modes, output metadata, and audio handling
using FFmpeg and FFprobe. They are skipped when either tool is unavailable.
Subtitle tests check SRT formatting, Unicode text, file protection, and the
Whisper adapter using a mocked backend. Actual speech recognition requires
a separate test with a downloaded model and an authorized speech sample.
Smart crop tests verify tracking, smoothing, missing-face behavior, PGM
analysis decoding, and actual FFmpeg crop motion and audio preservation
using synthetic video and simulated face detections. The OpenCV detector
itself still needs validation on real face footage. Studio tests exercise the
local HTTP API, authorization, upload validation, job routing and the real
FFmpeg export/download path. Optional-engine jobs are mocked. The dependency-free
Node smoke test exercises client-side controls and the three job payloads
with a DOM adapter, not a rendered browser. Animated-caption tests verify
SRT parsing, Unicode, cue styles, input safety and actual FFmpeg/libass
pixel changes during an animated cue, with audio preservation. Studio
routes uploaded and previously generated SRTs into the burn engine; the
API routing tests mock the subprocess. A live browser visual and playback
check is still required.

## Current scope

This is an initial utility, not a full video editor. Word-level karaoke
alignment, active-speaker tracking, scene selection, batch processing, and
custom background styling are not implemented. Contributions that solve a concrete problem, include
tests, and preserve source footage are welcome.

Please open an issue before making large changes. For bug reports, share
a reproducible command, OS, Python and FFmpeg versions, and a synthetic or
authorized sample instead of confidential client footage.

## License

MIT. See [LICENSE](LICENSE).
