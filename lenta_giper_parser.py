#!/usr/bin/env python3
"""
Обновление цен ЛЕНТА ГИПЕР через вашу реальную сессию Chrome.

Каталог Гипера сервер отдаёт только когда в сессии выбран адрес,
который обслуживается гипермаркетом. В свежем автобраузере его нет,
поэтому используем тот же отладочный Chrome, что и для Окей.

===================================================================
КАК ПОЛЬЗОВАТЬСЯ — просто:

   python3 lenta_giper_parser.py

Профиль Chrome помнит выбор Гипер (Петровка), поэтому скрипт всё
делает сам: открывает lenta.com, считывает каталог Гипера и пишет
в базу. Участие не требуется.

Если профиль когда-нибудь слетит на Супер — скрипт это заметит
(по числу товаров) и НЕ запишет ошибочные данные, а попросит
переключиться на Гипер в окне Chrome.

После — обновите http://localhost:5050
===================================================================
"""

import asyncio
import os
import signal
import socket
import subprocess
import time
from playwright.async_api import async_playwright

import db
import magnit_knorr_parser as mp
from magnit_knorr_parser import lenta_build_headers, lenta_search
from db import save_results

SEARCH_QUERY   = "кнорр"
CDP_PORT       = 9222
CDP_URL        = f"http://localhost:{CDP_PORT}"
CHROME_BIN     = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME_PROFILE = os.path.expanduser("~/chrome-debug-okey")  # тот же профиль, что у Окей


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
    # Всегда поднимаем СВЕЖИЙ Chrome: повторный CDP-коннект к уже использованному
    # инстансу падает ("context management not supported"). Убиваем старый на порту
    # и запускаем заново. Выбранный адрес сохранён в профиле — подтянется сам.
    kill_port(CDP_PORT)
    time.sleep(1)
    print("  Запускаю отладочный Chrome на lenta.com...")
    subprocess.Popen(
        [CHROME_BIN,
         f"--remote-debugging-port={CDP_PORT}",
         f"--user-data-dir={CHROME_PROFILE}",
         "https://lenta.com/"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        if _port_open(CDP_PORT):
            time.sleep(3)
            return
        time.sleep(1)
    print("   Chrome не поднял порт за 30 сек — продолжаю.")


async def run(brands):
    """Собирает каталог Гипера по каждому бренду в одной сессии. → {brand: [products]}"""
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(CDP_URL)
        except Exception as e:
            print(f"\n Не удалось подключиться к Chrome: {e}")
            return {}

        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await context.new_page()

        # Профиль помнит выбор Гипер — заходим сами, без участия.
        try:
            await page.goto("https://lenta.com/", wait_until="domcontentloaded", timeout=40000)
        except Exception:
            pass
        await page.wait_for_timeout(7000)   # ждём сессию/Qrator

        headers = await lenta_build_headers(context)
        out = {}
        for brand in brands:
            mp.SEARCH_QUERY = db.BRANDS[brand]["query"]
            out[brand] = await lenta_search(page, headers, f"Лента Гипер/{brand}")

        try:
            await page.close()
        except Exception:
            pass
        return out


# Порог канарейки: у Гипера Кнорра больше, чем у Супера (Супер ~4–9).
# Если Кнорра меньше — профиль слетел на Супер, НИЧЕГО не пишем.
GIPER_MIN = 12


def main():
    print("=" * 55)
    print("  Лента Гипер × все бренды")
    print("=" * 55)

    brands = list(db.BRANDS.keys())   # Кнорр + Heinz + Hellmann's
    ensure_chrome()
    res = asyncio.run(run(brands))
    if not res:
        print("  Не удалось подключиться к Chrome.")
        return

    # Канарейка по Кнорру: точно ли это Гипер, а не слип на Супер.
    knorr_n = len(res.get("Кнорр", []))
    print(f"\n  Кнорр в каталоге: {knorr_n}")
    if knorr_n < GIPER_MIN:
        print(f"   Кнорра всего {knorr_n} — похоже, профиль слетел на Супер.")
        print("     НИ ОДИН бренд не записан. Откройте Chrome, выберите адрес Гипера и запустите снова.")
        return

    # Гипер подтверждён → пишем все бренды (каждый в свою базу, с фильтром бренда).
    for brand in brands:
        db.set_brand(brand)
        prods = res.get(brand, [])
        date = save_results({"Лента Гипер": prods})
        print(f"  {brand}: собрано {len(prods)} → записано за {date}")
    db.set_brand("Кнорр")
    print("  Готово. Обновите сайт.")


if __name__ == "__main__":
    main()
