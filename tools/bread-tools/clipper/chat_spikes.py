"""Find the big moments in a stream from its chat: when chat explodes, something happened.

Free, no API key. Works on a Twitch VOD URL (downloads the chat replay with
chat-downloader, MIT license) or on a chat file you already have (JSON list of
{"t": seconds, "msg": "text"} or chat-downloader's own JSON output).

  python clipper/chat_spikes.py https://www.twitch.tv/videos/123456789 --out output/spikes.json
  python clipper/chat_spikes.py chat.json --top 15

Then feed it to the clipper:  python clipper/clip.py VOD_URL --chat output/spikes.json

How the score works: messages per 10 second bucket, compared with the stream's
own normal rate (robust z-score), plus a boost for hype words and emotes
(KEKW, LUL, POG, "clip it", "W", "no way"...). Peaks closer than 45s merge.
The clip window starts ~20s before the peak, because chat reacts after the moment.
"""
import argparse
import json
import re
import statistics
import sys
from pathlib import Path

HYPE = re.compile(
    r"\b(kekw|lul|lmao+|lol+|omegalul|pog\w*|clip (it|that)|clipped|no way|w+|l+|holy|wtf|insane|"
    r"actually|bro|nah+|ratio|gg|sheesh|monka\w*|pepe\w*|lets go+|let'?s go+|ez|\?{2,}|!{2,})\b",
    re.I,
)
BUCKET = 10.0


def load_chat(source: str, limit: int | None) -> list[dict]:
    p = Path(source)
    if p.exists():
        data = json.loads(p.read_text())
        out = []
        for m in data:
            t = m.get("t", m.get("time_in_seconds"))
            if t is None:
                continue
            out.append({"t": float(t), "msg": m.get("msg", m.get("message", "")) or ""})
        return out
    from chat_downloader import ChatDownloader  # pip install chat-downloader
    chat = ChatDownloader().get_chat(source, max_messages=limit)
    out = []
    for m in chat:
        t = m.get("time_in_seconds")
        if t is not None:
            out.append({"t": float(t), "msg": m.get("message", "") or ""})
    return out


def find_spikes(msgs: list[dict], top: int, pre: float = 20.0, post: float = 25.0) -> list[dict]:
    if not msgs:
        return []
    n = int(max(m["t"] for m in msgs) // BUCKET) + 1
    count, hype = [0] * n, [0] * n
    for m in msgs:
        i = int(m["t"] // BUCKET)
        count[i] += 1
        hype[i] += len(HYPE.findall(m["msg"]))
    med = statistics.median(count) or 1.0
    mad = statistics.median([abs(c - med) for c in count]) or 1.0
    scored = []
    for i in range(n):
        z = (count[i] - med) / (1.4826 * mad)
        h = hype[i] / max(1, count[i])  # hype words per message
        scored.append((z + 3.0 * h, i))
    scored.sort(reverse=True)
    picked = []
    floor = max(3.0, 0.2 * scored[0][0])  # ignore small wobbles next to real explosions
    for score, i in scored:
        t = i * BUCKET + BUCKET / 2
        if score < floor:
            break
        if all(abs(t - p["peak"]) >= 45 for p in picked):
            picked.append({"peak": round(t, 1), "start": round(max(0.0, t - pre), 1), "end": round(t + post, 1),
                           "score": round(score, 2), "msgs": count[i], "normal_rate": med,
                           "sample": [m["msg"] for m in msgs if i * BUCKET <= m["t"] < (i + 1) * BUCKET][:8]})
        if len(picked) == top:
            break
    return sorted(picked, key=lambda p: p["peak"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="Twitch VOD URL or chat JSON file")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--limit", type=int, help="max chat messages to download")
    ap.add_argument("--out", default="output/spikes.json")
    a = ap.parse_args()
    msgs = load_chat(a.source, a.limit)
    spikes = find_spikes(msgs, a.top)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(spikes, indent=2))
    print(f"{len(msgs)} chat messages, {len(spikes)} spikes -> {a.out}")
    for s in spikes:
        mm, ss = divmod(int(s["peak"]), 60)
        hh, mm = divmod(mm, 60)
        print(f"  {hh}:{mm:02d}:{ss:02d}  score {s['score']:>5}  {s['msgs']} msgs (normal {s['normal_rate']:.0f})")
    sys.exit(0 if spikes else 1)


if __name__ == "__main__":
    main()
