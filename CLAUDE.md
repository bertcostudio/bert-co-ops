# Bert Co. ops: notes for Claude

## Skills (in `.claude/skills/`, vetted Dec 16 2026, all free/MIT or Apache-2.0)

Load these when the work fits. Sources and pinned commits: `.claude/skills/SOURCES.md`.

**Software, websites and dashboards for customers** (use whichever apply):
- `ponytail` (+ `ponytail-review`, `ponytail-audit`, `ponytail-debt`): smallest change that fully solves the task; no over-engineering.
- `ui-ux-pro-max`: pick a style, palette, fonts and UX rules (`python scripts/search.py ... --design-system`).
- `frontend-design` (Anthropic): distinctive, production-grade frontend that doesn't look generic.
- `design-taste-frontend` (taste): anti-slop landing pages and company sites. Needs Node 22+ and Chromium; its Stop hook only gates while a `.taste-skill/build.json` build is active.
- `unslop`: strip AI-sounding prose from site copy, emails and docs.

**Interpreting alberto's prompts**: `in-your-own-words`. Before starting a new or ambiguous ask, restate his goal and the problem in one or two plain sentences, then act on that reading.

**Taking in software requests from customers**: `grill-me` (mattpocock/skills). Interview the customer in rounds of numbered questions, each with our recommended answer, until the scope is settled; then quote.

**Daily operations**: `ops/DAILY_OPS.md` is the runbook for the daily run (do the work, escalate one step at a time).

**Marketing for every product line** (shop, software, clipping, thumbnails, assets): the marketing skills from coreyhaines31/marketingskills, e.g. `copywriting`, `copy-editing`, `social`, `seo-audit`, `ai-seo`, `cro`, `launch`, `pricing`, `offers`, `emails`, `cold-email`, `ad-creative`, `marketing-ideas`, `marketing-plan`, `product-marketing`, `video`, `directory-submissions`. Start with `marketing-council` or `marketing-plan` when unsure which applies.

Rules: some skills recommend paid tools (analytics, ad platforms, partner SaaS). Never sign up or pay for one without alberto's OK; the money rule is spend nothing until there are orders. Keep products and copy original.
