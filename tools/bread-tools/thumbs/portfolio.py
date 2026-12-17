#!/usr/bin/env python3
"""Make the 10 Bert Co. portfolio thumbnails (queue task T001).

Original made-up videos across popular small-creator niches; no real people, brands or characters.
Gemini makes each background (charged to data/spend.jsonl against the monthly cap in config.yaml),
thumb.py adds the text, qa/qc.py checks it, and a portfolio grid is built for the Fiverr gig gallery.

Run from the repo root: python tools/bread-tools/thumbs/portfolio.py --out assets/thumbnails/portfolio
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import yaml
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from bread_common import FONT_BOLD, gemini_image, slug  # noqa: E402
from thumb import add_labels, add_text  # noqa: E402

COST = 0.034


def month_spend(spend: Path) -> float:
    m = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
    if not spend.exists():
        return 0.0
    return sum(json.loads(l)["usd"] for l in spend.read_text().splitlines()
               if l.strip() and json.loads(l).get("service") == "gemini" and json.loads(l).get("month") == m)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="assets/thumbnails/portfolio")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--spend", default="data/spend.jsonl")
    ap.add_argument("--raw-dir", help="use backgrounds already made (01.png..10.png), e.g. from the free Gemini app; no API spend")
    a = ap.parse_args()

    cfg = yaml.safe_load(Path(a.config).read_text())
    phase = cfg.get("phase", "phase0") if isinstance(cfg.get("phase"), str) else "phase0"
    caps = cfg.get("phases", cfg.get("caps", {}))
    cap = 5.0
    for k, v in (caps or {}).items():
        if k == phase and isinstance(v, dict):
            cap = float(v.get("gemini_usd_per_month", cap))
    briefs = json.loads((HERE / "portfolio.json").read_text())
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    spend = Path(a.spend)
    made = []
    for i, b in enumerate(briefs, 1):
        name = f"{i:02d}-{slug(b['video_title'], 30)}"
        final = out / f"{name}.jpg"
        if final.exists():
            made.append((final, b)); continue
        if a.raw_dir:
            raw = Path(a.raw_dir) / f"{i:02d}.png"
            if not raw.exists():
                print(f"missing {raw}"); continue
            src = Image.open(raw)
            img = add_labels(src, b["labels"]) if b.get("labels") else \
                add_text(src, b["overlay_text"], b["text_side"], valign=b.get("text_valign", "center"))
            img.save(final, quality=90, optimize=True)
            made.append((final, b)); continue
        used = month_spend(spend)
        if used + COST > cap:
            print(f"Stopping: Gemini spend ${used:.2f} would pass the ${cap:.2f} monthly cap."); break
        prompt = (f"YouTube thumbnail background, 16:9, for a {b['niche']} video. {b['scene']}. "
                  f"Bold, vivid, high contrast, one clear focal subject on the left two thirds. "
                  f"Keep the {b['text_side']} third simple and uncluttered for a big title. "
                  "Absolutely no text, letters, numbers, logos, brand names or watermarks anywhere in the image. "
                  "No real people or recognizable characters. "
                  "If a person or animal is in shot it must look like a real, unedited photo: real skin texture, "
                  "natural fur, normal proportions, natural light, no 3D-render or cartoon look, no glossy plastic finish.")
        print(f"[{i}/{len(briefs)}] {b['video_title']}")
        raw = gemini_image(prompt, out / "_raw" / name, aspect_ratio="16:9")
        with spend.open("a") as f:
            f.write(json.dumps({"month": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m"), "service": "gemini",
                                "kind": "thumbnail_portfolio", "usd": COST, "at": dt.datetime.now(dt.timezone.utc).isoformat()}) + "\n")
        img = add_text(Image.open(raw), b["overlay_text"], b["text_side"], valign=b.get("text_valign", "center"))
        img.save(final, quality=90, optimize=True)
        made.append((final, b))

    # report.json in the format qa/qc.py reads (overlay text per file)
    (out / "report.json").write_text(json.dumps(
        [{"file": str(p), "concept": {"text": b["overlay_text"] or " ".join(l[0] for l in b.get("labels", [])), "scene": b["scene"]}, "title": b["video_title"],
          "niche": b["niche"]} for p, b in made], indent=2))
    # gallery grid for the Fiverr gig (1280x769 style, 2 columns x 5 rows, captions under each)
    if made:
        tw, th, pad, cap_h = 620, 349, 20, 34
        rows = (len(made) + 1) // 2
        grid = Image.new("RGB", (2 * tw + 3 * pad, rows * (th + cap_h + pad) + pad), (22, 18, 34))
        d = ImageDraw.Draw(grid)
        f = ImageFont.truetype(str(FONT_BOLD), 22)
        for k, (p, b) in enumerate(made):
            x, y = pad + (k % 2) * (tw + pad), pad + (k // 2) * (th + cap_h + pad)
            grid.paste(Image.open(p).resize((tw, th)), (x, y))
            d.text((x, y + th + 6), f"{b.get('type', b['niche']).upper()}  •  {b['video_title']}", font=f, fill=(230, 220, 250))
        grid.save(out / "portfolio-grid.jpg", quality=88)
    # rename for qc.py, which looks for v*.jpg
    rc = subprocess.run([sys.executable, str(HERE.parent / "qa" / "qc.py"), "thumbs", str(out), "--no-ai"]).returncode
    print(f"Gemini spend this month: ${month_spend(spend):.2f} of ${cap:.2f}")
    sys.exit(0 if rc in (0, 2) else 1)


if __name__ == "__main__":
    main()
