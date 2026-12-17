#!/usr/bin/env python3
"""Daily print-on-demand pipeline for a general gift store: idea -> Gemini design -> Claude QA + listing -> Printify product -> Shopify.

Commands:
  python pod.py run        make up to the daily cap of products (respects paused / dry_run / caps)
  python pod.py discover   look up Printify shop id, blueprint and print-provider ids, write them to config.yaml
  python pod.py report     print a weekly summary from the log and Printify orders
  python pod.py retire     hide (set to draft) products with no sales after retire_after_days; reversible
  python pod.py etsy       copy proven sellers to the Etsy shop on Printify as unpublished drafts for alberto to approve
  python pod.py new-niche  have Claude add one new niche from trends.md (weekly, up to max_niches)

Secrets come from environment variables: GEMINI_API_KEY, CLAUDE_CODE_OAUTH_TOKEN (Claude subscription), PRINTIFY_TOKEN,
PRINTIFY_SHOP_ID. ANTHROPIC_API_KEY is optional and only used if the subscription token is absent.
"""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import math
import os
import random
import re
import sys
import time
from pathlib import Path

import requests
import yaml

import qc

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUT = ROOT / "output"
LOG = DATA / "log.jsonl"
WINNERS = DATA / "winners.yaml"   # proven sellers to remake as our own version (see research/winners-playbook.md)
SPEND = DATA / "spend.jsonl"
QC_LOG = DATA / "qc.jsonl"
CONFIG = ROOT / "config.yaml"

PRINTIFY = "https://api.printify.com/v1"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/models"
UA = "pod-pipeline/1.0"


# ---------------------------------------------------------------- helpers

def load_config() -> dict:
    return yaml.safe_load(CONFIG.read_text())


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(row) + "\n")


def lines(name: str) -> list[str]:
    path = DATA / name
    if not path.exists():
        return []
    return [l.strip() for l in path.read_text().splitlines()
            if l.strip() and not l.startswith("#")]


_ORDERS: int | None = None


def order_count() -> int:
    """Total Printify orders for the shop; 0 if Printify isn't set up yet."""
    global _ORDERS
    if _ORDERS is None:
        if not (os.environ.get("PRINTIFY_TOKEN") and os.environ.get("PRINTIFY_SHOP_ID")):
            _ORDERS = 0
        else:
            data = pf("GET", f"/shops/{os.environ['PRINTIFY_SHOP_ID']}/orders.json?limit=1")
            _ORDERS = int(data.get("total", len(data.get("data", []))))
    return _ORDERS


def phase(cfg: dict) -> int:
    if cfg.get("phase", "auto") != "auto":
        return int(cfg["phase"])
    n = order_count()
    return 0 if n == 0 else 1 if n < 10 else 2


def caps(cfg: dict) -> dict:
    return cfg["caps"][f"phase{phase(cfg)}"]


class CapReached(Exception):
    pass


# ---------------------------------------------------------------- spend + caps

def month_spend(service: str) -> float:
    month = now().strftime("%Y-%m")
    return sum(r["usd"] for r in read_jsonl(SPEND) if r["service"] == service and r["month"] == month)


def charge(cfg: dict, service: str, kind: str) -> None:
    """Record an estimated cost before a paid call; raise if it would cross the monthly cap."""
    usd = cfg["cost_estimates_usd"][kind]
    cap = caps(cfg)[f"{service}_usd_per_month"]
    if month_spend(service) + usd > cap:
        raise CapReached(f"{service} monthly cap ${cap} reached")
    append_jsonl(SPEND, {"month": now().strftime("%Y-%m"), "service": service, "kind": kind,
                         "usd": usd, "at": now().isoformat()})


def published_today() -> int:
    today = now().date().isoformat()
    return sum(1 for r in read_jsonl(LOG) if r.get("status") == "published" and r["at"][:10] == today)


def live_count() -> int:
    rows = read_jsonl(LOG)
    kinds = sum(len(r.get("printify") or {}) or 1 for r in rows if r.get("status") in ("published", "published_draft"))
    return kinds - sum(1 for r in rows if r.get("status") == "retired")


# ---------------------------------------------------------------- pricing

def round_up_99(x: float) -> float:
    """Smallest N.99 that is >= x."""
    p = math.ceil(x) - 0.01
    if p < x - 1e-9:
        p += 1
    return round(p, 2)


def price_cents(cost_cents: int, ship_cents: int, markup: float, band: list[float],
                suggested: float | None = None) -> int:
    """Floor = (cost + shipping) * markup rounded up to .99. Never below floor or band minimum.
    A Claude suggestion may raise the price, but not past the band maximum."""
    floor = round_up_99((cost_cents + ship_cents) / 100 * markup)
    price = max(floor, band[0])
    if suggested:
        price = max(price, min(round_up_99(suggested), band[1]))
    return int(round(price * 100))


# ---------------------------------------------------------------- Claude

