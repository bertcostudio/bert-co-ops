"""Shared helpers: Gemini text + image calls, paths, JSON parsing.

Set GEMINI_API_KEY (from https://aistudio.google.com/apikey). Model ids can be
overridden with GEMINI_TEXT_MODEL and GEMINI_IMAGE_MODEL.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FONT_BOLD = ROOT / "fonts" / "Anton-Regular.ttf"

TEXT_MODEL = os.environ.get("GEMINI_TEXT_MODEL", "gemini-flash-latest")
BRAND = os.environ.get("BREAD_BRAND", "Bert Co.")
IMAGE_MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image")


def have_gemini() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


def _client():
    if not have_gemini():
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Create one at https://aistudio.google.com/apikey "
            "and run: export GEMINI_API_KEY=..."
        )
    from google import genai

    return genai.Client()


def _retry(fn, tries: int = 4):
    delay = 5
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # rate limits on the free tier are common
            msg = str(e)
            if i == tries - 1 or not any(s in msg for s in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE")):
                raise
            print(f"  Gemini busy ({msg[:80]}...), retrying in {delay}s")
            time.sleep(delay)
            delay *= 2


def gemini_text(prompt: str, *, json_out: bool = False, images: list[Path] | None = None) -> str:
    """One text completion. With json_out=True the model is asked for JSON."""
    from google.genai import types
    from PIL import Image

    client = _client()
    contents: list = [prompt]
    for p in images or []:
        contents.append(Image.open(p))
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json" if json_out else None,
        temperature=0.7,
    )
    resp = _retry(lambda: client.models.generate_content(model=TEXT_MODEL, contents=contents, config=cfg))
    return resp.text or ""


def gemini_json(prompt: str, images: list[Path] | None = None):
    return parse_json(gemini_text(prompt, json_out=True, images=images))


def gemini_image(prompt: str, out: Path, *, aspect_ratio: str = "1:1", image_size: str | None = os.environ.get("GEMINI_IMAGE_SIZE") or None,
                 inputs: list[Path] | None = None) -> Path:
    """Generate (or edit, when inputs are given) one image and save it as PNG."""
    from google.genai import types
    from PIL import Image

    client = _client()
    contents: list = [prompt]
    for p in inputs or []:
        contents.append(Image.open(p))
    cfg = types.GenerateContentConfig(
        response_modalities=["IMAGE"],
        image_config=types.ImageConfig(aspect_ratio=aspect_ratio, **({"image_size": image_size} if image_size else {})),
    )
    resp = _retry(lambda: client.models.generate_content(model=IMAGE_MODEL, contents=contents, config=cfg))
    for cand in resp.candidates or []:
        for part in (cand.content.parts if cand.content else []) or []:
            if part.inline_data and part.inline_data.data:
                img = Image.open(io.BytesIO(part.inline_data.data))
                out.parent.mkdir(parents=True, exist_ok=True)
                img.save(out.with_suffix(".png"))
                return out.with_suffix(".png")
    raise RuntimeError(f"Gemini returned no image for prompt: {prompt[:120]}")


def parse_json(text: str):
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    return json.loads(text)


def slug(s: str, n: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:n] or "item"


def run_qc(kind: str, path) -> int:
    """Run the QC agent on finished output. 0 = pass, 1 = fail (don't ship), 2 = warnings."""
    import subprocess
    print("\n--- Quality check ---")
    return subprocess.run([sys.executable, str(ROOT / "qa" / "qc.py"), kind, str(path)]).returncode
