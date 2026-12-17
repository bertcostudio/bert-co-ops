import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pod

def test_round_up_99():
    assert pod.round_up_99(23.5) == 23.99
    assert pod.round_up_99(23.99) == 23.99
    assert pod.round_up_99(24.0) == 24.99
    assert pod.round_up_99(24.01) == 24.99

def test_price_floor_and_band():
    # mug cost $6.50 + ship $5.99 -> 12.49*1.6=19.98 -> 19.99, band min 16.99
    assert pod.price_cents(650, 599, 1.6, [16.99, 24.99]) == 1999
    # cheap item lifts to band minimum
    assert pod.price_cents(300, 200, 1.6, [16.99, 24.99]) == 1699
    # expensive 3XL tee: floor beats band max, never sells under floor
    assert pod.price_cents(1600, 700, 1.6, [24.99, 32.99]) == 3699
    # suggestion raises price but is capped at band max
    assert pod.price_cents(650, 599, 1.6, [16.99, 24.99], suggested=40) == 2499
    # suggestion below floor is ignored
    assert pod.price_cents(650, 599, 1.6, [16.99, 24.99], suggested=10) == 1999

def test_margin_positive_after_fees():
    for cost, ship in [(650, 599), (1200, 475), (2200, 900)]:
        p = pod.price_cents(cost, ship, 1.6, [0, 999]) / 100
        fee = p * 0.029 + 0.30
        assert p - (cost + ship) / 100 - fee > 0.25 * p

def test_caps(tmp_path, monkeypatch):
    monkeypatch.setattr(pod, "SPEND", tmp_path / "spend.jsonl")
    cfg = pod.load_config()
    cfg["phase"] = 1
    cfg["caps"]["phase1"]["gemini_usd_per_month"] = 0.1
    pod.charge(cfg, "gemini", "gemini_draft_image")
    pod.charge(cfg, "gemini", "gemini_draft_image")
    try:
        pod.charge(cfg, "gemini", "gemini_draft_image")
        assert False, "cap not enforced"
    except pod.CapReached:
        pass

def test_blocklist():
    assert pod.blocked("Corgi in a Disney castle") == "disney"
    assert pod.blocked("Corgi Mom watercolor") is None

def test_next_idea_skips_used(tmp_path, monkeypatch):
    monkeypatch.setattr(pod, "LOG", tmp_path / "log.jsonl")
    cfg = pod.load_config()
    a = pod.next_idea(cfg)
    pod.append_jsonl(pod.LOG, {"idea_key": a["idea_key"], "status": "draft", "at": "x"})
    assert a["idea_key"] in pod.used_ideas()
    assert a["subject"] in pod.lines(f"niches/{a['niche']}/subjects.txt")
    assert a["niche"] in cfg["niches"]

def test_niche_weight_zero_is_off():
    cfg = pod.load_config()
    cfg["niches"] = {k: 0 for k in cfg["niches"]}
    cfg["niches"]["hobby-humor"] = 1
    for _ in range(20):
        assert pod.next_idea(cfg)["niche"] == "hobby-humor"

def test_every_niche_has_files():
    cfg = pod.load_config()
    assert set(pod.active_niches(cfg)) == set(cfg["niches"])