def claude(cfg: dict, prompt: str, image_png: bytes | None = None, max_tokens: int = 1500) -> str:
    """Ask Claude. Default: the Claude Code CLI on alberto's Claude subscription (CLAUDE_CODE_OAUTH_TOKEN),
    so there is no API bill. Falls back to the paid API only if ANTHROPIC_API_KEY is set and the CLI isn't."""
    charge(cfg, "claude", "claude_call")
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or not os.environ.get("ANTHROPIC_API_KEY"):
        return claude_cli(cfg, prompt, image_png)
    import anthropic
    content: list = []
    if image_png is not None:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                     "data": base64.b64encode(image_png).decode()}})
    content.append({"type": "text", "text": prompt})
    msg = anthropic.Anthropic().messages.create(model=cfg["models"]["claude_api"], max_tokens=max_tokens,
                                                messages=[{"role": "user", "content": content}])
    return "".join(b.text for b in msg.content if b.type == "text")


def claude_cli(cfg: dict, prompt: str, image_png: bytes | None = None) -> str:
    import subprocess
    import tempfile
    args = ["claude", "-p", "--output-format", "json", "--model", cfg["models"]["claude"], "--max-turns", "3"]
    with tempfile.TemporaryDirectory() as tmp:
        if image_png is not None:
            path = Path(tmp) / "image.png"
            path.write_bytes(image_png)
            prompt = f"First use the Read tool to look at the image at {path}. Then answer.\n\n{prompt}"
            args += ["--allowedTools", "Read"]
        env = dict(os.environ)
        if env.get("CLAUDE_CODE_OAUTH_TOKEN"):
            # Tokens pasted from a terminal often carry a line wrap; the CLI rejects any whitespace.
            env["CLAUDE_CODE_OAUTH_TOKEN"] = "".join(env["CLAUDE_CODE_OAUTH_TOKEN"].split())
        r = subprocess.run(args, input=prompt, capture_output=True, text=True, timeout=300, cwd=tmp, env=env)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        out = None
    if r.returncode != 0 or out is None:
        detail = (out or {}).get("result") or (out or {}).get("subtype") or r.stderr[:500] or r.stdout[:500]
        raise RuntimeError(f"claude CLI failed (exit {r.returncode}): {str(detail)[:500]}")
    if out.get("is_error"):
        raise RuntimeError(f"claude CLI error: {out.get('result', '')[:300]}")
    return out.get("result", "")


def claude_json(cfg: dict, prompt: str, image_png: bytes | None = None) -> dict:
    text = claude(cfg, prompt + "\n\nReply with one JSON object only, no prose, no code fence.", image_png)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"Claude returned no JSON: {text[:200]}")
    return json.loads(m.group(0))


# ---------------------------------------------------------------- Gemini

def gemini_image(cfg: dict, prompt: str, final: bool) -> bytes:
    charge(cfg, "gemini", "gemini_final_image" if final else "gemini_draft_image")
    model = cfg["models"]["gemini_final" if final else "gemini_draft"]
    gen = {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "1:1"}}
    if final and cfg["models"].get("final_image_size"):
        gen["imageConfig"]["imageSize"] = cfg["models"]["final_image_size"]
    r = requests.post(f"{GEMINI}/{model}:generateContent",
                      headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                      json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen},
                      timeout=180)
    r.raise_for_status()
    for cand in r.json().get("candidates", []):
        for part in cand.get("content", {}).get("parts", []):
            data = part.get("inlineData") or part.get("inline_data")
            if data:
                return base64.b64decode(data["data"])
    raise ValueError("Gemini returned no image")


def to_print_file(png: bytes, target_px: int = 4000, transparent: bool = True) -> bytes:
    """Remove the plain background (if rembg is installed) and upscale to print size."""
    from PIL import Image
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    if transparent:
        try:
            from rembg import remove
            img = remove(img)
        except ImportError:
            print("  rembg not installed; keeping background")
    if max(img.size) < target_px:
        s = target_px / max(img.size)
        img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", dpi=(300, 300))
    return buf.getvalue()


# ---------------------------------------------------------------- Printify

def pf(method: str, path: str, **kw):
    headers = {"Authorization": f"Bearer {os.environ['PRINTIFY_TOKEN']}", "User-Agent": UA}
    for attempt in range(5):
        r = requests.request(method, PRINTIFY + path, headers=headers, timeout=120, **kw)
        if r.status_code == 429:
            time.sleep(30 * (attempt + 1))
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"Printify {method} {path} -> {r.status_code}: {r.text[:500]}")
        return r.json() if r.text else {}
    raise RuntimeError("Printify rate limited 5 times")


