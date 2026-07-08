# Retail Price Tracker

A production price-intelligence system that tracks four FMCG brands (Knorr,
Hellmann's, Heinz, Maggi) across **13 Moscow retail chains** — including 36
Lenta stores and 46 Magnit stores collected individually — and serves the data
through a live analytics dashboard.

> 🇷🇺 [Russian version of this README](README.ru.md)

Built solo, running daily in production. Every store below is scraped through a
different technique because every retailer defends its catalog differently.

---

## What it does

- **Collects** prices for ~120 unique products across 13 chains every day, and
  stores full daily history in SQLite.
- **Matches the same product across chains** despite each store spelling names
  differently — a hand-built normalizer (transliteration fixes, a lightweight
  Russian stemmer, canonical weights, brand-word stripping) so "Knorr Cup-a-Soup
  Cheese 15.6g" from one store lines up with "КНОРР Сырный суп 15,6 г" from another.
- **Serves** a Flask dashboard: price matrix, heatmap, per-chain analytics,
  price-history charts, and a styled Excel export with change highlighting.

Architecture: a home machine scrapes (residential IP + real Chrome profiles) →
writes SQLite → `rsync` to a VPS → Flask + gunicorn + nginx serves it 24/7.
The server only ever reads the data, so it has nothing worth compromising.

---

## Engineering highlights

**Reverse-engineered the Lenta store API.** Lenta ties the selected store to a
server-side session, not a cookie — so naively swapping cookies doesn't change
the catalog. I sniffed the traffic, found the `delivery/mode/set` endpoint, and
now switch between **36 stores in a single warm browser window** instead of
opening one Chrome per address. Their store directory
(`stores/pickup/search`, 952 points) is queried once to resolve every address to
a `storeId` automatically.

**Handled anti-bot defenses per-retailer, pragmatically.** Instead of an
arms race with Qrator/captcha via proxies and stealth plugins, the system drives
a real Chrome with warmed profiles (captcha passed once, remembered). Each
retailer gets the cheapest technique that works: direct JSON API (Magnit, SPAR),
`__NEXT_DATA__` extraction (Globus), or structural DOM scraping when the markup
is hash-obfuscated (Pyaterochka, Samokat).

**Correctness guards over blind trust.** Empty scrapes never overwrite good
data. "Canary" checks catch a store profile silently falling back to the wrong
catalog (e.g. hypermarket → delivery warehouse). A daily summary prints a
store×brand matrix flagging zeros and errors. These caught a real bug where Okey
was silently dropping every promo price.

**Store-level drill-down.** When a chain's price is a minimum across 46 physical
stores, that breakdown used to be thrown away. Now it's persisted — click a
chain on the dashboard and it expands to every individual store with its price,
cheapest highlighted.

**Rate-limit aware.** Bulk collection of 36 Lenta stores × 4 brands (144
requests) trips a 429; the collector backs off and paces requests to stay under
the limit.

---

## Tech stack

| Area | Tools |
|------|-------|
| Scraping | Python · Playwright · Chrome DevTools Protocol · raw HTTP APIs |
| Data | SQLite (per-brand DBs, full daily history) |
| Web | Flask · gunicorn · nginx · Chart.js · vanilla JS |
| Export | openpyxl (styled matrix, formulas, charts) |
| Ops | systemd · launchd (scheduled scrape + nightly DB backup) · rsync |

No heavy frameworks: SQLite instead of a DB server, vanilla JS instead of a SPA
build — deliberately matched to the problem size (~200 rows/day).

---

## Repository tour

```
db.py                  core: per-brand DBs, categorization, cross-store product matching
app.py                 Flask site: dashboard, matrix, heatmap, Excel export
update_all.py          pipeline: all chains in parallel groups → summary → sync
scraper_common.py      shared Chrome/price helpers

  # scrapers, one per retailer / technique
magnit_knorr_parser.py Magnit (×3 formats, 46 stores) + Auchan + Lenta API helpers
lenta_stores.py        Lenta Hyper+Super — 36 stores in ONE window via API
lenta_config.py        Lenta store list (storeId + group)
lenta_sniff.py         traffic sniffer used to reverse the store API
globus_multi.py        Globus (2 hypermarkets, self-pickup shelf prices)
okey / perekrestok / pyaterochka / samokat / lavka / spar_parser.py

templates/             dashboard, analytics, heatmap (shared _theme.html design system)
backup_dbs.py          automatic DB snapshots (nightly + pre-scrape, 30-day retention)
docs/DEPLOY.md         server setup notes
```

See [README.ru.md](README.ru.md) for the operator's runbook (warm-up, daily run,
deploy).

---

## Notes

- The dashboard is intentionally public (read-only price data); the server is
  administered over SSH only.
- Scraping targets Russian retailers that block foreign IPs, so it runs from a
  residential connection with VPN off.
- This is a personal project; retailer names and store addresses are public
  information used here for price comparison.
