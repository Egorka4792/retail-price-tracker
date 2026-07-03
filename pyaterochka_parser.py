#!/usr/bin/env python3
"""
Пятёрочка (5ka.ru) — DOM-скрейпинг через реальный debug-Chrome.
Вёрстка на Chakra (хеш-классы), поэтому цепляемся СТРУКТУРНО: за ссылку
/product/, цену собираем из кусочков около «₽». Классы не используем.

Настройка: открой 5ka.ru в debug-Chrome (9230), выбери адрес доставки Москва,
пройди проверку на бота.

Запуск:
    python3 pyaterochka_parser.py
Пишет под магазином «Пятёрочка». VPN выкл, окно 9230 «тёплое».
"""
import asyncio
import os
import re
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
LABEL          = "Пятёрочка"

EXTRACT_JS = r"""
() => {
  const out = [], seen = new Set();
  document.querySelectorAll('a[href*="/product/"]').forEach(a => {
    const href = a.getAttribute('href');
    if (seen.has(href)) return; seen.add(href);
    // карточка = ближайший предок, содержащий ₽
    let card = a;
    for (let i = 0; i < 7 && card.parentElement; i++) {
      card = card.parentElement;
      if ((card.textContent || '').includes('₽')) break;
    }
    const leaves = [...card.querySelectorAll('*')]
      .filter(e => e.children.length === 0 && (e.textContent || '').trim());
    // имя = самый длинный текст, не число/кнопка/рейтинг
    let name = '';
    for (const e of leaves) {
      const t = (e.textContent || '').trim();
      if (t.length > name.length && !/^[\d\s.,₽%]+$/.test(t) && !/корзин|отзыв|рейтинг/i.test(t)) name = t;
    }
    // цена: контейнер с ₽ → собрать цифровые кусочки по порядку
    const rubEl = leaves.find(e => (e.textContent || '').trim() === '₽')
               || leaves.find(e => (e.textContent || '').includes('₽'));
    let intp = '', kop = '';
    if (rubEl) {
      const box = rubEl.parentElement || rubEl;
      const digs = [...box.querySelectorAll('*')]
        .filter(e => e.children.length === 0 && /^\d+$/.test((e.textContent || '').trim()))
        .map(e => e.textContent.trim());
      intp = digs[0] || ''; kop = digs[1] || '';
    }
    out.push({ name, intp, kop });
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
    print("  Запускаю debug-Chrome на 5ka.ru...")
    subprocess.Popen(
        [CHROME_BIN, f"--remote-debugging-port={CDP_PORT}",
         f"--user-data-dir={CHROME_PROFILE}", "https://5ka.ru/"],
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
            items, seen = [], set()
            for pg in range(1, 11):          # пролистываем страницы поиска
                url = f"https://5ka.ru/search/?text={urllib.parse.quote(q)}"
                if pg > 1:
                    url += f"&page={pg}"
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=40000)
                except Exception:
                    pass
                raw = []
                for _ in range(6):
                    await page.wait_for_timeout(1200)
                    await page.mouse.wheel(0, 2000)
                    raw = await page.evaluate(EXTRACT_JS)
                    if raw:
                        break
                added = 0
                for it in raw:
                    nm = (it.get("name") or "").strip()
                    if not nm or nm in seen:
                        continue
                    seen.add(nm)
                    intp, kop = it.get("intp") or "", it.get("kop") or ""
                    price = f"{intp}.{kop}" if intp and kop else (intp or "")
                    items.append({"Название": nm, "Цена со скидкой": price, "Цена без скидки": ""})
                    added += 1
                if added == 0:               # новая страница ничего не дала — конец
                    break
            out[brand] = items
            print(f"  {brand}: карточек {len(items)}")
        return out


def main():
    print("=" * 55)
    print("  Пятёрочка × все бренды")
    print("=" * 55)

    brands = list(db.BRANDS.keys())
    ensure_chrome()
    res = asyncio.run(collect(brands))
    if not res or sum(len(v) for v in res.values()) == 0:
        print("  ⚠ Ничего не собрано — откройте 5ka.ru в окне 9230 и пройдите анти-бот.")
        print("     Базу за сегодня НЕ трогаю (старые данные сохранены).")
        raise RuntimeError("Пятёрочка: пустой сбор (окно 9230 не прогрето / анти-бот)")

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
