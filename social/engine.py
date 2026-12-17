"""Bert & Connie's organic content engine.

  python social/engine.py demo                 # sample videos + pins from placeholder products (no keys needed)
  python social/engine.py make [--n 3]         # render from the live store into output/social/ for a look
  python social/engine.py make --brand bertco  # Bert Co. tip videos
  python social/engine.py run                  # daily: fill every Buffer queue (dry_run in config = render only)
  python social/engine.py buffer-check         # after connecting channels: ids, boards, accepted fields
  python social/engine.py cleanup              # remove hosted media older than cleanup_days

Costs $0: images come from the store's own product mockups and the logo, video is Pillow + ffmpeg,
copy comes from hooks.yaml (or the Claude Code CLI on the subscription), Buffer's free plan publishes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent))

import content as C  # noqa: E402
import social_qc as Q  # noqa: E402
import render as R  # noqa: E402

PIPELINE = HERE.parent
LOG = PIPELINE / "data" / "social_log.jsonl"
OUT = PIPELINE / "output" / "social"
MUSIC = HERE / "music"
MASCOTS = HERE / "assets" / "connie"


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def pipeline_paused() -> bool:
    try:
        import yaml
        return bool(yaml.safe_load((PIPELINE / "config.yaml").read_text()).get("paused"))
    except Exception:
        return False


def mascot(rnd: random.Random) -> Path | None:
    pics = [p for p in MASCOTS.glob("*") if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
    return rnd.choice(pics) if pics and rnd.random() < 0.6 else None


def maybe_claude_caption(cfg: dict, plan: dict) -> str:
    if cfg.get("copywriter") != "claude":
        return plan["caption"]
    try:
        import pod  # pipeline/pod.py, Claude Code CLI on the subscription
        text = pod.claude(pod.load_config(), f"""Rewrite this TikTok/Instagram caption for a small gift shop run by
