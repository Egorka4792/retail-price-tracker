#!/usr/bin/env python3
"""
Яндекс Лавка (lavka.yandex.ru) — DOM-скрейпинг через реальный debug-Chrome.
Вёрстка на хеш-классах, поэтому цепляемся СТРУКТУРНО: за стабильные
data-testid (price-block / price-text / price-old-text), имя берём из img[alt].

Настройка: открой lavka.yandex.ru в debug-Chrome (9230), выбери адрес
доставки Москва, пройди проверку на бота.

Запуск:
    python3 lavka_parser.py
Пишет под магазином «Яндекс Лавка». VPN выкл, окно 9230 «тёплое».
"""
import asyncio
import os
import socket
import subprocess
import time
import urllib.parse

from playwright.async_api import async_playwright

import db
from db import save_results

CDP_PORT       = 9230
CDP_URL        = f"http://localhost:{CDP_PORT}"
CHROME_BIN     = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME_PROFILE = os.path.expanduser("~/chrome-debug-shops")
LABEL          = "Яндекс Лавка"

EXTRACT_JS = r"""
() => {
  const out = [], seen = new Set();
  document.querySelectorAll('[data-testid="price-block"]').forEach(pb => {
    // поднимаемся до карточки с img[alt]
    let card = pb;
    for (let i = 0; i < 8 && card.parentElement; i++) {
      card = card.parentElement;
      if (card.querySelector('img[alt]')) break;
    }
    const img = card.querySelector('img[alt]');
    const name = img ? (img.getAttribute('alt') || '').trim() : '';
    if (!name || seen.has(name)) return; seen.add(name);
    const digs = s => (s || '').replace(/[^\d]/g, '');
    const nEl = card.querySelector('[data-testid="price-text"]');
    const oEl = card.querySelector('[data-testid="price-old-text"]');
    out.push({
      name,
      newp: nEl ? digs(nEl.textContent) : '',
      oldp: oEl ? digs(oEl.textContent) : '',
    });
  });
  return out;
}
"""


def _port_open(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ensure_chrome():
    if _port_open(CDP_PORT):
        print("  debug-Chrome (магазины) уже открыт.")
        return
    print("  Запускаю debug-Chrome на lavka.yandex.ru...")
    subprocess.Popen(
        [CHROME_BIN, f"--remote-debugging-port={CDP_PORT}",
         f"--user-data-dir={CHROME_PROFILE}", "https://lavka.yandex.ru/"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        if _port_open(CDP_PORT):
            time.sleep(3)
            return
        time.sleep(1)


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
            url = f"https://lavka.yandex.ru/search?text={urllib.parse.quote(q)}"
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=40000)
            except Exception:
                pass
            acc, stale = {}, 0
            for _ in range(12):                      # копим карточки, подгружая прокруткой
                await page.wait_for_timeout(1300)
                cur = await page.evaluate(EXTRACT_JS)
                before = len(acc)
                for it in cur:
                    nm = (it.get("name") or "").strip()
                    if nm and nm not in acc:
                        acc[nm] = it
                await page.mouse.wheel(0, 3000)
                stale = stale + 1 if len(acc) == before else 0
                if before and stale >= 3:            # 3 прокрутки без новинок — конец
                    break
            items = [{
                "Название":        it["name"],
                "Цена со скидкой": it.get("newp") or "",
                "Цена без скидки": it.get("oldp") or "",
            } for it in acc.values()]
            out[brand] = items
            print(f"  {brand}: карточек {len(items)}")
        return out


def main():
    print("=" * 55)
    print("  Яндекс Лавка × все бренды")
    print("=" * 55)

    brands = list(db.BRANDS.keys())
    ensure_chrome()
    res = asyncio.run(collect(brands))
    if not res or sum(len(v) for v in res.values()) == 0:
        print("  ⚠ Ничего не собрано — откройте lavka.yandex.ru в окне 9230 (адрес Москва).")
        print("     Базу за сегодня НЕ трогаю (старые данные сохранены).")
        raise RuntimeError("Яндекс Лавка: пустой сбор (окно 9230 не прогрето / анти-бот)")

    for brand in brands:
        db.set_brand(brand)
        prods = res.get(brand, [])
        kept = sum(1 for p in prods if db.keep_product(p["Название"]))
        date = save_results({LABEL: prods})
        print(f"  {brand}: найдено {len(prods)}, подходит {kept} → записано за {date}")
        for p in prods[:6]:
            mark = "+" if db.keep_product(p["Название"]) else " "
            reg = f" (без скидки {p['Цена без скидки']})" if p["Цена без скидки"] else ""
            print(f"   {mark} {p['Цена со скидкой']} - {p['Название']}{reg}")
    db.set_brand("Кнорр")
    print("  Готово.")


if __name__ == "__main__":
    main()
