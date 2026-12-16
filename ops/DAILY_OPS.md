# Daily ops run (Bert Co.)

alberto's rule (Dec 16): do the work every day, don't just check it. Escalate only what truly needs him
(codes, passwords, ID/tax/bank/card, money beyond the caps, Etsy publish clicks, judgment calls the rules below
don't cover), ONE step at a time, one short line. Spend nothing beyond the existing caps.

Tools: GitHub (`gh api`, this repo), alberto's Chrome via Claude in Chrome (signed in as bertco.hq@gmail.com on
Gmail, Shopify admin, Printify, Fiverr, Upwork, Buffer). Reuse the one tab group this run made before; close
tabs when done. The Gmail connector is alberto's PERSONAL inbox: never use it for business mail.
If Chrome isn't reachable (laptop off), do the GitHub parts and say which parts waited.

## 1. Pipelines (GitHub Actions)
- Look at the last 24h of runs: daily-products, daily-social, support, weekly-report.
  `gh api "repos/bertcostudio/bert-co-ops/actions/runs?per_page=30"`
- A failed run: read its log, fix the cause on a branch, open a PR, merge it, re-run the failed jobs.
- Don't add workflows that duplicate these.

## 2. Orders and fulfillment
- Read `data/daily_report.txt` (written by daily-products) and Shopify admin > Orders.
- Printify auto-submits orders after 1h. Fix anything on-hold, payment-not-received, or in production
  over 7 days in Printify (bad address: email the customer for a corrected one; then resubmit).
- Unfulfilled Shopify order with no Printify order after 24h: push it to Printify manually.

## 3. Inbox (bertco.hq@gmail.com in Chrome)
- Answer every customer email inside 24h, in the brand voice (`unslop` the text), signed "Bert & Connie's".
- Rules are the ones in `support.py` and `config.yaml` `support:`: order status questions, product questions,
  photo requests get answered. Refund automatically in Shopify admin only when ALL hold: order under $40,
  not refunded before, under 5 auto-refunds and $120 this month (log in `data/support.jsonl`), and one of:
  a photo showing damage/misprint/wrong item, no delivery 25 days after shipping, or a cancel request within
  12h of an unfulfilled order. Prefer a free reprint through Printify when the customer wants the item.
- Angry customers, chargebacks, legal threats, business offers: label `needs-alberto`, tell alberto in one line.
- Follow-ups: a customer waiting on us gets an update; a question we asked with no reply after 3 days gets one
  polite nudge. Never message anyone who didn't write to us first (no cold email from this inbox).
- Append every refund or escalation to `data/support.jsonl` (same fields as support.py) and commit.

## 4. Listings
- `data/log.jsonl` / `data/qc.jsonl`: today's products. A QC-held product with a fixable problem (title, tags,
  price, art placement): fix it in Printify and publish. Unfixable: leave as draft.
- Shopify storefront spot-check: new products show, prices and images look right, links work.
- Etsy drafts must be published by a human (Etsy rule): tell alberto once when new ones are waiting.

## 5. Social and ads
- `data/social_log.jsonl` and `data/social_doctor.json`: every post shows the real product and links to its
  page on bertandconnies.com. Fix or delete any that don't (Buffer queue in Chrome).
- Ads: $0 until there are orders. After the first orders, propose a test of at most $5/day; never start one
  without alberto's yes.

## 6. Software customers (Fiverr bertcostudio, Upwork, site contact form)
- Reply to every new inquiry inside 24h. Use the `grill-me` skill to take in the request: one message per round,
  numbered questions, each with our recommended answer, until the scope is clear. Then quote from the
  Custom-requests bands (Small $150-300, Medium $300-900, Large $900-2,500) as a platform offer.
- Fiverr/Upwork buyers pay only on the platform. Never ask for or take payment, contacts or files off-platform.
- Paid order: build it (`ponytail`, plus `ui-ux-pro-max` / `frontend-design` / `design-taste-frontend` for UI),
  test it, deliver through the platform before the deadline. Revisions the same way.
- Turn down anything on the decline list (scraping logins, spam tools, cheats, adult, crypto/finance trading).

## 7. Tidy up
Close every Chrome tab this run opened, and its tab group, unless alberto needs it for a pending step today
(leave that one tab open and name it in the report).

## 8. Report
Post one short summary in the ops thread: what was done, numbers (orders, revenue, emails answered, posts,
listings), and at most ONE next step for alberto. If nothing needs him, say so.
