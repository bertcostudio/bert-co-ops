#!/usr/bin/env python3
"""Build a sellable game asset pack with Gemini.

Steps: item list (from the spec, or Gemini writes it) -> generate each item on
a flat magenta background -> cut the background out (chroma key, or rembg with
--rembg) -> trim, pad, export at several sizes (pixel-art mode downsamples and
reduces the palette) -> flag style outliers -> sprite sheet, store preview,
license, readme with the AI disclosure -> zip.

Spec file (JSON):
{
  "name": "Fantasy RPG Item Icons Vol 1",
  "style": "hand-painted fantasy RPG icon, thick dark outline, soft top-left lighting, rich saturated colors",
  "theme": "weapons, potions, armor and loot for a fantasy RPG",
  "count": 40,                 # used when "items" is missing
  "items": ["iron sword", ...],   # optional
  "sizes": [64, 128, 256],
  "pixel_art": false,
  "palette_colors": 32          # pixel-art only
}

Example: python assets/pack.py examples/asset-spec.json --out output/packs
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bread_common import run_qc, BRAND, FONT_BOLD, gemini_image, gemini_json, have_gemini, slug  # noqa: E402

KEY = (255, 0, 255)


def item_list(spec: dict) -> list[str]:
    if spec.get("items"):
        return spec["items"]
    n = spec.get("count", 30)
    return gemini_json(
        f"List {n} distinct, commonly needed game assets for this pack: {spec['theme']}. "
        "Generic fantasy/sci-fi archetypes only, no characters or items from existing games or franchises. "
        "Return a JSON list of short strings (2-5 words each)."
    )[:n]


def chroma_key(img: Image.Image, tol: int = 90) -> Image.Image:
    a = np.asarray(img.convert("RGB")).astype(np.int32)
    # sample the actual background colour from the corners
    corners = np.concatenate([a[:8, :8].reshape(-1, 3), a[:8, -8:].reshape(-1, 3),
                              a[-8:, :8].reshape(-1, 3), a[-8:, -8:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)
    dist = np.sqrt(((a - bg) ** 2).sum(axis=2))
    alpha = np.clip((dist - tol * 0.6) / (tol * 0.4) * 255, 0, 255).astype(np.uint8)
    # remove background-colour spill in a band around the cut-out edge (keeps real purples inside)
    from PIL import ImageFilter
    hard = Image.fromarray((alpha > 128).astype(np.uint8) * 255)
    band = np.asarray(hard.filter(ImageFilter.MinFilter(9))) < 128  # pixels within ~4px of the edge
    rgb = a.astype(np.float64)
    bgn = bg / max(bg.max(), 1)
    # amount of background colour mixed into each pixel: how much the "background channels" exceed the others
    hi, lo = bgn > 0.5, bgn <= 0.5
    if hi.any() and lo.any():
        excess = rgb[..., hi].min(axis=-1) - rgb[..., lo].max(axis=-1)
        fix = band & (excess > 0)
        for ch in np.where(hi)[0]:
            rgb[..., ch][fix] -= excess[fix]
        # semi-transparent edge pixels: fade more when they were mostly background
        alpha = np.where(fix, np.clip(alpha.astype(np.float64) - excess * 0.8, 0, 255), alpha).astype(np.uint8)
    out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha])
    return Image.fromarray(out, "RGBA")


def cut_out(img: Image.Image, use_rembg: bool) -> Image.Image:
    if use_rembg:
        from rembg import remove
        return remove(img).convert("RGBA")
    return chroma_key(img)


def trim_square(img: Image.Image, pad: float = 0.06) -> Image.Image:
    bbox = img.getchannel("A").point(lambda v: 255 if v > 20 else 0).getbbox()
    if bbox:
        img = img.crop(bbox)
    side = int(max(img.size) * (1 + 2 * pad))
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(img, ((side - img.width) // 2, (side - img.height) // 2), img)
    return canvas


def pixelate(img: Image.Image, size: int, colors: int) -> Image.Image:
    small = img.resize((size, size), Image.BOX)
    a = small.getchannel("A").point(lambda v: 255 if v > 127 else 0)
    rgb = small.convert("RGB").quantize(colors=colors, method=Image.MEDIANCUT, dither=Image.NONE).convert("RGB")
    rgb.putalpha(a)
    return rgb


def style_outliers(imgs: dict[str, Image.Image], z: float = 2.2) -> list[str]:
    """Flag items whose colour/brightness/fill differ a lot from the rest of the pack."""
    feats, names = [], []
    for name, im in imgs.items():
        arr = np.asarray(im.resize((64, 64)).convert("RGBA")).astype(float)
        m = arr[..., 3] > 128
        if m.sum() < 20:
            feats.append([0, 0, 0, 0]); names.append(name); continue
        px = arr[m][:, :3]
        hsv = np.asarray(Image.fromarray(px.astype(np.uint8).reshape(-1, 1, 3)).convert("HSV")).reshape(-1, 3)
        feats.append([hsv[:, 1].mean(), hsv[:, 2].mean(), px.std(), m.mean() * 255])
        names.append(name)
    f = np.array(feats)
    if len(f) < 5:
        return []
    zs = np.abs((f - f.mean(0)) / (f.std(0) + 1e-6))
    return [n for n, row in zip(names, zs) if row.max() > z]


def sheet(imgs: list[Image.Image], cell: int, cols: int = 8) -> Image.Image:
    rows = (len(imgs) + cols - 1) // cols
    s = Image.new("RGBA", (cols * cell, rows * cell), (0, 0, 0, 0))
    for i, im in enumerate(imgs):
        s.paste(im.resize((cell, cell), Image.NEAREST), ((i % cols) * cell, (i // cols) * cell))
    return s


def preview(imgs: list[Image.Image], title: str, out: Path):
    W, H = 1280, 720  # itch.io cover is 630x500; this works for store pages and social posts
    bg = Image.new("RGB", (W, H), (28, 30, 38))
    d = ImageDraw.Draw(bg)
    f = ImageFont.truetype(str(FONT_BOLD), 58)
    d.text((40, 24), title.upper(), font=f, fill=(255, 255, 255))
    d.text((40, 96), f"{len(imgs)} ASSETS  •  TRANSPARENT PNG  •  BY {BRAND.upper()}", font=ImageFont.truetype(str(FONT_BOLD), 28),
            fill=(255, 200, 60))
    cols, cell, gap = 10, 108, 12
    shown = imgs[:30]
    for i, im in enumerate(shown):
        x, y = 40 + (i % cols) * (cell + gap), 160 + (i // cols) * (cell + gap)
        d.rounded_rectangle((x, y, x + cell, y + cell), 12, fill=(44, 47, 60))
        t = im.resize((cell - 12, cell - 12), Image.NEAREST if im.width <= 64 else Image.LANCZOS)
        bg.paste(t, (x + 6, y + 6), t)
    bg.save(out, quality=92)


LICENSE = """{name} by {brand} - License

