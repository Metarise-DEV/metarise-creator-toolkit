# Metarise Studio

![Metarise Studio — Long-form in. Short-form out. A workflow from source footage to captioned vertical clips.](metarise-hero.svg)

<p align="center">
  <strong>One local workspace. Seven video tools. One production workflow.</strong>
</p>

<p align="center">
  <a href="#quick-start"><strong>Get started</strong></a> ·
  <a href="#tools">Explore tools</a> ·
  <a href="USER_GUIDE.md">Read the user guide</a> ·
  <a href="https://github.com/Metarise-DEV/metarise-creator-toolkit/issues">Share feedback</a>
</p>

Metarise Studio is an open-source, local-first video toolkit for creators, editors and creative teams. Transform a long-form recording into vertical draft Reels, Shorts and TikToks without sending private footage to a paid processing API.

## Meet your creative workspace

![Illustration of the Metarise Studio One-Click Production workspace, with a video preview, crop frame, export settings and Produce Reels button.](metarise-workspace.svg)

*Interface illustration inspired by the current Studio layout, not a captured screenshot.*

Import a video, select a tool, adjust your settings and export. Use each module independently, or let **One-Click Production** bring them together. The original media stays unchanged.

## Quick start

**1. Install the essentials**

You need Python 3.10+ and FFmpeg. Install FFmpeg with H.264 support (`libx264`), FFprobe and the `libass` subtitle filter for the full production workflow.

On macOS with Homebrew:

```sh
brew install ffmpeg
```

For Windows or Linux, see [FFmpeg downloads](https://ffmpeg.org/download.html).

**2. Clone and launch Studio**

```sh
git clone https://github.com/Metarise-DEV/metarise-creator-toolkit.git
cd metarise-creator-toolkit
python3 studio.py
```

Studio opens in your browser at `http://127.0.0.1:8765`. There is no online account or frontend build step. Basic vertical conversion works without additional Python packages.

**3. Enable optional AI tools**

For face detection and automatic transcription, install the optional dependencies in a virtual environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements-smart-crop.txt -r requirements-subtitles.txt
python3 studio.py
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`. The first transcription may download model weights; subsequent runs can use cached weights. See the [full setup guide](USER_GUIDE.md#metarise-studio-graphical-interface).

## Tools

| Tool | What it does |
| :--- | :--- |
| **[Vertical video](USER_GUIDE.md#what-it-does)** | Convert landscape footage into vertical H.264/AAC MP4 with crop or padding. |
| **[Smart crop](USER_GUIDE.md#face-aware-smart-crop-optional)** | Reframe around a detected face using optional OpenCV, with smoothed motion. |
| **[Subtitles](USER_GUIDE.md#automatic-subtitles-optional)** | Transcribe speech locally with optional faster-whisper, producing editable SRT. |
| **[Animated captions](USER_GUIDE.md#animated-captions)** | Burn SRT captions into the video with fade, pop or accent animation. |
| **[AI Clip Generator](USER_GUIDE.md#ai-clip-generator)** | Rank transcript excerpts using editorial signals, review ranges and export selected clips. |
| **[Silence & fillers](USER_GUIDE.md#silence--fillers)** | Review quiet gaps and optional isolated filler cues, then remove selected intervals. |
| **[AI B-roll Assistant](USER_GUIDE.md#ai-b-roll-assistant)** | Plan transcript-based visual inserts, match local photos/videos by filename, and render reviewed choices over the source. |
| **[One-Click Production](USER_GUIDE.md#one-click-production)** | Combine transcript analysis, clip selection, reframing, optional pause shortening and captions into a batch export. |

## From one recording to multiple drafts

1. **Transcribe** — bring a matching SRT or generate one locally.
2. **Find moments** — rank non-overlapping excerpts using transcript signals.
3. **Reframe** — choose automatic, face-aware, center crop or padding.
4. **Tighten (optional)** — shorten quiet gaps outside transcript cues, preserving caption timing.
5. **Style captions** — select animation and layout.
6. **Export** — download a ZIP with up to ten captioned MP4 drafts, retimed SRT files and a source-timestamp manifest.

**Want to illustrate your story?** Use the standalone B-roll Assistant before burning captions. It proposes a storyboard, not newly generated footage; you choose and import authorized media. The source timeline stays unchanged, so existing SRT timing is retained.

Default output: **1080 × 1920 · 9:16 · 30 fps**. Review every draft before sharing. Clip ranking suggests editorial candidates; it does not predict virality or replace a creator's judgment.

## Designed for local production

- **Local-first:** processing runs on your computer; no paid editing API is required.
- **Your original stays intact:** outputs are created separately.
- **Flexible:** graphical interface for daily work, Python CLI tools for custom workflows.
- **Open source:** inspect the implementation, adapt the tools and contribute improvements.

Studio keeps temporary media and job history for the current session. Download your results before closing the server. The UI is intended only for local use.

## Project status

Metarise Studio is an early-stage toolkit. Automated tests cover the Python modules, local HTTP interface, FFmpeg export, audio preservation, caption rendering, reviewed silence removal, subtitle retiming, B-roll composition with preserved source audio and batch ZIP creation with synthetic footage. The JavaScript smoke test uses a DOM adapter.

Real-world Whisper transcription, OpenCV face detection, editorial quality on real recordings, real speech pause/filler detection, B-roll editorial relevance and visual browser testing of the application still need validation. Smart crop tracks a spatial face target, not the active speaker; captions use segment timing, not word-by-word karaoke.

See [development and tests](USER_GUIDE.md#development-and-tests) for commands and the detailed test scope.

## Documentation and feedback

- [Complete user and developer guide](USER_GUIDE.md) — installation, CLI examples, options, limitations and tests.
- [One-Click Production guide](USER_GUIDE.md#one-click-production) — create a first batch of drafts.
- [Report issues or propose improvements](https://github.com/Metarise-DEV/metarise-creator-toolkit/issues) — describe the problem, environment and reproduction steps. Please use synthetic or authorized media rather than confidential client footage.
- [MIT license](LICENSE).

---

<p align="center"><strong>Metarise Studio</strong><br>
Built for the work behind meaningful content.</p>
