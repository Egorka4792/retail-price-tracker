#!/usr/bin/env python3
"""
Проверочный итог сбора за день: сколько позиций записалось по каждому
магазину и бренду, где 0, где шаг упал с ошибкой, и разбивка по категориям.

Используется в конце update_all.py (передаёт словарь ошибок шагов),
но можно запускать и отдельно для последней даты:

    python3 run_summary.py
"""
import os
import sqlite3

import db

# Канонический список магазинов (в порядке сбора) — чтобы видеть нули.
CANON_STORES = [
    "Магнит Доставка", "Магнит у дома", "Магнит Гипер", "Ашан", "Окей",
    "Лента Гипер", "Лента Супер", "Лента Доставка", "СПАР", "Глобус",
    "Перекрёсток", "Пятёрочка", "Самокат", "Яндекс Лавка",
]

# Какой шаг update_all отвечает за какие магазины (для пометки «ошибка шага»).
STEP_STORES = {
    "Магнит + Ашан": ["Магнит Доставка", "Магнит у дома", "Магнит Гипер", "Ашан"],
    "Окей":          ["Окей"],
    "Лента Доставка": ["Лента Доставка"],
    "Лента Гипер":   ["Лента Гипер"],
    "Лента Супер":   ["Лента Супер"],
    "СПАР":          ["СПАР"],
    "Глобус":        ["Глобус"],
    "Перекрёсток":   ["Перекрёсток"],
    "Пятёрочка":     ["Пятёрочка"],
    "Самокат":       ["Самокат"],
    "Яндекс Лавка":  ["Яндекс Лавка"],
}
# Окей собирает только Кнорр — для остальных брендов его 0 это норма.
KNORR_ONLY = {"Окей"}

# Известные «нормальные нули»: магазин просто не продаёт этот бренд.
# Показываем «·» вместо «0», чтобы не выглядело как сбой.
NO_BRAND = {
    "Перекрёсток": {"Кнорр"},
    "Пятёрочка":   {"Кнорр"},
}


def _store_step(store):
    for step, stores in STEP_STORES.items():
        if store in stores:
            return step
    return None


def _brand_counts(brand, date):
    """{store: count} и {category: count} за дату для бренда (или пусто)."""
    info = db.BRANDS[brand]
    if not os.path.exists(info["file"]):
        return {}, {}
    db.set_brand(brand)
    conn = sqlite3.connect(info["file"])
    rows = conn.execute(
        "SELECT store, name FROM prices WHERE date=?", (date,)
    ).fetchall()
    conn.close()
    by_store, by_cat = {}, {}
    for store, name in rows:
        by_store[store] = by_store.get(store, 0) + 1
        c = db.categorize(name)
        by_cat[c] = by_cat.get(c, 0) + 1
    return by_store, by_cat


def summary(errors=None, date=None):
    errors = errors or {}
    date = date or db.today_msk()
    brands = list(db.BRANDS.keys())

    counts = {b: _brand_counts(b, date) for b in brands}      # b -> (by_store, by_cat)

    print("\n" + "=" * 60)
    print(f"  ПРОВЕРОЧНЫЙ ИТОГ за {date}")
    print("=" * 60)

    # -- статус шагов --
    ok = [s for s in STEP_STORES if s not in errors]
    print(f"\nШаги: {len(ok)} ок, {len(errors)} с ошибкой")
    for step, msg in errors.items():
        print(f"   ✗ {step}: {msg}")

    # -- таблица магазины × бренды --
    print("\nЗаписано позиций (магазин × бренд):")
    head = f"  {'Магазин':<17}" + "".join(f"{b[:11]:>12}" for b in brands)
    print(head)
    print("  " + "-" * (len(head) - 2))
    for store in CANON_STORES:
        step = _store_step(store)
        errored = step in errors
        cells = []
        for b in brands:
            by_store = counts[b][0]
            n = by_store.get(store, 0)
            if errored:
                cell = "ERR"
            elif n == 0:
                norm_empty = (store in KNORR_ONLY and b != "Кнорр") \
                             or b in NO_BRAND.get(store, ())
                cell = "·" if norm_empty else "0"
            else:
                cell = str(n)
            cells.append(f"{cell:>12}")
        print(f"  {store:<17}" + "".join(cells))
    print("\n  Легенда: 0 — магазин отработал, но товаров бренда нет; "
          "· — норм. пусто (бренда там и не бывает); ERR — шаг упал.")

    # -- подозрительно пустые: 0 по ВСЕМ брендам, но шаг не упал --
    suspicious = []
    for store in CANON_STORES:
        if store in KNORR_ONLY:
            continue
        step = _store_step(store)
        if step in errors:
            continue                       # уже видно как ERR
        total = sum(counts[b][0].get(store, 0) for b in brands)
        if total == 0:
            suspicious.append(store)
    if suspicious:
        print("\n  ⚠ ПОДОЗРИТЕЛЬНО ПУСТО (0 по всем брендам — проверь окно/анти-бот):")
        print("     " + ", ".join(suspicious))

    # -- итоги и категории по брендам --
    print("\nПо брендам (всего за день + категории):")
    for b in brands:
        by_store, by_cat = counts[b]
        total = sum(by_store.values())
        stores_n = len([s for s in by_store if by_store[s]])
        cats = ", ".join(f"{c} {n}" for c, n in sorted(by_cat.items(), key=lambda x: -x[1]))
        print(f"   {b}: {total} позиций в {stores_n} магазинах")
        print(f"      {cats or '—'}")

    print("=" * 60)


if __name__ == "__main__":
    summary()
