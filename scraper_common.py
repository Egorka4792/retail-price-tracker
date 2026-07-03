#!/usr/bin/env python3
"""
Общие помощники всех парсеров (раньше были скопированы в каждом файле).

  port_open(port)      — слушает ли кто-то порт (жив ли debug-Chrome)
  kill_port(port)      — убить процесс на порту (старый debug-Chrome)
  ensure_chrome(...)   — поднять debug-Chrome с нужным профилем
  parse_price(text)    — '92,99 ₽' → '92.99' (текст цены из вёрстки)
  dedupe(lst)          — убрать дубли товаров по названию (без учёта регистра)
"""
import os
import re
import signal
import socket
import subprocess
import time

CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def port_open(port):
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


def ensure_chrome(profile, port, url, fresh=False):
    """
    Поднимает debug-Chrome с профилем на указанном порту и стартовой странице.

    fresh=True  — всегда СВЕЖИЙ инстанс: повторный CDP-коннект к уже
                  использованному Chrome падает ("context management not
                  supported"), поэтому старый убиваем и запускаем заново
                  (Окей / Лента Гипер / Лента Супер).
    fresh=False — если порт уже слушается, переиспользуем открытое окно
                  (shops-Chrome 9230: Глобус/Перекрёсток/Пятёрочка/Самокат/Лавка).
    """
    if fresh:
        kill_port(port)
        time.sleep(1)
    elif port_open(port):
        print("  debug-Chrome уже открыт.")
        return
    print(f"  Запускаю debug-Chrome ({url})...")
    subprocess.Popen(
        [CHROME_BIN, f"--remote-debugging-port={port}",
         f"--user-data-dir={os.path.expanduser(profile)}", url],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        if port_open(port):
            time.sleep(3)      # даём окну дорисоваться после открытия порта
            return
        time.sleep(1)
    print("   Chrome не поднял порт за 30 сек — продолжаю всё равно.")


def parse_price(text):
    """'92,99 ₽' → '92.99'. Берём только цифры и разделитель."""
    if not text:
        return ""
    m = re.search(r"(\d[\d\s]*[.,]?\d*)", str(text).replace("\xa0", " "))
    if not m:
        return ""
    return m.group(1).replace(" ", "").replace(",", ".").rstrip(".")


def dedupe(lst):
    """Убирает дубли товаров по названию (без учёта регистра), порядок сохраняется."""
    seen, out = set(), []
    for p in lst:
        k = p["Название"].lower()
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out
