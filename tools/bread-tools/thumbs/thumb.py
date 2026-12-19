#!/usr/bin/env python3
"""Make YouTube thumbnails from a short brief.

Steps: write concepts (Gemini text, or the brief's own) -> generate a 16:9
background with Gemini (optionally editing the client's face photo in) ->
add big bold text with Pillow -> check readability at phone size -> save a
contact sheet for review.

Brief file (JSON):
{
  "video_title": "I Survived 100 Days in Hardcore",
  "overlay_text": "DAY 100",            # 1-4 words; left out = Gemini suggests
  "niche": "gaming",
  "style": "bright, high contrast, dramatic lighting",
  "face_photo": "client_face.png",      # optional
  "variants": 3,
  "concepts": ["..."]                    # optional, skips concept writing
}

Example: python thumbs/thumb.py brief.json --out output/thumbs
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bread_common import run_qc, FONT_BOLD, gemini_image, gemini_json, have_gemini, slug  # noqa: E402

SIZE = (1280, 720)


def write_concepts(brief: dict) -> list[dict]:
    if brief.get("concepts"):
        return [{"scene": c, "text": brief.get("overlay_text", ""), "text_side": "right"} for c in brief["concepts"]]
    n = brief.get("variants", 3)
    prompt = f"""You design high click-through YouTube thumbnails.
Video title: {brief['video_title']}
Niche: {brief.get('niche', 'general')}
Style wanted: {brief.get('style', 'bold, high contrast')}
Overlay text (if fixed): {brief.get('overlay_text', 'suggest one')}
A face photo of the creator {'IS' if brief.get('face_photo') else 'is NOT'} provided.

