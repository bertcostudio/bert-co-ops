# Social engine (Bert & Connie's, Bert Co.)

Free, daily, hands-off posting to TikTok, Instagram Reels (auto-shared to Facebook) and Pinterest.

How it works, every morning at 7 AM Pacific (GitHub Actions, `daily-social`):
1. Reads the store's active products from Shopify (title, mockup image, price, age).
2. For each channel, finds the open posting times in the next 7 days (Buffer's free plan holds 10 per channel).
3. For each open time, picks products not shown on that channel in 14 days (30 for pins), picks a format,
   fills a hook and caption from `hooks.yaml`, and renders a 10 to 12 second 1080x1920 video or a 1000x1500 pin
   (Pillow + ffmpeg, brand colors, Connie badge, Fraunces font).
4. Hosts the file on the store's Shopify Files CDN, hands it to Buffer, and schedules it. Buffer publishes.
5. Logs every post in `data/social_log.jsonl`; hosted files are deleted after 21 days.

Cost: $0. No image generation: it uses the product mockups the store pipeline already made, plus the logo.
Optional `assets/connie/` (Connie mascot scenes or real photos) and `music/` (tracks licensed for commercial use).

## Commands (from the pipeline folder)
```
python social/engine.py demo                 # sample output with placeholder products, no keys needed
python social/engine.py make --n 3           # preview from the live store
python social/engine.py make --brand bertco  # Bert Co. tip videos
python social/engine.py buffer-check         # after connecting Buffer: prints channel and board ids
python social/engine.py run                  # what the daily job runs
python -m pytest social/tests -q
```

## Turn it on
1. Secrets: `BUFFER_API_KEY` (Buffer > Settings > API). Shopify app scopes add `read_files`, `write_files`.
2. `buffer-check`, then paste the channel ids and the Pinterest board id into `config.yaml`.
3. One dry run (`dry_run: true` renders only; videos are in the run's "social" artifact). Then `dry_run: false`.

## Formats
`connie_pick` (Connie's 3 picks), `gift_for` (4 gifts for one kind of person), `this_or_that` (A or B, comment bait),
`new_drop` (products under 4 days old), `rate_it` (one design, "rate it 1 to 10"). Weights in `config.yaml`.
Seasonal hooks switch on by date (`hooks.yaml` > seasons). The gift card hook only runs if the store sells one.

## Rules
- Only official APIs: Buffer (an approved TikTok, Meta and Pinterest partner). No bots, no fake engagement,
  no follow/unfollow, no buying views.
- TikTok's own API only posts privately for personal scripts, so Buffer is the route to public posts.
- Never promise delivery dates in copy. Paid ads are not in this code: nothing until 3 sales, then max $5/day
  with alberto's yes.
