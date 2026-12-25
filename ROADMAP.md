# ZIMS Roadmap — To-Do & Improvements

> Collected 2026-12-23 (Windows-first priorities). ✅ = already done in the ZIMSparkt branch.

## ✅ Done in ZIMSparkt
- **Doujin/comic covers** — CBZ/ZIP archives show a cover thumbnail in the Method 5 library grid (generated from page 1; text cover as fallback when image extraction fails).
- **UpgradeIn local solver** — integrated as the default CAPTCHA provider (CapSolver-compatible API at `149.41.200.200:8082`, ~$0.75/1k Turnstile, reCAPTCHA v2/v3, hCaptcha, AWS WAF, OCR engines live). Endpoint is plain HTTP (no TLS on the bare-IP service); set `captcha.base_url` to an HTTPS mirror when one is available.
- **Local proxy endpoints** — UpgradeIn residential proxies (HTTP `:8081` / SOCKS5 `:1081`, 195+ countries, rotating or sticky via `pass_session-ABC_country-ID`) surfaced in Luna's and Lilith's proxy settings.

## Quick wins
1. **CPU threads on Xeon** — cap crawler/builder worker pools to 2–3 cores instead of defaulting high; oversubscription hurts on shared Xeon VPS.
2. **Auto-open browser on start** — when Luna or Lilith starts on Windows, open the UI in the default browser automatically (keep `--no-browser` for headless/server use).
3. **README polish** — more spacing/whitespace for comfortable reading.
4. **Requirements section in README** —
   - Linux: Python 3.10+, ~200 MB storage minimum.
   - Windows: same (portable ZIP / exe).
   - Android (Termux): document the file-access challenge — Shizuku-Next + FV File Explorer workflow; verify actual storage needs on-device.

## Medium features
5. **Userscript 100+ video capture** — playlists longer than ~100 videos need: visit the link → auto-scroll to load everything → click "All visible" to capture the full playlist content. Fix the userscript accordingly.
6. **Language dropdown for ZIM metadata** — replace free-text language with a dropdown of common languages (eng, ind, spa, zho, rus, ara, por, fra, deu, jav, sun, …).
7. **Local browser cookie option** — clarify what the current option does, or implement "grab cookies from my browser directly" (Chrome/Edge/Firefox cookie jars) as an explicit, documented option.
8. **Tube-site rate limiting** — configurable jeda/pause between requests for YouTube and other video sites to avoid rate limits/blocks (per-site delay presets).
9. **AI tools: model fetch + secure key storage** — fetch the available model list from the provider API for the dropdown; store keys securely on Linux (env vars / 0600 config file); verify current env handling.

## Bigger features
10. **Resume interrupted jobs** — persist job progress (checkpoint file) so builds survive power loss / internet drops / crashes. Current behavior continues after restart, but make it explicit and robust (atomic writes, resume prompt in the UI).
11. **Simple updater from GitHub releases** — updates must be simple, non-forcing, and never lose the user's work archive; follow GitHub release updates (check release → download → replace binaries, keep the data dir untouched).
12. **Proxy explainer + illustrations** — add explanatory text and illustrations to Lilith & Luna: what proxies do, why good/residential proxies matter for scraping (IP bans, rate limits, geo-restrictions), rotation vs sticky, and the downsizing benefits.
13. **Design polish** — UI beautification pass (demo first when asked).

## Proxy provider notes
- **UpgradeIn (built-in default)** — 195+ countries, rotating residential, Rp 10.000/GB (~$0.60 USDT), sticky sessions `pass_session-ABC_country-ID`, trial +20 MB for new users, QRIS/Binance Pay. Solver add-on: $0.10 per GB topup.
- **Dahono Router** (router.dahono.com) — Indonesian infra platform, one QRIS balance for everything: residential proxy from Rp 15.000/GB (190+ countries, per-request or sticky rotation), plus a **free proxy tier** at `/proxy/free`, VPS Jakarta, AI gateway, GPU. Good local backup to UpgradeIn.
- **International options for YouTube/large-scale scraping** (2026 comparison):
  - Webshare — cheapest entry, ~$3.50/GB, good for bulk scraping on a budget.
  - Proxy-Cheap — ~$2.99/GB from 3 GB, city/ASN targeting.
  - Decodo (ex-Smartproxy) — ~$4/GB PAYG, ~$35 for 10 GB; best fixed-plan value with free trial.
  - IPRoyal — ~$7/GB, non-expiring traffic, sticky sessions up to 7 days; strong for long YouTube sessions.
  - SOAX — $90 min (25 GB), flexible rotation rules; good mid-tier.
  - Oxylabs / Bright Data — premium ($80+ PAYG), biggest pools (64–80M+ IPs), scraping APIs & compliance; overkill for hobby use.
- Rule of thumb: for YouTube scraping prefer **rotating residential with sticky option** (per-video session), 190+ country coverage, and pay-per-GB with non-expiring traffic.