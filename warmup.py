#!/usr/bin/env python3
"""
Прогрев всех окон debug-Chrome перед сбором.

Открывает разом все нужные окна с вкладками, чтобы ты ОДИН раз прошёл
капчи/Qrator и выбрал адреса — дальше запускай `python3 update_all.py`.

    python3 warmup.py           # открыть все окна
    python3 warmup.py --force   # переоткрыть даже уже запущенные

Уже открытые окна (порт занят) по умолчанию не трогаются.
VPN должен быть ВЫКЛ.
"""
import os
import subprocess
import sys
import time

from scraper_common import CHROME_BIN, port_open, kill_port

# Каждое окно: профиль, порт, вкладки, что сделать руками.
WINDOWS = [
    {
        "profile": "~/chrome-debug-shops", "port": 9230,
        "tabs": ["https://online.globus.ru/", "https://www.perekrestok.ru/",
                 "https://5ka.ru/", "https://samokat.ru/", "https://lavka.yandex.ru/"],
        "todo": "пройди капчи, выбери адрес доставки Москва во всех вкладках",
    },
    {
        "profile": "~/chrome-debug-okey", "port": 9222,
        "tabs": ["https://www.okeydostavka.ru/", "https://lenta.com/"],
        "todo": "Окей — пройди проверку; Лента — адрес доставки Петровка 28",
    },
    {
        "profile": "~/chrome-debug-lenta-giper1", "port": 9226,
        "tabs": ["https://lenta.com/"],
        "todo": "Лента Гипер+Супер — просто пройди Qrator (адреса переключит сам)",
    },
    {
        "profile": "~/chrome-debug-globus1", "port": 9231,
        "tabs": ["https://online.globus.ru/"],
        "todo": "Глобус — САМОВЫВОЗ: ул. Широкая, 2А",
    },
    {
        "profile": "~/chrome-debug-globus2", "port": 9232,
        "tabs": ["https://online.globus.ru/"],
        "todo": "Глобус — САМОВЫВОЗ: ш. Новоухтомское, 2А",
    },
]


def launch(win, force):
    prof, port, tabs = win["profile"], win["port"], win["tabs"]
    if port_open(port):
        if not force:
            print(f"  порт {port} уже открыт — пропускаю ({win['todo']})")
            return False
        kill_port(port)
        time.sleep(1)
    subprocess.Popen(
        [CHROME_BIN, f"--remote-debugging-port={port}",
         f"--user-data-dir={os.path.expanduser(prof)}", *tabs],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def main():
    force = "--force" in sys.argv
    print("=" * 58)
    print("  ПРОГРЕВ ОКОН CHROME (VPN должен быть ВЫКЛ)")
    print("=" * 58)
    opened = 0
    for win in WINDOWS:
        if launch(win, force):
            opened += 1
            print(f"  ✓ порт {win['port']}: {win['todo']}")
    if opened:
        # ждём, пока порты поднимутся
        time.sleep(4)
    print("\n" + "-" * 58)
    print(f"  Открыто окон: {opened}. Пройди во всех вкладках то, что указано,")
    print("  дождись товаров, затем запусти сбор:")
    print("      python3 update_all.py")
    print("-" * 58)


if __name__ == "__main__":
    main()
