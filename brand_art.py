"""One-off brand art with Gemini (Berner line). Run by .github/workflows/brand-art.yml.
Each job makes `n` variants into assets/shopify/berner/; spend is logged like the nightly run."""
import base64, os, sys, pathlib, requests
import pod

OUT = pathlib.Path("assets/shopify/berner")
JOBS = {
    "connie-no-text": {
        "image": OUT / "connie-logo-source.png",
        "prompt": ("Edit this round badge illustration: remove all lettering (the curved words at the bottom). "
                   "Keep the dog, the purple wizard hat with gold stars, the sparkle, the purple and gold rings and "
                   "the cream background exactly as they are. Where the lettering was, continue the dog's white chest "
                   "fur and the cream background naturally. No text anywhere. Square image, plain white outside the badge."),
    },
    "berner-sitting": {
        "image": None,
        "prompt": ("Flat vector illustration of a happy Bernese Mountain Dog sitting and facing forward, tongue out, "
                   "tricolor coat (black, rust and white) drawn with bold clean dark outlines and simple shapes, "
                   "a small gold star sparkle near its head, warm and friendly, sticker style for a T-shirt print, "
                   "centered and fully visible, isolated on a plain white background, no text, no frame."),
    },
}


def run(name: str, n: int) -> None:
    cfg = pod.load_config()
    job = JOBS[name]
    parts = [{"text": job["prompt"]}]
    if job["image"]:
        parts.append({"inline_data": {"mime_type": "image/png",
                                      "data": base64.b64encode(job["image"].read_bytes()).decode()}})
    for i in range(n):
        pod.charge(cfg, "gemini", "gemini_final_image")
        r = requests.post(f"{pod.GEMINI}/{cfg['models']['gemini_final']}:generateContent",
                          headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                          json={"contents": [{"parts": parts}],
                                "generationConfig": {"responseModalities": ["IMAGE"],
                                                     "imageConfig": {"aspectRatio": "1:1"}}}, timeout=180)
        r.raise_for_status()
        img = next((p.get("inlineData") or p.get("inline_data") for c in r.json().get("candidates", [])
                    for p in c.get("content", {}).get("parts", []) if p.get("inlineData") or p.get("inline_data")), None)
        if not img:
            print(f"{name} #{i + 1}: no image returned"); continue
        path = OUT / f"{name}-{i + 1}.png"
        path.write_bytes(base64.b64decode(img["data"]))
        print("saved", path)


LINE = [  # alberto's Berner brand line (Dec 17): permanent, never auto-published or retired
    {"kind": "mug", "art": "print-connie-badge.png", "scale": 0.42, "slug": "connie-mug",
     "title": "Connie the Wizard Berner Mug, Bernese Mountain Dog Coffee Mug",
     "body": "<p>Meet Connie, our Bernese Mountain Dog and the store manager of Bert &amp; Connie's. "
             "Here she is in her purple wizard hat, on a glossy 11 oz mug with a colored handle and inside.</p>"
             "<p>A cozy pick for Berner owners, dog moms and anyone who likes their coffee with a little magic.</p>"},
    {"kind": "tee", "art": "print-connie-badge.png", "scale": 0.75, "slug": "connie-tee",
     "title": "Connie the Wizard Berner Tee, Bernese Mountain Dog Shirt",
     "body": "<p>Connie, our Bernese Mountain Dog and store manager, in her starry purple wizard hat. "
             "Printed on a soft heavy cotton tee in classic colors.</p>"
             "<p>Made for Berner people and anyone whose dog is a little bit magic.</p>"},
    {"kind": "tee", "art": "print-berner-sitting.png", "scale": 0.6, "slug": "happy-berner-tee",
     "title": "Happy Bernese Mountain Dog Tee, Berner Lover Shirt",
     "body": "<p>A big, happy Bernese Mountain Dog sitting pretty, drawn in our own flat sticker style "
             "with a little gold sparkle. Printed on a soft heavy cotton tee.</p>"
             "<p>A gift for Berner owners, dog moms and dog dads.</p>"},
]
TAGS = ["Brand line", "Dog people", "bernese mountain dog", "berner gift", "berner mom", "dog lover gift",
        "dog mom gift", "bernese gift", "dog owner gift", "berner", "cute dog", "pet lover gift"]


def make_line() -> None:
    """Create the 3 brand-line products as unpublished Printify drafts and save their mockups."""
    cfg = pod.load_config()
    pod.ensure_shop_id()
    shop = os.environ["PRINTIFY_SHOP_ID"]
    uploads = {}
    for item in LINE:
        if item["art"] not in uploads:
            png = (OUT / item["art"]).read_bytes()
            uploads[item["art"]] = pod.pf("POST", "/uploads/images.json", json={
                "file_name": item["art"], "contents": base64.b64encode(png).decode()})["id"]
        kind = item["kind"]
        cfg["products"][kind]["scale"] = item["scale"]
        listing = {"titles": {kind: item["title"]}, "tags": TAGS,
                   "description_html": item["body"] + f"<p>{cfg['disclosure_line']}</p>"}
        res = pod.create_product(cfg, kind, uploads[item["art"]], listing, None, shop=shop, publish=False,
                                 phrase="")
        print(item["slug"], res)
        mock = pod.first_mockup_png(shop, res["product_id"])
        if mock:
            (OUT / f"mockup-{item['slug']}.jpg").write_bytes(mock)
        pod.append_jsonl(OUT / "line.jsonl", {"slug": item["slug"], **res})


def publish_line() -> None:
    """After alberto's yes: push the current copy from LINE, then publish the drafts to Shopify."""
    cfg = pod.load_config()
    pod.ensure_shop_id()
    shop = os.environ["PRINTIFY_SHOP_ID"]
    made = {r["slug"]: r["product_id"] for r in pod.read_jsonl(OUT / "line.jsonl")}
    for item in LINE:
        pid = made[item["slug"]]
        pod.pf("PUT", f"/shops/{shop}/products/{pid}.json", json={
            "title": item["title"], "tags": TAGS,
            "description": item["body"] + f"<p>{cfg['disclosure_line']}</p>"})
        pod.pf("POST", f"/shops/{shop}/products/{pid}/publish.json",
               json={"title": True, "description": True, "images": True, "variants": True,
                     "tags": True, "keyFeatures": True, "shipping_template": True})
        print("published", item["slug"], pid)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["line"]:
        make_line()
    elif args == ["publish-line"]:
        publish_line()
    elif args == ["status-line"]:
        pod.ensure_shop_id()
        shop = os.environ["PRINTIFY_SHOP_ID"]
        for r in pod.read_jsonl(OUT / "line.jsonl"):
            p = pod.pf("GET", f"/shops/{shop}/products/{r['product_id']}.json")
            print("status", r["slug"], "external:", p.get("external"), "locked:", p.get("is_locked"),
                  "visible:", p.get("visible"), "enabled:", sum(v["is_enabled"] for v in p["variants"]))
    else:
        for job in (args or list(JOBS)):
            run(job, 2)
