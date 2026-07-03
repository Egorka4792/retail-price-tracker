#!/usr/bin/env python3
"""
Автобэкап баз брендов (prices*.db) в backups/ с датой в имени.

Вызывается автоматически В НАЧАЛЕ update_all.py и run_daily.sh —
снимок делается ДО сбора, чтобы сохранить вчерашнее целое состояние
на случай, если сегодняшний сбор что-то испортит.

Можно запускать и вручную:
    python3 backup_dbs.py

Хранение: KEEP_DAYS дней, старые копии удаляются сами.
Восстановление: скопировать нужный файл из backups/ обратно
(например: cp backups/prices_20260702.db prices.db).
"""
import glob
import os
import re
import sqlite3
import time
from datetime import datetime

BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
BACKUP_DIR = os.path.join(BASE_DIR, "backups")
KEEP_DAYS  = 30

# Удаляем только СВОИ файлы вида prices*_YYYYMMDD.db —
# ручные бэкапы с другим именем не трогаем.
_OWN_BACKUP = re.compile(r"_\d{8}\.db$")


def backup_all():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d")
    made = []
    for src in sorted(glob.glob(os.path.join(BASE_DIR, "prices*.db"))):
        name = os.path.splitext(os.path.basename(src))[0]
        dst = os.path.join(BACKUP_DIR, f"{name}_{stamp}.db")
        # sqlite backup API — корректная копия даже при открытой базе
        s = sqlite3.connect(src)
        d = sqlite3.connect(dst)
        try:
            s.backup(d)
        finally:
            d.close()
            s.close()
        made.append(os.path.basename(dst))
    # повторный запуск в тот же день перезаписывает снапшот дня — это ок

    # -- чистка старых копий --
    cutoff = time.time() - KEEP_DAYS * 86400
    removed = 0
    for f in glob.glob(os.path.join(BACKUP_DIR, "prices*.db")):
        if _OWN_BACKUP.search(f) and os.path.getmtime(f) < cutoff:
            os.remove(f)
            removed += 1

    print(f"  Бэкап баз: {len(made)} шт. в backups/ ({', '.join(made)})"
          + (f"; удалено старых: {removed}" if removed else ""))


if __name__ == "__main__":
    backup_all()
