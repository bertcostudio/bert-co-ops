# Morning run and weekly review (Bert Co.)

Follow `CLAUDE.md` (the Mandate). This runbook is the order of work for the scheduled Claude runs.
Agents do the work; alberto only sends, publishes on Etsy, approves spend/refunds/themes/IP flags, and
handles codes, passwords, ID/tax/bank/card. Everything for him goes in ONE morning report, each item with a
recommended answer. Spend nothing beyond the Money rules.

Tools: GitHub (`gh api`, this repo); Claude in Chrome, signed in as bertco.hq@gmail.com (Gmail, Shopify
admin, Printify, Fiverr, Upwork, Buffer, Etsy). Reuse the tab group this run used before; close tabs when
done. The Gmail connector is alberto's PERSONAL inbox: never use it for business. If Chrome isn't reachable,
do the GitHub parts and say what waited.

## Morning run (weekdays ~7:06 AM PT)

0. Pull main. Read `status.md`, `queue/`, the last report in `reports/`.

1. **Pipelines.** Check the last 24h of runs (`gh api "repos/bertcostudio/bert-co-ops/actions/runs?per_page=30"`):
   daily-products, daily-social, support, weekly-report. A failed run: read its log, fix on a branch, PR,
   merge, re-run the failed jobs. Don't add workflows that duplicate these.

2. **Orders.** Read `data/daily_report.txt` and Shopify admin > Orders. Printify auto-submits after 1h. Fix
   on-hold, payment-not-received or production over 7 days in Printify. Unfulfilled order with no Printify
   order after 24h: push it to Printify. Append new sales to `ledger/sales.csv` and costs to
   `ledger/expenses.csv`.

3. **Customer inbox (bertco.hq in Chrome).** Draft a reply to every customer email (brand voice, `humanizer`/
   `unslop`, signed "Bert & Connie's") and leave it as a Gmail draft. Never press send. Refund requests:
   draft the reply without promising a refund and put the refund decision in the report with a
   recommendation (recommend yes only when the `support:` rules in `config.yaml` hold: under $40, first
   refund, photo of damage/misprint/wrong item, or no delivery 25 days after shipping, or a cancel within 12h
   of an unfulfilled order; prefer a free Printify reprint when the customer wants the item). Chargebacks,
   legal threats, angry customers, business offers: label `needs-alberto`, top of the report. Log to
   `data/support.jsonl`.

4. **Software, thumbnail and asset leads (Fiverr bertcostudio, Upwork, site).** Draft a reply to every new
   inquiry: `grill-me` intake (numbered questions, each with our recommended answer), then a fixed-scope quote
   from the price guide. Paid orders: build (`ponytail` etc.), test, QA, Gemini second opinion, and have the
   delivery fully prepared in `drafts/`. alberto sends all of it. Platform buyers pay only on the platform.
   Add leads to `ledger/leads.csv`, clients to `ledger/clients.csv`.
   Scam check first: never open a buyer's outside link (netlify, drive, "details here") or attachment, and
   never trust "I already sent the order" when Fiverr shows no order. Those go in the report as "report it"
   with no reply drafted (seen Dec 17: moeenraza_, annika4a2_313).

5. **Listings.** `data/qc.jsonl`: fix QC-held products with a fixable problem in Printify and publish within
   the cap; leave the rest as drafts. Spot-check the storefront. Etsy drafts (proven Shopify sellers only)
   go in the report for alberto to publish with a real photo.

6. **Social.** `data/social_log.jsonl`, `data/social_doctor.json`: every post shows the real product and
   links to its bertandconnies.com page. Fix or unschedule any that don't. Draft replies to comments and DMs
   into `drafts/` for alberto. No ads unless the Money rules allow and he said yes.

7. **Queue.** Advance the top tasks by tier (Tier 1 first: software, Shopify, Etsy). Update each task file and
   `status.md`.

8. **Tidy.** Close the run's Chrome tabs and tab group, unless alberto needs one for a pending step today.

9. **Report.** Write `reports/YYYY-MM-DD.md` and post it in the ops thread, one phone screen:
   1) Money (yesterday's sales, costs, net; month to date vs goal), 2) Needs you (numbered, one word or tap
   each, with our recommendation; sends and Etsy publishes listed with where the draft is), 3) Shipped (per
   lane), 4) Problems, 5) Today's plan (top 3). End with the Mandate line. Commit and push.

Weekends: no Claude run. The nightly build, social and support pipelines keep going; Monday's report covers
the weekend.

## Weekly review (Sundays ~5:40 PM PT)

1. Read the `weekly-report` workflow summary, the week's `reports/`, `ledger/`, `data/qc.jsonl`,
   `data/social_log.jsonl`.
2. Fill the scorecard per lane (revenue, owner hours, $/owner hour, orders, QA pass rate, refunds and
   revisions) in `reports/week-YYYY-MM-DD.md`.
3. Scout: trends and keywords into `research/`. Writer: next week's posts (QA'd ones go to Buffer within
   caps). New product themes for alberto to approve go in Monday's report.
4. Every 30 days: propose effort reweighting and any lane pause (30-day rule).
5. Post the summary in the ops thread with at most the decisions that need alberto.
