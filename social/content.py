"""Pure logic: products feed, picking what to post, filling hooks and captions, scheduling slots.
No network calls here except fetch_products (Shopify), so it is easy to test."""
from __future__ import annotations

import datetime as dt
import json
import random
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parent
NICHES = PIPELINE / "data" / "niches"


def load_yaml(name: str) -> dict:
    return yaml.safe_load((HERE / name).read_text())


# ---------------------------------------------------------------- products

def guess_niche(title: str, tags: list[str]) -> tuple[str, str]:
    """(niche, subject) from the pipeline's niche folders, by matching subjects in the title or tags."""
    text = " ".join([title] + tags).lower()
    best = ("_default", "")
    if NICHES.exists():
        for folder in sorted(NICHES.iterdir()):
            subj_file = folder / "subjects.txt"
            if not subj_file.exists():
                continue
            for s in subj_file.read_text().splitlines():
                s = s.strip()
                if s and not s.startswith("#") and re.search(rf"\b{re.escape(s.lower())}\b", text):
                    if len(s) > len(best[1]):
                        best = (folder.name, s)
    return best


def fetch_products(site: str) -> list[dict]:
    """Active products from Shopify with their main image, price and age."""
    import sys
    sys.path.insert(0, str(PIPELINE))
    import shopify  # noqa: E402  (pipeline/shopify.py)

    if not shopify.configured():
        return fetch_public_products(site)

    q = """query($after: String) { products(first: 100, after: $after, query: "status:active",
             sortKey: CREATED_AT, reverse: true) {
             pageInfo { hasNextPage endCursor }
             nodes { id title handle onlineStoreUrl tags createdAt isGiftCard
                     featuredMedia { preview { image { url } } }
                     priceRangeV2 { minVariantPrice { amount } } } } }"""
    out, after = [], None
    for _ in range(10):
        data = shopify.gql(q, {"after": after})["products"]
        for n in data["nodes"]:
            img = ((n.get("featuredMedia") or {}).get("preview") or {}).get("image") or {}
            if not img.get("url"):
                continue
            niche, subject = guess_niche(n["title"], n.get("tags") or [])
            out.append({"id": n["id"], "title": n["title"], "image": img["url"],
                        "url": f"{site.rstrip('/')}/products/{n['handle']}",
                        "price": float(n["priceRangeV2"]["minVariantPrice"]["amount"]),
                        "created_at": n["createdAt"], "niche": niche, "subject": subject,
                        "gift_card": bool(n.get("isGiftCard"))})
        if not data["pageInfo"]["hasNextPage"]:
            break
        after = data["pageInfo"]["endCursor"]
    return out


def fetch_public_products(site: str) -> list[dict]:
    """No Admin API keys needed: the storefront's public products.json lists every published product."""
    import requests
    out, page = [], 1
    while page <= 10:
        r = requests.get(f"{site.rstrip('/')}/products.json", params={"limit": 250, "page": page},
                         headers={"User-Agent": "bc-social"}, timeout=30)
        r.raise_for_status()
        items = r.json().get("products") or []
        for n in items:
            imgs = n.get("images") or []
            if not imgs:
                continue
            tags = n.get("tags") or []
            if isinstance(tags, str):
                tags = [t.strip() for t in tags.split(",") if t.strip()]
            niche, subject = guess_niche(n["title"], tags)
            prices = [float(v["price"]) for v in n.get("variants") or [] if v.get("price")]
            out.append({"id": f"gid://shopify/Product/{n['id']}", "title": n["title"], "image": imgs[0]["src"],
                        "url": f"{site.rstrip('/')}/products/{n['handle']}", "price": min(prices or [0]),
                        "created_at": n.get("created_at") or n.get("published_at"), "niche": niche,
                        "subject": subject, "gift_card": (n.get("product_type") or "").lower() == "gift card"})
        if len(items) < 250:
            break
        page += 1
    return out


