# Metarise Studio — User and developer guide

[Back to project overview](README.md)

A small, open-source command-line toolkit for creators and digital agencies.
Convert local videos into vertical MP4 files for Reels, Shorts, and TikTok
using FFmpeg, produce editable SRT subtitles with the optional
faster-whisper module, or automatically reframe around a detected face with
OpenCV, render stylized animated SRT captions into MP4, and propose short
clips from long-form videos. All tools process media locally without a paid
API. The optional browser-based **Metarise Studio** interface brings the
seven processing tools into one workspace, plus a One-Click Production
workflow that combines them.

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
- Select **Vertical video**, **Smart crop**, **Subtitles**, **Animated captions**, **AI Clip Generator**, **Silence & fillers**, **AI B-roll Assistant**, or **One-Click Production** in the sidebar.
- For animated captions, import a corrected SRT or select the last generated SRT, then choose a style.
- For AI Clip Generator, choose a matching SRT or automatic transcription, review suggested clips, adjust ranges, and export the selected MP4/SRT pairs in a ZIP.
- For Silence & fillers, analyze quiet audio, optionally use a matching SRT, review proposed cuts and export a shorter MP4.
- For AI B-roll Assistant, analyze a matching transcript, import local visual assets, review suggested moments and render only the chosen inserts.
- For One-Click Production, choose transcript analysis, framing and caption styling, then create a ZIP of captioned draft Reels in one job.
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
- Analyzes timed transcripts, proposes non-overlapping excerpts and exports reviewed short videos with retimed SRTs.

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

## AI Clip Generator

Turn a local long-form video (such as your own YouTube recording) into a
collection of short-form excerpts. The generator uses a timed transcript
and a transparent editorial ranking heuristic; it does not download online
videos or predict which clips will go viral.

### Graphical workflow

1. Import the original video in Metarise Studio and choose **AI Clip Generator**.
2. Import a matching UTF-8 SRT, reuse the last locally generated SRT, or choose
   automatic multilingual transcription with faster-whisper.
3. Set the minimum and maximum clip duration (20–60 seconds by default),
   number of suggestions (up to 10), and desired export dimensions and framing.
4. Select **Find clips**. Review the transcript excerpts and reasons for each
   proposal. Edit the start/end times or preview each start in the source video.
5. Select the clips you want and export a ZIP containing the MP4s, separate
   retimed SRTs (when cues intersect each clip), and a manifest of original
   timing. All reviewed ranges are expressed in seconds in the interface.

The ranking considers clear cue boundaries, speech coverage, speech rate,
opening questions and explanation/contrast indicators in English, French
and Arabic/Darija. It favors non-overlapping passages. A high signal score
is a heuristic, not a quality guarantee; human review is important.
The original source remains unchanged. Clip exports use center crop or
padding; face-aware tracking and subtitle burning are separate modules.

### Command-line workflow

Use a reviewed SRT without installing any AI package:

```sh
python3 clip_generator.py analyze long-video.mp4 plan.json --transcript long-video.srt --minimum 20 --maximum 60 --count 5
```

Omit `--transcript` to use optional local faster-whisper transcription; model
downloads, language options and offline mode work as with the subtitle tool.
For an existing SRT, ranking is rule-based and does not require a language
model, a paid API or a network call.

Review `plan.json` and prepare a `selection.json` file containing the desired
ranges, expressed in integer milliseconds (e.g. the following structure):

```json
[
  {"start_ms": 12000, "end_ms": 42000},
  {"start_ms": 68000, "end_ms": 98000}
]
```

Then render the selected clips (up to 10, each 1–180 seconds):

```sh
python3 clip_generator.py export long-video.mp4 plan.json selection.json clips.zip --width 1080 --height 1920 --framing crop
```

Use only a plan corresponding to the same original video. Studio enforces
the source association; the CLI checks the plan/source duration, not a
cryptographic content fingerprint. Output ZIPs are staged before publication.
Use the generated SRTs with Animated captions for burned-in text later.

## Silence & fillers

Tighten a talking-head recording without altering its framing. The local
FFmpeg silence detector proposes quiet intervals below the chosen threshold
(default −35 dB, minimum quiet period 0.8 s). Keep 0.2 s at each edge by
default so pauses are shortened rather than erased. Choose **Silence &
fillers** in Studio, import a video with audio and click **Find pauses**.

- Optional: import a matching UTF-8 SRT. Its cue intervals protect speech
  from quiet-gap cuts. Isolated, short cues containing a limited filler
  pattern (e.g. "um", "uh", "euh") are suggested separately, unchecked.