def ensure_shop_id():
    """If PRINTIFY_SHOP_ID is not set, find the Shopify-connected shop with the token."""
    if os.environ.get("PRINTIFY_TOKEN") and not os.environ.get("PRINTIFY_SHOP_ID"):
        shops = pf("GET", "/shops.json") or []
        pick = [s for s in shops if s.get("sales_channel") == "shopify"] or shops
        if pick:
            os.environ["PRINTIFY_SHOP_ID"] = str(pick[0]["id"])
    if os.environ.get("PRINTIFY_TOKEN") and not os.environ.get("PRINTIFY_ETSY_SHOP_ID"):
        etsy = [s for s in (pf("GET", "/shops.json") or []) if s.get("sales_channel") == "etsy"]
        if etsy:
            os.environ["PRINTIFY_ETSY_SHOP_ID"] = str(etsy[0]["id"])


def shipping_cents(bp: int, pp: int) -> dict[int, int]:
    """First-item US shipping cost per variant id."""
    data = pf("GET", f"/catalog/blueprints/{bp}/print_providers/{pp}/shipping.json")
    out: dict[int, int] = {}
    profiles = data.get("profiles", [])
    us = [x for x in profiles if "US" in x.get("countries", [])]
    for prof in us + profiles:  # US rates first; others only fill gaps
        for vid in prof["variant_ids"]:
            out.setdefault(vid, prof["first_item"]["cost"])
    return out


def pick_variants(bp: int, pp: int, colors: list[str] | None) -> list[dict]:
    variants = pf("GET", f"/catalog/blueprints/{bp}/print_providers/{pp}/variants.json")["variants"]
    if colors:
        wanted = {c.lower() for c in colors}
        variants = [v for v in variants if v.get("options", {}).get("color", "").lower() in wanted] or variants
    return variants[:100]  # Printify allows at most 100 enabled variants


def create_product(cfg: dict, kind: str, image_id: str, listing: dict, suggested: float | None,
                   shop: str | None = None, publish: bool = True, phrase: str | None = "") -> dict:
    p = cfg["products"][kind]
    bp, pp = p["blueprint_id"], p["print_provider_id"]
    variants = pick_variants(bp, pp, p.get("colors"))
    ids = [v["id"] for v in variants]
    body = {
        "title": listing["titles"][kind],
        "description": listing["description_html"],
        "tags": listing["tags"][:13],
        "blueprint_id": bp,
        "print_provider_id": pp,
        "variants": [{"id": i, "price": 9999, "is_enabled": True} for i in ids],
        "print_areas": [{"variant_ids": ids, "placeholders": [{
            "position": p.get("position", "front"),
            "images": [{"id": image_id, "x": 0.5, "y": 0.5, "scale": p.get("scale", 1), "angle": 0}]}]}],
    }
    shop = shop or os.environ["PRINTIFY_SHOP_ID"]
    prod = pf("POST", f"/shops/{shop}/products.json", json=body)
    # Real costs are known only after creation: reprice every variant with the rule.
    ship = shipping_cents(bp, pp)
    band = cfg["pricing"]["bands_usd"][kind]
    priced = [{"id": v["id"], "is_enabled": True,
               "price": price_cents(v["cost"], ship.get(v["id"], 0), cfg["pricing"]["markup"], band, suggested)}
              for v in prod["variants"] if v["id"] in ids]
    pf("PUT", f"/shops/{shop}/products/{prod['id']}.json", json={"variants": priced})
    result = {"product_id": prod["id"], "prices": sorted({v["price"] for v in priced})}
    problems, score = run_qc(cfg, kind, shop, prod["id"], listing, ship, band, phrase, etsy=not publish)
    result.update({"qc_pass": not problems, "qc_problems": problems, "qc_score": score})
    if not publish or problems:
        return result
    pf("POST", f"/shops/{shop}/products/{prod['id']}/publish.json",
       json={"title": True, "description": True, "images": True, "variants": True,
             "tags": True, "keyFeatures": True, "shipping_template": True})
    return result


def first_mockup_png(shop: str, product_id: str) -> bytes | None:
    """Printify renders mockups a few seconds after creation; wait briefly for the default one."""
    for _ in range(6):
        prod = pf("GET", f"/shops/{shop}/products/{product_id}.json")
        imgs = [i for i in prod.get("images", []) if i.get("is_default")] or prod.get("images", [])
        if imgs:
            r = requests.get(imgs[0]["src"], timeout=60)
            if r.ok:
                return r.content
        time.sleep(5)
    return None


