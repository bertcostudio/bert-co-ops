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
    buf = io.BytesIO(); Image.new("RGB", (64, 64), "white").save(buf, "PNG")
    png = buf.getvalue()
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