- Preview the original near each proposed cut; listen and uncheck any pause
  you want to preserve. Explicitly select any filler you want to remove.
- Click **Remove selected intervals**. Preview and download the resulting MP4.
  Video and audio are cut together; the original remains unchanged. Existing
  subtitle timestamps are no longer valid after standalone removal; regenerate
  the SRT for the edited video.

Quietness is not speech detection: music, room noise, whispering and timed
dramatic pauses can defeat or mislead the detector. Fillers inside longer
caption cues are not detected, and Arabic/Darija or mixed-language examples
need human judgment. Suggestions are limited to 120 per analysis; a nearly
silent recording is not automatically cut. Real speech quality still needs
validation. Expect visible jump cuts and frame-level timing differences.

CLI (with FFmpeg and FFprobe, no new Python dependencies):

```sh
python3 silence_removal.py analyze source.mp4 pauses.json --threshold -35 --minimum 0.8 --padding 0.2
```

Add `--transcript source.srt` to protect cue intervals and propose isolated
fillers. Review `pauses.json`, then create a JSON array of the IDs to remove
(e.g. `[1, 3]`, only for IDs that actually exist).

```sh
python3 silence_removal.py export source.mp4 pauses.json selection.json clean.mp4
```

The export validates the plan against the exact source file digest and
duration. It protects existing outputs unless `--overwrite` is supplied.
Only the selected intervals are removed.

## AI B-roll Assistant

Create a visual storyboard from a timed transcript, then manually match
suggested insert slots with your own B-roll. It is a local keyword-based
editorial assistant, **not** an image/video generation model or a stock-media
download service. The optional Whisper engine can supply a transcript; the
actual shot suggestions come from a small editable vocabulary for English,
French and Arabic/Darija-related terms.

1. Import a source video, then choose **AI B-roll Assistant**.
2. Choose a matching UTF-8 SRT file, reuse generated captions, or transcribe
   locally. Set insert length (1.5–5 s), spacing and maximum slots (1–12).
3. Click **Find B-roll moments**. Each suggestion shows the source excerpt,
   timestamp, theme, shot direction and search idea. Unknown concepts get a
   generic suggestion for manual judgment, not a fabricated subject.
4. Import photos or videos to the local library (JPEG, PNG, WebP, MP4, MOV,
   MKV, WebM, AVI or M4V; up to 100 MB each, 24 assets per Studio session).
   The UI suggests a filename match when terms overlap; it does not interpret
   image content. Use only authorized footage and images.
5. Preview the moment in the original and choose an asset for each approved
   slot. Unselected slots remain untouched. Video inserts use the beginning
   of the file and need sufficient duration; still images fill the slot.
6. Click **Render selected B-roll**. The output is a separate MP4 with
   full-frame inserts, center-fill crop, and the source audio only
   (re-encoded; insert audio is ignored). The source timeline is preserved
   within frame-level timing tolerance. Existing SRT timing can be reused.

For best results, add B-roll before burning captions: full-frame inserts
cover the original picture, including any text already burned into it.
Editorial suggestions and filename matches are not semantic or visual
understanding. Review context for every insert and use a suitable source
and asset aspect ratio. No stock downloads, AI-created visuals, semantic
image indexing, transitions or automatic B-roll insertion in One-Click
Production are implemented. The separate review step is intentional.

CLI example:

```sh
python3 broll_generator.py analyze source.mp4 storyboard.json --transcript source.srt --count 6 --seconds 3 --gap 5
```

Omit `--transcript` for optional local Whisper. Inspect the storyboard and
create a selection JSON file mapping actual candidate IDs to authorized
local assets (illustrative example, change the paths and IDs):

```json
[
  {"id": 1, "asset": "media/notes.jpg"},
  {"id": 2, "asset": "media/workspace.mp4"}
]
```

```sh
python3 broll_generator.py export source.mp4 storyboard.json selection.json with-broll.mp4
```

The plan is bound to the exact source file; export validates candidate IDs
and source digest. The source and assets are protected from overwriting.
If a video insert is too short, choose a longer asset (or reanalyze with
a shorter slot). A failed composition does not publish a partial output.

## One-Click Production

Combine the original six processing tools in a single, local job (pause shortening
is optional). B-roll remains a standalone, manually reviewed tool:

1. Import a long-form video and a matching reviewed SRT, or choose local
   faster-whisper transcription.
