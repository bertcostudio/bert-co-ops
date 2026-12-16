"""Customer support autopilot: read the support inbox, answer routine emails, refund within limits, escalate the rest.

Env: SUPPORT_EMAIL, SUPPORT_APP_PASSWORD (a Gmail app password), plus the Shopify and Anthropic env vars.
Every action is logged to data/support.jsonl. Anything outside the rules is labeled "needs-alberto" and left unread.
"""
from __future__ import annotations

import base64
import email
import email.utils
import imaplib
import json
import os
import re
import smtplib
from email.message import EmailMessage
from email.header import decode_header, make_header

import pod
import shopify

SUPPORT_LOG = pod.DATA / "support.jsonl"
IMAP_HOST, SMTP_HOST = "imap.gmail.com", "smtp.gmail.com"
SKIP_SENDERS = re.compile(r"no-?reply|mailer-daemon|postmaster|notifications?@|@shopify\.com|@printify\.com", re.I)


# ---------------------------------------------------------------- rules (pure, tested)

def month_refunds() -> tuple[int, float]:
    month = pod.now().strftime("%Y-%m")
    rows = [r for r in pod.read_jsonl(SUPPORT_LOG) if r.get("action") == "refund" and r["at"][:7] == month]
    return len(rows), sum(r["amount"] for r in rows)


def refund_decision(cfg: dict, intent: str, order: dict | None, has_photo_proof: bool,
                    days_since_fulfilled: float | None) -> tuple[bool, str]:
    """Return (auto_refund_ok, reason). Conservative: any doubt escalates to alberto."""
    rules = cfg["support"]
    if order is None:
        return False, "no matching order"
    if float(order["totalRefundedSet"]["shopMoney"]["amount"]) > 0:
        return False, "order already refunded once"
    total = float(order["totalPriceSet"]["shopMoney"]["amount"])
    if total > rules["auto_refund_max_usd"]:
        return False, f"order ${total:.2f} is over the ${rules['auto_refund_max_usd']} auto-refund limit"
    count, spent = month_refunds()
    if count >= rules["max_auto_refunds_per_month"] or spent + total > rules["max_auto_refund_usd_per_month"]:
        return False, "monthly auto-refund limit reached"
    if intent in ("damaged", "misprint", "wrong_item"):
        return (True, "photo shows the problem") if has_photo_proof else (False, "no photo proof")
    if intent == "lost":
        if days_since_fulfilled is not None and days_since_fulfilled >= rules["lost_after_days"]:
            return True, f"no delivery {days_since_fulfilled:.0f} days after shipping"
        return False, "too early to call it lost"
    if intent == "cancel" and order.get("displayFulfillmentStatus") == "UNFULFILLED":
        age_h = (pod.now() - pod.dt.datetime.fromisoformat(order["createdAt"].replace("Z", "+00:00"))).total_seconds() / 3600
        if age_h <= rules["cancel_window_hours"]:
            return True, "cancel request inside the window, not yet made"
        return False, "cancel request outside the window"
    return False, f"intent {intent} never auto-refunds"


# ---------------------------------------------------------------- mail

