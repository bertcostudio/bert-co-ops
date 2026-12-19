#!/usr/bin/env python3
"""Reject near-copies before anything is listed, delivered or published.

Compares every candidate image with the reference images saved during market
research (best-selling listings that inspired the trend brief). References are
used ONLY for this comparison, never as inputs to generation.

Two checks:
1. Perceptual hashes (free, offline): catches the same composition, crops,
   recolors and small edits.
2. Gemini vision (with GEMINI_API_KEY): asks whether a candidate copies a
   reference's specific design, and whether it shows a trademarked character,
   logo or brand.

Rejected files are moved to <candidates>/_rejected and listed in lookalike-report.json.
Exit code 1 if anything was rejected.

Example: python qa/lookalike.py output/packs/my-pack/pack/256px --refs research/refs
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import imagehash
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bread_common import gemini_json, have_gemini  # noqa: E402

EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def flat(path: Path) -> Image.Image:
    im = Image.open(path)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        im = bg
    return im.convert("RGB")


def hashes(im: Image.Image):
    return (imagehash.phash(im), imagehash.dhash(im), imagehash.whash(im),
            imagehash.phash(im.transpose(Image.FLIP_LEFT_RIGHT)))


def hash_distance(a, b) -> int:
    pa, da, wa, fa = a
    pb, db, wb, _ = b
    return min(pa - pb, fa - pb) + (da - db) // 2 + (wa - wb) // 2


TRADEMARK_PROMPT = """You are a strict IP reviewer for a marketplace.
Image 1 is a CANDIDATE we made. {refs_note}
Answer in JSON with keys:
copies_reference (true/false: does the candidate copy the specific composition, character design,
  layout or distinctive details of any reference image, beyond sharing a general style or theme?),
which_reference (index or null),
trademark (true/false: does the candidate show a recognisable trademarked character, logo, brand,
  mascot or franchise element, e.g. from a game, film, sports team or company?),
trademark_what (string or null),
reason (one sentence)."""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("candidates", help="folder of images to check")
    ap.add_argument("--refs", help="folder of reference images from research")
    ap.add_argument("--threshold", type=int, default=20,
                    help="hash distance at or below this = too similar (lower is stricter about rejecting less)")
    ap.add_argument("--no-ai", action="store_true", help="skip the Gemini vision check")
    ap.add_argument("--dry-run", action="store_true", help="report only, don't move rejected files")
    a = ap.parse_args()

    cdir = Path(a.candidates)
    cands = sorted(p for p in cdir.rglob("*") if p.suffix.lower() in EXTS and "_rejected" not in p.parts)
    refs = sorted(p for p in Path(a.refs).rglob("*") if p.suffix.lower() in EXTS) if a.refs else []
    ref_h = {r: hashes(flat(r)) for r in refs}
    use_ai = have_gemini() and not a.no_ai
    if not use_ai:
        print("Gemini check off (no key or --no-ai): hash check only, trademark check skipped.")

    report = []
    for c in cands:
        ch = hashes(flat(c))
        nearest = min(((hash_distance(ch, h), r) for r, h in ref_h.items()), default=(999, None))
        row = {"file": str(c), "nearest_ref": str(nearest[1]) if nearest[1] else None,
               "hash_distance": nearest[0], "reasons": []}
        if nearest[0] <= a.threshold:
            row["reasons"].append(f"looks like {Path(nearest[1]).name} (distance {nearest[0]})")
        if use_ai:
            # send the 3 closest references so the model compares against the likeliest sources
            close = [r for _, r in sorted((hash_distance(ch, h), r) for r, h in ref_h.items())[:3]]
            note = (f"Images 2-{len(close) + 1} are REFERENCE listings (indexes 0-{len(close) - 1})."
                    if close else "There are no reference images; only do the trademark check.")
            try:
                v = gemini_json(TRADEMARK_PROMPT.format(refs_note=note), images=[c, *close])
                v = v[0] if isinstance(v, list) else v
                row["ai"] = v
                if v.get("copies_reference"):
                    row["reasons"].append(f"AI: copies a reference ({v.get('reason')})")
                if v.get("trademark"):
                    row["reasons"].append(f"AI: trademark ({v.get('trademark_what')})")
            except Exception as e:
                row["reasons"].append(f"AI check failed, review by hand: {e}")
        row["verdict"] = "reject" if row["reasons"] else "pass"
        report.append(row)
        print(f"{row['verdict'].upper():6} {c.name}" + (f"  <- {'; '.join(row['reasons'])}" if row["reasons"] else ""))

    rejected = [r for r in report if r["verdict"] == "reject"]
    if rejected and not a.dry_run:
        rej = cdir / "_rejected"
        rej.mkdir(exist_ok=True)
        for r in rejected:
            src = Path(r["file"])
            shutil.move(str(src), rej / src.name)
    (cdir.parent / f"lookalike-report-{cdir.name}.json").write_text(json.dumps(report, indent=2))
    print(f"\n{len(cands) - len(rejected)} passed, {len(rejected)} rejected. Report: {cdir / 'lookalike-report.json'}")
    sys.exit(1 if rejected else 0)


if __name__ == "__main__":
    main()
