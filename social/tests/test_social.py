"""Run: python -m pytest social/tests -q   (from the pipeline folder)"""
import datetime as dt
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent))

import buffer as B  # noqa: E402
import content as C  # noqa: E402

UTC = dt.timezone.utc
CFG = C.load_yaml("config.yaml")
HOOKS = C.load_yaml("hooks.yaml")


def prod(i, niche="dog-breed-gifts", subject="Corgi", days_old=10, price=18.99):
    now = dt.datetime(2026, 12, 16, 12, tzinfo=UTC)
    return {"id": f"p{i}", "title": f"{subject} Mom Mug, Funny {subject} Gift", "image": "x.png", "url": f"u{i}",
            "price": price, "created_at": (now - dt.timedelta(days=days_old)).isoformat(), "niche": niche,
            "subject": subject, "gift_card": False}


def test_slots_respect_queue_cap_and_taken():
    now = dt.datetime(2026, 12, 16, 12, tzinfo=UTC)  # 4 AM Pacific
    slots = C.open_slots(CFG, "pinterest", [], now)
    assert len(slots) == CFG["max_queue_per_channel"]
    log = [{"channel": "pinterest", "due_at": slots[0].isoformat()}]
    again = C.open_slots(CFG, "pinterest", log, now)
    assert slots[0] not in again and len(again) == CFG["max_queue_per_channel"] - 1


def test_slots_are_pacific_times():
    now = dt.datetime(2026, 12, 16, 12, tzinfo=UTC)
    first = C.open_slots(CFG, "tiktok", [], now)[0]
    assert first.astimezone(C.ZoneInfo("America/Los_Angeles")).strftime("%H:%M") == "18:30"


def test_recent_products_blocks_repeats():
    now = dt.datetime(2026, 12, 16, tzinfo=UTC)
    log = [{"channel": "tiktok", "due_at": (now - dt.timedelta(days=3)).isoformat(), "product_ids": ["p1"]},
           {"channel": "tiktok", "due_at": (now - dt.timedelta(days=30)).isoformat(), "product_ids": ["p2"]},
           {"channel": "instagram", "due_at": now.isoformat(), "product_ids": ["p3"]}]
    assert C.recent_products(log, "tiktok", 14, now) == {"p1"}


def test_pick_products_prefers_one_niche_and_skips_gift_cards():
    ps = [prod(1), prod(2, subject="Dachshund"), prod(3, "hobby-humor", "fishing"), prod(4)]
    ps.append({**prod(9), "gift_card": True})
    picks = C.pick_products(ps, set(), 3, random.Random(1))
    assert len(picks) == 3 and len({p["niche"] for p in picks}) == 1
    assert all(not p["gift_card"] for p in picks)


def test_season_window_wraps_new_year_and_gift_card_rule():
    assert C.season_hooks(HOOKS, dt.date(2027, 1, 3), False)
    assert C.season_hooks(HOOKS, dt.date(2026, 12, 20), False) == []
    assert C.season_hooks(HOOKS, dt.date(2026, 12, 20), True)


def test_video_plan_fills_every_placeholder():
    for fmt, k in C.FORMAT_SIZE.items():
        plan = C.build_video_plan(fmt, [prod(i) for i in range(k)], HOOKS, CFG, random.Random(0),
                                  dt.date(2026, 12, 16))
        blob = plan["hook"] + plan["caption"] + "".join(s["text"] for s in plan["slides"])
        assert "{" not in blob and "}" not in blob, blob
        assert len(plan["slides"]) == k


def test_short_title():
    assert C.short_title("Corgi Mom Mug, Funny Corgi Gift for Dog Lovers") == "Corgi Mom Mug"


def test_choose_format_needs_new_product_for_new_drop():
    now = dt.datetime(2026, 12, 16, tzinfo=UTC)
    old = [prod(i, days_old=20) for i in range(5)]
    assert all(C.choose_format(CFG, old, random.Random(s), now) != "new_drop" for s in range(50))


def test_metadata_drops_unknown_keys(monkeypatch):
    schema = {"PostInputMetaData": {"pinterest": {"kind": "INPUT_OBJECT", "name": "PinterestPostMetaInput"}},
              "PinterestPostMetaInput": {"title": {}, "url": {}, "boardServiceId": {}}}
    monkeypatch.setattr(B, "input_fields", lambda n: schema.get(n, {}))
    out = B.build_metadata("pinterest", {"board": "b1", "title": "T", "url": "U", "nonsense": 1})
    assert out == {"pinterest": {"boardServiceId": "b1", "title": "T", "url": "U"}}
    assert B.build_metadata("tiktok", {"x": 1}) is None


def test_guess_niche_from_pipeline_subjects():
    niche, subject = C.guess_niche("Golden Retriever Dad Tee", [])
    assert (niche, subject) == ("dog-breed-gifts", "Golden Retriever")
