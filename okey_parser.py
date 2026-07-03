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
import os
import re
import signal
import socket
import subprocess
import time
from playwright.async_api import async_playwright

SEARCH_QUERY = "Кнорр"
CDP_PORT     = 9222
CDP_URL      = f"http://localhost:{CDP_PORT}"
COLUMNS      = ["Название", "Цена со скидкой", "Цена без скидки"]

CHROME_BIN     = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME_PROFILE = os.path.expanduser("~/chrome-debug-okey")


def _port_open(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def kill_port(port):
    """Убить процесс, слушающий порт (старый debug-Chrome)."""
    try:
        res = subprocess.run(["lsof", "-ti", f"tcp:{port}"],
                             capture_output=True, text=True)
        for pid in res.stdout.split():
            try:
                os.kill(int(pid), signal.SIGKILL)
            except Exception:
                pass
    except Exception:
        pass


def ensure_chrome():
    """
    Поднимаем СВЕЖИЙ отладочный Chrome (отдельный профиль).
    Повторный CDP-коннект к уже использованному инстансу падает
    ("context management not supported"), поэтому сначала убиваем старый
    Chrome на порту, потом запускаем заново. Профиль сохраняет «пропуск»
    проверки на бота — обычно проходить надо один раз.
    """
    kill_port(CDP_PORT)
    time.sleep(1)
    print("  Запускаю отладочный Chrome (отдельное окно)...")
    subprocess.Popen(
        [CHROME_BIN,
         f"--remote-debugging-port={CDP_PORT}",
         f"--user-data-dir={CHROME_PROFILE}",
         "https://www.okeydostavka.ru/"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    # Ждём пока поднимется порт
    for _ in range(30):
        if _port_open(CDP_PORT):
            print("  Chrome поднялся.")
            time.sleep(3)
            return
        time.sleep(1)
    print("   Chrome не поднял порт за 30 сек — продолжаю всё равно.")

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

        const curEl = tile.querySelector(
            '.product_price, .price, [class*="ProductPrice"], [class*="price_now"], ' +
            '[class*="current"], [class*="sale"], .price_value'
        );
        const oldEl = tile.querySelector(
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


def okey_price(text):
    if not text:
        return ""
    m = re.search(r"(\d[\d\s]*[.,]?\d*)", text.replace("\xa0", " "))
    if not m:
        return ""
    return m.group(1).replace(" ", "").replace(",", ".").rstrip(".")


def dedupe(lst):
    seen, out = set(), []
    for p in lst:
        k = p["Название"].lower()
        if k not in seen:
            seen.add(k); out.append(p)
    return out


async def main():
    print("=" * 55)
    print("  Окей × Кнорр")
    print("=" * 55)

    import db
    db.set_brand("Кнорр")   # Окей собирает только Кнорр → пишем в базу Кнорра

    ensure_chrome()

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
