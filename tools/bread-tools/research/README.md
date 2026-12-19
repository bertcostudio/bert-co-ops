# Market research

Each week, before making new thumbnails, asset packs or store designs:

1. Look at best sellers by hand or with Claude reading public pages at a normal pace (no mass scraping):
   Etsy and Shopify stores in the niche, itch.io "Top sellers" under Game Assets, Fiverr's top thumbnail gigs,
   and the most-viewed YouTube videos in the niche.
2. Save screenshots of the listings that inspired you into `research/refs/<niche>/`.
   They are used ONLY by `qa/lookalike.py` to catch near-copies. Never give them to Gemini as inputs.
3. Fill in a copy of `trend-brief-template.md` and save it as `research/briefs/YYYY-MM-DD-<niche>.md`.
