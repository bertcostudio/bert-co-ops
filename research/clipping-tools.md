# Clipping: tools beyond Gemini (Dec 17)

## 1. Chat spikes find the moments (built, free)
`clipper/chat_spikes.py VOD_URL` downloads the Twitch chat replay (chat-downloader, MIT) and flags
the 10-second windows where chat jumps far above its normal rate, weighted by hype words and emotes
(KEKW, LUL, POG, "clip it", W, ???). `clip.py VOD_URL --chat spikes.json` then picks clips around
those peaks (window starts ~20s before the peak, since chat reacts late). Gemini, if on, gets the
spike times and chat samples as hints; the free heuristic adds the spike score directly.
Order of signals: chat spikes > transcript (Gemini or heuristic). Runs on alberto's PC (Twitch and
YouTube are blocked in the cloud container).

## 2. Picking streamers (TwitchTracker-style data)
Scout checks TwitchTracker/StreamsCharts pages in Chrome by hand once a week (no scraping).
Good target for a retainer or permission deal:
- 50-800 average viewers, growing over 90 days (small enough to say yes, big enough to have moments)
- streams 4+ days a week, VODs enabled, English
- no clip channel already posting daily on TikTok/Shorts
- category not built on other people's content (no watch-parties, react streams, music)
Log candidates in `ledger/leads.csv` (lane = clipping). alberto approves before anyone is contacted.

## 3. Opus Clip free tier as a second opinion (checked opus.pro/pricing-page, Dec 17)
Free: 60 credits/month (about 60 min of video), watermark on exports, clips expire after 3 days.
Cheapest paid: Starter $15/month (needs alberto's yes; not now).
Use: upload one VOD a week, compare its top picks and "virality score" with ours, and keep only the
timestamps. Never post an Opus export (watermark). Our clipper renders the final cut.

## 4. Better money than $1-3 per 1,000 views
- Clipping retainer for small streamers: 30 clips/month posted to their own or a shared clip account,
  $150-300/month (est.). Draft pitch: `drafts/clipping-retainer-pitch.md`. alberto sends.
- Fiverr gig "Twitch/YouTube stream to vertical clips": draft `drafts/fiverr-clip-gig.md`. Goes live
  after the W-9 review clears, inside the 4-gig rotation.
- Whop campaigns stay as the zero-outreach baseline (3 lined up in `drafts/tonight-owner-steps.md`).

## Joined campaign rules (Dec 17)
Canva AI 2.1 (Clipping Culture): only videos/images from Canva's official folder (Brief Google Doc on the
campaign page); add on-screen text explaining the new feature; for everyday creators or business
audiences; no explicit content. TikTok/YouTube $2/1K, Instagram $1.50/1K (paid by follower country; under
100 followers = lowest rate). Min $2, max $800 per clip. Tier-3 country views unpaid.
Dune Awakening Wave 2 (Clip Farm): gameplay and trailer content from the brief folder. Caption must say
"Now up to 50% off. Blood and Ice expansion free." (in the caption, not a comment), include #DuneAwakening
#BloodAndIce, tag @Funcom on YouTube and @duneawakening on TikTok/Instagram. Needs 50%+ US/UK/CA/AU audience.
$1.50/1K all platforms, min $2.25 ($3 YouTube), max $300 per clip.
GTA Clips (ArthurTV): TikTok only, $1.50/1K, min $15, max $300. Source: his YouTube GTA playlist only. Tag
@arthurtvlive. No AI-generated footage or narration (AI-assisted editing and captions are fine), no
low-effort or duplicate cuts; every clip needs a beginning, middle and end. All clips are approved before pay.
Note: all 3 campaigns pay on TikTok, so one TikTok clip account unlocks all of them.
