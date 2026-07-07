#!/usr/bin/env python3
"""
ЛЕНТА ГИПЕР по нескольким адресам гипермаркетов с объединением.

Настоящая Лента Гипер (не доставка!): гипер от супера отличается только
выбранным адресом на lenta.com. Цены во всех гиперах одинаковые, а вот
АССОРТИМЕНТ может отличаться — поэтому держим 3 профиля Chrome с адресами
разных гипермаркетов: товары объединяются, цена = среднее по адресам,
где товар есть (по одинаковым ценам среднее ничего не искажает).

РАЗОВАЯ НАСТРОЙКА (один раз):
    python3 lenta_giper_multi.py --setup
Откроются 3 окна Chrome. В КАЖДОМ окне введите СВОЙ адрес ГИПЕРМАРКЕТА
(из списка адресов гиперов) и дождитесь появления товаров. Профили
запомнят выбор. Закрывать окна не нужно.

ОБЫЧНЫЙ ЗАПУСК (потом — само):
    python3 lenta_giper_multi.py
Собирает по всем адресам, объединяет и пишет "Лента Гипер" в базу.
"""
import asyncio
import sys
from playwright.async_api import async_playwright

import db
import magnit_knorr_parser as mp
from magnit_knorr_parser import (
    lenta_build_headers, lenta_search, close_popups, average_products,
)
from db import save_results
from scraper_common import ensure_chrome

LABEL = "Лента Гипер"

# Каждый адрес гипермаркета = свой профиль Chrome + свой порт отладки.
# (9223–9225 заняты Лентой Супер, 9222 — Окей/Доставка.)
LENTA_ADDRESSES = [
    {"profile": "~/chrome-debug-lenta-giper1", "port": 9226},
    {"profile": "~/chrome-debug-lenta-giper2", "port": 9227},
    {"profile": "~/chrome-debug-lenta-giper3", "port": 9228},
]

# Канарейка: у Гипера Кнорра заметно больше, чем у Супера (Супер ~4–9).
# Если по адресу Кнорра меньше — профиль слетел на Супер/дефолт: пропускаем,
# чтобы не смешать супермаркетский каталог с гипермаркетом.
GIPER_MIN = 12


def launch_chrome(profile, port):
    # Всегда СВЕЖИЙ Chrome (fresh): адрес сохранён в папке профиля — подтянется сам.
    ensure_chrome(profile, port, "https://lenta.com/", fresh=True)


async def collect_one(port, idx, brands):
    """Собирает каталог Гипера по каждому бренду в одной сессии. → {brand: [products]}"""
    url = f"http://localhost:{port}"
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(url)
        except Exception as e:
            print(f"  [гипер {idx}] не удалось подключиться к Chrome: {e}")
            return {}
        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await ctx.new_page()
        try:
            await page.goto("https://lenta.com/", wait_until="domcontentloaded", timeout=40000)
        except Exception:
            pass
        await page.wait_for_timeout(8000)
        await close_popups(page)
        await page.wait_for_timeout(1000)
        headers = await lenta_build_headers(ctx)
        out = {}
        for brand in brands:
            mp.SEARCH_QUERY = db.BRANDS[brand]["query"]
            out[brand] = await lenta_search(page, headers, f"Гипер/{brand}/адрес{idx}")
        try:
            await page.close()
        except Exception:
            pass
        return out


def main():
    print("=" * 55)
    print("  Лента Гипер (адреса гипермаркетов) × все бренды")
    print("=" * 55)

    brands = list(db.BRANDS.keys())

    if "--setup" in sys.argv:
        print("Открываю окна Chrome по числу адресов...")
        for i, a in enumerate(LENTA_ADDRESSES, 1):
            launch_chrome(a["profile"], a["port"])
            print(f"  Окно {i} (порт {a['port']})")
        print("\nВ КАЖДОМ окне введите РАЗНЫЙ адрес ГИПЕРМАРКЕТА Лента")
        print("и дождитесь появления товаров. Потом запускайте без --setup:")
        print("    python3 lenta_giper_multi.py")
        return

    # По каждому бренду копим списки товаров с разных адресов (для объединения).
    per_brand = {b: [] for b in brands}
    used = 0
    for i, a in enumerate(LENTA_ADDRESSES, 1):
        launch_chrome(a["profile"], a["port"])
        print(f"\n>>> Гипер-адрес {i} (порт {a['port']})")
        res = asyncio.run(collect_one(a["port"], i, brands))
        knorr_n = len(res.get("Кнорр", []))
        print(f"  Кнорр: {knorr_n}")
        if knorr_n and knorr_n < GIPER_MIN:
            print(f"  ВНИМАНИЕ: Кнорра всего {knorr_n} — похоже на Супер. Адрес {i} пропущен.")
            continue
        if any(res.get(b) for b in brands):
            used += 1
            for b in brands:
                if res.get(b):
                    per_brand[b].append(res[b])

    if used == 0:
        print("\nНи по одному адресу не собралось. Настройте адреса гиперов:")
        print("    python3 lenta_giper_multi.py --setup")
        raise RuntimeError("Лента Гипер: ни один адрес не собрался (настройте --setup)")

    for b in brands:
        db.set_brand(b)
        averaged = average_products(per_brand[b]) if per_brand[b] else []
        date = save_results({LABEL: averaged})
        print(f"  {b}: объединено {len(averaged)} (по {len(per_brand[b])} адр.) → записано за {date}")
    db.set_brand("Кнорр")
    print("\nГотово. Обновите сайт.")


if __name__ == "__main__":
    main()
