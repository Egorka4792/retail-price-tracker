#!/usr/bin/env python3
"""
Самокат (samokat.ru) — DOM-скрейпинг через реальный debug-Chrome.
Каталог городской (Москва целиком, адрес выбирать не нужно).
Имя берём из img[alt], цену — из блока с ₽ (новая + зачёркнутая старая).

Настройка: открой samokat.ru в debug-Chrome (9230), город Москва.

Запуск:
    python3 samokat_parser.py
Пишет под магазином «Самокат». VPN выкл, окно 9230 «тёплое».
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
LABEL          = "Самокат"

EXTRACT_JS = r"""
() => {
  const out = [], seen = new Set();
  document.querySelectorAll('a[href*="/product/"]').forEach(a => {
    const href = a.getAttribute('href');
    if (seen.has(href)) return; seen.add(href);
    const img = a.querySelector('img[alt]');
    const name = img ? (img.getAttribute('alt') || '').trim() : '';
    if (!name) return;
    // самый маленький контейнер с ₽ (блок цены)
    let box = null;
    a.querySelectorAll('*').forEach(e => {
      const t = e.textContent || '';
      if (t.includes('₽') && t.replace(/\s/g, '').length <= 14) {
        if (!box || t.length < box.textContent.length) box = e;
      }
    });
    let newp = '', oldp = '';
    if (box) {
      box.querySelectorAll('*').forEach(e => {
        if (e.children.length) return;
        const d = (e.textContent || '').replace(/[^\d]/g, '');
        if (!d) return;
        const dec = getComputedStyle(e).textDecorationLine || '';
        if (dec.includes('line-through')) oldp = d;
        else if (!newp) newp = d;
      });
      if (!newp) { const m = (box.textContent || '').match(/(\d+)\s*₽/); if (m) newp = m[1]; }
    }
    out.push({ name, newp, oldp });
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
    print("  Запускаю debug-Chrome на samokat.ru...")
    subprocess.Popen(
        [CHROME_BIN, f"--remote-debugging-port={CDP_PORT}",
         f"--user-data-dir={CHROME_PROFILE}", "https://samokat.ru/"],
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
            url = f"https://samokat.ru/search?value={urllib.parse.quote(q)}"
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=40000)
            except Exception:
                pass
            raw = []
            for _ in range(8):
                await page.wait_for_timeout(1500)
                await page.mouse.wheel(0, 2500)
                raw = await page.evaluate(EXTRACT_JS)
                if raw:
                    break
            items = []
            for it in raw:
                nm = (it.get("name") or "").strip()
                if not nm:
                    continue
                items.append({
                    "Название":        nm,
                    "Цена со скидкой": it.get("newp") or "",
                    "Цена без скидки": it.get("oldp") or "",
                })
            out[brand] = items
            print(f"  {brand}: карточек {len(items)}")
        return out


def main():
    print("=" * 55)
    print("  Самокат × все бренды")
    print("=" * 55)

    brands = list(db.BRANDS.keys())
    ensure_chrome()
    res = asyncio.run(collect(brands))
    if not res or sum(len(v) for v in res.values()) == 0:
        print("  ⚠ Ничего не собрано — откройте samokat.ru в окне 9230 (город Москва).")
        print("     Базу за сегодня НЕ трогаю (старые данные сохранены).")
        raise RuntimeError("Самокат: пустой сбор (окно 9230 не прогрето)")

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