def test_paused(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(pod, "load_config", lambda: {"paused": True})
    pod.cmd_run()
    assert "paused" in capsys.readouterr().out

def test_dry_run_end_to_end(tmp_path, monkeypatch):
    """Full run with Gemini and Claude faked: writes drafts, never calls Printify."""
    import io
    from PIL import Image
    png = _png((4000, 4000), (1000, 1000, 3000, 3000))
    monkeypatch.setattr(pod, "LOG", tmp_path / "log.jsonl")
    monkeypatch.setattr(pod, "SPEND", tmp_path / "spend.jsonl")
    monkeypatch.setattr(pod, "OUT", tmp_path / "out")
    monkeypatch.setattr(pod, "ROOT", tmp_path)
    monkeypatch.setattr(pod, "gemini_image", lambda cfg, prompt, final: png)
    monkeypatch.setattr(pod, "to_print_file", lambda b, **k: b)
    monkeypatch.setattr(pod, "pf", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Printify called")))
    def fake_json(cfg, prompt, image_png=None):
        if "image briefs" in prompt:
            return {"image_prompt": "a corgi", "design_name": "Happy Corgi Line Art"}
        if "quality and legal" in prompt:
            return {"pass": True, "reasons": [], "score": 7}
        return {"titles": {k: "t" for k in cfg["products"]}, "description_html": "<p>x</p>",
                "tags": ["corgi mug"], "suggested_price_usd": {}}
    monkeypatch.setattr(pod, "claude_json", fake_json)
    monkeypatch.setattr(pod, "_ORDERS", None)
    monkeypatch.delenv("PRINTIFY_TOKEN", raising=False)
    real_load = pod.load_config
    monkeypatch.setattr(pod, "load_config", lambda: {**real_load(), "dry_run": True})
    pod.cmd_run()
    rows = pod.read_jsonl(pod.LOG)
    assert len(rows) == pod.load_config()["caps"]["phase0"]["products_per_day"] and all(r["status"] == "draft" for r in rows)

def test_auto_phase_before_orders(monkeypatch):
    monkeypatch.setattr(pod, "_ORDERS", None)
    monkeypatch.delenv("PRINTIFY_TOKEN", raising=False)
    cfg = pod.load_config()
    assert cfg["phase"] == "auto" and pod.phase(cfg) == 0
    assert pod.caps(cfg)["gemini_usd_per_month"] <= 5
    monkeypatch.setattr(pod, "_ORDERS", 3)
    assert pod.phase(cfg) == 1
    monkeypatch.setattr(pod, "_ORDERS", 12)
    assert pod.phase(cfg) == 2

def test_retire_candidates():
    old = (pod.now() - pod.dt.timedelta(days=20)).isoformat()
    new = (pod.now() - pod.dt.timedelta(days=3)).isoformat()
    rows = [
        {"status": "published", "at": old, "idea_key": "a", "printify": {"mug": {"product_id": "1"}, "tee": {"product_id": "2"}}},
        {"status": "published", "at": new, "idea_key": "b", "printify": {"mug": {"product_id": "3"}}},
    ]
    got = pod.retire_candidates(rows, sold={"2"}, days=14, retired=set())
    assert got == [("a", "1")]
    assert pod.retire_candidates(rows, sold=set(), days=14, retired={"1", "2"}) == []


import support

def _order(total=25.0, refunded=0.0, fulfilled_days=None, status="FULFILLED", age_h=48):
    created = (pod.now() - pod.dt.timedelta(hours=age_h)).isoformat().replace("+00:00", "Z")
    o = {"id": "gid://shopify/Order/1", "name": "#1001", "createdAt": created, "displayFulfillmentStatus": status,
         "totalPriceSet": {"shopMoney": {"amount": str(total)}},
         "totalRefundedSet": {"shopMoney": {"amount": str(refunded)}}, "fulfillments": [], "transactions": []}
    return o

def test_refund_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(support, "SUPPORT_LOG", tmp_path / "s.jsonl")
    cfg = pod.load_config()
    d = support.refund_decision
    assert d(cfg, "damaged", _order(), True, 5)[0] is True
    assert d(cfg, "damaged", _order(), False, 5)[0] is False          # no photo
    assert d(cfg, "damaged", _order(total=80), True, 5)[0] is False   # over limit
    assert d(cfg, "damaged", _order(refunded=5), True, 5)[0] is False # already refunded
    assert d(cfg, "lost", _order(), False, 10)[0] is False            # too early
    assert d(cfg, "lost", _order(), False, 30)[0] is True
    assert d(cfg, "cancel", _order(status="UNFULFILLED", age_h=2), False, None)[0] is True
    assert d(cfg, "cancel", _order(status="UNFULFILLED", age_h=30), False, None)[0] is False
    assert d(cfg, "where_is_order", _order(), False, 5)[0] is False
    assert d(cfg, "damaged", None, True, 5)[0] is False
    for _ in range(5):
        pod.append_jsonl(support.SUPPORT_LOG, {"at": pod.now().isoformat(), "action": "refund", "amount": 20})
    assert d(cfg, "damaged", _order(), True, 5)[0] is False           # monthly cap

def test_claude_uses_subscription_cli(tmp_path, monkeypatch):
    import subprocess, types
    monkeypatch.setattr(pod, "SPEND", tmp_path / "spend.jsonl")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "x")
    seen = {}
    def fake_run(args, input, **k):
        seen["args"], seen["input"] = args, input
        return types.SimpleNamespace(returncode=0, stdout='{"is_error": false, "result": "{\\"pass\\": true}"}', stderr="")
    monkeypatch.setattr(subprocess, "run", fake_run)
    cfg = pod.load_config()
    assert pod.claude_json(cfg, "check", image_png=b"png") == {"pass": True}
    assert seen["args"][:2] == ["claude", "-p"] and "Read" in seen["args"]
    assert "image.png" in seen["input"]


def test_etsy_only_proven_sellers():
    rows = [
        {"status": "published", "at": "1", "idea_key": "a", "image_id": "i1", "printify": {"mug": {"product_id": "1"}}},
        {"status": "published", "at": "2", "idea_key": "b", "image_id": "i2", "printify": {"mug": {"product_id": "2"}}},
        {"status": "published", "at": "3", "idea_key": "c", "image_id": "i3", "printify": {"mug": {"product_id": "3"}}},
    ]
    got = pod.etsy_candidates(rows, sold={"1", "3"}, done={"c"}, limit=2)
    assert [r["idea_key"] for r in got] == ["a"]

def test_etsy_off_by_default(capsys):
    pod.cmd_etsy()
    assert "skipped" in capsys.readouterr().out


# ---------------------------------------------------------------- QC agent
import io as _io
import qc

DISC = "Original design created with AI assistance and printed to order by our production partner."
GOOD_DESC = ("<p>For the reader who says just one more chapter and means five. A cozy stack of books and coffee.</p>"
             "<p>11oz ceramic mug with a colored handle and interior. A sweet gift for book club friends.</p>"
             f"<p>{DISC}</p>")
GOOD_TAGS = ["book lover mug", "reading gift", "book club gift", "librarian gift", "teacher mug"]


def _png(size, box=None, mode="RGBA"):
    from PIL import Image, ImageDraw
    img = Image.new(mode, size, (0, 0, 0, 0) if mode == "RGBA" else (255, 255, 255))
    if box:
        ImageDraw.Draw(img).rectangle(box, fill=(20, 20, 20, 255) if mode == "RGBA" else (20, 20, 20))
    b = _io.BytesIO(); img.save(b, "PNG"); return b.getvalue()


def test_qc_design():
    assert qc.check_design(_png((4000, 4000), (1000, 1000, 3000, 3000))) == []
    assert any("too small" in x for x in qc.check_design(_png((1000, 1000), (200, 200, 800, 800))))
    assert any("nearly empty" in x for x in qc.check_design(_png((4000, 4000))))
    assert any("whole canvas" in x for x in qc.check_design(_png((4000, 4000), (0, 0, 4000, 4000))))
    assert any("transparent" in x for x in qc.check_design(_png((4000, 4000), (10, 10, 50, 50), mode="RGB")))


def test_qc_listing():
    title = "Just One More Chapter Mug, Book Lover Coffee Mug"
    assert qc.check_listing(title, GOOD_DESC, GOOD_TAGS, DISC, ["disney"]) == []
    assert any("missing the AI" in x for x in qc.check_listing(title, GOOD_DESC.replace(DISC, ""), GOOD_TAGS, DISC, []))
    assert any("handmade" in x for x in qc.check_listing("Handmade " + title, GOOD_DESC, GOOD_TAGS, DISC, []))
    assert any("disney" in x for x in qc.check_listing(title + " Disney", GOOD_DESC, GOOD_TAGS, DISC, ["disney"]))
    assert any("tags" in x for x in qc.check_listing(title, GOOD_DESC, GOOD_TAGS[:2], DISC, []))
    long = GOOD_TAGS + ["easily distracted by birds"]
    assert qc.check_listing(title, GOOD_DESC, long, DISC, []) == []
    assert any("20 characters" in x for x in qc.check_listing(title, GOOD_DESC, long, DISC, [], etsy=True))


def test_qc_prices():
    band = [16.99, 24.99]
    ok = [{"id": 1, "price": 1799, "cost": 640}]
    assert qc.check_prices(ok, {1: 729}, band, 0.35) == []
    assert any("band minimum" in x for x in qc.check_prices([{"id": 1, "price": 999, "cost": 640}], {}, band, 0.35))
    assert any("margin" in x for x in qc.check_prices([{"id": 1, "price": 1799, "cost": 1500}], {}, band, 0.35))
    assert qc.check_prices([{"id": 1, "price": 100, "cost": 640, "is_enabled": False}], {}, band, 0.35) == []


def test_qc_mockup():
    assert qc.check_mockup(lambda p, i: {"pass": True, "score": 8}, b"x", "mug", "t", "") == ([], 8)
    probs, _ = qc.check_mockup(lambda p, i: {"pass": False, "reasons": ["text cut off"]}, b"x", "mug", "t", "")
    assert probs == ["mockup: text cut off"]


def test_failed_qc_is_never_published(tmp_path, monkeypatch):
    monkeypatch.setattr(pod, "QC_LOG", tmp_path / "qc.jsonl")
    calls = []
    prod = {"id": "p1", "title": "Corgi Line Art Mug, Minimalist Corgi Coffee Mug", "description": GOOD_DESC,
            "tags": GOOD_TAGS, "variants": [{"id": 1, "price": 1799, "cost": 640, "is_enabled": True}],
            "images": [{"src": "http://x/m.png", "is_default": True}]}
    def fake_pf(method, path, **kw):
        calls.append((method, path))
        return prod if method in ("POST", "GET") and "publish" not in path else {}
    monkeypatch.setattr(pod, "pf", fake_pf)
    monkeypatch.setattr(pod, "pick_variants", lambda bp, pp, c: [{"id": 1}])
    monkeypatch.setattr(pod, "shipping_cents", lambda bp, pp: {1: 729})
    monkeypatch.setattr(pod, "first_mockup_png", lambda s, p: b"png")
    cfg = pod.load_config()
    cfg["disclosure_line"] = DISC
    cfg["products"]["mug"].update(blueprint_id=635, print_provider_id=99)
    listing = {"titles": {"mug": prod["title"]}, "description_html": GOOD_DESC, "tags": GOOD_TAGS}

    monkeypatch.setattr(pod, "claude_json", lambda c, p, i=None: {"pass": False, "reasons": ["art cropped"], "score": 7})
    r = pod.create_product(cfg, "mug", "img", listing, None, shop="s")
    assert r["qc_pass"] is False and not any("publish" in c[1] for c in calls)

    calls.clear()
    monkeypatch.setattr(pod, "claude_json", lambda c, p, i=None: {"pass": True, "score": 8})
    r = pod.create_product(cfg, "mug", "img", listing, None, shop="s")
    assert r["qc_pass"] is True and any("publish" in c[1] for c in calls)
    assert len(pod.read_jsonl(tmp_path / "qc.jsonl")) == 2


def test_publish_hand_made_drafts(tmp_path, monkeypatch):
    monkeypatch.setattr(pod, "LOG", tmp_path / "log.jsonl")
    monkeypatch.setattr(pod, "QC_LOG", tmp_path / "qc.jsonl")
    monkeypatch.setenv("PRINTIFY_SHOP_ID", "s")
    good = {"id": "a", "blueprint_id": 635, "print_provider_id": 99, "updated_at": "u1",
            "title": "Corgi Line Art Mug, Minimalist Corgi Coffee Mug", "description": GOOD_DESC, "tags": GOOD_TAGS,
            "variants": [{"id": 1, "price": 1799, "cost": 640, "is_enabled": True}], "images": [],
            "external": {"id": "", "handle": ""}}
    live = dict(good, id="b", external={"id": "x"})
    other = dict(good, id="c", blueprint_id=999)
    published = []
    def fake_pf(method, path, **kw):
        if path.endswith("products.json"):
            return {"data": [good, live, other]}
        if "publish" in path:
            published.append(path); return {}
        return good
    monkeypatch.setattr(pod, "pf", fake_pf)
    monkeypatch.setattr(pod, "shipping_cents", lambda bp, pp: {1: 729})
    monkeypatch.setattr(pod, "first_mockup_png", lambda s, p: b"png")
    prompts = []
    monkeypatch.setattr(pod, "claude_json", lambda c, p, i=None: prompts.append(p) or {"pass": True, "score": 8})
    cfg = pod.load_config(); cfg["disclosure_line"] = DISC
    rows = pod.publish_drafts(cfg)
    assert [r["status"] for r in rows] == ["published_draft"] and published == ["/shops/s/products/a/publish.json"]
    assert "spelled correctly" in prompts[0]
    assert pod.live_count() == 1

    # a held-back draft is not re-checked until it is edited
    monkeypatch.setattr(pod, "claude_json", lambda c, p, i=None: {"pass": False, "reasons": ["blurry"]})
    good["id"] = "d"; published.clear()
    assert pod.publish_drafts(cfg)[0]["status"] == "qc_failed"
    assert pod.publish_drafts(cfg) == [] and published == []
    good["updated_at"] = "u2"
    assert len(pod.publish_drafts(cfg)) == 1


def test_qc_listing_handles_html_entities():
    desc = GOOD_DESC.replace(DISC, DISC.replace(" ", "&nbsp;", 3))
    assert qc.check_listing("Just One More Chapter Mug, Book Lover Coffee Mug", desc, GOOD_TAGS, DISC, []) == []

def test_winners_first_and_skip_used(tmp_path, monkeypatch):
    monkeypatch.setattr(pod, "LOG", tmp_path / "log.jsonl")
    w = tmp_path / "winners.yaml"
    w.write_text('winners:\n  - {niche: dog-breed-gifts, subject: Corgi, style: "line art", phrase: "{subject} Mama"}\n'
                 '  - {niche: no-such-niche, subject: X, style: "y"}\n')
    monkeypatch.setattr(pod, "WINNERS", w)
    cfg = pod.load_config()
    cfg["winners_share"] = 1
    a = pod.next_idea(cfg)
    assert a["source"] == "winners" and a["subject"] == "Corgi" and a["phrase"] == "Corgi Mama"
    pod.append_jsonl(pod.LOG, {"idea_key": a["idea_key"], "status": "draft", "at": "x"})
    assert pod.next_idea(cfg).get("source") != "winners"   # used up, and unknown niches are ignored

def test_seed_winners_are_valid():
    cfg = pod.load_config()
    rows = pod.winner_ideas(cfg, set())
    assert len(rows) >= 5
    for r in rows:
        assert pod.blocked(" ".join(str(v) for v in r.values())) is None


def test_brand_line_drafts_are_left_for_alberto(tmp_path, monkeypatch):
    monkeypatch.setattr(pod, "LOG", tmp_path / "log.jsonl")
    monkeypatch.setattr(pod, "QC_LOG", tmp_path / "qc.jsonl")
    monkeypatch.setenv("PRINTIFY_SHOP_ID", "s")
    berner = {"id": "z", "blueprint_id": 635, "print_provider_id": 99, "updated_at": "u1", "title": "Berner Mug",
              "tags": ["Brand line", "berner mug"], "external": {"id": ""}}
    monkeypatch.setattr(pod, "pf", lambda m, p, **kw: {"data": [berner]} if p.endswith("products.json") else {})
    assert pod.publish_drafts(pod.load_config()) == []