Bert and his dog Connie (the "store manager"). Keep it under 220 characters, warm and a little funny, one question
to invite comments, no emojis spam (max 2), no claims about delivery dates, keep the hashtags at the end as given.
Return only the caption.\n\n{plan['caption']}""")
        return text.strip() or plan["caption"]
    except Exception as e:
        print(f"  claude caption skipped: {e}")
        return plan["caption"]


# ---------------------------------------------------------------- rendering

def render_video(plan: dict, out: Path, seed: int, rnd: random.Random, cfg: dict) -> Path:
    b = "bc"
    slides, durs = [R.slide_hook(b, plan["hook"], seed, mascot(rnd))], [1.9]
    s = plan["slides"]
    if plan["format"] == "this_or_that":
        slides.append(R.slide_versus(b, s[0]["image"], s[1]["image"], plan["hook"], seed + 1))
        durs.append(3.2)
    for i, sl in enumerate(s):
        slides.append(R.slide_product(b, sl["image"], sl["text"], sl["price"], seed + 2 + i, sl["label"]))
        durs.append(3.0 if len(s) == 1 else 2.1)
    slides.append(R.slide_end(b, plan["end_line"], cfg["shop_label"], seed + 9))
    durs.append(2.0)
    return R.video(slides, durs, out, MUSIC)


def render_pin(plan: dict, out: Path, seed: int, cfg: dict) -> Path:
    return R.save_png(R.pin("bc", plan["image"], plan["title"], cfg["shop_label"], seed), out)


def render_bertco(tip: dict, out: Path, seed: int) -> Path:
    slides = R.slide_tip("bertco", tip["hook"], tip["points"], seed)
    slides.append(R.slide_end("bertco", "Small tools, big time savings", "fiverr.com/bertcostudio", seed + 9))
    return R.video(slides, [2.2] + [2.4] * len(tip["points"]) + [2.0], out, MUSIC)


def video_plan(cfg, hooks, products, log, channel, rnd, when) -> dict | None:
    avoid = C.recent_products(log, channel, cfg["repeat_days"], when)
    fmt = C.choose_format(cfg, products, rnd, when)
    if fmt == "new_drop":
        new = [p for p in products if C.age_days(p, when) < 4 and p["id"] not in avoid and not p.get("gift_card")]
        picks = [rnd.choice(new)] if new else C.pick_products(products, avoid, 1, rnd)
    else:
        picks = C.pick_products(products, avoid, C.FORMAT_SIZE[fmt], rnd)
    if not picks:
        return None
    if len(picks) < C.FORMAT_SIZE[fmt]:
        fmt = "rate_it"
        picks = picks[:1]
    has_gc = any(p.get("gift_card") for p in products)
    return C.build_video_plan(fmt, picks, hooks, cfg, rnd, when.date(), has_gc)


# ---------------------------------------------------------------- demo products

def demo_products() -> list[dict]:
    """Placeholder 'mockups' drawn from the logo so the look can be checked before the store has products."""
    from PIL import Image, ImageDraw
    folder = OUT / "demo" / "fake-products"
    folder.mkdir(parents=True, exist_ok=True)
    items = [("Corgi Mom Mug", "dog-breed-gifts", "Corgi", 18.99), ("Golden Retriever Dad Tee", "dog-breed-gifts",
             "Golden Retriever", 27.99), ("Life Is Better With a Dachshund Mug", "dog-breed-gifts", "Dachshund", 18.99),
             ("Just One More Chapter Mug", "coffee-and-books", "", 17.99),
             ("Easily Distracted by Pickleball Tee", "hobby-humor", "pickleball", 26.99)]
    out = []
    badge = R.badge("bc", 420)
    for i, (title, niche, subj, price) in enumerate(items):
        p = folder / f"p{i}.png"
        im = Image.new("RGBA", (1000, 1000), (238, 236, 232, 255))
        d = ImageDraw.Draw(im)
        if "Mug" in title:
            d.rounded_rectangle((260, 260, 700, 800), 40, fill="white", outline=(200, 200, 200), width=6)
            d.arc((640, 380, 860, 640), -90, 90, fill="white", width=48)
            im.alpha_composite(badge.resize((360, 360)), (300, 350))
        else:
            d.polygon([(330, 200), (670, 200), (860, 330), (780, 450), (700, 400), (700, 860), (300, 860),
                       (300, 400), (220, 450), (140, 330)], fill=(30, 30, 34))
            im.alpha_composite(badge.resize((300, 300)), (350, 380))
        im.save(p)
        out.append({"id": f"demo-{i}", "title": title, "image": p, "url": f"https://bertandconnies.com/products/demo-{i}",
                    "price": price, "created_at": (now() - dt.timedelta(days=i * 2)).isoformat(),
                    "niche": niche, "subject": subj, "gift_card": False})
    return out


# ---------------------------------------------------------------- commands

def cmd_demo(args) -> None:
    cfg, hooks = C.load_yaml("config.yaml"), C.load_yaml("hooks.yaml")
    products = demo_products()
    folder = OUT / "demo"
    when = now()
    for i, fmt in enumerate(["connie_pick", "this_or_that", "new_drop"]):
        rnd = random.Random(i)
        k = C.FORMAT_SIZE[fmt]
        picks = [p for p in products if p["niche"] == "dog-breed-gifts"][:k] if k > 1 else products[:1]
        plan = C.build_video_plan(fmt, picks, hooks, cfg, rnd, when.date())
        path = render_video(plan, folder / f"{fmt}.mp4", i * 10, rnd, cfg)
        (folder / f"{fmt}.txt").write_text(f"HOOK: {plan['hook']}\n\nCAPTION:\n{plan['caption']}\n")
        print(f"video {path}")
    for i, p in enumerate(products[:2]):
        plan = C.build_pin_plan(p, hooks, cfg, random.Random(i))
        print(f"pin {render_pin(plan, folder / f'pin-{i}.png', i, cfg)}  [{plan['title']}]")
    tip = hooks["bertco"]["tips"][0]
    print(f"bertco {render_bertco(tip, folder / 'bertco-tip.mp4', 3)}")


def cmd_make(args) -> None:
    cfg, hooks = C.load_yaml("config.yaml"), C.load_yaml("hooks.yaml")
    folder = OUT / f"{now():%Y%m%d-%H%M%S}"
    if args.brand == "bertco":
        for i, tip in enumerate(hooks["bertco"]["tips"][: args.n]):
            path = render_bertco(tip, folder / f"bertco-{i + 1}.mp4", i)
            cap = hooks["bertco"]["caption"].format(site=cfg["bertco"]["site"]) + "\n\n" + " ".join(hooks["bertco"]["tags"])
            path.with_suffix(".txt").write_text(cap + "\n")
            print(path)
        return
    products = C.fetch_products(cfg["site"])
    rnd = random.Random()
    for i in range(args.n):
        plan = video_plan(cfg, hooks, products, [], "preview", rnd, now())
        if not plan:
            print("no products yet")
            return
        path = render_video(plan, folder / f"{i + 1}-{plan['format']}.mp4", i * 10, rnd, cfg)
        path.with_suffix(".txt").write_text(f"HOOK: {plan['hook']}\n\nCAPTION:\n{maybe_claude_caption(cfg, plan)}\n")
        print(path)
    for i, p in enumerate(rnd.sample(products, min(args.n, len(products)))):
        plan = C.build_pin_plan(p, hooks, cfg, rnd)
        print(render_pin(plan, folder / f"pin-{i + 1}.png", i, cfg))


def cmd_run(args) -> None:
    cfg, hooks = C.load_yaml("config.yaml"), C.load_yaml("hooks.yaml")
    if cfg.get("paused") or pipeline_paused():
        print("paused")
        return
    dry = cfg["dry_run"] or args.dry
    log = C.read_jsonl(LOG)
    real_log = [r for r in log if not r.get("dry") and not r.get("held")]
    products = C.fetch_products(cfg["site"])
    if not products:
        print("no active products in the store yet; nothing to post")
        return
    rnd = random.Random()
    folder = OUT / f"{now():%Y%m%d}"
    import buffer as B
    org = None if dry else B.organization_id()
    made = 0
    for name, ch in cfg["channels"].items():
        if not ch.get("enabled"):
            continue
        if not dry and not ch.get("buffer_channel_id"):
            print(f"{name}: no buffer_channel_id in config yet, skipped")
            continue
        slots = C.open_slots(cfg, name, real_log, now())
        if dry:
            slots = slots[:2]
        if cfg.get("max_new_per_channel"):
            slots = slots[:int(cfg["max_new_per_channel"])]
        for when in slots:
            if ch["kind"] == "video":
                plan = video_plan(cfg, hooks, products, real_log, name, rnd, when)
                if not plan:
                    break
                text = maybe_claude_caption(cfg, plan)
                path = render_video(plan, folder / f"{name}-{when:%m%d-%H%M}.mp4", rnd.randint(0, 999), rnd, cfg)
            else:
                avoid = C.recent_products(real_log, name, cfg["pin_repeat_days"], when)
                picks = C.pick_products(products, avoid, 1, rnd, same_niche=False)
                if not picks:
                    break
                plan = C.build_pin_plan(picks[0], hooks, cfg, rnd)
                text = plan["description"]
                path = render_pin(plan, folder / f"{name}-{when:%m%d-%H%M}.png", rnd.randint(0, 999), cfg)
            row = {"ts": now().isoformat(), "channel": name, "service": ch["service"], "kind": ch["kind"],
                   "format": plan["format"], "product_ids": plan["product_ids"], "due_at": when.isoformat(),
                   "file": str(path.relative_to(PIPELINE)), "text": text}
            res = Q.check_post(path, ch["service"], ch["kind"], text, title=plan.get("title", ""),
                               link=plan.get("link", ""), channel=name, log=real_log,
                               live_links=(cfg.get("qc") or {}).get("live_links", True) and not dry)
            row["qc"] = res
            if not res["ok"]:
                row["held"] = True
                if dry:
                    row["dry"] = True
                C.append_jsonl(LOG, row)
                print(f"[qc hold] {name} {when:%a %H:%M} {plan['format']}: {'; '.join(res['errors'])}")
                continue
            for w in res["warnings"]:
                print(f"[qc warn] {name} {path.name}: {w}")
            if dry:
                row["dry"] = True
                print(f"[dry] {name} {when:%a %H:%M} UTC {plan['format']} -> {path.name}")
            else:
                gid = None
                if cfg.get("hosting") == "shopify":
                    url, gid = B.host_on_shopify(path, plan.get("hook") or plan.get("title", ""))
                    asset = B.upload_from_url(url, path.name, org)
                else:
                    asset = B.upload_file(path, org)
                wanted = dict(cfg["service_metadata"].get(ch["service"]) or {})
                if ch["service"] == "pinterest":
                    wanted.update({"title": plan["title"], "url": plan["link"]})
                elif ch["service"] == "youtube":
                    wanted.update({"title": plan.get("hook", "")[:95]})
                meta = B.build_metadata(ch["service"], wanted)
                post_id = B.create_post(ch["buffer_channel_id"], text, when.isoformat().replace("+00:00", "Z"),
                                        asset, "video" if ch["kind"] == "video" else "image", meta)
                row.update({"buffer_post_id": post_id, "shopify_file": gid,
                            "music": ch["kind"] == "video" and ("library" if any(MUSIC.glob("*.mp3")) else False),
                            "caption_v": 3})
                real_log.append(row)
                print(f"{name} {when:%a %H:%M} UTC {plan['format']} -> buffer {post_id}")
            C.append_jsonl(LOG, row)
            made += 1
    print(f"done: {made} item(s){' (dry run)' if dry else ''}")


def cmd_buffer_check(args) -> None:
    import buffer as B
    org = B.organization_id()
    print(f"organization: {org}")
    for c in B.channels(org):
        print(f"  {c['service']:10} {c['id']}  {c.get('displayName') or c['name']}  paused={c['isQueuePaused']}")
    root = B.input_fields("PostInputMetaData")
    for svc, t in sorted(root.items()):
        print(f"  metadata.{svc}: {sorted(B.input_fields(B._named(t) or ''))}")
    print("  CreatePostInput:", sorted(B.input_fields("CreatePostInput")))
    ch_fields = B.gql('query { __type(name: "Channel") { fields { name } } }')["__type"]["fields"]
    print("  Channel fields:", [f["name"] for f in ch_fields])


def cmd_doctor(args) -> None:
    """Checks every outside dependency and writes data/social_doctor.json (committed by the workflow)."""
    out: dict = {"ts": now().isoformat()}
    try:
        import shopify
        d = shopify.gql("{ currentAppInstallation { accessScopes { handle } } shop { name primaryDomain { url } } }")
        out["shopify_scopes"] = sorted(s["handle"] for s in d["currentAppInstallation"]["accessScopes"])
        out["shop"] = d["shop"]
        out["products"] = len(C.fetch_products(C.load_yaml("config.yaml")["site"]))
    except Exception as e:  # noqa: BLE001
        out["shopify_error"] = str(e)[:400]
    try:
        import buffer as B
        org = B.organization_id()
        out["buffer_org"] = org
        out["channels"] = B.channels(org)
        def tfields(name):
            t = B.gql('query($n: String!) { __type(name: $n) { kind fields { name type { name kind ofType { name kind ofType { name kind } } } } possibleTypes { name } } }', {"n": name})["__type"]
            return t
        out["Channel"] = tfields("Channel")
        names = set()
        for f in (out["Channel"] or {}).get("fields") or []:
            t = f["type"]
            while t and not t.get("name"):
                t = t.get("ofType")
            if t and t.get("name"):
                names.add(t["name"])
        all_types = B.gql("{ __schema { types { name } } }")["__schema"]["types"]
        names |= {t["name"] for t in all_types if any(k in t["name"] for k in ("Board", "Pinterest", "Upload", "Asset"))}
        out["types"] = {n: tfields(n) for n in sorted(names) if not n.startswith("__")}
        out["mutations"] = [f["name"] for f in B.gql('{ __type(name: "Mutation") { fields { name } } }')["__type"]["fields"]]
    except Exception as e:  # noqa: BLE001
        out["buffer_error"] = str(e)[:400]
    try:
        out["public_products"] = [p["url"] for p in C.fetch_public_products(C.load_yaml("config.yaml")["site"])]
    except Exception as e:  # noqa: BLE001
        out["public_products_error"] = str(e)[:300]
    try:
        import buffer as B
        import requests
        out["pinterest_boards"] = B.gql("""query($org: OrganizationId!) { channels(input: { organizationId: $org }) {
            id service metadata { ... on PinterestMetadata { boards { id serviceId name url } } } } }""",
            {"org": out.get("buffer_org")})["channels"]
        out["board_input_fields"] = sorted(B.input_fields("PinterestPostMetadataInput"))
        probe = {}
        org = out.get("buffer_org")
        probe["refresh_input"] = sorted(B.input_fields("RefreshPinterestBoardsInput"))
        try:
            probe["refresh"] = B.gql("""mutation($i: RefreshPinterestBoardsInput!) { refreshPinterestBoards(input: $i) {
                __typename ... on RefreshPinterestBoardsSuccess { boards { id serviceId name } } } }""",
                {"i": {"channelId": "6b21f14eb77058c040dd635e"}})
        except Exception as e:  # noqa: BLE001
            probe["refresh_error"] = str(e)[:300]
        import base64
        png = HERE / "assets" / "bc-badge.png"
        data = png.read_bytes()
        md = ",".join(f"{k} {base64.b64encode(v.encode()).decode()}" for k, v in
                      {"filename": png.name, "filetype": "image/png", "name": png.name,
                       "organizationId": org or "", "contentType": "image/png"}.items())
        auth = B._headers()["Authorization"]
        r = requests.post(B.UPLOADS, headers={"Authorization": auth, "Tus-Resumable": "1.0.0",
                                              "Upload-Length": str(len(data)), "Upload-Metadata": md}, timeout=60)
        probe["create"] = [r.status_code, dict(r.headers), r.text[:300]]
        loc = r.headers.get("Location")
        if loc:
            if loc.startswith("/"):
                loc = "https://uploads.buffer.com" + loc
            r2 = requests.patch(loc, headers={"Authorization": auth, "Tus-Resumable": "1.0.0", "Upload-Offset": "0",
                                              "Content-Type": "application/offset+octet-stream"}, data=data, timeout=120)
            probe["patch"] = [r2.status_code, dict(r2.headers), r2.text[:500]]
            r3 = requests.head(loc, headers={"Authorization": auth, "Tus-Resumable": "1.0.0"}, timeout=30)
            probe["head"] = [r3.status_code, dict(r3.headers)]
        out["buffer_upload_probe"] = probe
    except Exception as e:  # noqa: BLE001
        out["buffer_probe_error"] = str(e)[:300]
    path = PIPELINE / "data" / "social_doctor.json"
    path.write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: v for k, v in out.items() if k not in ("types", "Channel")}, indent=1, default=str)[:4000])


def cmd_remusic(args) -> None:
    """Re-renders queued videos that went out silent, with a music track, and swaps the file on the Buffer post."""
    cfg, hooks = C.load_yaml("config.yaml"), C.load_yaml("hooks.yaml")
    import buffer as B
    log = C.read_jsonl(LOG)
    products = {p["id"]: p for p in C.fetch_products(cfg["site"])}
    org = B.organization_id()
    rnd = random.Random()
    folder = OUT / f"{now():%Y%m%d}-music"
    done = 0
    for row in log:
        if (row.get("dry") or row.get("held") or row.get("kind") != "video" or not row.get("buffer_post_id")
                or (row.get("music") == "library" and row.get("caption_v") == 3) or dt.datetime.fromisoformat(row["due_at"]) < now() + dt.timedelta(minutes=40)):
            continue
        picks = [products[i] for i in row["product_ids"] if i in products]
        if len(picks) != len(row["product_ids"]):
            print(f"skip {row['buffer_post_id']}: product gone")
            continue
        when = dt.datetime.fromisoformat(row["due_at"])
        plan = C.build_video_plan(row["format"], picks, hooks, cfg, rnd, when.date(),
                                  any(p.get("gift_card") for p in products.values()))
        if row.get("caption_v") != 2 and "\n\nShop it:" in row["text"]:
            head, rest = row["text"].split("\n\nShop it:", 1)
            tags = rest.rsplit("\n\n", 1)[-1]
            row["text"] = f"{head}\n\n{C.shop_block(row['format'], picks)}\n\n{tags}"
        row["text"] = re.sub(r"\s*\b[\w-]+\.(?:com|shop|store)\b/?\S*", "", row["text"])
        path = render_video(plan, folder / f"{row['channel']}-{when:%m%d-%H%M}.mp4", rnd.randint(0, 999), rnd, cfg)
        res = Q.check_post(path, row["service"], "video", row["text"], link=plan.get("link", ""))
        if not res["ok"]:
            print(f"[qc hold] {row['buffer_post_id']}: {res['errors']}")
            continue
        ch = cfg["channels"][row["channel"]]
        meta = B.build_metadata(ch["service"], dict(cfg["service_metadata"].get(ch["service"]) or {}))
        asset = B.upload_file(path, org)
        B.edit_post_media(row["buffer_post_id"], asset, "video", row["text"],
                          when.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                          ch["buffer_channel_id"], meta)
        row["music"] = "library"
        row["caption_v"] = 3
        row["file"] = str(path.relative_to(PIPELINE))
        done += 1
        print(f"music added: {row['channel']} {when:%a %H:%M} -> {row['buffer_post_id']}")
    LOG.write_text("".join(json.dumps(r) + "\n" for r in log))
    print(f"done: {done} video(s) re-made with music")


def cmd_cleanup(args) -> None:
    cfg = C.load_yaml("config.yaml")
    import buffer as B
    log = C.read_jsonl(LOG)
    cut = now() - dt.timedelta(days=cfg["cleanup_days"])
    old = [r for r in log if r.get("shopify_file") and not r.get("cleaned")
           and dt.datetime.fromisoformat(r["due_at"]) < cut]
    if not old:
        print("nothing to clean")
        return
    B.delete_shopify_files([r["shopify_file"] for r in old])
    ids = {r["shopify_file"] for r in old}
    for r in log:
        if r.get("shopify_file") in ids:
            r["cleaned"] = True
    LOG.write_text("".join(json.dumps(r) + "\n" for r in log))
    print(f"removed {len(old)} hosted file(s)")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo")
    m = sub.add_parser("make")
    m.add_argument("--n", type=int, default=3)
    m.add_argument("--brand", choices=["bc", "bertco"], default="bc")
    r = sub.add_parser("run")
    r.add_argument("--dry", action="store_true")
    sub.add_parser("buffer-check")
    sub.add_parser("doctor")
    sub.add_parser("remusic")
    sub.add_parser("cleanup")
    a = ap.parse_args()
    {"demo": cmd_demo, "make": cmd_make, "run": cmd_run, "buffer-check": cmd_buffer_check, "doctor": cmd_doctor, "remusic": cmd_remusic,
     "cleanup": cmd_cleanup}[a.cmd](a)


if __name__ == "__main__":
    main()