def age_days(p: dict, now: dt.datetime) -> float:
    try:
        created = dt.datetime.fromisoformat(p["created_at"].replace("Z", "+00:00"))
    except Exception:
        return 999
    return (now - created).total_seconds() / 86400


# ---------------------------------------------------------------- history

def recent_products(log: list[dict], channel: str, days: int, now: dt.datetime) -> set[str]:
    cut = now - dt.timedelta(days=days)
    seen = set()
    for row in log:
        if row.get("channel") != channel:
            continue
        when = dt.datetime.fromisoformat(row["due_at"])
        if when >= cut:
            seen.update(row.get("product_ids", []))
    return seen


def pick_products(products: list[dict], avoid: set[str], k: int, rnd: random.Random,
                  same_niche: bool = True) -> list[dict]:
    """k products not featured recently, preferring one niche so the video tells one story."""
    fresh = [p for p in products if p["id"] not in avoid and not p.get("gift_card")] or \
            [p for p in products if not p.get("gift_card")]
    if not fresh:
        return []
    if same_niche:
        by_niche: dict[str, list[dict]] = {}
        for p in fresh:
            by_niche.setdefault(p["niche"], []).append(p)
        big = [ps for ps in by_niche.values() if len(ps) >= k]
        pool = rnd.choice(big) if big else fresh  # mixed niches beat a too-short video
    else:
        pool = fresh
    pool = pool[:]
    rnd.shuffle(pool)
    return pool[:k]


# ---------------------------------------------------------------- copy

def niche_info(hooks: dict, p: dict) -> dict:
    info = hooks["niches"].get(p.get("niche") or "_default") or hooks["niches"]["_default"]
    subject = p.get("subject") or ""
    subject_tag = re.sub(r"[^a-z0-9]", "", subject.lower())
    fill = {"subject": subject or "gift", "subject_tag": subject_tag or "giftideas"}
    who = info["who"].format(**fill) if subject else hooks["niches"]["_default"]["who"]
    tags = [t.format(**fill) for t in info["tags"]]
    return {"who": who, "who_short": info["who_short"], "subject": subject or "gift", "tags": tags}


def season_hooks(hooks: dict, today: dt.date, has_gift_card: bool) -> list[str]:
    md = today.strftime("%m-%d")
    out = []
    for s in hooks.get("seasons", []):
        a, b = s["start"], s["end"]
        inside = a <= md <= b if a <= b else (md >= a or md <= b)  # windows that wrap New Year
        if inside and (s.get("requires") != "gift_card" or has_gift_card):
            out += s["hooks"]
    return out


def price_label(price: float) -> str:
    return f"${price:,.2f}".replace(".00", "")


def shop_block(fmt: str, products: list[dict]) -> str:
    """Product names and prices, then the call to action. TikTok and Instagram captions can't hold
    clickable links, so the store link lives in each profile's bio and captions point there."""
    lines = []
    for i, p in enumerate(products):
        label = ("A: " if i == 0 else "B: ") if fmt == "this_or_that" else ""
        lines.append(f"{label}{short_title(p['title'])}, {price_label(p['price'])}")
    return "\n".join(lines) + "\n\nTap the link in our bio to shop. Printed to order and shipped in the US."


