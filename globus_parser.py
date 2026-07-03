#!/usr/bin/env python3
"""
Глобус (online.globus.ru) — Next.js. Товары читаем из __NEXT_DATA__ на странице
поиска через реальный debug-Chrome (анти-бот проходится в окне; API не трогаем).

Настройка (один раз): открой online.globus.ru в debug-Chrome, выбери доставку
Москва, пройди проверку на бота. Профиль запомнит.

Запуск:
    python3 globus_parser.py
Собирает Кнорр + Heinz + Hellmann's, пишет под магазином «Глобус».
ВАЖНО: VPN выкл. Окно debug-Chrome (порт 9230) должно быть открыто и «тёплое».
"""
import asyncio
import os
import socket
import subprocess
import time
import urllib.parse

from playwright.async_api import async_playwright

import db
import magnit_knorr_parser as mp   # для единообразия (не обязателен)
from db import save_results

CDP_PORT       = 9230
CDP_URL        = f"http://localhost:{CDP_PORT}"
CHROME_BIN     = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME_PROFILE = os.path.expanduser("~/chrome-debug-shops")
GLOBUS_LABEL   = "Глобус"


def _port_open(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ensure_chrome():
    if _port_open(CDP_PORT):
        print("  debug-Chrome (магазины) уже открыт.")
        return
    print("  Запускаю debug-Chrome на globus.ru...")
    subprocess.Popen(
        [CHROME_BIN, f"--remote-debugging-port={CDP_PORT}",
         f"--user-data-dir={CHROME_PROFILE}", "https://online.globus.ru/"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        if _port_open(CDP_PORT):
            time.sleep(3)
            return
        time.sleep(1)


def _extract_items(next_data):
    """Находит массив товаров в __NEXT_DATA__ (react-query dehydratedState)."""
    try:
        queries = next_data["props"]["pageProps"]["dehydratedState"]["queries"]
    except (KeyError, TypeError):
        return []
    items = []
    for q in queries:
        try:
            pages = q["state"]["data"]["pages"]
        except (KeyError, TypeError):
            continue
        if not isinstance(pages, list):
            continue
        for pg in pages:
            try:
                its = pg["data"]["products"]["items"]
            except (KeyError, TypeError):
                continue
            if isinstance(its, list):
                items += its
    return items


def _parse_item(it):
    name = " ".join(x for x in [(it.get("name_optional") or "").strip(),
                                (it.get("name_required") or "").strip()] if x)
    price = it.get("price")     # копейки, текущая цена
    cost  = it.get("cost")      # копейки, цена без скидки (или null)
    return {
        "Название":        name,
        "Цена со скидкой": f"{price/100:.2f}" if price else "",
        "Цена без скидки": f"{cost/100:.2f}" if cost else "",
    }


async def collect(brands):
    import json as _json
    out = {}
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(CDP_URL)
        except Exception as e:
            print(f"  Не удалось подключиться к Chrome: {e}")
            return {}
        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = ctx.pages[-1] if ctx.pages else await ctx.new_page()
        for brand in brands:
            q = db.BRANDS[brand]["query"]
            url = f"https://online.globus.ru/search?q={urllib.parse.quote(q)}"
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=40000)
            except Exception:
                pass
            await page.wait_for_timeout(4000)
            raw = await page.evaluate(
                "() => { const e=document.getElementById('__NEXT_DATA__'); return e?e.textContent:''; }")
            items = _extract_items(_json.loads(raw)) if raw else []
            out[brand] = [_parse_item(it) for it in items]
            print(f"  {brand}: в __NEXT_DATA__ товаров {len(items)}")
        return out


def main():
    print("=" * 55)
    print("  Глобус × все бренды")
    print("=" * 55)

    brands = list(db.BRANDS.keys())
    ensure_chrome()
    res = asyncio.run(collect(brands))
    if not res or sum(len(v) for v in res.values()) == 0:
        print("  ⚠ Ничего не собрано — откройте globus.ru в окне 9230 и пройдите анти-бот.")
        print("     Базу за сегодня НЕ трогаю (старые данные сохранены).")
        raise RuntimeError("Глобус: пустой сбор (окно 9230 не прогрето / анти-бот)")

    for brand in brands:
        db.set_brand(brand)
        prods = res.get(brand, [])
        kept = sum(1 for p in prods if db.keep_product(p["Название"]))
        date = save_results({GLOBUS_LABEL: prods})
        print(f"  {brand}: найдено {len(prods)}, подходит {kept} → записано за {date}")
        for p in prods[:6]:
            mark = "+" if db.keep_product(p["Название"]) else " "
            print(f"   {mark} {p['Цена со скидкой']} - {p['Название']}")
    db.set_brand("Кнорр")
    print("  Готово.")


if __name__ == "__main__":
    main()