def run_qc(cfg: dict, kind: str, shop: str, product_id: str, listing: dict, ship: dict,
           band: list[float], phrase: str | None, etsy: bool = False,
           updated_at: str | None = None) -> tuple[list[str], int | None]:
    """QC agent: listing, price and mockup checks on the created (still unpublished) product."""
    q = cfg.get("qc", {})
    prod = pf("GET", f"/shops/{shop}/products/{product_id}.json")
    problems = qc.check_listing(prod.get("title", ""), prod.get("description", ""), prod.get("tags", []),
                                cfg.get("disclosure_line", ""), lines("blocklist.txt"), etsy=etsy)
    problems += qc.check_prices(prod.get("variants", []), ship, band, q.get("min_margin", 0.35))
    score = None
    if q.get("mockup_check", True):
        png = first_mockup_png(shop, product_id)
        if png is None:
            problems.append("mockup: Printify did not return a mockup image")
        else:
            more, score = qc.check_mockup(lambda prompt, img: claude_json(cfg, prompt, img), png, kind,
                                          prod.get("title", ""), phrase)
            problems += more
            if score is not None and score < q.get("min_score", 6):
                problems.append(f"mockup: sellability score {score} is under {q.get('min_score', 6)}")
    append_jsonl(QC_LOG, {"at": now().isoformat(), "kind": kind, "shop": shop, "product_id": product_id,
                          "updated_at": updated_at or prod.get("updated_at"), "title": prod.get("title"), "pass": not problems,
                          "problems": problems, "score": score})
    return problems, score


# ---------------------------------------------------------------- pipeline steps

def blocked(text: str) -> str | None:
    low = text.lower()
    for term in lines("blocklist.txt"):
        if term.lower() in low:
            return term
    return None


def used_ideas() -> set[str]:
    return {r["idea_key"] for r in read_jsonl(LOG) if "idea_key" in r}


def active_niches(cfg: dict) -> dict[str, float]:
    return {n: w for n, w in (cfg.get("niches") or {}).items()
            if w and w > 0 and lines(f"niches/{n}/subjects.txt") and lines(f"niches/{n}/styles.txt")}


def winner_ideas(cfg: dict, used: set[str]) -> list[dict]:
    """Unused rows from data/winners.yaml: a proven product type, subject, style and phrase format to remake
    with our own art. Only niches that are switched on count."""
    if not WINNERS.exists():
        return []
    niches = active_niches(cfg)
    out = []
    for w in (yaml.safe_load(WINNERS.read_text()) or {}).get("winners") or []:
        if w.get("niche") not in niches or not w.get("subject") or not w.get("style"):
            continue
        phrase = (w.get("phrase") or "").format(subject=w["subject"].title())
        key = f"{w['niche']}|{w['subject']}|{w['style']}|{phrase}"
        if key not in used:
            out.append({"niche": w["niche"], "subject": w["subject"], "style": w["style"], "phrase": phrase,
                        "idea_key": key, "source": "winners"})
    return out


def next_idea(cfg: dict) -> dict:
    used = used_ideas()
    niches = active_niches(cfg)
    if not niches:
        raise CapReached("no active niches in config.yaml")
    rng = random.Random(now().isoformat())
    winners = winner_ideas(cfg, used)
    if winners and rng.random() < cfg.get("winners_share", 0.5):
        return winners[0]
    for _ in range(1000):
        niche = rng.choices(list(niches), weights=list(niches.values()))[0]
        subjects, styles = lines(f"niches/{niche}/subjects.txt"), lines(f"niches/{niche}/styles.txt")
        phrases = lines(f"niches/{niche}/phrases.txt")
        subject, style = rng.choice(subjects), rng.choice(styles)
        phrase = rng.choice(phrases).format(subject=subject.title()) if phrases and rng.random() < 0.5 else ""
        key = f"{niche}|{subject}|{style}|{phrase}"
        if key not in used:
            return {"niche": niche, "subject": subject, "style": style, "phrase": phrase, "idea_key": key}
    raise CapReached("idea queue exhausted; add subjects, styles or phrases, or run new-niche")


def write_brief(cfg: dict, idea: dict) -> dict:
    trends = (DATA / "trends.md").read_text() if (DATA / "trends.md").exists() else ""
    return claude_json(cfg, f"""You write image briefs for an original print-on-demand design.
Niche: {idea['niche']}. Subject: {idea['subject']}. Art style: {idea['style']}.
Text on the design: {json.dumps(idea['phrase']) if idea['phrase'] else 'none, art only'}.
Current trend notes (use for direction only, never copy any listing): {trends[:3000]}

Rules: fully original artwork; no brands, logos, characters, celebrities, team names or trademarked phrases;
the subject must look accurate (an animal breed must match its real coat, ears, proportions); single centered subject, plain pure white background,
no mockup, no product, no border, no watermark, printable at small sizes.
Return keys: "image_prompt" (one detailed paragraph for an image model, include the exact text in quotes if any),
"design_name" (3 to 6 words).""")


def qa(cfg: dict, idea: dict, png: bytes) -> dict:
    return claude_json(cfg, f"""You are the quality and legal check for a print-on-demand store.
Niche: {idea['niche']}. Intended subject: {idea['subject']}, in this style: {idea['style']}.
Required text (must match exactly, or no text at all if empty): {json.dumps(idea['phrase'])}.
Reject if ANY of: misspelled, extra or garbled text; anatomy errors (extra legs, eyes, ears);
subject not clearly recognizable; watermark, signature or logo; resembles a known brand, cartoon character,
famous artwork or a design you recognize from a store; background not plain; too detailed to print on a mug.
Return keys: "pass" (true/false), "reasons" (list of short strings), "score" (1-10 commercial appeal).""", png)


