# Metarise Studio

**Local video production for creators, editors and creative teams.**

![Metarise Studio: original landscape frame and vertical captioned output rendered by the toolkit](metarise-hero.svg)

[Quick start](#quick-start) · [Tools](#tools) · [Documentation](USER_GUIDE.md) · [Contribute](DEVELOPMENT.md)

Convert long-form recordings into vertical clips, generate subtitles, refine the edit and prepare a batch for publication. Media processing runs locally; no editing account or paid processing API is required.

## Workspace

![Actual Metarise Studio workspace after a vertical video export](metarise-workspace.svg)

The capture shows a completed local conversion. The example above uses real photo-based source footage and frames from the actual conversion and caption-rendering tools. [Visual credits](VISUAL_CREDITS.md).

## Quick start

Requirements: Python 3.10+ and FFmpeg with H.264, FFprobe and libass.

On macOS:

```sh
brew install ffmpeg
```

For Windows and Linux, see [FFmpeg downloads](https://ffmpeg.org/download.html).

Clone and launch:

```sh
git clone https://github.com/Metarise-DEV/metarise-creator-toolkit.git
cd metarise-creator-toolkit
python3 studio.py
```

The workspace opens at `http://127.0.0.1:8765`. Basic conversion has no additional Python dependencies.

For local Whisper transcription and OpenCV face detection:

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements-smart-crop.txt -r requirements-subtitles.txt
python3 studio.py
```

See the [installation guide](USER_GUIDE.md#metarise-studio-graphical-interface) for Windows activation, optional models and setup details.

## Tools

| Tool | Capability |
| --- | --- |
| [Vertical video](USER_GUIDE.md#what-it-does) | Reformat footage with center crop or padding. |
| [Smart crop](USER_GUIDE.md#face-aware-smart-crop-optional) | Follow a dominant detected face with smoothed camera motion. |
| [Subtitles](USER_GUIDE.md#automatic-subtitles-optional) | Generate editable SRT captions with local Whisper. |
| [Animated captions](USER_GUIDE.md#animated-captions) | Render timed captions using configurable motion and typography. |
| [Clip Generator](USER_GUIDE.md#clip-generator) | Rank transcript excerpts, review ranges and export selected clips. |
| [Silence & fillers](USER_GUIDE.md#silence--fillers) | Review quiet gaps and isolated filler cues before removing intervals. |
| [B-roll Planner](USER_GUIDE.md#b-roll-planner) | Plan transcript-based inserts, match local photos or video, and render reviewed choices. |
| [One-Click Production](USER_GUIDE.md#one-click-production) | Prepare captioned vertical clips in one batch. |

## Production workflow

Import footage → prepare transcript → select excerpts → reframe → shorten quiet gaps (optional) → style captions → export.

One-Click Production packages draft clips (MP4), editable timed captions (SRT), and a manifest with source timestamps. Default output is 1080 × 1920 at 30 fps. B-roll is a separate editorial review step.

## Documentation

- [User guide](USER_GUIDE.md) — installation, tool options and CLI examples.
- [Development guide](DEVELOPMENT.md) — architecture, automated checks, validation coverage and contributing.
- [GitHub Issues](https://github.com/Metarise-DEV/metarise-creator-toolkit/issues) — report a reproducible issue or propose an improvement.
- [Visual credits](VISUAL_CREDITS.md).

## License

[MIT](LICENSE). Built by Metarise.
