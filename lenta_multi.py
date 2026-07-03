#!/usr/bin/env python3
"""
ЛЕНТА СУПЕР по нескольким московским адресам с усреднением.

У Ленты нет списка магазинов с кодами: каталог зависит от адреса доставки.
Чтобы поднять покрытие, держим НЕСКОЛЬКО профилей Chrome, в каждом — свой
московский адрес. Скрипт собирает каталог по каждому адресу и усредняет
цены по товару (как у Магнита по магазинам).

РАЗОВАЯ НАСТРОЙКА (один раз):
    python3 lenta_multi.py --setup
Откроются окна Chrome по числу адресов. В КАЖДОМ окне введите СВОЙ
московский адрес супермаркета и дождитесь появления товаров. Профили
запомнят выбор. Закрывать окна не нужно.

ОБЫЧНЫЙ ЗАПУСК (потом — само):
    python3 lenta_multi.py
Собирает по всем адресам, усредняет и пишет "Лента Супер" в базу.
"""
import asyncio
import os
import signal
import socket
import subprocess
import sys
import time
from playwright.async_api import async_playwright

import db
import magnit_knorr_parser as mp
from magnit_knorr_parser import (
    lenta_build_headers, lenta_search, close_popups, average_products,
)
from db import save_results

SEARCH_QUERY = "кнорр"
CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# Каждый адрес = свой профиль Chrome + свой порт отладки.
# Профиль 1 — тот, что уже настроен (lenta-super). 2 и 3 — новые.
LENTA_ADDRESSES = [
    {"profile": "~/chrome-debug-lenta-super",  "port": 9223},
    {"profile": "~/chrome-debug-lenta-super2", "port": 9224},
    {"profile": "~/chrome-debug-lenta-super3", "port": 9225},
]

# Если по адресу пришло столько товаров — это, видимо, Гипер, а не Супер:
# такой адрес пропускаем, чтобы не мешать гипермаркетские цены с супермаркетом.
GIPER_LOOKALIKE = 28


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


def launch_chrome(profile, port):
    # Всегда поднимаем СВЕЖИЙ Chrome: повторный CDP-коннект к уже
    # использованному инстансу падает ("context management not supported").
    # Поэтому сначала убиваем старый Chrome на этом порту, потом запускаем заново.
    # Адрес профиля сохранён в его папке — при перезапуске подтянется сам.
    kill_port(port)
    time.sleep(1)
    subprocess.Popen(
        [CHROME_BIN,
         f"--remote-debugging-port={port}",
         f"--user-data-dir={os.path.expanduser(profile)}",
         "https://lenta.com/"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        if _port_open(port):
            time.sleep(3)
            return
        time.sleep(1)


async def collect_one(port, idx, brands):
    """Собирает каталог Супера по каждому бренду в одной сессии. → {brand: [products]}"""
    url = f"http://localhost:{port}"
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(url)
        except Exception as e:
            print(f"  [адрес {idx}] не удалось подключиться к Chrome: {e}")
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
            out[brand] = await lenta_search(page, headers, f"Супер/{brand}/адрес{idx}")
        try:
            await page.close()
        except Exception:
            pass
        return out


def main():
    print("=" * 55)
    print("  Лента Супер (адреса) x Кнорр / Heinz / Hellmann's")
    print("=" * 55)

    brands = list(db.BRANDS.keys())   # Кнорр + Heinz + Hellmann's

    if "--setup" in sys.argv:
        print("Открываю окна Chrome по числу адресов...")
        for i, a in enumerate(LENTA_ADDRESSES, 1):
            launch_chrome(a["profile"], a["port"])
            print(f"  Окно {i} (порт {a['port']})")
        print("\nВ КАЖДОМ окне введите РАЗНЫЙ московский адрес супермаркета")
        print("и дождитесь появления товаров. Потом запускайте без --setup:")
        print("    python3 lenta_multi.py")
        return

    # По каждому бренду копим списки товаров с разных адресов (для усреднения).
    per_brand = {b: [] for b in brands}
    used = 0
    for i, a in enumerate(LENTA_ADDRESSES, 1):
        launch_chrome(a["profile"], a["port"])
        print(f"\n>>> Адрес {i} (порт {a['port']})")
        res = asyncio.run(collect_one(a["port"], i, brands))
        knorr_n = len(res.get("Кнорр", []))
        print(f"  Кнорр: {knorr_n}")
        if knorr_n >= GIPER_LOOKALIKE:
            print(f"  ВНИМАНИЕ: Кнорра {knorr_n} — похоже на Гипер. Адрес {i} пропущен.")
            continue
        if any(res.get(b) for b in brands):
            used += 1
            for b in brands:
                if res.get(b):
                    per_brand[b].append(res[b])

    if used == 0:
        print("\nНи по одному адресу не собралось. Настройте адреса:")
        print("    python3 lenta_multi.py --setup")
        return

    for b in brands:
        db.set_brand(b)
        averaged = average_products(per_brand[b]) if per_brand[b] else []
        date = save_results({"Лента Супер": averaged})
        print(f"  {b}: усреднено {len(averaged)} (по {len(per_brand[b])} адр.) → записано за {date}")
    db.set_brand("Кнорр")
    print("\nГотово. Обновите сайт.")


if __name__ == "__main__":
    main()