def write_listing(cfg: dict, idea: dict, brief: dict) -> dict:
    kinds = list(cfg["products"])
    return claude_json(cfg, f"""Write Shopify listings for an original design: "{brief['design_name']}".
Niche: {idea['niche']}. Subject: {idea['subject']}. Style: {idea['style']}. Text on design: {json.dumps(idea['phrase'])}.
Products: {kinds}. Write for the words real buyers of this niche search, such as "{idea['subject']} gift" or "{idea['subject']} mug".
Use the structure top Etsy and Shopify sellers use: title starts with subject + product type + who it is for
(e.g. "Corgi Mom Mug, Funny Corgi Gift for Dog Lovers"), then one style or occasion detail; first sentence of the
description repeats the main keyword naturally. Write every word fresh; never reuse another seller's text.
Rules: honest; never say handmade or hand drawn; end the description with this exact line:
"{cfg.get('disclosure_line', '')}"; no brand or trademark terms; no medical or false claims;
title under 70 characters, buyer search words first.
Return keys: "titles" (object with one title per product key), "description_html" (2 short paragraphs + a
<ul> of 3 gift-use bullets, shared by all products), "tags" (13 lowercase search phrases),
"suggested_price_usd" (object per product key: a competitive retail price you would expect, or null).""")


def make_one(cfg: dict) -> dict:
    idea = next_idea(cfg)
    hit = blocked(" ".join(idea.values()))
    if hit:
        return {**idea, "status": "blocked", "reason": hit}
    brief = write_brief(cfg, idea)
    hit = blocked(brief["image_prompt"])
    if hit:
        return {**idea, "status": "blocked", "reason": hit}

    draft, verdict = None, None
    for attempt in range(2):
        candidate = gemini_image(cfg, brief["image_prompt"], final=False)
        verdict = qa(cfg, idea, candidate)
        if verdict.get("pass"):
            draft = candidate
            break
    if draft is None:
        return {**idea, "status": "rejected", "reasons": verdict.get("reasons") if verdict else []}

    final = gemini_image(cfg, brief["image_prompt"], final=True)
    final_verdict = qa(cfg, idea, final)
    if not final_verdict.get("pass"):
        final = draft  # draft already passed; use it rather than an unchecked final
    listing = write_listing(cfg, idea, brief)
    shop_tag = (cfg.get("collection_tags") or {}).get(idea.get("niche"))
    if shop_tag:  # first, so the 13-tag cut never drops it
        listing["tags"] = [shop_tag] + [t for t in listing.get("tags", []) if t != shop_tag]
    hit = blocked(json.dumps(listing))
    if hit:
        return {**idea, "status": "blocked", "reason": hit}

    slug = re.sub(r"[^a-z0-9]+", "-", brief["design_name"].lower()).strip("-")
    folder = OUT / f"{now():%Y%m%d-%H%M%S}-{slug}"
    folder.mkdir(parents=True, exist_ok=True)
    print_png = to_print_file(final)
    design_problems = qc.check_design(print_png, cfg.get("qc", {}).get("min_design_px", 2400))
    if design_problems:
        return {**idea, "status": "qc_failed", "reasons": design_problems}
    (folder / "design.png").write_bytes(print_png)
    (folder / "listing.json").write_text(json.dumps({"idea": idea, "brief": brief, "listing": listing,
                                                     "qa": final_verdict}, indent=2))
    row = {**idea, "design_name": brief["design_name"], "folder": str(folder.relative_to(ROOT)),
           "qa_score": final_verdict.get("score")}

    if cfg["dry_run"]:
        return {**row, "status": "draft"}

    up = pf("POST", "/uploads/images.json",
            json={"file_name": f"{slug}.png", "contents": base64.b64encode(print_png).decode()})
    products = {}
    for kind, p in cfg["products"].items():
        if not p.get("blueprint_id"):
            continue
        suggested = (listing.get("suggested_price_usd") or {}).get(kind)
        products[kind] = create_product(cfg, kind, up["id"], listing, suggested, phrase=idea.get("phrase", ""))
    if not any(v.get("qc_pass") for v in products.values()):
        return {**row, "status": "qc_failed", "printify": products,
                "reasons": sorted({x for v in products.values() for x in v.get("qc_problems", [])})}
    return {**row, "status": "published", "printify": products, "image_id": up["id"], "listing": listing}


