#!/usr/bin/env python3
"""
Финальная чистка базы Heinz (prices_heinz.db) по актуальному правилу
db._heinz_keep: несладкие соусы 200 г + майонез 300 г + классический кетчуп.
Убирает вкусовые кетчупы, саше 25 / фасовку 800, десертные соусы, не-продукты.

    python3 clean_heinz.py          # предпросмотр (ничего не удаляет)
    python3 clean_heinz.py --apply  # удалить лишнее из базы (по всем датам)

Чистит и таблицу baseline. Затем можно синхронизировать базу на сервер.
"""
import sqlite3
import sys

import db

DB_FILE = "prices_heinz.db"


def main():
    apply = "--apply" in sys.argv
    db.set_brand("Heinz")

    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT id, date, store, name FROM prices").fetchall()

    keep_ids, drop_rows = [], []
    for r in rows:
        (keep_ids if db.keep_product(r["name"]) else drop_rows).append(r)

    drop_names = sorted({r["name"] for r in drop_rows})
    print("=" * 60)
    print(f"  ЧИСТКА Heinz — всего строк: {len(rows)}")
    print(f"  оставляем: {len(keep_ids)}   удаляем: {len(drop_rows)}")
    print("=" * 60)
    print(f"\nУникальных названий на удаление: {len(drop_names)}")
    for n in drop_names:
        print("   -", n)

    # baseline тоже подчистим (иначе «пропавшие» товары засорят сравнение)
    base = conn.execute("SELECT rowid, name FROM baseline").fetchall()
    base_drop = [b["rowid"] for b in base if not db.keep_product(b["name"])]

    if not apply:
        print(f"\n(Предпросмотр. Строк prices к удалению: {len(drop_rows)}, "
              f"baseline: {len(base_drop)}.)")
        print("Запусти с --apply, чтобы применить.")
        return

    drop_ids = [r["id"] for r in drop_rows]
    conn.executemany("DELETE FROM prices WHERE id=?", [(i,) for i in drop_ids])
    conn.executemany("DELETE FROM baseline WHERE rowid=?", [(i,) for i in base_drop])
    conn.commit()
    left = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    print(f"\nГотово. Удалено {len(drop_ids)} строк prices + {len(base_drop)} baseline. "
          f"Осталось {left} строк.")
    conn.close()


if __name__ == "__main__":
    main()
