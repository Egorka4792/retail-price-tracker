#!/usr/bin/env python3
"""
ГЛОБУС по двум гипермаркетам (те же, что мониторит ПрайсТюнер):
  1) Москва, ул. Широкая, 2А
  2) Москва, ш. Новоухтомское, 2А

В каждом профиле Chrome на online.globus.ru должен быть выбран
САМОВЫВОЗ из своего гипермаркета — тогда __NEXT_DATA__ отдаёт
полочные цены этого магазина, а не онлайн-доставку.
Товары с двух гиперов объединяются, цена = МИНИМАЛЬНАЯ по магазинам,
где товар есть (где дешевле всего нашли).

РАЗОВАЯ НАСТРОЙКА (один раз):
    python3 globus_multi.py --setup
Откроются 2 окна Chrome. В КАЖДОМ выберите самовывоз из СВОЕГО
гипермаркета (подсказка печатается) и пройдите анти-бот, если появится.

ОБЫЧНЫЙ ЗАПУСК:
    python3 globus_multi.py
Пишет под магазином «Глобус». VPN выкл.
"""
import asyncio
import json
import sys
import urllib.parse

from playwright.async_api import async_playwright

import db
from magnit_knorr_parser import merge_products
from db import save_results
from scraper_common import ensure_chrome

LABEL = "Глобус"

# Каждый гипермаркет = свой профиль Chrome + свой порт.
# (9222 Окей/Доставка, 9223-25 Лента Супер, 9226-28 Лента Гипер, 9230 shops.)
GLOBUS_STORES = [
    {"profile": "~/chrome-debug-globus1", "port": 9231, "hint": "ул. Широкая, 2А"},
    {"profile": "~/chrome-debug-globus2", "port": 9232, "hint": "ш. Новоухтомское, 2А"},
]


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


async def collect_one(port, idx, brands):
    """Собирает каталог одного гипера по каждому бренду. → {brand: [products]}"""
    url = f"http://localhost:{port}"
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(url)
        except Exception as e:
            print(f"  [гипер {idx}] не удалось подключиться к Chrome: {e}")
            return {}
        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = ctx.pages[-1] if ctx.pages else await ctx.new_page()
        out = {}
        for brand in brands:
            q = db.BRANDS[brand]["query"]
            surl = f"https://online.globus.ru/search?q={urllib.parse.quote(q)}"
            try:
                await page.goto(surl, wait_until="domcontentloaded", timeout=40000)
            except Exception:
                pass
            await page.wait_for_timeout(4000)
            raw = await page.evaluate(
                "() => { const e=document.getElementById('__NEXT_DATA__'); return e?e.textContent:''; }")
            items = _extract_items(json.loads(raw)) if raw else []
            out[brand] = [_parse_item(it) for it in items]
            print(f"  [гипер {idx}] {brand}: товаров {len(items)}")
        return out


def main():
    print("=" * 55)
    print("  Глобус (2 гипермаркета) × все бренды")
    print("=" * 55)

    brands = list(db.BRANDS.keys())

    if "--setup" in sys.argv:
        print("Открываю окна Chrome по числу гиперов...")
        for i, s in enumerate(GLOBUS_STORES, 1):
            ensure_chrome(s["profile"], s["port"], "https://online.globus.ru/")
            print(f"  Окно {i} (порт {s['port']}) → выберите САМОВЫВОЗ: {s['hint']}")
        print("\nВ каждом окне: самовывоз из указанного гипермаркета, дождитесь товаров.")
        print("Потом запускайте без --setup:  python3 globus_multi.py")
        return

    per_brand = {b: [] for b in brands}   # brand -> [(гипер, товары)]
    used = 0
    for i, s in enumerate(GLOBUS_STORES, 1):
        ensure_chrome(s["profile"], s["port"], "https://online.globus.ru/")
        print(f"\n>>> Гипер {i}: {s['hint']} (порт {s['port']})")
        res = asyncio.run(collect_one(s["port"], i, brands))
        if any(res.get(b) for b in brands):
            used += 1
            for b in brands:
                if res.get(b):
                    per_brand[b].append((s["hint"], res[b]))
        else:
            print(f"  Гипер {i} пуст — окно не прогрето / анти-бот?")

    if used == 0:
        print("\n  ⚠ Ничего не собрано ни с одного гипера.")
        print("     Базу за сегодня НЕ трогаю (старые данные сохранены).")
        raise RuntimeError("Глобус: пустой сбор (настройте окна: globus_multi.py --setup)")

    for b in brands:
        db.set_brand(b)
        tagged = per_brand[b]                         # [(гипер, товары)]
        merged = merge_products([it for _, it in tagged]) if tagged else []
        kept = sum(1 for p in merged if db.keep_product(p["Название"]))
        date = save_results({LABEL: merged})
        if len(tagged) > 1:                           # разбивка по гиперам
            db.save_breakdown(LABEL, {hint: it for hint, it in tagged})
        print(f"  {b}: объединено {len(merged)} (из {len(tagged)} маг.), подходит {kept} → за {date}")
    db.set_brand("Кнорр")
    print("  Готово.")


if __name__ == "__main__":
    main()
