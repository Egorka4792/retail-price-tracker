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
from magnit_knorr_parser import (
    lenta_build_headers, lenta_search, lenta_set_store, merge_products,
)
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
            full = json.loads(urllib.parse.unquote(ck["App_Cache_MissionAddressMode"]))
            m = full["ma"]
            # mt=HM гипермаркет, SM/остальное — супермаркет (ориентир, проверь глазами)
            group = "Лента Гипер" if m.get("mt") == "HM" else "Лента Супер"
            print(f"storeId={m.get('i')}  режим={full.get('t')}  тип={m.get('mt')} → {group}")
            print(f"  ТК {m.get('t')} · код {m.get('a')} · {m.get('af')}")
            print(f'\n  строка для lenta_config.py:')
            print(f'  {{"id": {m.get("i")}, "mode": "pickup", "group": "{group}", "note": "{m.get("af","")}"}},')
        except Exception as e:
            print("не удалось прочитать магазин из куки:", e)


async def collect(brands):
    """Один проход по всем адресам конфига. → {group: {brand: [batch, batch...]}}
    Каждый адрес — отдельный batch внутри своей группы (для усреднения)."""
    out = {}   # group -> brand -> список списков товаров (по адресам)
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
            group, sid, mode = st["group"], st["id"], st.get("mode", "pickup")
            note = st.get("note", "")
            headers = await lenta_build_headers(ctx, mode=mode)
            status = await lenta_set_store(page, headers, sid, mode)
            if status != 200:
                print(f"  [{group}/{note}] set магазина → HTTP {status}, пропускаю")
                continue
            await page.wait_for_timeout(1500)
            g = out.setdefault(group, {b: [] for b in brands})
            last_n = 0
            for brand in brands:
                mp.SEARCH_QUERY = db.BRANDS[brand]["query"]
                items = await lenta_search(page, headers, f"{group}/{brand}")
                if items:
                    g[brand].append((note, items))   # помним, с какого адреса
                    if brand == "Кнорр":
                        last_n = len(items)
                await page.wait_for_timeout(1000)   # троттлинг между брендами (429)
            n = last_n
            print(f"  [{group}] storeId={sid} ({note}) — Кнорр {n} тов.")
            await page.wait_for_timeout(1500)        # пауза между магазинами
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
    res = asyncio.run(collect(brands))          # group -> brand -> [batch по адресам]
    if not res:
        print("  Ничего не собрано (окно не прогрето / Qrator).")
        raise RuntimeError("Лента: пустой сбор")

    # Внутри группы берём МИНИМАЛЬНУЮ цену по адресам (объединяя ассортимент),
    # пишем 1 магазин на группу («где дешевле всего нашли») + разбивку по адресам.
    for brand in brands:
        db.set_brand(brand)
        batch = {}
        for group, per_brand in res.items():
            tagged = per_brand.get(brand, [])            # список (адрес, товары)
            batch[group] = merge_products([it for _, it in tagged]) if tagged else []
            # разбивка: {адрес: товары} — суммируем товары, если адрес встретился дважды
            sub = {}
            for note, items in tagged:
                sub.setdefault(note, []).extend(items)
            if sub:
                db.save_breakdown(group, sub, date=db.today_msk())
        date = save_results(batch)
        summ = ", ".join(f"{g} {len(v)}" for g, v in batch.items())
        print(f"  {brand}: {summ} → за {date}")
    db.set_brand("Кнорр")
    print("\nГотово. Обновите сайт.")


if __name__ == "__main__":
    main()
