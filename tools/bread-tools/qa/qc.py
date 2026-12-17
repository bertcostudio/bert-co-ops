#!/usr/bin/env python3
"""Bert Co. quality control: nothing is posted, delivered or listed without a PASS.

  python qa/qc.py clips  output/clips/<video>              [--platform tiktok|shorts|reels] [--min 15 --max 60]
  python qa/qc.py thumbs output/thumbs/<title>
  python qa/qc.py assets output/packs/<pack>               [--refs research/refs/<niche>]

All checks are free and run offline (ffmpeg, Pillow, numpy). With GEMINI_API_KEY
set, an extra AI review is added (text models are on Gemini's free tier):
clips get a check of title/caption/hook, thumbnails and asset previews a
visual review for trademarks, text errors and obvious defects. Use --no-ai to skip.

Writes qc-report.json and qc-report.md next to the files.
Exit code 0 = everything PASS, 1 = something FAILED (do not ship), 2 = only WARNINGS.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageStat

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bread_common import gemini_json, have_gemini  # noqa: E402

PLATFORM_LIMITS = {  # max seconds, max MB
    "tiktok": (600, 287), "shorts": (180, 2000), "reels": (180, 1000),
}
BANNED_WORDS = re.compile(r"\b(guaranteed|free money|giveaway|official)\b", re.I)


class Report:
    def __init__(self, kind: str, target: Path):
        self.kind, self.target, self.items = kind, target, []

    def item(self, name: str):
        row = {"item": name, "fail": [], "warn": [], "ok": []}
        self.items.append(row)
        return row

    def status(self, row):
        return "FAIL" if row["fail"] else "WARN" if row["warn"] else "PASS"

    def save(self) -> int:
        out_dir = self.target if self.target.is_dir() else self.target.parent
        data = [{**r, "status": self.status(r)} for r in self.items]
        (out_dir / "qc-report.json").write_text(json.dumps(data, indent=2))
        lines = [f"# QC report: {self.kind} ({self.target.name})", "", "| Item | Status | Problems |", "|---|---|---|"]
        for r in data:
            probs = "; ".join(r["fail"] + [f"(warn) {w}" for w in r["warn"]]) or "none"
            lines.append(f"| {r['item']} | {r['status']} | {probs} |")
        (out_dir / "qc-report.md").write_text("\n".join(lines) + "\n")
        fails = sum(1 for r in data if r["status"] == "FAIL")
        warns = sum(1 for r in data if r["status"] == "WARN")
        for r in data:
            extra = "; ".join(r["fail"] + r["warn"])
            print(f"{r['status']:4}  {r['item']}" + (f"  <- {extra}" if extra else ""))
        print(f"\n{len(data) - fails - warns} pass, {warns} warn, {fails} fail. Report: {out_dir / 'qc-report.md'}")
        return 1 if fails else 2 if warns else 0


# ---------------- clips ----------------

def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def ff_filter_log(path: Path, vf: str | None = None, af: str | None = None) -> str:
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path)]
    if vf:
        cmd += ["-vf", vf]
    if af:
        cmd += ["-af", af]
    cmd += ["-f", "null", "-"]
    return subprocess.run(cmd, capture_output=True, text=True).stderr


def qc_clips(folder: Path, a) -> Report:
    rep = Report("clips", folder)
    meta = {}
    if (folder / "clips.json").exists():
        meta = {Path(c["file"]).name: c for c in json.loads((folder / "clips.json").read_text())}
    max_s, max_mb = PLATFORM_LIMITS[a.platform]
    titles = []
    for mp4 in sorted(folder.glob("*.mp4")):
        r = rep.item(mp4.name)
        info = probe(mp4)
        v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
        au = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
        dur = float(info["format"]["duration"])
        mb = int(info["format"]["size"]) / 1e6
        if not v or (int(v["width"]), int(v["height"])) != (1080, 1920):
            r["fail"].append(f"not 1080x1920 vertical ({v and v['width']}x{v and v['height']})")
        if v and v.get("codec_name") != "h264":
            r["fail"].append(f"video codec {v.get('codec_name')}, want h264")
        if not au:
            r["fail"].append("no audio")
        if dur < a.min_len or dur > min(a.max_len, max_s):
            r["fail"].append(f"length {dur:.0f}s outside {a.min_len:.0f}-{min(a.max_len, max_s):.0f}s")
        if mb > max_mb:
            r["fail"].append(f"file {mb:.0f} MB over {a.platform} limit {max_mb} MB")
        if au:
            log = ff_filter_log(mp4, af="ebur128=framelog=quiet")
            m = re.findall(r"I:\s+(-?[\d.]+) LUFS", log)
            if m:
                lufs = float(m[-1])
                if not -18 <= lufs <= -10:
                    r["warn"].append(f"loudness {lufs:.1f} LUFS (aim -14)")
                else:
                    r["ok"].append(f"loudness {lufs:.1f} LUFS")
            log = ff_filter_log(mp4, af="silencedetect=n=-45dB:d=1.5")
            silences = re.findall(r"silence_duration: ([\d.]+)", log)
            if silences:
                r["warn"].append(f"{len(silences)} silent gap(s) over 1.5s (dead air)")
            starts = re.findall(r"silence_start: ([\d.]+)", log)
            if starts and float(starts[0]) < 0.5:
                r["fail"].append("silent at the start: no hook in the first second")
        log = ff_filter_log(mp4, vf="blackdetect=d=0.5:pix_th=0.08,freezedetect=n=0.003:d=2")
        if "black_start" in log:
            r["fail"].append("black frames (0.5s+)")
        if "freeze_start" in log:
            r["warn"].append("frozen picture for 2s+")
        c = meta.get(mp4.name)
        if not meta:
            r["warn"].append("no clips.json: disclosure and caption not verified")
        elif c:
            if not c.get("disclosure"):
                r["fail"].append("no ad disclosure recorded (campaigns require it)")
            cap = c.get("caption", "")
            if not cap or len(cap) > 150:
                r["warn"].append("post caption missing or over 150 characters")
            if BANNED_WORDS.search(c.get("title", "") + " " + cap):
                r["fail"].append("risky wording in title/caption (guaranteed/giveaway/official)")
            titles.append(c.get("title", ""))
    # near-duplicate titles hurt reach and look like spam
    for i in range(len(titles)):
        for j in range(i + 1, len(titles)):
            a1, b1 = set(titles[i].lower().split()), set(titles[j].lower().split())
            if a1 and b1 and len(a1 & b1) / len(a1 | b1) > 0.7:
                rep.items[j]["warn"].append(f"title too similar to clip {i + 1}")
    if have_gemini() and not a.no_ai and meta:
        try:
            v = gemini_json(
                "You review short-form clip posts for a clipping campaign. For each, flag only real problems: "
                "weak or confusing hook, misleading/clickbait title that misrepresents the content, hashtags spam, "
                "missing #ad style disclosure in caption, offensive content. Return JSON list of "
                "{file, problems: [strings]} (empty list when fine).\n" + json.dumps(list(meta.values()), indent=1))
            for x in v:
                for r in rep.items:
                    if r["item"] == Path(x.get("file", "")).name and x.get("problems"):
                        r["warn"] += [f"AI: {p}" for p in x["problems"]]
        except Exception as e:
            print(f"(AI review skipped: {e})")
    return rep


# ---------------- thumbnails ----------------

LIVING = ("man", "woman", "person", "people", "kid", "child", "face", "guy", "girl", "boy", "chef", "athlete",
          "couple", "dog", "cat", "puppy", "kitten", "pet", "animal", "bird", "horse")


def ai_look(img: Path) -> dict:
    """How obviously AI-made does it look to a normal viewer? alberto (Dec 17): people and pets
    that look plastic, glossy or cartoonish fail."""
    v = gemini_json(
        "Rate how obviously AI-generated this image looks to an ordinary YouTube viewer, 1 (looks like a real "
        "photo or a deliberate pro design) to 10 (screams AI). Look hardest at people and animals: plastic or "
        "waxy skin, glossy over-smooth fur, cartoon or 3D-render faces on a 'photo', giant eyes, perfect "
        "symmetry, rim-light glow everywhere, extra or fused fingers, melted objects. "
        'Return JSON {"score": int, "tells": [short strings]}.', images=[img])
    return v[0] if isinstance(v, list) else v

def ai_visual(img: Path, what: str) -> list[str]:
    v = gemini_json(
        f"You are a strict quality reviewer for {what}. List only real problems: misspelled or garbled text, "
        "trademarked characters/logos/brands, watermarks, deformed hands/faces, obvious AI artifacts, "
        "unreadable text at small size, anything offensive. Return JSON {\"problems\": [strings]}.",
        images=[img])
    v = v[0] if isinstance(v, list) else v
    return v.get("problems", [])


def qc_thumbs(folder: Path, a) -> Report:
    rep = Report("thumbs", folder)
    report = {}
    if (folder / "report.json").exists():
        report = {Path(x["file"]).name: x for x in json.loads((folder / "report.json").read_text())}
    skip = ("-background", "review-sheet", "portfolio-grid")
    for p in [q for q in sorted(folder.glob("*.jpg")) + sorted(folder.glob("*.png")) if not any(k in q.name for k in skip)]:
        r = rep.item(p.name)
        im = Image.open(p)
        if im.size != (1280, 720):
            r["fail"].append(f"size {im.size[0]}x{im.size[1]}, YouTube wants 1280x720")
        if p.stat().st_size > 2_000_000:
            r["fail"].append(f"{p.stat().st_size / 1e6:.1f} MB, YouTube limit is 2 MB")
        small = im.convert("RGB").resize((168, 94), Image.LANCZOS)
        contrast = ImageStat.Stat(small.convert("L")).stddev[0]
        sat = ImageStat.Stat(small.convert("HSV")).mean[1]
        if contrast < 45:
            r["fail"].append(f"low contrast at phone size ({contrast:.0f})")
        if sat < 60:
            r["warn"].append(f"dull colours ({sat:.0f})")
        # the corner where YouTube puts the video length should stay simple
        corner = np.asarray(im.convert("L").crop((1100, 640, 1280, 720))).astype(float)
        if corner.std() > 60:
            r["warn"].append("busy bottom-right corner (YouTube covers it with the time stamp)")
        text = (report.get(p.name, {}).get("concept") or {}).get("text", "")
        if len(text.split()) > 4:
            r["fail"].append(f"overlay text has {len(text.split())} words (max 4)")
        scene = json.dumps(report.get(p.name, {})).lower()
        living = any(f" {w}" in scene or f"{w} " in scene for w in LIVING)
        if have_gemini() and not a.no_ai:
            try:
                r["warn"] += [f"AI: {x}" for x in ai_visual(p, "YouTube thumbnails")]
                look = ai_look(p)
                score = int(look.get("score", 0))
                tells = ", ".join(look.get("tells", [])[:4])
                if score >= 6 or (living and score >= 5):
                    r["fail"].append(f"looks obviously AI ({score}/10): {tells}. Regenerate as a real photo.")
                elif score >= 4:
                    r["warn"].append(f"a bit AI-looking ({score}/10): {tells}")
            except Exception as e:
                r["warn"].append(f"AI review failed: {e}")
        elif living:
            r["warn"].append("person or animal in shot: a human must confirm it doesn't look obviously AI "
                             "(plastic skin, glossy fur, cartoon face)")
    return rep


# ---------------- asset packs ----------------

def fringe_score(im: Image.Image, key=(255, 0, 255)) -> float:
    """Share of visible edge pixels that still carry the background colour."""
    arr = np.asarray(im.convert("RGBA")).astype(float)
    a = arr[..., 3]
    edge = (a > 20) & (a < 250)
    if edge.sum() < 10:
        return 0.0
    rgb = arr[..., :3][edge]
    mag = (np.minimum(rgb[:, 0], rgb[:, 2]) - rgb[:, 1]) > 60
    return float(mag.mean())


def qc_assets(root: Path, a) -> Report:
    rep = Report("assets", root)
    pack = root / "pack"
    sizes = sorted((int(d.name[:-2]) for d in pack.glob("*px") if d.is_dir()))
    if not sizes:
        r = rep.item("pack")
        r["fail"].append("no size folders found")
        return rep
    names = {s: {p.name for p in (pack / f"{s}px").glob("*.png")} for s in sizes}
    allnames = set().union(*names.values())
    r = rep.item("pack structure")
    for s in sizes:
        missing = allnames - names[s]
        if missing:
            r["fail"].append(f"{s}px is missing {len(missing)} file(s): {', '.join(sorted(missing)[:3])}")
    for f in ("LICENSE.txt", "README.txt"):
        if not (pack / f).exists():
            r["fail"].append(f"missing {f}")
    readme = (pack / "README.txt").read_text() if (pack / "README.txt").exists() else ""
    if "AI" not in readme:
        r["fail"].append("README has no AI disclosure (itch.io requires disclosure)")
    zips = list(root.glob("*.zip"))
    if not zips:
        r["fail"].append("no zip built")
    else:
        zn = zipfile.ZipFile(zips[0]).namelist()
        if not any(n.endswith("LICENSE.txt") for n in zn):
            r["fail"].append("zip has no LICENSE.txt")
        if any("lookalike-report" in n or "qc-report" in n for n in zn):
            r["fail"].append("zip contains internal report files")
        mb = zips[0].stat().st_size / 1e6
        if mb > 1000:
            r["fail"].append(f"zip {mb:.0f} MB over itch.io 1 GB limit")
    if not (root / "cover-630x500.png").exists() and not (root / "preview.jpg").exists():
        r["warn"].append("no cover or preview image")
    if len(allnames) < 10:
        r["warn"].append(f"only {len(allnames)} assets: packs under 10 sell poorly")

    big = max(sizes)
    feats = {}
    for name in sorted(allnames):
        row = rep.item(name)
        im = Image.open(pack / f"{big}px" / name).convert("RGBA")
        if im.size != (big, big):
            row["fail"].append(f"size {im.size}, expected {big}x{big}")
        al = np.asarray(im.getchannel("A"))
        if al[[0, 0, -1, -1], [0, -1, 0, -1]].max() > 10:
            row["fail"].append("background not transparent in the corners")
        cover = (al > 128).mean()
        if cover < 0.05:
            row["fail"].append(f"nearly empty ({cover:.0%} of the canvas)")
        if (al[:2, :] > 128).any() or (al[-2:, :] > 128).any() or (al[:, :2] > 128).any() or (al[:, -2:] > 128).any():
            row["warn"].append("touches the edge of the canvas (may be cropped)")
        fr = fringe_score(im)
        if fr > 0.15:
            row["fail"].append(f"background colour fringe on {fr:.0%} of edge pixels")
        elif fr > 0.05:
            row["warn"].append(f"slight background fringe ({fr:.0%} of edge pixels)")
        small = Image.open(pack / f"{min(sizes)}px" / name).convert("RGBA") if (pack / f"{min(sizes)}px" / name).exists() else None
        if small is not None and (np.asarray(small.getchannel("A")) > 128).mean() < 0.03:
            row["fail"].append(f"invisible at {min(sizes)}px")
        feats[name] = row
    if a.refs:
        res = subprocess.run([sys.executable, str(Path(__file__).parent / "lookalike.py"), str(pack / f"{big}px"),
                              "--refs", a.refs, "--dry-run"] + (["--no-ai"] if a.no_ai else []),
                             capture_output=True, text=True)
        for line in res.stdout.splitlines():
            if line.startswith("REJECT"):
                nm = line.split()[1]
                if nm in feats:
                    feats[nm]["fail"].append("lookalike: " + line.split("<-", 1)[-1].strip())
    else:
        r["warn"].append("no --refs given: lookalike check against researched listings skipped")
    if have_gemini() and not a.no_ai:
        prev = root / "preview.jpg"
        if prev.exists():
            try:
                r["warn"] += [f"AI: {x}" for x in ai_visual(prev, "a game asset pack preview")]
            except Exception as e:
                r["warn"].append(f"AI review failed: {e}")
    return rep


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["clips", "thumbs", "assets"])
    ap.add_argument("path")
    ap.add_argument("--platform", choices=list(PLATFORM_LIMITS), default="tiktok")
    ap.add_argument("--min", dest="min_len", type=float, default=10)
    ap.add_argument("--max", dest="max_len", type=float, default=90)
    ap.add_argument("--refs", help="assets: reference images folder for the lookalike check")
    ap.add_argument("--no-ai", action="store_true")
    a = ap.parse_args()
    path = Path(a.path)
    rep = {"clips": qc_clips, "thumbs": qc_thumbs, "assets": qc_assets}[a.kind](path, a)
    sys.exit(rep.save())


if __name__ == "__main__":
    main()
