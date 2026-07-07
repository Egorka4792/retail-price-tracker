#!/usr/bin/env python3
"""
ЛЕНТА — все магазины из lenta_config.py в ОДНОМ окне Chrome.

Больше не нужно 10 хромов: магазин переключается запросом к серверной
сессии (lenta_set_store), затем читается каталог. Один тёплый профиль,
список store_id — собираем сколько угодно адресов подряд.

РАЗОВО прогреть окно (пройти Qrator):
    python3 lenta_stores.py --setup     # откроет окно на lenta.com

УЗНАТЬ storeId текущего магазина окна (для пополнения lenta_config.py):
    python3 lenta_stores.py --whoami

СБОР (обычный запуск):
    python3 lenta_stores.py
Каждый магазin из конфига пишется под своим label по всем брендам.

VPN выкл. Окно (порт 9226) должно быть открыто и «тёплое».
"""
import asyncio
import json
import sys
import urllib.parse

from playwright.async_api import async_playwright

import db
import magnit_knorr_parser as mp
from magnit_knorr_parser import lenta_build_headers, lenta_search, lenta_set_store
from db import save_results
from scraper_common import ensure_chrome
from lenta_config import LENTA_STORES

CDP_PORT       = 9226
CDP_URL        = f"http://localhost:{CDP_PORT}"
CHROME_PROFILE = "~/chrome-debug-lenta-giper1"


async def _whoami():
    async with async_playwright() as pw:
        b = await pw.chromium.connect_over_cdp(CDP_URL)
        ctx = b.contexts[0] if b.contexts else await b.new_context()
        ck = {c["name"]: c["value"] for c in await ctx.cookies("https://lenta.com")}
        try:
            m = json.loads(urllib.parse.unquote(ck["App_Cache_MissionAddressMode"]))["ma"]
            print(f"storeId={m.get('i')}  режим={json.loads(urllib.parse.unquote(ck['App_Cache_MissionAddressMode'])).get('t')}")
            print(f"  ТК {m.get('t')} · код {m.get('a')} · {m.get('af')}")
            print(f'\n  строка для lenta_config.py:')
            print(f'  {{"id": {m.get("i")}, "mode": "pickup", "label": "Лента {m.get("t")}"}},')
        except Exception as e:
            print("не удалось прочитать магазин из куки:", e)


async def collect(brands):
    """Один проход по всем магазинам конфига. → {label: {brand: [products]}}"""
    out = {}
    async with async_playwright() as pw:
        b = await pw.chromium.connect_over_cdp(CDP_URL)
        ctx = b.contexts[0] if b.contexts else await b.new_context()
        page = ctx.pages[-1] if ctx.pages else await ctx.new_page()
        try:
            await page.goto("https://lenta.com/", wait_until="domcontentloaded", timeout=40000)
        except Exception:
            pass
        await page.wait_for_timeout(3000)

        for st in LENTA_STORES:
            label, sid, mode = st["label"], st["id"], st.get("mode", "pickup")
            headers = await lenta_build_headers(ctx, mode=mode)
            status = await lenta_set_store(page, headers, sid, mode)
            if status != 200:
                print(f"  [{label}] set магазина → HTTP {status}, пропускаю")
                continue
            await page.wait_for_timeout(2000)
            per_brand = {}
            for brand in brands:
                mp.SEARCH_QUERY = db.BRANDS[brand]["query"]
                per_brand[brand] = await lenta_search(page, headers, f"{label}/{brand}")
            out[label] = per_brand
            n = len(per_brand.get("Кнорр", []))
            print(f"  [{label}] storeId={sid} ({mode}) — Кнорр {n} тов.")
        return out


def main():
    if "--setup" in sys.argv:
        ensure_chrome(CHROME_PROFILE, CDP_PORT, "https://lenta.com/", fresh=True)
        print("Окно открыто. Пройди Qrator/капчу, выбери магазин при желании.")
        print("Потом: python3 lenta_stores.py  (или --whoami для storeId).")
        return
    if "--whoami" in sys.argv:
        asyncio.run(_whoami())
        return

    print("=" * 55)
    print(f"  Лента — {len(LENTA_STORES)} магазинов в одном окне × все бренды")
    print("=" * 55)

    brands = list(db.BRANDS.keys())
    ensure_chrome(CHROME_PROFILE, CDP_PORT, "https://lenta.com/", fresh=True)
    res = asyncio.run(collect(brands))
    if not res:
        print("  Ничего не собрано (окно не прогрето / Qrator).")
        raise RuntimeError("Лента: пустой сбор")

    # Пишем каждый магазин под своим label, по всем брендам.
    for brand in brands:
        db.set_brand(brand)
        batch = {label: per_brand.get(brand, []) for label, per_brand in res.items()}
        date = save_results(batch)
        total = sum(len(v) for v in batch.values())
        print(f"  {brand}: {total} позиций по {len(batch)} магазинам → за {date}")
    db.set_brand("Кнорр")
    print("\nГотово. Обновите сайт.")


if __name__ == "__main__":
    main()