def publish_drafts(cfg: dict, limit: int = 5) -> list[dict]:
    """Drafts made by hand in Printify (no pipeline row) get the same QC and are published if they pass.
    Drafts QC already held back are not re-checked until someone edits them."""
    shop = os.environ["PRINTIFY_SHOP_ID"]
    kinds = {p["blueprint_id"]: k for k, p in cfg["products"].items() if p.get("blueprint_id")}
    held = {(r["product_id"], r.get("updated_at")) for r in read_jsonl(QC_LOG) if not r["pass"]}
    # Products the pipeline made itself were already QC'd at creation; only hand-made drafts are checked here.
    ours = {str(v.get("product_id")) for r in read_jsonl(LOG) if r.get("status") in ("published", "qc_failed")
            and not str(r.get("idea_key", "")).startswith("manual|") for v in (r.get("printify") or {}).values()}
    out = []
    data = pf("GET", f"/shops/{shop}/products.json", params={"limit": 50}).get("data", [])
    print(f"drafts: shop {shop} has {len(data)} products: " + "; ".join(
        f"{p.get('title', '')[:30]} bp={p.get('blueprint_id')} live={bool((p.get('external') or {}).get('id'))} locked={p.get('is_locked')}"
        for p in data[:10]))
    for prod in data:
        if len(out) >= limit:
            break
        if (prod.get("external") or {}).get("id") or prod.get("is_locked") or prod["blueprint_id"] not in kinds:
            continue
        if (prod["id"], prod.get("updated_at")) in held or str(prod["id"]) in ours:
            continue
        if cfg.get("brand_line_tag") in (prod.get("tags") or []):
            continue  # brand line: alberto approves and we publish by hand; never logged, so never retired
        kind = kinds[prod["blueprint_id"]]
        ship = shipping_cents(prod["blueprint_id"], prod["print_provider_id"])
        problems, score = run_qc(cfg, kind, shop, prod["id"], {}, ship, cfg["pricing"]["bands_usd"][kind], None,
                                 updated_at=prod.get("updated_at"))
        if not problems:
            pf("POST", f"/shops/{shop}/products/{prod['id']}/publish.json",
               json={"title": True, "description": True, "images": True, "variants": True,
                     "tags": True, "keyFeatures": True, "shipping_template": True})
        row = {"at": now().isoformat(), "status": "published_draft" if not problems else "qc_failed",
               "idea_key": f"manual|{prod['id']}", "design_name": prod.get("title"), "qc_score": score,
               "printify": {kind: {"product_id": prod["id"]}}, "reasons": problems}
        append_jsonl(LOG, row)
        print(f"  {row['status']}: {prod.get('title')} {problems or ''}")
        out.append(row)
    return out


def cmd_run() -> None:
    cfg = load_config()
    if cfg.get("paused"):
        print("paused: true in config.yaml; nothing to do")
        return
    if not cfg["dry_run"] and os.environ.get("PRINTIFY_TOKEN") and os.environ.get("PRINTIFY_SHOP_ID"):
        publish_drafts(cfg)
    c = caps(cfg)
    todo = min(c["products_per_day"] - published_today(), c["max_live_products"] - live_count())
    if cfg["dry_run"]:
        todo = c["products_per_day"]
    print(f"phase {phase(cfg)}: making {max(todo, 0)} design(s); dry_run={cfg['dry_run']}")
    made = 0
    for _ in range(max(todo, 0) * 3):  # allow for rejects, bounded
        if made >= todo:
            break
        try:
            row = make_one(cfg)
        except CapReached as e:
            print(f"stopped: {e}")
            append_jsonl(LOG, {"at": now().isoformat(), "status": "cap", "reason": str(e)})
            break
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 429 and GEMINI in str(e.response.url):
                msg = ("Gemini returned 429: this API key has no image quota. Image models need billing "
                       "turned on for the key in Google AI Studio (the free tier allows 0 images).")
                print(f"stopped: {msg}")
                append_jsonl(LOG, {"at": now().isoformat(), "status": "blocked_gemini_quota", "reason": msg})
                break
            raise
        row["at"] = now().isoformat()
        append_jsonl(LOG, row)
        print(f"  {row['status']}: {row.get('design_name', row['idea_key'])}")
        if row["status"] in ("published", "draft"):
            made += 1


# ---------------------------------------------------------------- retire products with no sales

def sold_product_ids() -> set[str]:
    shop, ids, page = os.environ["PRINTIFY_SHOP_ID"], set(), 1
    while page <= 40:
        data = pf("GET", f"/shops/{shop}/orders.json?limit=50&page={page}")
        for o in data.get("data", []):
            for li in o.get("line_items", []):
                ids.add(str(li.get("product_id")))
        if page >= data.get("last_page", 1):
            break
        page += 1
    return ids


def retire_candidates(rows: list[dict], sold: set[str], days: int, retired: set[str]) -> list[tuple[str, str]]:
    """(log idea_key, printify product id) for published products older than `days` with no sales."""
    cutoff = (now() - dt.timedelta(days=days)).isoformat()
    out = []
    for r in rows:
        if r.get("status") not in ("published", "published_draft") or r["at"] >= cutoff:
            continue
        for kind, info in (r.get("printify") or {}).items():
            pid = str(info["product_id"])
            if pid not in sold and pid not in retired:
                out.append((r["idea_key"], pid))
    return out


