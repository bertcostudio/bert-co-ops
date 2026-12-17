#!/usr/bin/env python3
"""Turn a long video into vertical short clips with captions.

Pipeline: download (yt-dlp) -> transcribe (faster-whisper) -> pick moments
(Gemini, or a free heuristic without a key) -> render 1080x1920 clips with
burned-in word captions and the campaign's ad disclosure.

Only use footage you have rights to, such as the source files a clipping
campaign gives you.

Examples:
  python clipper/clip.py SOURCE_URL --n 8 --disclosure "#ad" --brief "Campaign wants funny reactions"
  python clipper/clip.py video.mp4 --layout fit --n 5
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bread_common import run_qc, FONT_BOLD, gemini_json, have_gemini, slug  # noqa: E402

W, H = 1080, 1920


# ---------- 1. get the source ----------

def fetch(src: str, work: Path) -> Path:
    p = Path(src)
    if p.exists():
        return p
    work.mkdir(parents=True, exist_ok=True)
    out = work / "source.%(ext)s"
    subprocess.run([
        sys.executable, "-m", "yt_dlp", "-f", "bv*[height<=1080]+ba/b[height<=1080]/b",
        "--merge-output-format", "mp4", "-o", str(out), src,
    ], check=True)
    return next(work.glob("source.*"))


# ---------- 2. transcribe ----------

def transcribe(video: Path, cache: Path, model_size: str) -> list[dict]:
    """Returns word list: [{"w": str, "s": float, "e": float}]"""
    if cache.exists():
        return json.loads(cache.read_text())
    from faster_whisper import WhisperModel

    print(f"Transcribing with whisper '{model_size}' (first run downloads the model)...")
    model = WhisperModel(model_size, device="auto", compute_type="int8")
    segments, _ = model.transcribe(str(video), word_timestamps=True, vad_filter=True)
    words = []
    for seg in segments:
        for w in seg.words or []:
            words.append({"w": w.word.strip(), "s": round(w.start, 2), "e": round(w.end, 2)})
    cache.write_text(json.dumps(words))
    return words


def lines_with_times(words: list[dict], every: float = 8.0) -> str:
    """Compact transcript for the model: one line per ~8 seconds."""
    out, buf, t0 = [], [], None
    for w in words:
        if t0 is None:
            t0 = w["s"]
        buf.append(w["w"])
        if w["e"] - t0 >= every:
            out.append(f"[{t0:.0f}-{w['e']:.0f}] {' '.join(buf)}")
            buf, t0 = [], None
    if buf:
        out.append(f"[{t0:.0f}-{words[-1]['e']:.0f}] {' '.join(buf)}")
    return "\n".join(out)


# ---------- 3. pick moments ----------

def pick_with_gemini(words, n, min_len, max_len, brief, spikes=None) -> list[dict]:
    chat = ""
    if spikes:
        chat = "\nTwitch chat exploded at these times (seconds, score); the moment usually happens 5-20s before the peak. Strongly prefer these:\n" + \
            "\n".join(f"- {s['peak']}s score {s['score']}: chat said {'; '.join(s['sample'][:4])}" for s in spikes) + "\n"
    prompt = f"""You are an expert short-form video editor picking clips for TikTok, YouTube Shorts and Reels.
From this timestamped transcript, pick the {n} best self-contained moments.
Each clip must be {min_len}-{max_len} seconds, start right on a strong hook (no slow intro),
end on a payoff, and not overlap with other clips. Vary the type of moment.
Campaign brief: {brief or 'none, pick the most engaging moments'}
{chat}
Return JSON: a list of objects with keys
start (seconds), end (seconds), title (under 60 chars, for the post),
hook (first line the viewer hears, quoted), caption (post caption under 150 chars, 2-4 relevant hashtags),
why (one short reason).

Transcript:
{lines_with_times(words)}"""
    clips = gemini_json(prompt)
    return [c for c in clips if float(c["end"]) - float(c["start"]) >= min_len * 0.8]


HYPE = re.compile(r"(!|\?|no way|what|oh my|let'?s go|insane|crazy|wow|haha|lol|wait|bro)", re.I)


def pick_heuristic(words, n, min_len, max_len, spikes=None) -> list[dict]:
    """Free fallback: score windows by speech density and excitement words."""
    if not words:
        return []
    L = (min_len + max_len) / 2
    end_t = words[-1]["e"]
    cands, t = [], words[0]["s"]
    while t + L <= end_t:
        ws = [w for w in words if t <= w["s"] < t + L]
        text = " ".join(w["w"] for w in ws)
        score = len(ws) / L + 2.0 * len(HYPE.findall(text)) / max(1, len(ws)) * 10
        # chat exploded inside this window: strongest signal we have
        score += sum(sp["score"] for sp in (spikes or []) if t + 3 <= sp["peak"] <= t + L)
        cands.append((score, t, text))
        t += 5
    cands.sort(reverse=True)
    picked = []
    for score, s, text in cands:
        if all(abs(s - p["start"]) >= L for p in picked):
            picked.append({"start": s, "end": s + L, "title": text[:55], "hook": text[:80],
                           "caption": text[:120], "why": f"heuristic score {score:.2f}"})
        if len(picked) == n:
            break
    return sorted(picked, key=lambda c: c["start"])


def snap(clip: dict, words: list[dict]) -> dict:
    """Snap start/end to word boundaries so captions don't cut mid-word."""
    s, e = float(clip["start"]), float(clip["end"])
    inside = [w for w in words if w["s"] >= s - 0.5 and w["e"] <= e + 0.8]
    if inside:
        s, e = inside[0]["s"] - 0.15, inside[-1]["e"] + 0.35
    clip["start"], clip["end"] = max(0.0, round(s, 2)), round(e, 2)
    return clip


