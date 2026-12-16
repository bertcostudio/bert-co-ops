"""Draws slides, pins and vertical videos with Pillow + ffmpeg. No AI calls, no cost.

Safe zone: TikTok/Reels cover roughly the top 150 px, the bottom 380 px and the right 140 px with buttons and
captions, so all text stays inside SAFE.
"""
from __future__ import annotations

import io
import random
import shutil
import subprocess
import tempfile
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
FONTS = HERE / "fonts"
ASSETS = HERE / "assets"

W, H = 1080, 1920
PIN_W, PIN_H = 1000, 1500
SAFE = (80, 170, 930, 1520)  # left, top, right, bottom

BRANDS = {
    "bc": {"bg": (251, 246, 234), "ink": (75, 26, 107), "accent": (242, 168, 29), "badge": "bc-badge.png",
           "name": "Bert & Connie's"},
    "bertco": {"bg": (75, 26, 107), "ink": (251, 246, 234), "accent": (242, 168, 29), "badge": "bertco-badge.png",
               "name": "Bert Co."},
}


def font(size: int, kind: str = "serif") -> ImageFont.FreeTypeFont:
    if kind == "bold":
        return ImageFont.truetype(str(FONTS / "Anton-Regular.ttf"), size)
    f = ImageFont.truetype(str(FONTS / "Fraunces.ttf"), size)
    try:
        f.set_variation_by_axes([72, 800, 50, 1])  # opsz, wght, SOFT, WONK
    except Exception:
        pass
    return f


def wrap(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str]:
    words, out, line = text.split(), [], ""
    for w in words:
        test = f"{line} {w}".strip()
        if draw.textlength(test, font=f) <= width or not line:
            line = test
        else:
            out.append(line)
            line = w
    if line:
        out.append(line)
    return out


def fit_text(draw, text: str, box_w: int, box_h: int, start: int, kind: str = "serif", min_size: int = 40):
    """Largest font size (stepping down) whose wrapped text fits the box. Returns (font, lines, line_height)."""
    size = start
    while True:
        f = font(size, kind)
        lines = wrap(draw, text, f, box_w)
        lh = int(size * 1.15)
        if (len(lines) * lh <= box_h and all(draw.textlength(l, font=f) <= box_w for l in lines)) or size <= min_size:
            return f, lines, lh
        size -= 4


