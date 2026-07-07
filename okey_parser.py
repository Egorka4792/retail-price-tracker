#!/usr/bin/env python3
"""
Обновление цен Окей (okeydostavka.ru) для сайта.

okeydostavka блокирует автоматический браузер, поэтому используем
ваш настоящий Chrome (отдельный профиль), который проходит проверку.
Скрипт сам запускает этот Chrome — обычный Chrome закрывать НЕ нужно.

===================================================================
КАК ПОЛЬЗОВАТЬСЯ — просто одна команда:

   python3 okey_parser.py

Скрипт сам откроет отдельное окно Chrome. ПЕРВЫЙ раз, если появится
проверка на бота — пройдите её в этом окне (и выберите Москва).
Профиль запомнит «пропуск», дальше проверку проходить обычно не нужно.

Результат пишется в базу сайта (prices.db, магазин «Окей» за сегодня).
После — обновите http://localhost:5050
===================================================================
"""

import asyncio
from playwright.async_api import async_playwright

from scraper_common import ensure_chrome, parse_price, dedupe

SEARCH_QUERY = "Кнорр"
CDP_PORT     = 9222
CDP_URL      = f"http://localhost:{CDP_PORT}"
COLUMNS      = ["Название", "Цена со скидкой", "Цена без скидки"]

CHROME_PROFILE = "~/chrome-debug-okey"

OKEY_SEARCH_URL = (
    "https://www.okeydostavka.ru/webapp/wcs/stores/servlet/SearchDisplay"
    "?storeId=10151&catalogId=10551&langId=-20&sType=SimpleSearch"
    "&resultCatEntryType=2&showResultsPage=true&searchSource=Q"
    "&beginIndex={begin}&pageSize={size}&searchTerm={term}"
)

OKEY_EXTRACT_JS = """
() => {
    const out = [];
    const tiles = document.querySelectorAll(
        '.product, li.product, [class*="product_listing"] [class*="product"], ' +
        '[class*="ItemThumb"], [id^="product_"]'
    );
    const seen = new Set();
    tiles.forEach(tile => {
        const nameEl = tile.querySelector(
            '.product_name, .name, [class*="ProductName"], [class*="product-name"], ' +
            'a[href*="/product/"], a[title]'
        );
        let name = nameEl ? (nameEl.getAttribute('title') || nameEl.textContent).trim() : '';
        if (!name || seen.has(name)) return;

        // Вёрстка WebSphere (см. debug_okey.html):
        //   текущая/промо: <span id="offerPrice__..." class="price label label-red">
        //   старая:        <span id="listPrice__..."  class="label small crossed">
        const curEl = tile.querySelector(
            '[id^="offerPrice"], .product_price, .price, [class*="ProductPrice"], ' +
            '[class*="price_now"], [class*="current"], [class*="sale"], .price_value'
        );
        const oldEl = tile.querySelector(
            '[id^="listPrice"], .crossed, [class*="crossed"], ' +
            '.old_price, .was_price, [class*="oldPrice"], [class*="price_old"], ' +
            's, del, strike, [class*="strike"]'
        );
        const cur = curEl ? curEl.textContent.trim() : '';
        const old = oldEl ? oldEl.textContent.trim() : '';
        if (!cur && !old) return;

        seen.add(name);
        out.push({ name, cur, old });
    });
    return out;
}
"""


okey_price = parse_price   # прежнее имя — та же логика, теперь общая


async def main():
    print("=" * 55)
    print("  Окей × Кнорр")
    print("=" * 55)

    import db
    db.set_brand("Кнорр")   # Окей собирает только Кнорр → пишем в базу Кнорра

    # Всегда СВЕЖИЙ Chrome (fresh): повторный CDP-коннект к использованному падает.
    ensure_chrome(CHROME_PROFILE, CDP_PORT, "https://www.okeydostavka.ru/", fresh=True)

    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(CDP_URL)
        except Exception as e:
            print("\n Не удалось подключиться к отладочному Chrome.")
            print(f"   (детали: {e})")
            return

        # Берём существующий контекст вашего Chrome (с пройденной защитой)
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await context.new_page()

        all_products = []
        page_size = 36
        begin = 0
        first = True

        while begin < page_size * 20:
            url = OKEY_SEARCH_URL.format(begin=begin, size=page_size, term=SEARCH_QUERY.lower())
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=40000)
            except Exception:
                pass
            await page.wait_for_timeout(5000)

            # Ждём появления карточек. На первой странице даём до 2 минут —
            # если выскочила проверка на бота, пройдите её в окне Chrome.
            if first:
                print("  Если в окне Chrome появилась проверка на бота — пройдите её.")
                print("  Жду появления товаров (до 2 минут)...")
            max_wait = 120 if first else 20
            raw = []
            waited = 0
            while waited < max_wait:
                raw = await page.evaluate(OKEY_EXTRACT_JS)
                if raw:
                    break
                await page.wait_for_timeout(2000)
                waited += 2

            if first:
                first = False
                try:
                    with open("debug_okey.html", "w", encoding="utf-8") as f:
                        f.write(await page.content())
                except Exception:
                    pass

            batch = []
            for it in raw:
                cur = okey_price(it.get("cur", ""))
                old = okey_price(it.get("old", ""))
                if not old or old == cur:
                    batch.append({"Название": it["name"], "Цена со скидкой": cur, "Цена без скидки": ""})
                else:
                    batch.append({"Название": it["name"], "Цена со скидкой": cur, "Цена без скидки": old})

            all_products.extend(batch)
            print(f"  [Окей] beginIndex={begin} +{len(batch)}")

            if len(batch) < page_size:
                break
            begin += page_size

        await page.close()

    products = dedupe(all_products)
    print(f"\n  Итого Окей: {len(products)}")

    if not products:
        print("\n  Товары не считались — пришлите debug_okey.html, подгоню селекторы.")
        return

    # Пишем Окей в базу сайта за сегодня (остальные магазины не трогаем)
    from db import save_results
    date = save_results({"Окей": products})
    print(f"   Окей записан в базу за {date}. Обновите сайт (localhost:5050).")


if __name__ == "__main__":
    asyncio.run(main())
