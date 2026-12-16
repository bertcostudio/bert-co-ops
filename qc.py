"""Store QC agent: the last gate before any product goes live.

Every product is created in Printify as a draft first. It is published only if every check here passes;
otherwise it stays an unpublished draft and the reasons go to data/qc.jsonl and the weekly report.

Checks (all free except the mockup look, which runs on the Claude subscription, not a paid API):
  design   print file is big enough, has a transparent background, and isn't blank or a solid block
  listing  title, description, tags: length, honesty words, blocklist, required AI + production-partner line
  price    every variant inside its price band and above the minimum margin after costs, shipping and fees
  mockup   Claude looks at the real Printify mockup: placement, cropping, legibility, text matches, no lookalikes
"""
from __future__ import annotations

import io
import json
import re

BANNED_CLAIMS = ["handmade", "hand made", "hand-drawn", "hand drawn", "hand painted", "hand-painted",
                 "official", "licensed", "authentic", "free shipping", "100% satisfaction", "guaranteed",
                 "best seller", "bestseller", "#1", "cures", "heals"]
HTML_TAG = re.compile(r"<[^>]+>")


def plain(html_text: str) -> str:
    import html
    text = html.unescape(HTML_TAG.sub(" ", html_text or "")).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------- design file

def check_design(png: bytes, min_px: int = 2400) -> list[str]:
    from PIL import Image
    img = Image.open(io.BytesIO(png))
    problems = []
    if max(img.size) < min_px:
        problems.append(f"design too small to print: {img.size[0]}x{img.size[1]}px, need {min_px}px on the long side")
    if img.mode != "RGBA":
        problems.append("design has no transparent background")
        return problems
    alpha = img.getchannel("A").resize((200, 200))
    covered = sum(1 for a in alpha.getdata() if a > 20) / 40000
    if covered < 0.03:
        problems.append(f"design is nearly empty ({covered:.0%} of the canvas has ink)")
    if covered > 0.97:
        problems.append("design fills the whole canvas; the background was probably not removed")
    return problems


# ---------------------------------------------------------------- listing text

def check_listing(title: str, description_html: str, tags: list[str], disclosure: str,
                  blocklist: list[str], etsy: bool = False) -> list[str]:
    problems = []
    desc = plain(description_html)
    low = f"{title} {desc} {' '.join(tags)}".lower()
    if not 15 <= len(title) <= (140 if etsy else 70):
        problems.append(f"title length {len(title)} (want 15-{140 if etsy else 70})")
    if len(desc) < 150:
        problems.append(f"description too short ({len(desc)} characters)")
    if disclosure and disclosure.lower().rstrip(".") not in desc.lower():
        problems.append(f"description is missing the AI and production-partner line (ends: ...{desc[-90:]!r})")
    for word in BANNED_CLAIMS:
        if word in low:
            problems.append(f"misleading claim: '{word}'")
    for term in blocklist:
        if term and term.lower() in low:
            problems.append(f"blocked term: '{term}'")
    clean = [t.strip().lower() for t in tags if t.strip()]
    if len(clean) < 5:
        problems.append(f"only {len(clean)} tags (want 5-13)")
    if len(set(clean)) != len(clean):
        problems.append("duplicate tags")
    if etsy:
        if len(clean) > 13:
            problems.append("Etsy allows 13 tags at most")
        long_tags = [t for t in clean if len(t) > 20]
        if long_tags:
            problems.append(f"Etsy tags over 20 characters: {long_tags}")
    return problems


# ---------------------------------------------------------------- price

def check_prices(variants: list[dict], ship_cents: dict, band_usd: list[float], min_margin: float,
                 fee_pct: float = 0.029, fee_fixed_cents: int = 30) -> list[str]:
    """variants: Printify variants with id, price, cost (cents), is_enabled."""
    problems = []
    lo, hi = round(band_usd[0] * 100), round(band_usd[1] * 100)
    for v in variants:
        if not v.get("is_enabled", True):
            continue
        price, cost = v["price"], v.get("cost", 0)
        ship = ship_cents.get(v["id"], 0)
        if price < lo:
            problems.append(f"variant {v['id']}: ${price/100:.2f} is under the ${lo/100:.2f} band minimum")
        if price > hi and price > (cost + ship) * 1.6 + 100:
            problems.append(f"variant {v['id']}: ${price/100:.2f} is over the ${hi/100:.2f} band maximum")
        # Buyer pays shipping at checkout in Printify's default setup, so margin = price - cost - fees.
        profit = price - cost - (price * fee_pct + fee_fixed_cents)
        if price and profit / price < min_margin:
            problems.append(f"variant {v['id']}: margin {profit/price:.0%} is under {min_margin:.0%}")
    return problems[:10]


# ---------------------------------------------------------------- mockup (Claude vision)

MOCKUP_PROMPT = """You are the final quality check before a print-on-demand product goes on sale.
Product: {kind}. Title: {title!r}. Text on the design: {phrase_rule}
Look at this real product mockup and fail it if ANY of these is true:
- the design is cut off, off-center, tiny, or runs past the printable area
- text is misspelled, garbled, upside down or hard to read at normal size
- the design is hard to see against the product color (for example dark art on a dark shirt)
- visible artifacts: white box or halo around the art, jagged edges, blur, watermark
- it looks like a known brand, character, team, famous artwork or another seller's design
- the title or product does not match what the image shows
Return JSON keys: "pass" (true/false), "reasons" (list of short strings), "score" (1-10 how sellable it looks)."""


def check_mockup(ask_claude, mockup_png: bytes, kind: str, title: str, phrase: str | None) -> tuple[list[str], int | None]:
    """ask_claude(prompt, png) -> dict. Returns (problems, score)."""
    if phrase is None:
        rule = "not given; any text must be spelled correctly and make sense with the title."
    elif phrase:
        rule = f"must read exactly {phrase!r}."
    else:
        rule = "none expected; fail it if words appear."
    verdict = ask_claude(MOCKUP_PROMPT.format(kind=kind, title=title, phrase_rule=rule), mockup_png)
    if verdict.get("pass"):
        return [], verdict.get("score")
    return [f"mockup: {r}" for r in (verdict.get("reasons") or ["failed visual check"])], verdict.get("score")
