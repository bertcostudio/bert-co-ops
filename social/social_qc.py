"""QC agent for social posts. Every video or pin is checked here before it goes to Buffer.

Costs $0: ffprobe + Pillow + plain rules. A post with any error is held (logged, not sent);
warnings are logged and the post still goes out.

  python social/social_qc.py output/social/20261216/tiktok-1216-1830.mp4 --service tiktok --text "caption"
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

# Platform limits (Dec 2026). Kept a little under the hard limits.
LIMITS = {
    "tiktok":    {"caption": 2200, "tags": 8,  "min_s": 3, "max_s": 60},
    "instagram": {"caption": 2200, "tags": 10, "min_s": 3, "max_s": 90},
    "youtube":   {"caption": 5000, "tags": 8,  "min_s": 3, "max_s": 60},
    "pinterest": {"caption": 500,  "tags": 6,  "title": 100},
}
VIDEO_SIZE = (1080, 1920)
PIN_SIZE = (1000, 1500)
MAX_BYTES = 250 * 1024 * 1024

# Words that get shops flagged or make claims we can't back. Brands = trademark risk.
BANNED = [
    "disney", "marvel", "pixar", "star wars", "pokemon", "pokémon", "nintendo", "harry potter", "hogwarts",
    "nfl", "nba", "mlb", "nike", "adidas", "sesame street", "taylor swift", "barbie", "lego", "hello kitty",
    "official merch", "licensed", "guaranteed", "100% free", "free shipping", "cure", "miracle",
    "follow for follow", "f4f", "like4like", "giveaway",
]
JUNK = ["{", "}", "None", "nan", "undefined", "lorem", "TODO", "[object"]
OK_DOMAINS = ("bertandconnies.com", "myshopify.com", "fiverr.com")


def _probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format",
                          str(path)], capture_output=True, text=True)
    if out.returncode:
        raise ValueError(out.stderr.strip()[:200] or "ffprobe failed")
    return json.loads(out.stdout)


def _blank(img) -> bool:
    """True if a frame is almost one flat colour (render failed)."""
    from PIL import ImageStat
    stat = ImageStat.Stat(img.convert("L").resize((90, 160)))
    return stat.stddev[0] < 6


def _frames(path: Path, duration: float, n: int = 3):
    from PIL import Image
    import io
    for i in range(n):
        t = duration * (i + 0.5) / n
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                            "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True)
        if r.returncode or not r.stdout:
            yield None
        else:
            yield Image.open(io.BytesIO(r.stdout))


def check_video(path: Path, service: str, errors: list, warnings: list) -> None:
    lim = LIMITS.get(service, LIMITS["tiktok"])
    try:
        info = _probe(path)
    except ValueError as e:
        errors.append(f"video unreadable: {e}")
        return
    v = [s for s in info["streams"] if s.get("codec_type") == "video"]
    a = [s for s in info["streams"] if s.get("codec_type") == "audio"]
    if not v:
        errors.append("no video stream")
        return
    w, h = int(v[0]["width"]), int(v[0]["height"])
    if (w, h) != VIDEO_SIZE:
        errors.append(f"size {w}x{h}, want {VIDEO_SIZE[0]}x{VIDEO_SIZE[1]}")
    dur = float(info["format"].get("duration") or 0)
    if not lim["min_s"] <= dur <= lim["max_s"]:
        errors.append(f"length {dur:.1f}s outside {lim['min_s']}-{lim['max_s']}s")
    if v[0].get("codec_name") != "h264":
        errors.append(f"codec {v[0].get('codec_name')}, want h264")
    if v[0].get("pix_fmt") not in ("yuv420p", "yuvj420p"):
        warnings.append(f"pixel format {v[0].get('pix_fmt')}")
    if not a:
        errors.append("no audio track")
    else:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True)
        m = re.search(r"mean_volume: (-?[0-9.]+) dB", r.stderr)
        if m and float(m.group(1)) < -45:
            errors.append("no music (audio is silent)")
    if path.stat().st_size > MAX_BYTES:
        errors.append("file over 250 MB")
    for i, frame in enumerate(_frames(path, dur)):
        if frame is None:
            errors.append(f"frame {i + 1} could not be read")
        elif _blank(frame):
            errors.append(f"frame {i + 1} is blank")


def check_pin(path: Path, errors: list, warnings: list) -> None:
    from PIL import Image
    try:
        img = Image.open(path)
        img.load()
    except Exception as e:  # noqa: BLE001
        errors.append(f"image unreadable: {e}")
        return
    if img.size != PIN_SIZE:
        errors.append(f"size {img.size[0]}x{img.size[1]}, want {PIN_SIZE[0]}x{PIN_SIZE[1]}")
    if _blank(img):
        errors.append("image is blank")
    if path.stat().st_size > 20 * 1024 * 1024:
        errors.append("image over 20 MB")


def check_text(text: str, service: str, errors: list, warnings: list, title: str = "") -> None:
    lim = LIMITS.get(service, LIMITS["tiktok"])
    t = (text or "").strip()
    if len(t) < 15:
        errors.append("caption missing or too short")
    if len(t) > lim["caption"]:
        errors.append(f"caption {len(t)} chars, max {lim['caption']}")
    if "title" in lim:
        if not title.strip():
            errors.append("pin title missing")
        elif len(title) > lim["title"]:
            errors.append(f"pin title {len(title)} chars, max {lim['title']}")
    both = f"{title} {t}"
    for j in JUNK:
        if re.search(rf"(?<!\w){re.escape(j)}(?!\w)" if j.isalpha() else re.escape(j), both):
            errors.append(f"template leftover {j!r}")
    low = both.lower()
    for b in BANNED:
        if re.search(rf"(?<![a-z]){re.escape(b)}(?![a-z])", low):
            errors.append(f"banned word {b!r}")
    tags = re.findall(r"#\w+", t)
    if len(tags) > lim["tags"]:
        warnings.append(f"{len(tags)} hashtags, keep to {lim['tags']}")
    if len(set(x.lower() for x in tags)) < len(tags):
        warnings.append("repeated hashtag")
    if re.search(r"(.)\1{5,}", t):
        warnings.append("long repeated characters")
    if sum(c.isupper() for c in t) > 0.5 * max(1, sum(c.isalpha() for c in t)):
        warnings.append("mostly capitals")


def check_link(url: str, errors: list, warnings: list, live: bool = False) -> None:
    if not url:
        return
    p = urlparse(url)
    if p.scheme != "https":
        errors.append(f"link not https: {url}")
    if not (p.hostname or "").endswith(OK_DOMAINS):
        errors.append(f"link off-brand domain: {p.hostname}")
    if live and not errors:
        import urllib.request
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "bc-qc"})
            with urllib.request.urlopen(req, timeout=15) as r:
                if r.status >= 400:
                    errors.append(f"link returns {r.status}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"link check failed: {str(e)[:80]}")


def check_repeat(text: str, channel: str, log: list[dict], errors: list) -> None:
    norm = re.sub(r"\W+", " ", (text or "").lower()).strip()
    for r in log[-200:]:
        if r.get("channel") == channel and re.sub(r"\W+", " ", (r.get("text") or "").lower()).strip() == norm:
            errors.append("same caption already posted on this channel")
            return


def check_post(path: Path, service: str, kind: str, text: str, *, title: str = "", link: str = "",
               channel: str = "", log: list[dict] | None = None, live_links: bool = False) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        errors.append("file missing or empty")
    elif kind == "video":
        check_video(path, service, errors, warnings)
    else:
        check_pin(path, errors, warnings)
    check_text(text, service, errors, warnings, title if service == "pinterest" else "")
    check_link(link, errors, warnings, live_links)
    if "/products/" not in (text or "") and "/products/" not in (link or ""):
        errors.append("no product link to the store")
    if service in ("tiktok", "instagram"):
        if re.search(r"https?://|\b\w+\.(?:com|shop|store)\b", text or ""):
            errors.append("link in caption (not clickable on this platform; use 'link in our bio')")
        if "link in our bio" not in (text or "").lower():
            errors.append("caption has no 'link in our bio' call to action")
    if log:
        check_repeat(text, channel or service, log, errors)
    return {"ok": not errors, "errors": errors, "warnings": warnings}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--service", default="tiktok")
    ap.add_argument("--text", default="")
    ap.add_argument("--title", default="")
    ap.add_argument("--link", default="")
    a = ap.parse_args()
    kind = "video" if a.file.endswith(".mp4") else "pin"
    res = check_post(Path(a.file), a.service, kind, a.text, title=a.title, link=a.link)
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["ok"] else 1)