def build_video_plan(fmt: str, products: list[dict], hooks: dict, cfg: dict, rnd: random.Random,
                     today: dt.date, has_gift_card: bool = False) -> dict:
    """Everything the renderer and poster need for one video: hook, slides, caption, products."""
    spec = hooks["formats"][fmt]
    info = niche_info(hooks, products[0])
    price_cap = int(max(p["price"] for p in products) + 0.999)
    fill = {**info, "price": price_cap, "site": cfg["shop_label"]}
    pool = list(spec["hooks"])
    seasonal = [h for h in season_hooks(hooks, today, has_gift_card) if fmt in ("gift_for", "connie_pick")]
    if seasonal and rnd.random() < 0.5:
        pool = seasonal
    hook = rnd.choice(pool).format(**fill)
    slides = []
    for i, p in enumerate(products, 1):
        label = "AB"[i - 1] if fmt == "this_or_that" else None
        text = spec["slide"].format(n=i, title=short_title(p["title"]), label=label or "", **info)
        slides.append({"product_id": p["id"], "image": p["image"], "text": text, "label": label,
                       "price": price_label(p["price"]) if fmt != "this_or_that" else None})
    tags = list(dict.fromkeys(info["tags"] + hooks["brand_tags"]))[:5]
    caption = spec["caption"].format(**fill)
    caption = f"{caption}\n\n{shop_block(fmt, products)}\n\n" + " ".join(tags)
    return {"format": fmt, "hook": hook, "slides": slides, "caption": caption,
            "end_line": rnd.choice(hooks["end_card"]), "product_ids": [p["id"] for p in products],
            "link": products[0]["url"]}


def short_title(title: str, max_len: int = 46) -> str:
    """Product titles are written for search ("Corgi Mom Mug, Funny Corgi Gift for ..."): keep the first clause."""
    t = re.split(r"\s[-|–—]\s|,|\|", title)[0].strip()
    return t if len(t) <= max_len else t[: max_len - 1].rsplit(" ", 1)[0] + "…"


def build_pin_plan(p: dict, hooks: dict, cfg: dict, rnd: random.Random) -> dict:
    info = niche_info(hooks, p)
    title = rnd.choice(hooks["pin"]["titles"]).format(title=short_title(p["title"]), **info)
    desc = hooks["pin"]["description"].format(title=short_title(p["title"]), **info)
    tags = " ".join(t for t in info["tags"][:3])
    desc = f"{desc} Shop: {p['url']} {tags}"
    return {"format": "pin", "title": title[:100], "description": desc[:500], "image": p["image"],
            "product_ids": [p["id"]], "link": p["url"]}


def choose_format(cfg: dict, products: list[dict], rnd: random.Random, now: dt.datetime) -> str:
    weights = dict(cfg["video_formats"])
    if not any(age_days(p, now) < 4 for p in products):
        weights.pop("new_drop", None)
    real = [p for p in products if not p.get("gift_card")]
    if len(real) < 2:
        weights = {k: v for k, v in weights.items() if k in ("new_drop", "rate_it")} or {"rate_it": 1}
    names, w = zip(*[(k, v) for k, v in weights.items() if v > 0])
    return rnd.choices(names, weights=w, k=1)[0]


FORMAT_SIZE = {"connie_pick": 3, "gift_for": 4, "this_or_that": 2, "new_drop": 1, "rate_it": 1}


# ---------------------------------------------------------------- schedule

def open_slots(cfg: dict, channel: str, log: list[dict], now: dt.datetime) -> list[dt.datetime]:
    """Future posting times for this channel that are not taken yet, limited by Buffer's queue size."""
    ch = cfg["channels"][channel]
    tz = ZoneInfo(cfg["timezone"])
    taken = {row["due_at"] for row in log if row.get("channel") == channel}
    queued = sum(1 for row in log if row.get("channel") == channel and not row.get("dry")
                 and dt.datetime.fromisoformat(row["due_at"]) > now)
    room = max(0, cfg["max_queue_per_channel"] - queued)
    local_now = now.astimezone(tz)
    slots = []
    for day in range(cfg["days_ahead"]):
        date = (local_now + dt.timedelta(days=day)).date()
        for t in ch["times"]:
            hh, mm = map(int, t.split(":"))
            when = dt.datetime(date.year, date.month, date.day, hh, mm, tzinfo=tz)
            if when <= now + dt.timedelta(minutes=30):
                continue
            iso = when.astimezone(dt.timezone.utc).isoformat()
            if iso not in taken:
                slots.append(when.astimezone(dt.timezone.utc))
    return slots[:room]


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(row) + "\n")
