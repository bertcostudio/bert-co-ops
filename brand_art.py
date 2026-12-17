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


if __name__ == "__main__":
    for job in (sys.argv[1:] or list(JOBS)):
        run(job, 2)