2. Set clip duration bounds and maximum number of drafts. The existing clip
   generator ranks and selects non-overlapping excerpts using transcript-based
   editorial signals.
3. Select **Auto** framing, explicit Smart Crop (OpenCV), center crop, or
   padding. Auto uses Smart Crop when OpenCV is installed and ordinary center
   crop otherwise. The existing crop tools generate each short-form video.
4. Optionally enable **Shorten quiet gaps** after reframing. Only quiet gaps outside transcript cues are removed; spoken fillers are never auto-removed. The caption timeline is remapped and each manifest entry records the removed ranges relative to the original clip start. This option requires a decodable audio stream.
5. The original cue timings are shifted to the clip's timeline and the
   animated-caption renderer burns the chosen style into the MP4.
6. Download one ZIP with captioned Reels, each matching editable SRT, and a
   manifest containing source timestamps, editorial signal/reasons and
   effective framing. The original source remains unchanged.

In the Studio sidebar select **One-Click Production**. Once the local
source, transcript mode, and options are set, click **Produce Reels**.
The button starts a single asynchronous job and the archive is offered
once every selected render succeeds.

To run the same workflow without a graphical interface:

```sh
python3 production_workflow.py long-video.mp4 drafts.zip --transcript long-video.srt --minimum 20 --maximum 60 --count 5 --framing auto --style pop
```

Add `--remove-silence` to shorten quiet gaps; tune `--silence-threshold`, `--silence-minimum` and `--silence-padding`. Omit `--transcript` to use local Whisper. Manual framing options are
`smart`, `crop` and `pad`. Use `--language ar` for Arabic as the main
spoken language, or `--offline` when model weights are already cached.
Default output is 1080 × 1920 at 30 fps. See `python3 production_workflow.py
--help` for dimensions, quality, face detection, style, size, safe margin,
font and other settings.

The workflow creates **drafts** for editorial review; it neither predicts
reach nor posts to social platforms. It automatically accepts the top
ranked candidates. For detailed manual clip selection, use the standalone
AI Clip Generator review screen first. The renderer requires FFmpeg with
libass and FFprobe; local transcription and smart framing have their
respective optional dependencies. Smart Crop follows a spatial face
target, not the active speaker. Native fonts and mixed-language speech
quality vary across systems. The smart branch trims without cropping first
and uses high-quality intermediate encodes before the final caption render;
this requires extra CPU time, disk space and re-encoding. The finished ZIP
is staged and only published after all requested renders succeed.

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
Node smoke test exercises client-side controls and job payloads
with a DOM adapter, not a rendered browser. Animated-caption tests verify
SRT parsing, Unicode, cue styles, input safety and actual FFmpeg/libass
pixel changes during an animated cue, with audio preservation. Studio
routes uploaded and previously generated SRTs into the burn engine; the
API routing tests mock the subprocess. Clip-generator tests verify ranking,
non-overlap, duration bounds, actual MP4/SRT ZIP creation, and the end-to-end
Studio HTTP analysis/export workflow with a synthetic source and SRT. The
DOM-adapter test verifies edited clip ranges are sent to the exporter. Real
speech transcription, editorial selection on real long-form footage, and
visual browser checks still require testing. One-Click Production tests
exercise real center/pad reframing, caption rendering, audio and ZIP
packing, failure atomicity and the Studio HTTP path using synthetic
footage. The smart branch renders with simulated face detections; the
automatic-transcription adapter is exercised with a simulated transcript.
Silence removal tests exercise event parsing, cue protection, filler proposals, source verification, actual audio/video cuts, retimed production captions, HTTP review/export and DOM-adapter selection. Synthetic tones and gaps are not substitutes for real speech tests.
B-roll tests cover multilingual topic cues, bounded intervals, selection validation, actual still/video inserts, source-audio retention and the local API/DOM adapter. Real editorial relevance and visual review of the application still require testing.
Real OpenCV detection, Whisper recognition and real long-form editorial
quality remain unverified in this test environment.

## Current scope

This is an initial utility, not a full video editor. Word-level karaoke
alignment, active-speaker tracking, visual scene-change analysis, and
custom background styling are not implemented. Contributions that solve a concrete problem, include
tests, and preserve source footage are welcome.

Please open an issue before making large changes. For bug reports, share
a reproducible command, OS, Python and FFmpeg versions, and a synthetic or
authorized sample instead of confidential client footage.

## License

MIT. See [LICENSE](LICENSE).