def cmd_retire() -> None:
    import shopify
    cfg = load_config()
    if cfg.get("paused") or cfg["dry_run"] or not shopify.configured():
        print("retire skipped (paused, dry_run, or Shopify not configured)"); return
    rows = read_jsonl(LOG)
    retired = {str(r["product_id"]) for r in rows if r.get("status") == "retired"}
    shop = os.environ["PRINTIFY_SHOP_ID"]
    for key, pid in retire_candidates(rows, sold_product_ids(), cfg["retire_after_days"], retired):
        ext = (pf("GET", f"/shops/{shop}/products/{pid}.json").get("external") or {}).get("id")
        if not ext:
            continue
        shopify.set_product_status(f"gid://shopify/Product/{ext}", "DRAFT")
        append_jsonl(LOG, {"at": now().isoformat(), "status": "retired", "idea_key": key, "product_id": pid})
        print(f"  retired {pid} ({key})")


# ---------------------------------------------------------------- Etsy (human-approved drafts)

def etsy_candidates(rows: list[dict], sold: set[str], done: set[str], limit: int) -> list[dict]:
    """Designs that already sold on Shopify and aren't on Etsy yet, newest first."""
    out = []
    for r in reversed(rows):
        if r.get("status") != "published" or r["idea_key"] in done or not r.get("image_id"):
            continue
        if any(str(i["product_id"]) in sold for i in (r.get("printify") or {}).values()):
            out.append(r)
        if len(out) >= limit:
            break
    return out


def cmd_etsy() -> None:
    """Copy proven Shopify sellers into the Etsy shop on Printify WITHOUT publishing.
    alberto reviews each one and clicks Publish himself (Etsy bans bot-only listings since Oct 22, 2026)."""
    cfg = load_config()
    e = cfg.get("etsy", {})
    if cfg.get("paused") or not e.get("enabled") or not os.environ.get("PRINTIFY_ETSY_SHOP_ID"):
        print("etsy skipped (paused, disabled, or PRINTIFY_ETSY_SHOP_ID not set)"); return
    rows = read_jsonl(LOG)
    done = {r["idea_key"] for r in rows if r.get("status") == "etsy_draft"}
    today = now().date().isoformat()
    left = e["drafts_per_day"] - sum(1 for r in rows if r.get("status") == "etsy_draft" and r["at"][:10] == today)
    sold = sold_product_ids() if e.get("only_proven_sellers", True) else None
    pool = etsy_candidates(rows, sold, done, max(left, 0)) if sold is not None else \
        [r for r in reversed(rows) if r.get("status") == "published" and r["idea_key"] not in done and r.get("image_id")][:max(left, 0)]
    etsy_shop = os.environ["PRINTIFY_ETSY_SHOP_ID"]
    existing = {p.get("title") for p in pf("GET", f"/shops/{etsy_shop}/products.json", params={"limit": 50}).get("data", [])}
    for r in pool:
        made = {}
        for kind in e.get("products", list(cfg["products"])):
            if (r.get("listing") or {}).get("titles", {}).get(kind) in existing:
                continue  # already copied (e.g. an earlier run stopped before logging it)
            if cfg["products"].get(kind, {}).get("blueprint_id"):
                made[kind] = create_product(cfg, kind, r["image_id"], r["listing"], None,
                                            shop=os.environ["PRINTIFY_ETSY_SHOP_ID"], publish=False,
                                            phrase=r.get("phrase", ""))
        append_jsonl(LOG, {"at": now().isoformat(), "status": "etsy_draft", "idea_key": r["idea_key"],
                           "design_name": r.get("design_name"), "printify": made})
        print(f"  Etsy draft ready for review: {r.get('design_name')}")


# ---------------------------------------------------------------- new niches

