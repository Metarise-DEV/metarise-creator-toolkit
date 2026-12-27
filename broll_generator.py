"""Plan and render reviewed local B-roll inserts from a timed transcript.

This is a lightweight multilingual editorial heuristic, not a generative
video model. Use only footage/stills you own or have permission to edit.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

from burn_captions import parse_srt
from clip_generator import (normalize_cues, probe_duration, read_json, read_transcript,
                            validate_target, publish, write_json, bounded)
from silence_removal import fingerprint
from subtitles import transcribe
from toolkit import quality

MAX_INSERTS = 12
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ASSET_EXTENSIONS = VIDEO_EXTENSIONS | IMAGE_EXTENSIONS
MAX_ASSET_BYTES = 100 * 1024**2
# Topic tokens are deliberately transparent and editable. Strong cues come
# from the actual speaker's words, not imagined events or factual claims.
TOPICS = [
    ("Creativity", "Show a process: a sketchbook, notes or a small experiment.",
     "sketch notebook creative creativity idea design drawing dessin croquis idee idees creativite creer creation carnet imagination ابتكار إبداع ابداع فكرة افكار أفكار رسم خيال",
     "sketchbook brainstorming creative process"),
    ("Learning", "Show a close-up of study notes, a book, or someone practicing.",
     "learning learn study student book books reading education teacher apprendre apprendre étudiant etudiant lire lecture livre livres etude formation école ecole درس تعلم دراسة كتاب قراءة تلميذ طالب تعليم",
     "study notes reading book practice"),
    ("Business & work", "Show a workspace, planning session, or hands at work.",
     "business work company team strategy agency client project founder entrepreneur travail entreprise equipe équipe projet strategie agence professionnel client fondateur marque marketing شركة عمل مشروع فريق عميل استراتيجية مقاولة تسويق",
     "workspace planning team working"),
    ("Technology", "Show a relevant device, code, interface, or technical process.",
     "technology computer software code digital ai camera smartphone edit video technology informatique ordinateur logiciel numerique intelligence artificielle montage caméra camera تقنيات تكنولوجيا حاسوب برمجة هاتف ذكاء رقمي كاميرا فيديو",
     "computer screen software device"),
    ("Relationships", "Show an interaction, conversation, or a meaningful everyday gesture.",
     "people person relationship family friend conversation communication audience personne relation famille ami parler conversation communication جمهور ناس أشخاص شخص علاقة عائلة صديق حديث تواصل",
     "conversation human interaction everyday gesture"),
    ("Reflection", "Use a quiet observational detail: walking, writing, or pausing to think.",
     "thinking think perception focus reflection question mind perspective attention mental mindset penser pensee réflexion reflexion perception attention esprit conscience question نظر تفكير وعي إدراك ادراك تركيز عقل سؤال",
     "reflection journaling observation walking"),
    ("Time & progress", "Show an action in progress, a timer, calendar, or repeated practice.",
     "time habit daily progress routine practice process consistency patience temps habitude quotidien progres progrès routine pratique processus patience وقت عادة يومي تقدم ممارسة صبر",
     "calendar practice progress routine"),
]
STOP = set("the and for with that this you your are was were have has from les des une dans pour avec que qui est sont sur aux nous vous mais pas par plus son ses cette ces leur alors ainsi donc على من في إلى الى إن أن ان هذا هذه الذي التي هو هي كان مع ما لا كل ديال باش اللي هاد واحد شي".split())


def tokens(text: str) -> list[str]:
    clean = "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                    if not unicodedata.combining(c))
    return re.findall(r"[^\W\d_]+", clean, re.UNICODE)


def topic_for(text):
    words = set(tokens(text)) - STOP
    scores = []
    for title, direction, vocabulary, search in TOPICS:
        terms = set(tokens(vocabulary))
        matches = words & terms
        scores.append((len(matches), title, direction, search, sorted(matches),
                       sorted(terms | set(tokens(search)))))
    best = max(scores, key=lambda x: x[0])
    if best[0]:
        return best
    # For unmatched concepts never pretend to understand the footage; offer
    # a generic illustrative option tied to actual transcript keywords.
    keywords = list(dict.fromkeys(w for w in tokens(text) if len(w) >= 4 and w not in STOP))[:5]
    return (0, "Contextual detail", "Choose a concrete visual related to this excerpt; otherwise keep the speaker on screen.",
            " ".join(keywords) or "contextual detail", keywords, keywords)


def propose(cues, duration, count=6, seconds=3.0, gap=5.0):
    """Rank transcript anchors, avoid the opening beat and competing inserts."""
    if not 1 <= count <= MAX_INSERTS or not 1.5 <= seconds <= 5 or not 2 <= gap <= 30:
        raise ValueError("Invalid B-roll plan settings.")
    plans = []
    normalized = normalize_cues(cues, duration)
    for i, cue in enumerate(normalized):
        start = max(1000, cue.start+200)
        end = min(cue.end, start+round(seconds*1000), duration-200)
        if end-start < 1500:
            # Group contiguous speech cues, up to the requested window length.
            j = i
            while end-start < 1500 and j+1 < len(normalized) and normalized[j+1].start-cue.end <= 500:
                j += 1
                end = min(normalized[j].end, start+round(seconds*1000), duration-200)
                if end-start >= 1500:
                    break
            text = " ".join(c.text for c in normalized[i:j+1])
        else:
            text = cue.text
        if end-start < 1500 or len(tokens(text)) < 3:
            continue
        score, topic, direction, search, matched, terms = topic_for(text[:500])
        plans.append({"start_ms": start, "end_ms": end, "theme": topic,
                      "direction": direction, "search_terms": search,
                      "matched_terms": matched, "match_terms": terms,
                      "excerpt": text[:280] + ("…" if len(text)>280 else ""),
                      "signal": "keyword match" if score else "manual interpretation",
                      "_rank": score})
    plans.sort(key=lambda item: (-item["_rank"], item["start_ms"]))
    chosen = []
    for item in plans:
        if any(item["start_ms"] < other["end_ms"]+gap*1000 and
               item["end_ms"] > other["start_ms"]-gap*1000 for other in chosen):
            continue
        chosen.append(item)
        if len(chosen) == count:
            break
    chosen.sort(key=lambda item: item["start_ms"])
    for index, candidate in enumerate(chosen, 1):
        candidate.pop("_rank")
        candidate["id"] = index
    return chosen


def validate_selection(plan, selection):
    if not isinstance(plan, dict) or type(plan.get("duration_ms")) is not int or plan["duration_ms"] <= 0:
        raise ValueError("Invalid B-roll plan.")
    candidates = plan.get("candidates")
    if not isinstance(candidates, list) or len(candidates)>MAX_INSERTS:
        raise ValueError("Invalid B-roll candidates.")
    known = {}
    prior = 0
    for row in candidates:
        if not isinstance(row, dict):
            raise ValueError("Invalid candidate.")
        ident, start, end = row.get("id"), row.get("start_ms"), row.get("end_ms")
        if type(ident) is not int or ident<1 or ident in known or type(start) is not int or type(end) is not int or not prior <= start < end <= plan["duration_ms"] or not 1500 <= end-start <= 5000:
            raise ValueError("Invalid candidate interval.")
        known[ident] = row
        prior = end
    if not isinstance(selection, list) or not 1 <= len(selection) <= MAX_INSERTS:
        raise ValueError("Choose 1–12 inserts and local media.")
    actual = []
    seen = set()
    for item in selection:
        if not isinstance(item, dict):
            raise ValueError("Invalid selection.")
        ident, asset = item.get("id"), item.get("asset")
        if type(ident) is not int or ident not in known or ident in seen or not isinstance(asset,str) or not asset or len(asset)>4096:
            raise ValueError("Select an asset for each distinct proposed insert.")
        seen.add(ident)
        row = known[ident]
        actual.append({"id": ident, "start_ms": row["start_ms"], "end_ms": row["end_ms"], "asset": asset})
    return sorted(actual,key=lambda x:x["start_ms"])


def geometry(ffprobe, source):
    result = json.loads(subprocess.check_output([ffprobe,"-v","error","-select_streams","V:0",
                       "-show_streams","-of","json",str(source)]))
    streams = result.get("streams", [])
    if not streams:
        raise ValueError("Input must contain visual media.")
    video = streams[0]
    width, height = int(video["width"]), int(video["height"])
    for side in video.get("side_data_list", []):
        if abs(int(side.get("rotation",0))) % 180 == 90:
            width,height = height,width
            break
    if not 2 <= width <= 8192 or not 2 <= height <= 8192:
        raise ValueError("Unsupported source dimensions.")
    return width+width%2,height+height%2


def render(ffmpeg, ffprobe, source, target, selection, duration, crf=20):
    width,height = geometry(ffprobe,source)
    command = [ffmpeg,"-hide_banner","-nostdin","-n","-i",str(source)]
    # Generate a deterministic full-frame insert. Asset audio is never used.
    filters = [f"[0:V:0]setpts=PTS-STARTPTS,scale={width}:{height},setsar=1[base]"]
    last = "base"
    for i,row in enumerate(selection,1):
        asset = Path(row["asset"]).resolve()
        if not asset.is_file() or asset.suffix.lower() not in ASSET_EXTENSIONS or asset.stat().st_size > MAX_ASSET_BYTES:
            raise ValueError("Each B-roll asset must be a supported image/video no larger than 100 MB.")
        if asset == source:
            raise ValueError("Choose separate B-roll media, not the original source.")
        length = (row["end_ms"]-row["start_ms"])/1000
        start,end = row["start_ms"]/1000,row["end_ms"]/1000
        if asset.suffix.lower() in IMAGE_EXTENSIONS:
            command += ["-loop","1","-framerate","30","-t",f"{length:.3f}","-i",str(asset)]
        else:
            if probe_duration(ffprobe,asset) < row["end_ms"]-row["start_ms"]-40:
                raise ValueError(f"B-roll video is shorter than the proposed {length:.2f}s insert: {asset.name}.")
            # Limit decoding to the needed prefix.
            command += ["-t",f"{length:.3f}","-i",str(asset)]
        filters.append(f"[{i}:V:0]trim=duration={length:.3f},setpts=PTS-STARTPTS+{start:.3f}/TB,"
                       f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                       f"crop={width}:{height},setsar=1[insert{i}]")
        # End-exclusive enable protects the original shot at each boundary.
        filters.append(f"[{last}][insert{i}]overlay=eof_action=pass:repeatlast=0:"
                       f"enable='gte(t,{start:.3f})*lt(t,{end:.3f})'[mix{i}]")
        last = f"mix{i}"
    with tempfile.TemporaryDirectory(prefix="metarise-broll-") as temp:
        graph = Path(temp)/"overlay.ffscript"
        graph.write_text(";\n".join(filters),encoding="utf-8")
        subprocess.run(command+["-filter_complex_threads","1","-filter_complex_script",str(graph),
                                "-map",f"[{last}]","-map","0:a:0?","-t",f"{duration/1000:.3f}",
                                "-c:v","libx264","-preset","veryfast","-crf",str(crf),
                                "-pix_fmt","yuv420p","-fps_mode","vfr","-c:a","aac","-b:a","192k",
                                "-movflags","+faststart",str(target)],check=True)


def finite_range(lo,hi):
    def parse(value):
        number = float(value)
        if not math.isfinite(number) or not lo<=number<=hi:
            raise argparse.ArgumentTypeError(f"Expected {lo}–{hi}.")
        return number
    return parse


def analyze(args,ffprobe):
    source,target = args.input.resolve(),args.output.absolute()
    validate_target(source,target,".json",args.overwrite)
    duration = probe_duration(ffprobe,source)
    if args.transcript:
        cues,language = read_transcript(args.transcript),"provided SRT"
    else:
        text,_,language = transcribe(source,model_name=args.model,
                                     language=None if args.language=="auto" else args.language,
                                     offline=args.offline)
        cues = parse_srt(text)
    plan = {"version":1,"duration_ms":duration,"sha256":fingerprint(source),
            "transcript_source":language,"method":"multilingual keyword heuristic; review required",
            "candidates":propose(cues,duration,args.count,args.seconds,args.gap)}
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staged=Path(temp)/"plan.json"
        write_json(staged,plan)
        publish(staged,target,args.overwrite)
    print(f"Proposed {len(plan['candidates'])} B-roll slots. Review before using your media.",flush=True)
    return 0


def export(args,ffmpeg,ffprobe):
    source,target=args.input.resolve(),args.output.absolute()
    validate_target(source,target,".mp4",args.overwrite)
    plan=read_json(args.plan)
    duration=probe_duration(ffprobe,source)
    if not isinstance(plan,dict) or plan.get("duration_ms")!=duration or plan.get("sha256")!=fingerprint(source):
        raise ValueError("Analyze this exact video before rendering B-roll.")
    selection=validate_selection(plan,read_json(args.selection))
    for row in selection:
        asset=Path(row["asset"]).resolve()
        if target.resolve()==asset:
            raise ValueError("Output must not overwrite any B-roll asset.")
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staged=Path(temp)/"broll.mp4"
        render(ffmpeg,ffprobe,source,staged,selection,duration,args.crf)
        publish(staged,target,args.overwrite)
    print(f"Saved video with {len(selection)} reviewed B-roll insert(s): {target}",flush=True)
    return 0


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    a=sub.add_parser("analyze")
    a.add_argument("input",type=Path)
    a.add_argument("output",type=Path)
    a.add_argument("--transcript",type=Path)
    a.add_argument("--model",choices=("tiny","base","small","medium","large-v3"),default="small")
    a.add_argument("--language",choices=("auto","ar","fr","en"),default="auto")
    a.add_argument("--offline",action="store_true")
    a.add_argument("--count",type=bounded(1,MAX_INSERTS),default=6)
    a.add_argument("--seconds",type=finite_range(1.5,5),default=3.)
    a.add_argument("--gap",type=finite_range(2,30),default=5.)
    a.add_argument("--overwrite",action="store_true")
    e=sub.add_parser("export")
    e.add_argument("input",type=Path)
    e.add_argument("plan",type=Path)
    e.add_argument("selection",type=Path)
    e.add_argument("output",type=Path)
    e.add_argument("--crf",type=quality,default=20)
    e.add_argument("--overwrite",action="store_true")
    args=parser.parse_args(argv)
    try:
        ffprobe,ffmpeg=shutil.which("ffprobe"),shutil.which("ffmpeg")
        if not ffprobe or (args.action=="export" and not ffmpeg):
            raise ValueError("FFmpeg and FFprobe are required.")
        return analyze(args,ffprobe) if args.action=="analyze" else export(args,ffmpeg,ffprobe)
    except Exception as exc:
        print(f"Error: {exc}",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
