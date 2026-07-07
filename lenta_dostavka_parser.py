#!/usr/bin/env python3
"""
Обновление цен ЛЕНТА ДОСТАВКА (бывш. «Лента Гипер») через реальный Chrome.

Это ОНЛАЙН-ДОСТАВКА Ленты: адрес Петровка 28 → склад mp300. Цены доставки,
не полка конкретного магазина. Настоящая Лента Гипер собирается отдельно
по адресам гипермаркетов — lenta_giper_multi.py.
Используем тот же отладочный Chrome, что и для Окей (порт 9222).

===================================================================
КАК ПОЛЬЗОВАТЬСЯ — просто:

   python3 lenta_giper_parser.py

Профиль Chrome помнит адрес доставки (Петровка), поэтому скрипт всё
делает сам: открывает lenta.com, считывает каталог доставки и пишет
в базу. Участие не требуется.

Если профиль когда-нибудь слетит на Супер — скрипт это заметит
(по числу товаров) и НЕ запишет ошибочные данные, а попросит
вернуть адрес Петровка в окне Chrome.

После — обновите http://localhost:5050
===================================================================
"""

import asyncio
from playwright.async_api import async_playwright

import db
import magnit_knorr_parser as mp
from magnit_knorr_parser import lenta_build_headers, lenta_search
from db import save_results
from scraper_common import ensure_chrome

SEARCH_QUERY   = "кнорр"
CDP_PORT       = 9222
CDP_URL        = f"http://localhost:{CDP_PORT}"
CHROME_PROFILE = "~/chrome-debug-okey"  # тот же профиль, что у Окей


async def run(brands):
    """Собирает каталог Доставки по каждому бренду в одной сессии. → {brand: [products]}"""
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(CDP_URL)
        except Exception as e:
            print(f"\n Не удалось подключиться к Chrome: {e}")
            return {}

        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await context.new_page()

        # Профиль помнит адрес доставки — заходим сами, без участия.
        try:
            await page.goto("https://lenta.com/", wait_until="domcontentloaded", timeout=40000)
        except Exception:
            pass
        await page.wait_for_timeout(7000)   # ждём сессию/Qrator

        headers = await lenta_build_headers(context)
        out = {}
        for brand in brands:
            mp.SEARCH_QUERY = db.BRANDS[brand]["query"]
            out[brand] = await lenta_search(page, headers, f"Лента Доставка/{brand}")

        try:
            await page.close()
        except Exception:
            pass
        return out


# Порог канарейки: у Доставки (склад mp300) Кнорра ~30, у Супера ~4–9.
# Если Кнорра меньше — профиль слетел на Супер, НИЧЕГО не пишем.
DOSTAVKA_MIN = 12


def main():
    print("=" * 55)
    print("  Лента Доставка × все бренды")
    print("=" * 55)

    brands = list(db.BRANDS.keys())   # Кнорр + Heinz + Hellmann's
    # Всегда СВЕЖИЙ Chrome (fresh): адрес доставки сохранён в профиле, подтянется сам.
    ensure_chrome(CHROME_PROFILE, CDP_PORT, "https://lenta.com/", fresh=True)
    res = asyncio.run(run(brands))
    if not res:
        print("  Не удалось подключиться к Chrome.")
        return

    # Канарейка по Кнорру: точно ли это Доставка (mp300), а не слип на Супер.
    knorr_n = len(res.get("Кнорр", []))
    print(f"\n  Кнорр в каталоге: {knorr_n}")
    if knorr_n < DOSTAVKA_MIN:
        print(f"   Кнорра всего {knorr_n} — похоже, профиль слетел на Супер.")
        print("     НИ ОДИН бренд не записан. Откройте Chrome, выберите адрес Петровка 28 и запустите снова.")
        return

    # Доставка подтверждена → пишем все бренды (каждый в свою базу, с фильтром бренда).
    for brand in brands:
        db.set_brand(brand)
        prods = res.get(brand, [])
        date = save_results({"Лента Доставка": prods})
        print(f"  {brand}: собрано {len(prods)} → записано за {date}")
    db.set_brand("Кнорр")
    print("  Готово. Обновите сайт.")


if __name__ == "__main__":
    main()