# ---------- 4. captions (ASS) ----------

def ass_time(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def build_ass(words, start, end, disclosure: str, out: Path, words_per_line: int = 3):
    font = "Anton"
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},92,&H00FFFFFF,&H0000FFFF,&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,7,3,2,60,60,560,1
Style: Disc,{font},54,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,1,0,3,4,0,8,60,60,140,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    if disclosure:
        ev.append(f"Dialogue: 1,{ass_time(0)},{ass_time(min(3.5, end - start))},Disc,,0,0,0,,{disclosure}")
    ws = [w for w in words if w["s"] >= start - 0.05 and w["e"] <= end + 0.05]
    for i in range(0, len(ws), words_per_line):
        chunk = ws[i:i + words_per_line]
        cs = chunk[0]["s"] - start
        ce = (ws[i + words_per_line]["s"] if i + words_per_line < len(ws) else chunk[-1]["e"]) - start
        # highlight the word being spoken in yellow
        for j, w in enumerate(chunk):
            ws_ = w["s"] - start
            we_ = (chunk[j + 1]["s"] if j + 1 < len(chunk) else ce + start) - start
            parts = []
            for k, x in enumerate(chunk):
                txt = re.sub(r"[{}\\]", "", x["w"]).upper()
                parts.append("{\\c&H00E5FF&}" + txt + "{\\c&HFFFFFF&}" if k == j else txt)
            ev.append(f"Dialogue: 0,{ass_time(ws_)},{ass_time(max(we_, ws_ + 0.05))},Cap,,0,0,0,,{' '.join(parts)}")
        _ = cs
    out.write_text(header + "\n".join(ev) + "\n", encoding="utf-8")


# ---------- 5. render ----------

def render(video: Path, clip: dict, ass: Path, out: Path, layout: str):
    s, e = clip["start"], clip["end"]
    fontsdir = str(FONT_BOLD.parent)
    if layout == "crop":
        vf = f"crop=ih*9/16:ih,scale={W}:{H}"
    else:  # fit: blurred full-frame background + sharp video in the middle
        vf = (f"split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=25:3[bg];"
              f"[b]scale={W}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")
    vf += f",ass='{ass}':fontsdir='{fontsdir}'"
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{s}", "-to", f"{e}", "-i", str(video),
           "-filter_complex", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="URL or local video file")
    ap.add_argument("--out", default="output/clips", help="output folder")
    ap.add_argument("--n", type=int, default=6, help="number of clips")
    ap.add_argument("--min", dest="min_len", type=float, default=20)
    ap.add_argument("--max", dest="max_len", type=float, default=55)
    ap.add_argument("--disclosure", default="#ad", help="text shown for the first 3.5s ('' for none)")
    ap.add_argument("--brief", default="", help="what the campaign wants")
    ap.add_argument("--layout", choices=["crop", "fit"], default="crop",
                    help="crop = fill the screen (talking heads); fit = blurred background (gameplay)")
    ap.add_argument("--whisper", default="small", help="whisper model: tiny/base/small/medium/large-v3")
    ap.add_argument("--transcript", help="use an existing words JSON instead of transcribing")
    ap.add_argument("--heuristic", action="store_true", help="skip Gemini even if a key is set")
    ap.add_argument("--chat", help="spikes.json from chat_spikes.py: chat hype peaks steer the picks")
    a = ap.parse_args()

    out = Path(a.out)
    video = fetch(a.source, out / "_work")
    stem = slug(video.stem)
    run = out / stem
    run.mkdir(parents=True, exist_ok=True)

    words = json.loads(Path(a.transcript).read_text()) if a.transcript else \
        transcribe(video, run / "transcript.json", a.whisper)
    print(f"Transcript: {len(words)} words")

    spikes = json.loads(Path(a.chat).read_text()) if a.chat else None
    if spikes:
        print(f"Using {len(spikes)} chat spikes to steer the picks")
    if have_gemini() and not a.heuristic:
        print("Picking moments with Gemini...")
        clips = pick_with_gemini(words, a.n, a.min_len, a.max_len, a.brief, spikes)
    else:
        print("Picking moments with the free heuristic (set GEMINI_API_KEY for smarter picks)...")
        clips = pick_heuristic(words, a.n, a.min_len, a.max_len, spikes)

    results = []
    for i, c in enumerate(clips, 1):
        c = snap(c, words)
        name = f"{i:02d}-{slug(c.get('title', 'clip'), 30)}"
        ass = run / f"{name}.ass"
        build_ass(words, c["start"], c["end"], a.disclosure, ass)
        mp4 = run / f"{name}.mp4"
        print(f"Rendering {mp4.name} ({c['start']:.1f}s to {c['end']:.1f}s)")
        render(video, c, ass, mp4, a.layout)
        ass.unlink(missing_ok=True)
        c["file"] = str(mp4)
        c["disclosure"] = a.disclosure
        results.append(c)

    (run / "clips.json").write_text(json.dumps(results, indent=2))
    print(f"\nDone: {len(results)} clips in {run}. Titles and captions are in clips.json.")
    sys.exit(run_qc("clips", run))


if __name__ == "__main__":
    main()
