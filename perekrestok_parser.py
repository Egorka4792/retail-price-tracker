#!/usr/bin/env python3
"""
Перекрёсток (perekrestok.ru) — DOM-скрейпинг через реальный debug-Chrome
(анти-бот проходится в окне; API/перехват не трогаем).

Настройка (один раз): открой perekrestok.ru в debug-Chrome (порт 9230),
выбери адрес доставки Москва, пройди проверку на бота.

Запуск:
    python3 perekrestok_parser.py
Собирает Кнорр + Heinz + Hellmann's, пишет под магазином «Перекрёсток».
VPN выкл. Окно debug-Chrome (9230) должно быть открыто и «тёплое».
"""
import asyncio
import urllib.parse

from playwright.async_api import async_playwright

import db
from db import save_results
from scraper_common import ensure_chrome, parse_price as _price

CDP_PORT       = 9230
CDP_URL        = f"http://localhost:{CDP_PORT}"
CHROME_PROFILE = "~/chrome-debug-shops"
LABEL          = "Перекрёсток"

EXTRACT_JS = r"""
() => {
  const cards = [...document.querySelectorAll('.product-card__content, [class*="product-card__content"]')];
  return cards.map(c => {
    const nameEl = c.querySelector('[class*="product-card__title"]');
    const newEl  = c.querySelector('[class*="price-new"]');
    const oldEl  = c.querySelector('[class*="price-old"]');
    return {
      name: nameEl ? nameEl.textContent.trim() : '',
      cur:  newEl  ? newEl.textContent.trim()  : '',
      old:  oldEl  ? oldEl.textContent.trim()  : ''
    };
  }).filter(x => x.name);
}
"""


async def collect(brands):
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
            url = f"https://www.perekrestok.ru/cat/search?search={urllib.parse.quote(q)}"
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=40000)
            except Exception:
                pass
            # ждём отрисовки карточек + докрутим
            raw = []
            for _ in range(8):
                await page.wait_for_timeout(1500)
                await page.mouse.wheel(0, 2000)
                raw = await page.evaluate(EXTRACT_JS)
                if raw:
                    break
            seen, items = set(), []
            for it in raw:
                nm = it["name"]
                if nm in seen:
                    continue
                seen.add(nm)
                items.append({
                    "Название":        nm,
                    "Цена со скидкой": _price(it["cur"]),
                    "Цена без скидки": _price(it["old"]),
                })
            out[brand] = items
            print(f"  {brand}: карточек {len(items)}")
        return out


def main():
    print("=" * 55)
    print("  Перекрёсток × все бренды")
    print("=" * 55)

    brands = list(db.BRANDS.keys())
    ensure_chrome(CHROME_PROFILE, CDP_PORT, "https://www.perekrestok.ru/")
    res = asyncio.run(collect(brands))
    if not res or sum(len(v) for v in res.values()) == 0:
        print("  ⚠ Ничего не собрано — откройте perekrestok.ru в окне 9230 и пройдите анти-бот.")
        print("     Базу за сегодня НЕ трогаю (старые данные сохранены).")
        raise RuntimeError("Перекрёсток: пустой сбор (окно 9230 не прогрето / анти-бот)")

    for brand in brands:
        db.set_brand(brand)
        prods = res.get(brand, [])
        kept = sum(1 for p in prods if db.keep_product(p["Название"]))
        date = save_results({LABEL: prods})
        print(f"  {brand}: найдено {len(prods)}, подходит {kept} → записано за {date}")
        for p in prods[:6]:
            mark = "+" if db.keep_product(p["Название"]) else " "
            print(f"   {mark} {p['Цена со скидкой']} - {p['Название']}")
    db.set_brand("Кнорр")
    print("  Готово.")


if __name__ == "__main__":
    main()
