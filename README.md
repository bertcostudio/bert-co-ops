# Bert & Connie's store pipeline (Bert Co.)

A daily job that designs, lists, prices and publishes original products to Shopify through Printify, across any
number of niches (pets, hobbies, jobs, outdoors, books, and whatever the weekly niche job adds).
Gemini draws, Claude writes briefs, checks quality and writes listings, Printify prints and ships.

## One-time setup (alberto, about 2 hours)

1. **Shopify**: start the trial at shopify.com, pick Basic ($1/month for 3 months). Turn on Shopify Payments and add a bank account.
2. **Printify**: create a free account, install the Printify app from the Shopify App Store, connect the store.
   In Printify settings: turn on automatic order approval and add a card (this makes fulfillment hands-off).
3. **Printify token**: Printify > My Profile > Connections > generate a Personal Access Token (all scopes).
4. **Gemini key**: aistudio.google.com > Get API key. Turn on billing and set a $15/month budget alert in Google Cloud billing.
5. **Claude (no API bill)**: on your computer run `npm install -g @anthropic-ai/claude-code`, then `claude setup-token`
   and sign in with your Claude account (Pro or higher). It prints a long-lived token. The pipeline uses your
   subscription through the Claude Code CLI, so there is no Anthropic API cost.
6. **GitHub**: create a private repo and upload this folder. In repo Settings > Secrets and variables > Actions, add
   `GEMINI_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN`, `PRINTIFY_TOKEN`. Never paste keys into chat.
7. **Support inbox**: create a Gmail for the store (e.g. hello.bertandconnies@gmail.com), turn on 2-step verification,
   then make an App Password (Google Account > Security > App passwords). Add secrets `SUPPORT_EMAIL` and
   `SUPPORT_APP_PASSWORD`. Put this address on the store's contact page.
8. **Shopify API app** (for order lookups and hiding unsold products): in the Shopify Dev Dashboard (dev.shopify.com) create
   an app in the same organization as the store, give it the Admin API scopes `read_orders`, `write_orders`,
   `read_products`, `write_products`, and install it on the store. Add secrets `SHOPIFY_STORE`
   (yourstore.myshopify.com), `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET`.
9. **Shopify sales channels** (free): add "Google & YouTube" and "Pinterest" from the Shopify App Store. Both sync
   every product automatically, so Pinterest pins and Google Shopping listings need no extra code.

## First run (Claude can do these once the secrets exist)

```bash
pip install -r requirements.txt
python pod.py discover        # prints your shop id, fills blueprint and print provider ids in config.yaml
```

Add the printed shop id as the `PRINTIFY_SHOP_ID` secret. Then in GitHub, Actions > daily-products > Run workflow.
`dry_run: true` makes 3 designs and listings without publishing; download them from the run's "designs" artifact.
Once the style looks right, set `dry_run: false` in `config.yaml`. From then on it publishes daily at 14:17 UTC.

## Controls

| Setting in config.yaml | What it does |
| --- | --- |
| `paused: true` | stops everything |
| `dry_run` | true = drafts only, false = publish |
| `phase` | `auto` (default): phase0 caps until the first order, phase1 until 10 orders, then phase2. Or set 0, 1 or 2 by hand |
| `caps` | products per day, max live products, monthly Gemini and Claude spend |
| `pricing` | markup and price band per product |
| `niches` | which niches run and how much weight each gets; 0 turns one off |
| `data/niches/<name>/` | subjects, styles and phrases for each niche; add a folder to add a niche by hand |
| `max_niches` | the weekly `new-niche` job adds one Claude-proposed niche per week until this many |
| `data/blocklist.txt` | terms QA always rejects (brands, characters, trademarks) |
| `data/trends.md` | trend notes Claude reads for direction; refresh monthly |

Spend caps are enforced from estimated per-call costs in `cost_estimates_usd`; the budget alerts in Google Cloud
and the Anthropic console are the real backstop.

## Customer support drafter (support.py, every 3 hours)

Per the Mandate (CLAUDE.md), agents never send email and never refund. Claude reads new emails, matches them to
Shopify orders, and saves a reply for "where is my order", product questions and photo requests as a Gmail draft
that alberto reviews and sends. Refund requests are labeled `needs-alberto` with a recommendation: we recommend a
refund only when the order is under $40, not already refunded, under 5 refunds and $120 this month, and there is
a photo of damage, misprint or wrong item, no delivery 25 days after shipping, or a cancel request within 12
hours. Angry customers, chargebacks, legal threats, business offers and custom requests are labeled too.
It starts with `support.dry_run: true` (logs what it would draft in data/support.jsonl).

## QC agent (qc.py, every product)

Nothing goes live without passing QC. Each product is created in Printify as an unpublished draft, checked, and
only then published. A failure stays a draft and shows up in `data/qc.jsonl` and the weekly report.

| Check | What fails it | Cost |
|---|---|---|
| Design file | under 2400px, no transparent background, nearly empty, or a solid block | free (code) |
| Listing | title over 70 characters, short description, missing the AI + production-partner line, "handmade"/"official"/"free shipping" style claims, blocklisted terms, under 5 or duplicate tags; Etsy: over 13 tags or tags over 20 characters | free (code) |
| Price | any variant under its band minimum or under 35% margin after product cost and card fees | free (code) |
| Mockup | Claude looks at the real Printify mockup: cropped or off-center art, misspelled text, poor contrast on the product color, halos or blur, lookalikes of brands or other sellers, title not matching the image; or a sellability score under 6 | Claude subscription |

This is on top of the design QA that already runs on every Gemini image before it is used. Settings are under
`qc:` in `config.yaml`.

## Product rotation

`python pod.py retire` (runs daily) sets any product with no sales after 14 days to draft. It disappears from the
store but can be switched back on in Shopify at any time.

## Etsy (human-approved drafts)

Etsy removes listings posted by bots with no person involved (rules from Oct 22, 2026). So `python pod.py etsy`
(daily) copies up to 2 designs a day that already sold on Shopify into the Etsy shop on Printify, unpublished, with
the AI and production-partner disclosure in the description. alberto opens Printify > Bert & Connie's (Etsy) >
products, checks each draft, and clicks Publish (about 1 minute each). Setup: connect the Etsy shop in Printify,
add its shop id (from `python pod.py discover`) as the `PRINTIFY_ETSY_SHOP_ID` secret, set `etsy.enabled: true`.
Etsy charges $0.20 per published listing, which is why only proven sellers go there.

## Spending rule

Nothing is spent ahead of orders except the unavoidable minimum: Shopify ($1/month during the trial), the domain,
and Gemini image costs (phase0 hard cap $5 a month, 2 products a day; Gemini has no free API tier for images).
Claude runs on your existing subscription, so it adds no bill.
Printify charges only when a customer orders, out of that customer's payment. No ads, samples, inventory, paid apps
or Printify Premium. The pipeline has no code that can buy ads or samples.

## Pricing rule

Price = (Printify product cost + first-item US shipping) x 1.6, rounded up to .99, never below the band minimum.
Claude's suggested price can raise it up to the band maximum. Expensive variants (3XL) can exceed the band max so no
item ever sells under the margin floor.

## Originality

Bestsellers and trend sites inform `data/trends.md` (which breeds, products, styles, phrasing sell). Claude writes every
brief in its own words, Gemini draws from scratch, and QA rejects anything that resembles a brand, character, famous
artwork or a design it recognizes. Never feed another seller's image or exact phrase into the pipeline.

## Tests

`python -m pytest -q tests` checks pricing, caps, blocklist, the kill switch, and a full dry run with the AI calls faked.