Write {n} clearly different concepts. Each must have one focal subject, a strong emotion or curiosity gap,
simple background, and leave one side empty for text. Do not copy any famous creator's thumbnail
or use trademarked characters or logos.
Return JSON list of objects: scene (image prompt, no text in the image), text (1-4 words, all caps),
text_side ("left" or "right": the empty side)."""
    return gemini_json(prompt)[:n]


def fit_font(draw, text, max_w, max_h, start=200):
    size = start
    while size > 30:
        f = ImageFont.truetype(str(FONT_BOLD), size)
        l, t, r, b = draw.multiline_textbbox((0, 0), text, font=f, spacing=6, stroke_width=size // 12)
        if r - l <= max_w and b - t <= max_h:
            return f
        size -= 6
    return ImageFont.truetype(str(FONT_BOLD), 30)


def add_text(img: Image.Image, text: str, side: str = "right", color=(255, 230, 0), valign: str = "center") -> Image.Image:
    img = img.convert("RGB").resize(SIZE, Image.LANCZOS)
    if not text:
        return img
    words = text.upper().split()
    d = ImageDraw.Draw(img)
    box_w, box_h = int(SIZE[0] * 0.46), int(SIZE[1] * 0.55)
    # try every 1- or 2-line split and keep the one that allows the biggest type (reads at 120px)
    options = [" ".join(words)] + [" ".join(words[:k]) + "\n" + " ".join(words[k:]) for k in range(1, len(words))
                                     if len(" ".join(words[k:])) > 2 and len(" ".join(words[:k])) > 1]  # no orphan "IT" or "I"
    txt, f = max(((o, fit_font(d, o, box_w, box_h)) for o in options), key=lambda x: x[1].size)
    l, t, r, b = d.multiline_textbbox((0, 0), txt, font=f, spacing=6, stroke_width=f.size // 12)
    x = 50 if side == "left" else SIZE[0] - (r - l) - 50
    y = (SIZE[1] - (b - t)) // 2 - t
    if valign == "bottom":  # keep faces at the top clear
        y = SIZE[1] - (b - t) - 70 - t
    # soft dark glow behind the text for contrast on busy backgrounds
    glow = Image.new("L", SIZE, 0)
    ImageDraw.Draw(glow).multiline_text((x, y), txt, font=f, fill=200, spacing=6, stroke_width=f.size // 6)
    glow = glow.filter(ImageFilter.GaussianBlur(18))
    img.paste(Image.new("RGB", SIZE, (0, 0, 0)), (0, 0), glow)
    d = ImageDraw.Draw(img)
    d.multiline_text((x, y), txt, font=f, fill=color, spacing=6, stroke_width=f.size // 12,
                     stroke_fill=(0, 0, 0), align="left" if side == "left" else "right")
    return img


def add_labels(img: Image.Image, labels: list, color=(255, 230, 0)) -> Image.Image:
    """Place short labels at relative spots, e.g. prices on two products in a versus shot.
    labels: [[text, x_frac, y_frac, height_frac], ...] (x,y = centre)."""
    img = img.convert("RGB").resize(SIZE, Image.LANCZOS)
    d = ImageDraw.Draw(img)
    for text, xf, yf, hf in labels:
        f = ImageFont.truetype(str(FONT_BOLD), max(20, int(SIZE[1] * hf)))
        l, t, r, b = d.textbbox((0, 0), text, font=f, stroke_width=f.size // 12)
        x, y = int(SIZE[0] * xf - (r - l) / 2 - l), int(SIZE[1] * yf - (b - t) / 2 - t)
        d.text((x, y), text, font=f, fill=color, stroke_width=f.size // 12, stroke_fill=(0, 0, 0))
    return img


def qa(img: Image.Image, text: str) -> dict:
    """Checks that matter on a phone: few words, contrast, not washed out."""
    small = img.resize((168, 94), Image.LANCZOS)
    stat = ImageStat.Stat(small.convert("L"))
    contrast = stat.stddev[0]
    sat = ImageStat.Stat(small.convert("HSV")).mean[1]
    issues = []
    if len(text.split()) > 4:
        issues.append("more than 4 words of text")
    if contrast < 45:
        issues.append(f"low contrast ({contrast:.0f}, want 45+)")
    if sat < 70:
        issues.append(f"dull colors (saturation {sat:.0f}, want 70+)")
    return {"contrast": round(contrast), "saturation": round(sat), "pass": not issues, "issues": issues}


def contact_sheet(paths: list[Path], out: Path):
    tiles = [Image.open(p).resize((640, 360)) for p in paths]
    small = [Image.open(p).resize((168, 94)) for p in paths]
    sheet = Image.new("RGB", (640 + 40 + 168, max(1, len(tiles)) * 380), (24, 24, 24))
    for i, (t, s) in enumerate(zip(tiles, small)):
        sheet.paste(t, (0, i * 380))
        sheet.paste(s, (680, i * 380 + 133))  # how it looks in search results on a phone
    sheet.save(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("brief", help="brief JSON file")
    ap.add_argument("--out", default="output/thumbs")
    ap.add_argument("--background", help="use this image instead of generating one (testing / manual art)")
    a = ap.parse_args()

    brief = json.loads(Path(a.brief).read_text())
    out = Path(a.out) / slug(brief["video_title"])
    out.mkdir(parents=True, exist_ok=True)
    face = Path(a.brief).parent / brief["face_photo"] if brief.get("face_photo") else None

    if a.background:
        concepts = [{"scene": "provided background", "text": brief.get("overlay_text", ""), "text_side": "right"}]
    else:
        if not have_gemini():
            sys.exit("Set GEMINI_API_KEY first (see README).")
        concepts = write_concepts(brief)

    report, finals = [], []
    for i, c in enumerate(concepts, 1):
        raw = out / f"v{i}-background.png"
        if a.background:
            Image.open(a.background).save(raw)
        else:
            prompt = (f"YouTube thumbnail background, 16:9. {c['scene']}. Style: {brief.get('style', 'bold, vivid')}. "
                      f"Keep the {c.get('text_side', 'right')} third of the frame simple and uncluttered for a title. "
                      "Absolutely no text, letters, logos or watermarks in the image. "
                      "People and animals must look like a real, unedited photo: real skin and fur texture, natural "
                      "light, normal proportions, no 3D-render, cartoon or glossy plastic look.")
            if face:
                prompt = ("Use the person in the attached photo as the main subject, keep their face recognisable "
                          "with an expressive, exaggerated emotion. " + prompt)
            print(f"Generating variant {i}...")
            raw = gemini_image(prompt, raw, aspect_ratio="16:9", inputs=[face] if face else None)
        text = brief.get("overlay_text") or c.get("text", "")
        final = add_text(Image.open(raw), text, c.get("text_side", "right"))
        fp = out / f"v{i}.jpg"
        final.save(fp, quality=92)
        finals.append(fp)
        report.append({"file": str(fp), "concept": c, "qa": qa(final, text)})

    contact_sheet(finals, out / "review-sheet.jpg")
    (out / "report.json").write_text(json.dumps(report, indent=2))
    for r in report:
        print(f"{Path(r['file']).name}: {'PASS' if r['qa']['pass'] else 'CHECK: ' + '; '.join(r['qa']['issues'])}")
    print(f"Review sheet: {out / 'review-sheet.jpg'}")
    sys.exit(run_qc("thumbs", out))


if __name__ == "__main__":
    main()
