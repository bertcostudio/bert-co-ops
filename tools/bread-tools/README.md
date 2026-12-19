# bread-tools (Bert Co.)

Brand: **Bert Co.** for clipping, thumbnails and game assets. Change it with the `BREAD_BRAND` environment variable.

Free tools for three side businesses: clipping, YouTube thumbnails and game asset packs.
Gemini makes every image. Everything runs on your own computer at no cost beyond Gemini usage
(about $0.04 per image on the paid API, or the free tier while volume is low).

| Tool | What it does |
|---|---|
| `clipper/clip.py` | Long video in, vertical 1080x1920 clips out, with word-by-word captions, loudness fixed, and the ad disclosure on screen. Also writes a title and post caption for each clip. |
| `thumbs/thumb.py` | A short brief in, 3 thumbnail options out, with bold text, a phone-size readability check and a review sheet. |
| `assets/pack.py` | A pack spec in, a ready-to-sell zip out: transparent PNGs in 3 sizes, sprite sheets, a store preview image, license and readme with the AI disclosure. Flags items that don't match the pack's style. |
| `qa/qc.py` | The quality-control agent. Runs automatically at the end of every tool, or by hand: `python qa/qc.py clips|thumbs|assets <folder>`. Clips: 1080x1920 H.264, length, file size, loudness (-14 LUFS), dead air, silent start, black or frozen frames, ad disclosure, caption length, risky wording, duplicate titles. Thumbnails: 1280x720, under 2 MB, contrast at phone size, colour, max 4 words, busy time-stamp corner. Asset packs: every size present, transparent corners, background fringe, empty or cropped icons, license, AI disclosure, zip contents, lookalike check. With a Gemini key it adds a free AI review. FAIL means don't ship. |
| `qa/lookalike.py` | Rejects anything that looks like a reference listing from research, or (with Gemini) shows a trademarked character or logo. Run it before listing or delivering anything. |

## One-time setup (about 20 minutes)

1. Install **Python 3.11+** (python.org) and **ffmpeg**
   - Windows: `winget install Gyan.FFmpeg`
   - Mac: `brew install ffmpeg`
2. In this folder:
   ```
   python -m venv .venv
   # Windows: .venv\Scripts\activate     Mac/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. Get a Gemini API key at https://aistudio.google.com/apikey and set it:
   - Windows (PowerShell): `setx GEMINI_API_KEY "your-key"` then open a new terminal
   - Mac/Linux: add `export GEMINI_API_KEY="your-key"` to `~/.zshrc` or `~/.bashrc`
   - In Google Cloud billing, set a budget alert (for example $10/month) before turning on billing.
4. Install the Anton font from `fonts/` (double-click it, then Install) so captions render in it.

## Daily use

**Clips** (only from campaigns or creators that give you rights):
```
python clipper/clip.py "<campaign source video URL or file>" --n 8 --disclosure "#ad" --brief "<what the campaign wants>"
python clipper/clip.py gameplay.mp4 --layout fit --n 5     # gameplay: keeps the full frame over a blurred background
```
Twitch VODs: find the moments chat went wild for first, then clip around them:
```
python clipper/chat_spikes.py https://www.twitch.tv/videos/<id> --out output/spikes.json
python clipper/clip.py https://www.twitch.tv/videos/<id> --chat output/spikes.json --n 8
```
More on streamer picking and Opus Clip as a second opinion: `research/clipping-tools.md`.
Clips and `clips.json` (titles, hooks, captions) land in `output/clips/<video>/`. Watch each one, post it, and submit
the link to the campaign within 30 minutes. Never buy views.
The first run downloads the Whisper speech model (about 500 MB for `small`). Use `--whisper base` on a slow PC.

**Thumbnails:**
```
python thumbs/thumb.py examples/thumb-brief.json
```
Copy `examples/thumb-brief.json` for each order. Put the client's face photo next to it and set `"face_photo"`.
Open `review-sheet.jpg`: big version on the left, phone-size on the right. Deliver the one that reads best.

**Asset packs:**
```
python assets/pack.py examples/asset-spec.json
python qa/lookalike.py output/packs/<pack>/pack/256px --refs research/refs/<niche>
```
Re-run `pack.py` after deleting any bad raw images in `output/packs/<pack>/raw/`: it only regenerates what's missing.
Then list it on itch.io with `templates/itch-asset-listing.md`.

## Rules built in
- Research first (`research/README.md`), then original concepts. Reference images are never fed to Gemini.
- The lookalike check rejects near-copies and trademarks. Its hash threshold is 20; real look-alikes score 0-15 and
  unrelated images 40+.
- Clips carry the campaign's ad disclosure. itch.io packs carry the AI disclosure (required).
- Fiverr: AI is allowed, but work must be customized, and you must honor a buyer's request for no AI.

## Model settings
Defaults: `gemini-3.1-flash-image` for images, `gemini-flash-latest` for text. Override with the
`GEMINI_IMAGE_MODEL` and `GEMINI_TEXT_MODEL` environment variables if Google renames models.