You may use these assets in unlimited personal and commercial projects
(games, apps, videos, prototypes), modified or unmodified.
Credit is appreciated but not required.

You may NOT resell, redistribute or share these assets on their own or as part
of another asset pack, even if modified.
"""

README = """{name}
by {brand}

{count} game assets as transparent PNG files, in sizes {sizes}px.
Also included: sprite sheets (8 columns) for each size.

AI disclosure: these assets were created with generative AI (Google Gemini)
and then cleaned up, cut out, resized and checked by hand.
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec")
    ap.add_argument("--out", default="output/packs")
    ap.add_argument("--rembg", action="store_true", help="use the rembg model instead of chroma key")
    ap.add_argument("--raw-dir", help="skip generation and use images already in this folder (one PNG per item)")
    ap.add_argument("--sheets", nargs="+", help="skip generation: split these grid sheets (e.g. made in the Gemini app) into items")
    ap.add_argument("--grid", type=int, default=4, help="cells per row/column in --sheets (default 4)")
    ap.add_argument("--names", nargs="*", help="item names for --sheets cells, in reading order")
    a = ap.parse_args()

    spec = json.loads(Path(a.spec).read_text())
    root = Path(a.out) / slug(spec["name"])
    raw_dir = root / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    if a.sheets:
        raws, k = [], 0
        for sh in a.sheets:
            im = Image.open(sh).convert("RGB")
            cw, ch = im.width / a.grid, im.height / a.grid
            for r in range(a.grid):
                for c in range(a.grid):
                    k += 1
                    name = slug(a.names[k - 1]) if a.names and k <= len(a.names) else f"item-{k}"
                    p = raw_dir / f"{k:03d}-{name}.png"
                    im.crop((round(c * cw), round(r * ch), round((c + 1) * cw), round((r + 1) * ch))).save(p)
                    raws.append(p)
    elif a.raw_dir:
        raws = sorted(Path(a.raw_dir).glob("*.png"))
    else:
        if not have_gemini():
            sys.exit("Set GEMINI_API_KEY first (see README).")
        items = item_list(spec)
        (root / "items.json").write_text(json.dumps(items, indent=2))
        raws = []
        for i, it in enumerate(items, 1):
            p = raw_dir / f"{i:03d}-{slug(it)}.png"
            if not p.exists():
                print(f"[{i}/{len(items)}] {it}")
                prompt = (f"A single game asset: {it}. Style: {spec['style']}. "
                          "One object only, centered, fully inside the frame, facing the viewer at a 3/4 angle. "
                          "Solid flat pure magenta (#FF00FF) background, no shadow on the background, "
                          "no text, no border, no watermark.")
                try:
                    gemini_image(prompt, p, aspect_ratio="1:1")
                except Exception as e:  # keep going; one failure shouldn't kill the pack
                    print(f"  skipped: {e}")
                    continue
            raws.append(p)

    clean: dict[str, Image.Image] = {}
    for p in raws:
        clean[p.stem] = trim_square(cut_out(Image.open(p).convert("RGB"), a.rembg))

    flagged = style_outliers(clean)
    if flagged:
        print("Style outliers to look at (regenerate or drop):", ", ".join(flagged))

    pack = root / "pack"
    if pack.exists():
        shutil.rmtree(pack)
    sizes = spec.get("sizes", [64, 128, 256])
    for s in sizes:
        d = pack / f"{s}px"
        d.mkdir(parents=True)
        frames = []
        for name, im in clean.items():
            out = pixelate(im, s, spec.get("palette_colors", 32)) if spec.get("pixel_art") \
                else im.resize((s, s), Image.LANCZOS)
            out.save(d / f"{name.split('-', 1)[-1]}.png")
            frames.append(out)
        sheet(frames, s).save(pack / f"spritesheet_{s}px.png")

    big = [pixelate(im, 32, spec.get("palette_colors", 32)) if spec.get("pixel_art") else im
           for im in clean.values()]
    preview(big, spec["name"], root / "preview.jpg")
    (pack / "LICENSE.txt").write_text(LICENSE.format(name=spec["name"], brand=BRAND))
    (pack / "README.txt").write_text(README.format(name=spec["name"], brand=BRAND, count=len(clean),
                                                   sizes=", ".join(map(str, sizes))))
    zip_path = shutil.make_archive(str(root / slug(spec["name"])), "zip", pack)
    (root / "qa.json").write_text(json.dumps({"items": len(clean), "style_outliers": flagged}, indent=2))
    print(f"\nPack: {zip_path}\nPreview: {root / 'preview.jpg'}\nNext: run qa/lookalike.py on {pack / str(max(sizes)) }px")
    sys.exit(run_qc("assets", root))


if __name__ == "__main__":
    main()
