#!/usr/bin/env python3
"""
Обновить ВСЕ магазины одной командой:

    python3 update_all.py            # параллельно (быстро)
    python3 update_all.py --serial   # по-старому, строго по очереди

Магазины, не делящие один debug-Chrome, собираются ПАРАЛЛЕЛЬНО —
каждая группа в своём процессе (глобальный бренд db._BRAND не пересекается):

  Группа 1: Магнит (×3) + Ашан    — авто (Playwright, своё окно)
  Группа 2: Окей → Лента Доставка — общий debug-Chrome 9222, последовательно
  Группа 3: Лента Супер           — свои профили (порты 9223/9224/9225)
  Группа 4: Лента Гипер           — адреса гиперов (порты 9226/9227/9228)
  Группа 5: СПАР                  — публичный API (без браузера)
  Группа 6: Глобус                — 2 гипера, самовывоз (порты 9231/9232)
  Группа 7: Перекрёсток → Пятёрочка → Самокат → Лавка
                                  — общий shops-Chrome 9230, последовательно

Внутри группы шаги идут по очереди (общий порт/профиль), группы — одновременно.
Вывод каждого шага печатается с префиксом [Магазин].

Всё пишется в базы брендов (prices*.db) за сегодня и заливается на сервер.
После — откройте сайт (адрес задаётся в config_local.py).
"""

try:
    from config_local import SITE_URL
except ImportError:
    SITE_URL = "http://localhost:5050"  # запасной локальный адрес

import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import run_summary

HERE = os.path.dirname(os.path.abspath(__file__))

# Группы: внутри — последовательно (общий Chrome), между собой — параллельно.
# Имена шагов совпадают с run_summary.STEP_STORES (для проверочного итога).
GROUPS = [
    [("Магнит + Ашан", "scrape_to_db.py")],
    [("Окей", "okey_parser.py"),
     ("Лента Доставка", "lenta_dostavka_parser.py")],
    [("Лента Супер", "lenta_multi.py")],
    [("Лента Гипер", "lenta_giper_multi.py")],
    [("СПАР", "spar_parser.py")],
    [("Глобус", "globus_multi.py")],
    [("Перекрёсток", "perekrestok_parser.py"),
     ("Пятёрочка", "pyaterochka_parser.py"),
     ("Самокат", "samokat_parser.py"),
     ("Яндекс Лавка", "lavka_parser.py")],
]

_print_lock = threading.Lock()   # чтобы строки разных групп не смешивались


def _run_step(step, script, errors):
    """Запускает шаг отдельным процессом, печатает вывод с префиксом [шаг].
    Ненулевой код выхода → шаг помечается ошибкой (для итога run_summary)."""
    with _print_lock:
        print(f"\n##### {step}: старт #####")
    tail = []   # последние строки вывода — текст ошибки для итога
    try:
        proc = subprocess.Popen(
            [sys.executable, "-u", os.path.join(HERE, script)],
            cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
        )
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                tail.append(line)
                tail[:-3] = []      # держим только 3 последние строки
            with _print_lock:
                print(f"[{step}] {line}")
        code = proc.wait()
        if code != 0:
            errors[step] = tail[-1] if tail else f"код выхода {code}"
    except Exception as e:
        errors[step] = str(e)
        with _print_lock:
            print(f"[{step}] Ошибка запуска: {e}")


def _run_group(group, errors):
    for step, script in group:
        _run_step(step, script, errors)


def main():
    serial = "--serial" in sys.argv
    print("=" * 55)
    print("  ОБНОВЛЕНИЕ ВСЕХ МАГАЗИНОВ"
          + (" (по очереди)" if serial else " (параллельно)"))
    print("=" * 55)

    # -- Бэкап баз ДО сбора: сохраняем вчерашнее целое состояние ----
    try:
        import backup_dbs
        backup_dbs.backup_all()
    except Exception as e:
        print(f"   Бэкап не удался (сбор продолжаю): {e}")

    errors = {}   # шаг -> текст ошибки (для проверочного итога в конце)

    if serial:
        for group in GROUPS:
            _run_group(group, errors)
    else:
        with ThreadPoolExecutor(max_workers=len(GROUPS)) as ex:
            futures = [ex.submit(_run_group, g, errors) for g in GROUPS]
            for f in futures:
                f.result()

    # -- Проверочный итог: что записалось, где 0, где ошибка -----
    try:
        run_summary.summary(errors)
    except Exception as e:
        print(f"   Не удалось построить итог: {e}")

    # -- Отправка базы на сервер (если настроено) -------------
    sync = os.path.join(HERE, "sync_to_server.sh")
    if os.path.exists(sync):
        with open(sync) as f:
            configured = "ВАШ_IP_СЕРВЕРА" not in f.read()
        if configured:
            print("\n##### Синхронизация с сервером #####")
            try:
                subprocess.run(["bash", sync], check=False)
            except Exception as e:
                print(f"   Синхронизация не удалась: {e}")

    print("\n" + "=" * 55)
    print(f" Готово. Проверяйте наш сайт: {SITE_URL}")
    print("=" * 55)


if __name__ == "__main__":
    main()