def text_of(msg: email.message.Message) -> tuple[str, list[bytes]]:
    body, images = [], []
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype == "text/plain" and not part.get_filename():
            body.append(part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace"))
        elif ctype.startswith("image/") and len(images) < 3:
            images.append(part.get_payload(decode=True))
    text = "\n".join(body)
    text = re.split(r"\nOn .+wrote:\n", text)[0]  # drop quoted history
    return text[:4000], images


def send(to: str, subject: str, body: str, in_reply_to: str | None) -> None:
    m = EmailMessage()
    m["From"], m["To"] = os.environ["SUPPORT_EMAIL"], to
    m["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    if in_reply_to:
        m["In-Reply-To"] = m["References"] = in_reply_to
    m.set_content(body)
    with smtplib.SMTP_SSL(SMTP_HOST, 465) as s:
        s.login(os.environ["SUPPORT_EMAIL"], os.environ["SUPPORT_APP_PASSWORD"])
        s.send_message(m)


# ---------------------------------------------------------------- Claude steps

def classify(cfg: dict, sender: str, subject: str, text: str, orders: list[dict]) -> dict:
    return pod.claude_json(cfg, f"""You are the support agent for an online gift store ({cfg['support']['store_name']}).
Products are printed to order by a production partner. Production 2-5 business days, US shipping 3-7 business days.
Policy: no returns for change of mind or wrong size; free replacement or refund for damaged, misprinted, wrong or
lost items with a photo (lost: no photo needed); cancellations only within {cfg['support']['cancel_window_hours']} hours.

Customer: {sender}
Subject: {subject}
Message: {text}
Their recent orders (from Shopify): {json.dumps(orders)[:3000]}

Classify and draft a reply. Intents: where_is_order, damaged, misprint, wrong_item, lost, cancel, change_order,
product_question, custom_request, wholesale_or_business, complaint_or_angry, legal_or_chargeback, spam, other.
Return keys: "intent", "order_name" (like "#1001" or null), "summary" (one line),
"reply" (friendly, short, signed "{cfg['support']['signature']}"; include tracking links from the order data if
relevant; never promise a refund, the system adds that line if approved; never invent facts),
"escalate" (true if a human should decide: angry customer, legal, chargeback, business offers, custom requests,
anything unclear).""")


def photo_shows_problem(cfg: dict, intent: str, images: list[bytes]) -> bool:
    for img in images:
        try:
            v = pod.claude_json(cfg, f"""A customer says their print-on-demand item is {intent.replace('_', ' ')}.
Does this photo clearly show a physical product with that problem (damage, misprint, or a different design than a
typical store listing)? Be strict. Return keys: "shows_problem" (true/false), "why".""", _to_png(img))
            if v.get("shows_problem"):
                return True
        except Exception as e:  # unreadable image counts as no proof
            print("  photo check failed:", e)
    return False


def _to_png(raw: bytes) -> bytes:
    import io
    from PIL import Image
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    img.thumbnail((1200, 1200))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- main loop

def days_since_fulfilled(order: dict) -> float | None:
    if not order.get("fulfillments"):
        return None
    first = min(f["createdAt"] for f in order["fulfillments"])
    return (pod.now() - pod.dt.datetime.fromisoformat(first.replace("Z", "+00:00"))).total_seconds() / 86400


def log(row: dict) -> None:
    pod.append_jsonl(SUPPORT_LOG, {"at": pod.now().isoformat(), **row})


def handle(cfg: dict, imap: imaplib.IMAP4_SSL, uid: bytes) -> None:
    _, data = imap.uid("fetch", uid, "(RFC822)")
    msg = email.message_from_bytes(data[0][1])
    sender = email.utils.parseaddr(msg["From"])[1]
    subject = str(make_header(decode_header(msg.get("Subject", ""))))
    msg_id = msg.get("Message-ID")
    if SKIP_SENDERS.search(sender) or sender.lower() == os.environ["SUPPORT_EMAIL"].lower():
        imap.uid("store", uid, "+FLAGS", "(\\Seen)")
        return
    # loop guard: at most N automatic replies per customer per week
    week = (pod.now() - pod.dt.timedelta(days=7)).isoformat()
    recent = [r for r in pod.read_jsonl(SUPPORT_LOG) if r.get("to") == sender and r["at"] >= week and r.get("action") == "reply"]
    text, images = text_of(msg)
    orders = shopify.orders_for_email(sender) if shopify.configured() else []
    c = classify(cfg, sender, subject, text, orders)
    escalate = c.get("escalate") or c["intent"] in cfg["support"]["always_escalate"] or len(recent) >= cfg["support"]["max_replies_per_customer_per_week"]
    if c["intent"] == "spam":
        imap.uid("store", uid, "+FLAGS", "(\\Seen)")
        log({"action": "spam", "from": sender, "subject": subject})
        return

    reply = c["reply"]
    if not escalate and c["intent"] in ("damaged", "misprint", "wrong_item", "lost", "cancel"):
        order = None
        if c.get("order_name"):
            order = shopify.order_by_name(c["order_name"])
            if order and order.get("email", "").lower() != sender.lower():
                order = None  # never act on someone else's order
        order = order or (orders[0] if orders else None)
        proof = c["intent"] in ("damaged", "misprint", "wrong_item") and photo_shows_problem(cfg, c["intent"], images)
        ok, why = refund_decision(cfg, c["intent"], order, proof, days_since_fulfilled(order) if order else None)
        if ok and not cfg["support"].get("dry_run", True):
            amount = float(order["totalPriceSet"]["shopMoney"]["amount"])
            shopify.refund(order, amount, f"auto: {c['intent']}; {why}")
            log({"action": "refund", "order": order["name"], "amount": amount, "reason": why, "to": sender})
            reply += f"\n\nWe've refunded your order {order['name']} in full (${amount:.2f}). It should show on your statement in 5 to 10 business days."
        elif ok:
            log({"action": "refund_dry_run", "order": order["name"], "reason": why, "to": sender})
        elif c["intent"] in ("damaged", "misprint", "wrong_item") and not images:
            reply += "\n\nCould you reply with a photo of the item? As soon as we see it we'll make it right."
        else:
            escalate = True
            c["summary"] += f" (refund not automatic: {why})"

    if escalate:
        imap.uid("store", uid, "+X-GM-LABELS", "needs-alberto")
        imap.uid("store", uid, "-FLAGS", "(\\Seen)")
        log({"action": "escalate", "from": sender, "subject": subject, "intent": c["intent"], "summary": c["summary"]})
        return
    if cfg["support"].get("dry_run", True):
        log({"action": "reply_dry_run", "to": sender, "intent": c["intent"], "reply": reply})
    else:
        send(sender, subject, reply, msg_id)
        log({"action": "reply", "to": sender, "intent": c["intent"], "summary": c["summary"]})
    imap.uid("store", uid, "+FLAGS", "(\\Seen)")


def cmd_support() -> None:
    cfg = pod.load_config()
    if cfg.get("paused") or not cfg.get("support", {}).get("enabled"):
        print("support paused or disabled"); return
    if not os.environ.get("SUPPORT_APP_PASSWORD"):
        print("no SUPPORT_APP_PASSWORD; the daily ops run answers the inbox in Chrome instead"); return
    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    imap.login(os.environ["SUPPORT_EMAIL"], os.environ["SUPPORT_APP_PASSWORD"])
    imap.select("INBOX")
    _, data = imap.uid("search", None, "X-GM-RAW", '"is:unread -label:needs-alberto"')
    uids = data[0].split()[: cfg["support"]["max_emails_per_run"]]
    print(f"{len(uids)} new email(s)")
    for uid in uids:
        try:
            handle(cfg, imap, uid)
        except pod.CapReached as e:
            print("stopped:", e); break
        except Exception as e:
            print("  failed, leaving unread:", e)
            log({"action": "error", "error": str(e)[:300]})
    imap.logout()


if __name__ == "__main__":
    cmd_support()
