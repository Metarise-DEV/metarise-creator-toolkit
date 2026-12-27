# Development and validation

Metarise Studio is a Python and FFmpeg application with a browser-based
local workspace. Contributions should preserve the source media, keep
processing local, and maintain deterministic behavior where possible.

## Architecture

| Component | Responsibility |
| --- | --- |
| `studio.py`, `studio.html` | Local HTTP workspace, tool routing, jobs and file review |
| `toolkit.py`, `smart_crop.py` | Vertical conversion and face-aware crop |
| `subtitles.py`, `burn_captions.py` | Transcript generation and caption rendering |
| `clip_generator.py`, `silence_removal.py` | Clip selection and pause editing |
| `broll_generator.py` | B-roll planning and reviewed compositing |
| `production_workflow.py` | Batch production and manifest generation |

## Run the checks

Install Python 3.10+ and FFmpeg with FFprobe and libass, then run:

```sh
python3 -m unittest -v
node --test test_studio_ui.js
```

The Python suite includes unit and media integration checks. Deterministic
generated fixtures keep checks reproducible, independent of client media
and external services. Media integration tests require the appropriate
FFmpeg capabilities. The JavaScript suite exercises client-state
transitions and job requests using a DOM adapter.

For a browser-level export check, install Playwright and its Chromium
runtime:

```sh
python3 -m pip install playwright
python3 -m playwright install chromium
python3 browser_e2e.py
```

The browser check starts the local server, imports an actual media file
through the UI, runs an export and validates its downloaded streams and
dimensions. The GitHub Actions workflow runs the automated checks on
pushes and pull requests.

## Validation coverage

| Area | Coverage |
| --- | --- |
| Core processing | Crop and pad geometry, output metadata, audio preservation, file safety |
| Subtitles | SRT formatting, Unicode handling, protection of existing outputs, transcription-adapter contracts |
| Smart crop | Tracking and smoothing, missing-face behavior, FFmpeg motion and audio preservation |
| Caption rendering | SRT parsing, styles, rendered frame changes, input handling and audio |
| Clip Generator | Ranking, interval bounds, review/export, ZIP and retimed captions |
| Silence & fillers | Quiet-gap parsing, cue protection, source verification, real cuts and subtitle remapping |
| B-roll Planner | Topic matching, selection validation, still/video composition, source-audio retention |
| One-Click Production | Batch export, crop/pad framing, caption rendering, atomic failure, manifest |
| Studio | Local HTTP authorization, uploads, job routing, review/export and browser UI state |

Whisper and OpenCV integration adapters are checked with controlled
fixtures; model accuracy, actual face detection and editorial quality on
long-form recordings require separate real-media validation. Browser
capabilities vary by platform and codec. The repository screenshot was
captured from a running Studio session; the accompanying source/output
frames were rendered using the project's own conversion and caption
tools. See [visual credits](VISUAL_CREDITS.md) for the sample.

## Contributing

Open an issue for substantial changes before implementation. Describe the
problem, expected behavior, platform and Python/FFmpeg versions. Include a
reproducible command or small authorized media sample rather than sharing
confidential footage.

For pull requests, keep changes focused, include relevant assertions and
run the checks described above. Document behavior changes and any new
optional dependency. Review all generated media before publishing.