def draw_text_block(img: Image.Image, text: str, box: tuple[int, int, int, int], color, stroke=None,
                    start: int = 120, kind: str = "serif", align: str = "center") -> int:
    """Draws wrapped text centered in box (l, t, r, b). Returns the y below the last line."""
    d = ImageDraw.Draw(img)
    l, t, r, b = box
    f, lines, lh = fit_text(d, text, r - l, b - t, start, kind)
    y = t + max(0, ((b - t) - len(lines) * lh) // 2)
    for line in lines:
        tw = d.textlength(line, font=f)
        x = l + ((r - l) - tw) / 2 if align == "center" else l
        kw = {"stroke_width": max(3, f.size // 14), "stroke_fill": stroke} if stroke else {}
        d.text((x, y), line, font=f, fill=color, **kw)
        y += lh
    return y


def sprinkle(img: Image.Image, color, n: int = 26, seed: int = 0) -> None:
    """Small four-point stars in the background, like the logo's hat."""
    rnd = random.Random(seed)
    d = ImageDraw.Draw(img)
    for _ in range(n):
        x, y, s = rnd.randint(0, img.width), rnd.randint(0, img.height), rnd.randint(6, 16)
        d.polygon([(x, y - s), (x + s * 0.28, y - s * 0.28), (x + s, y), (x + s * 0.28, y + s * 0.28),
                   (x, y + s), (x - s * 0.28, y + s * 0.28), (x - s, y), (x - s * 0.28, y - s * 0.28)],
                  fill=color + (90,) if len(color) == 3 else color)


def background(brand: str, size=(W, H), seed: int = 0) -> Image.Image:
    b = BRANDS[brand]
    img = Image.new("RGBA", size, b["bg"] + (255,))
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    sprinkle(layer, b["accent"], n=int(size[0] * size[1] / 80000), seed=seed)
    return Image.alpha_composite(img, layer)


def badge(brand: str, px: int) -> Image.Image:
    im = Image.open(ASSETS / BRANDS[brand]["badge"]).convert("RGBA")
    return im.resize((px, px), Image.LANCZOS)


def load_image(src: str | Path) -> Image.Image:
    if isinstance(src, Path) or not str(src).startswith("http"):
        return Image.open(src).convert("RGBA")
    r = requests.get(str(src), timeout=60)
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content)).convert("RGBA")


def card(img: Image.Image, size: int, radius: int = 48, border=None) -> Image.Image:
    """Square rounded card with a soft shadow, product centered on white."""
    inner = Image.new("RGBA", (size, size), (255, 255, 255, 255))
    p = ImageOps.contain(img, (size - 40, size - 40), Image.LANCZOS)
    inner.alpha_composite(p, ((size - p.width) // 2, (size - p.height) // 2))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size, size), radius, fill=255)
    out = Image.new("RGBA", (size + 60, size + 60), (0, 0, 0, 0))
    shadow = Image.new("RGBA", out.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((30, 42, size + 30, size + 42), radius, fill=(40, 20, 60, 70))
    out = Image.alpha_composite(out, shadow.filter(ImageFilter.GaussianBlur(14)))
    out.paste(inner, (30, 30), mask)
    if border:
        ImageDraw.Draw(out).rounded_rectangle((30, 30, size + 30, size + 30), radius, outline=border, width=8)
    return out


def pill(img: Image.Image, text: str, center_x: int, y: int, fill, ink, size: int = 64) -> None:
    d = ImageDraw.Draw(img)
    f = font(size)
    tw = d.textlength(text, font=f)
    pad = size * 0.6
    d.rounded_rectangle((center_x - tw / 2 - pad, y, center_x + tw / 2 + pad, y + size * 1.55), size, fill=fill)
    d.text((center_x - tw / 2, y + size * 0.18), text, font=f, fill=ink)


# ---------------------------------------------------------------- slides (1080x1920)

def slide_hook(brand: str, hook: str, seed: int = 0, mascot: Path | None = None) -> Image.Image:
    b = BRANDS[brand]
    img = background(brand, seed=seed)
    l, t, r, _ = SAFE
    draw_text_block(img, hook, (l, t + 40, r, t + 640), b["ink"], start=132)
    if mascot is not None:
        m = ImageOps.contain(load_image(mascot), (860, 860), Image.LANCZOS)
        img.alpha_composite(card(m, 820), ((W - 880) // 2, 800))
    else:
        bd = badge(brand, 760)
        img.alpha_composite(bd, ((W - 760) // 2, 780))
    return img


def slide_product(brand: str, image, top_text: str, price: str | None = None, seed: int = 0,
                  label: str | None = None) -> Image.Image:
    b = BRANDS[brand]
    img = background(brand, seed=seed)
    l, t, r, _ = SAFE
    draw_text_block(img, top_text, (l, t, r, t + 330), b["ink"], start=96)
    c = card(load_image(image), 860, border=b["accent"] if label else None)
    img.alpha_composite(c, ((W - c.width) // 2, 520))
    if label:
        pill(img, label, W // 2, 470, b["ink"], b["accent"], size=80)
    if price:
        pill(img, price, W // 2, 1420, b["accent"], b["ink"], size=60)
    return img


def slide_versus(brand: str, a, b_img, hook: str, seed: int = 0) -> Image.Image:
    br = BRANDS[brand]
    img = background(brand, seed=seed)
    l, t, r, _ = SAFE
    draw_text_block(img, hook, (l, t, r, t + 260), br["ink"], start=96)
    for i, (src, lab) in enumerate(((a, "A"), (b_img, "B"))):
        c = card(load_image(src), 470, border=br["accent"])
        x = 5 if i == 0 else W - c.width - 5
        img.alpha_composite(c, (x, 640))
        pill(img, lab, x + c.width // 2, 640 + c.height + 10, br["ink"], br["accent"], size=80)
    d = ImageDraw.Draw(img)
    f = font(90)
    d.text((W / 2 - d.textlength("vs", font=f) / 2, 1230), "vs", font=f, fill=br["accent"])
    return img


def slide_end(brand: str, line: str, site_label: str, seed: int = 0) -> Image.Image:
    b = BRANDS[brand]
    img = background(brand, seed=seed)
    bd = badge(brand, 640)
    img.alpha_composite(bd, ((W - 640) // 2, 260))
    y = draw_text_block(img, site_label, (SAFE[0], 960, SAFE[2], 1120), b["ink"], start=84)
    draw_text_block(img, line, (SAFE[0], y + 10, SAFE[2], y + 170), b["ink"], start=60)
    pill(img, "link in bio", W // 2, y + 210, b["accent"], b["ink"], size=56)
    return img


def slide_tip(brand: str, hook: str, points: list[str], seed: int = 0) -> list[Image.Image]:
    """Bert Co. style: hook slide, one slide per point."""
    b = BRANDS[brand]
    slides = []
    first = background(brand, seed=seed)
    draw_text_block(first, hook, (SAFE[0], SAFE[1] + 40, SAFE[2], SAFE[1] + 760), b["ink"], start=128)
    bd = badge(brand, 560)
    first.alpha_composite(bd, ((W - 560) // 2, 960))
    slides.append(first)
    for i, p in enumerate(points, 1):
        s = background(brand, seed=seed + i)
        pill(s, f"{i}", W // 2, SAFE[1] + 120, b["accent"], BRANDS[brand]["bg"] if brand == "bc" else (75, 26, 107),
             size=110)
        draw_text_block(s, p, (SAFE[0], SAFE[1] + 420, SAFE[2], SAFE[3] - 120), b["ink"], start=112)
        slides.append(s)
    return slides


# ---------------------------------------------------------------- pins (1000x1500)

def pin(brand: str, image, title: str, site_label: str, seed: int = 0) -> Image.Image:
    b = BRANDS[brand]
    img = background(brand, (PIN_W, PIN_H), seed=seed)
    c = card(load_image(image), 880)
    img.alpha_composite(c, ((PIN_W - c.width) // 2, 40))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 1000, PIN_W, PIN_H), fill=b["ink"])
    draw_text_block(img, title, (60, 1040, PIN_W - 60, 1330), b["accent"], start=84)
    bd = badge(brand, 120)
    img.alpha_composite(bd, (60, 1355))
    f = font(46)
    d.text((200, 1392), site_label, font=f, fill=b["bg"])
    return img


# ---------------------------------------------------------------- video

def save_png(img: Image.Image, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, "PNG", optimize=True)
    return path


def video(slides: list[Image.Image], durations: list[float], out: Path, music_dir: Path | None = None,
          fps: int = 30) -> Path:
    """Slides -> 1080x1920 H.264 MP4 with a gentle push-in on each slide and hard cuts (native TikTok feel).
    Adds a music bed from music_dir if any file is there (use only tracks licensed for commercial use),
    otherwise a silent track so every platform accepts the file."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is not installed")
    out.parent.mkdir(parents=True, exist_ok=True)
    total = sum(durations)
    with tempfile.TemporaryDirectory() as tmp:
        args = ["ffmpeg", "-y", "-loglevel", "error"]
        parts = []
        for i, (s, d) in enumerate(zip(slides, durations)):
            p = Path(tmp) / f"s{i}.png"
            s.convert("RGB").save(p)
            args += ["-i", str(p)]  # one frame in; zoompan emits exactly d frames
            frames = int(d * fps)
            parts.append(f"[{i}:v]scale=1620:2880,zoompan=z='min(zoom+0.0007,1.07)':x='iw/2-(iw/zoom/2)':"
                         f"y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={fps},setsar=1,format=yuv420p[v{i}]")
        n = len(slides)
        tracks = sorted(music_dir.glob("*.mp3")) + sorted(music_dir.glob("*.m4a")) if music_dir and music_dir.exists() else []
        if tracks:
            args += ["-i", str(random.choice(tracks))]
            audio = (f"[{n}:a]atrim=0:{total},afade=t=in:d=0.4,afade=t=out:st={max(0, total - 1.2)}:d=1.2,"
                     f"volume=0.8[a]")
        else:
            args += ["-f", "lavfi", "-t", f"{total}", "-i", "anullsrc=r=44100:cl=stereo"]
            audio = f"[{n}:a]anull[a]"
        concat = "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]"
        args += ["-filter_complex", ";".join(parts + [concat, audio]), "-map", "[v]", "-map", "[a]",
                 "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-t", f"{total}", str(out)]
        r = subprocess.run(args, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {r.stderr[-800:]}")
    return out
