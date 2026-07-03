#!/usr/bin/env python3
"""
Сброс истории цен: удаляет все дни СТРОГО ДО сегодня во всех базах брендов,
чтобы сегодняшний полноценный парсинг стал «днём 1». Чистит и baseline
(сравнивать не с чем — первый день).

    python3 reset_history.py          # предпросмотр
    python3 reset_history.py --apply  # применить

После — синхронизируйте базы на сервер (sync_to_server.sh).
"""
import os
import sqlite3
import sys

import db


def main():
    apply = "--apply" in sys.argv
    today = db.today_msk()
    print(f"Сегодня (МСК): {today} — станет первым днём.\n")

    for brand, info in db.BRANDS.items():
        f = info["file"]
        if not os.path.exists(f):
            print(f"{brand:12} — базы нет, пропускаю")
            continue
        conn = sqlite3.connect(f)
        old = conn.execute(
            "SELECT date, COUNT(*) FROM prices WHERE date < ? GROUP BY date ORDER BY date",
            (today,)).fetchall()
        old_rows = sum(n for _, n in old)
        today_rows = conn.execute(
            "SELECT COUNT(*) FROM prices WHERE date = ?", (today,)).fetchone()[0]
        base = conn.execute("SELECT COUNT(*) FROM baseline").fetchone()[0]
        print(f"{brand:12} {f}")
        print(f"    удалить старых дней: {[d for d, _ in old]} → строк {old_rows}")
        print(f"    baseline к очистке: {base};  останется за сегодня: {today_rows}")
        if apply:
            conn.execute("DELETE FROM prices WHERE date < ?", (today,))
            conn.execute("DELETE FROM baseline")
            conn.commit()
            left = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
            print(f"    ✓ применено. В базе осталось {left} строк (только сегодня).")
        conn.close()

    if not apply:
        print("\n(Предпросмотр. Запусти с --apply, чтобы сбросить историю.)")


if __name__ == "__main__":
    main()