def cmd_new_niche() -> None:
    """Claude proposes one new evergreen niche from trends.md and adds it at weight 1, within max_niches."""
    cfg = load_config()
    if cfg.get("paused"):
        print("paused"); return
    niches = cfg.setdefault("niches", {})
    if len(active_niches(cfg)) >= cfg.get("max_niches", 8):
        print("max_niches reached; nothing added"); return
    trends = (DATA / "trends.md").read_text() if (DATA / "trends.md").exists() else ""
    prop = claude_json(cfg, f"""Propose ONE new print-on-demand niche for a general gift store (mugs, tees, hoodies, posters).
Existing niches, do not repeat or overlap: {list(niches)}.
Trend notes: {trends[:3000]}
Rules: evergreen or seasonal demand from a clear buyer group; original art only; no brands, characters, celebrities,
sports teams, politics, religion, medical claims, or trademarked phrases; nothing offensive.
Return keys: "slug" (lowercase-hyphenated), "why" (one sentence), "subjects" (15 to 25 short subjects),
"styles" (4 to 6 art style descriptions), "phrases" (4 to 8 short original phrases using {{subject}} or not).""")
    slug = re.sub(r"[^a-z0-9-]+", "-", prop["slug"].lower()).strip("-")
    text = json.dumps(prop)
    hit = blocked(text)
    if hit or not slug or slug in niches:
        print(f"rejected proposal {slug!r}: {hit or 'duplicate or empty'}"); return
    folder = DATA / "niches" / slug
    folder.mkdir(parents=True, exist_ok=True)
    for key in ("subjects", "styles", "phrases"):
        (folder / f"{key}.txt").write_text("\n".join(prop.get(key, [])) + "\n")
    niches[slug] = 1
    CONFIG.write_text(yaml.safe_dump(cfg, sort_keys=False))
    append_jsonl(LOG, {"at": now().isoformat(), "status": "new_niche", "niche": slug, "why": prop.get("why")})
    print(f"added niche {slug}: {prop.get('why')}")


# ---------------------------------------------------------------- discover + report

def cmd_discover() -> None:
    cfg = load_config()
    shops = pf("GET", "/shops.json")
    print("Shops:", [(s["id"], s["title"], s.get("sales_channel")) for s in shops])
    blueprints = pf("GET", "/catalog/blueprints.json")
    for kind, p in cfg["products"].items():
        matches = [b for b in blueprints if p["search"].lower() in b["title"].lower()]
        if not matches:
            print(f"{kind}: no blueprint matching '{p['search']}'; edit products.{kind}.search")
            continue
        bp = matches[0]
        providers = pf("GET", f"/catalog/blueprints/{bp['id']}/print_providers.json")
        print(f"{kind}: blueprint {bp['id']} '{bp['title']}'; providers:",
              [(x["id"], x["title"]) for x in providers])
        if providers and not p.get("print_provider_id"):
            p["blueprint_id"], p["print_provider_id"] = bp["id"], providers[0]["id"]
    CONFIG.write_text(yaml.safe_dump(cfg, sort_keys=False))
    print("Wrote ids to config.yaml. Review the chosen print providers (prefer US ones with good ratings).")


def cmd_report() -> None:
    cfg = load_config()
    rows = read_jsonl(LOG)
    week = (now() - dt.timedelta(days=7)).isoformat()
    recent = [r for r in rows if r.get("at", "") >= week]
    by = {}
    for r in recent:
        by[r["status"]] = by.get(r["status"], 0) + 1
    print(f"Last 7 days: {by}")
    print(f"Live products (log): {live_count()} / cap {caps(cfg)['max_live_products']}")
    print(f"Spend this month: gemini ${month_spend('gemini'):.2f}, claude ${month_spend('claude'):.2f}")
    sup = [r for r in read_jsonl(DATA / "support.jsonl") if r.get("at", "") >= week]
    acts = {}
    for r in sup:
        acts[r["action"]] = acts.get(r["action"], 0) + 1
    print(f"Support last 7 days: {acts}")
    qcr = [r for r in read_jsonl(QC_LOG) if r.get("at", "") >= week]
    if qcr:
        failed = [r for r in qcr if not r["pass"]]
        print(f"QC last 7 days: {len(qcr) - len(failed)} passed, {len(failed)} held back as drafts")
        for r in failed[:10]:
            print(f"  QC held: {r.get('title')}: {'; '.join(r['problems'][:3])}")
    etsy_new = [r for r in recent if r.get("status") == "etsy_draft"]
    if etsy_new:
        print(f"Etsy drafts waiting for alberto to review and publish in Printify: {[r.get('design_name') for r in etsy_new]}")
    for r in sup:
        if r["action"] == "escalate":
            print(f"  NEEDS ALBERTO: {r['from']}: {r['summary']}")
    if os.environ.get("PRINTIFY_TOKEN") and os.environ.get("PRINTIFY_SHOP_ID"):
        orders = pf("GET", f"/shops/{os.environ['PRINTIFY_SHOP_ID']}/orders.json")
        data = orders.get("data", [])
        stuck = [o["id"] for o in data if o.get("status") in ("on-hold", "payment-not-received")]
        print(f"Printify orders on first page: {len(data)}; needing attention: {stuck}")
        for o in data:
            if o.get("created_at", "")[:10] >= week[:10] or o.get("status") not in ("fulfilled", "canceled"):
                print(f"  order {o.get('metadata', {}).get('shop_order_label', o['id'])}: {o.get('status')}, "
                      f"created {o.get('created_at', '')[:10]}, total ${o.get('total_price', 0) / 100:.2f}")


if __name__ == "__main__":
    ensure_shop_id()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    {"run": cmd_run, "discover": cmd_discover, "report": cmd_report, "new-niche": cmd_new_niche,
     "retire": cmd_retire, "etsy": cmd_etsy}[cmd]()
