id: T001
lane: thumbnails
tier: 2
status: review (alberto)
owner_gate: approve (alberto picks which pieces go on the gig)
brief: Build 10 original portfolio thumbnails before launching the thumbnail gig. 1280x720, under 2 MB,
5 words or fewer, one focal point, readable at phone size. Use made-up channels and topics across popular
small-creator niches (gaming, cooking, fitness, tech review, finance basics, travel, DIY, education). No real
people's faces or celebrity likeness: use Gemini-made original characters, objects or scenes. Skills:
thumbnail-design, image-prompt, nano-banana, canva. Tools: bread-tools thumbs/thumb.py, qa/qc.py.
Output to assets/thumbnails/portfolio/. Gemini cost counts against the $5/month cap: draft cheap, finalize
the best 10.

## Notes
- 2026-12-17 Designer: 10 backgrounds made free in the Gemini app (no API spend), text added with
  thumb.py (Anton font), all 1280x720 JPG under 300 KB. QA (qa/qc.py): 10 pass, 0 warn, 0 fail. Files and
  portfolio-grid.jpg in assets/thumbnails/portfolio/. Gate: alberto picks the gig gallery (recommend all 10).
- 2026-12-17 alberto: pets and fitness looked too obviously AI. Redone as realistic photos (real skin and fur,
  natural light); fitness title moved to the bottom so it clears the face. QC now has an "obvious AI look"
  check (Gemini score; fails at 6+, or 5+ with a person/animal) and, offline, asks a human to confirm any
  shot with a person or animal. Prompts in thumb.py/portfolio.py now demand a real-photo look for living subjects.
- 2026-12-17 Expanded to 16 to cover all 12 proven layout types (research/winners-playbook.md): added burning
  question, versus, close-up reaction, humor, emotional moment, quote. All realistic Gemini photos of made-up
  people, navy/black + neon yellow. Text layout now picks the split that gives the biggest type (checked at
  120px wide). Versus uses price labels (thumb.add_labels). QA: 9 pass, 7 warn (warns = "human confirms
  people/pets don't look AI" until the Gemini review runs), 0 fail.
