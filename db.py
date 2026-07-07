#!/usr/bin/env python3
"""
База данных цен (SQLite). Хранит полную историю по дням.
Используется и сборщиком, и сайтом.
"""

import os
import re
import sqlite3
from datetime import datetime, timezone, timedelta

# Абсолютный путь — базы всегда рядом с этим файлом.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MSK = timezone(timedelta(hours=3))  # Москва

# Латинские буквы-двойники → кириллица (магазины пишут «Cоус» с латинской C и т.п.).
# Применяем ПОСЛЕ lower() — только строчные визуальные двойники, чтобы не задеть
# латинские бренд-слова (heinz/hellmann сохраняются целиком и одинаково).
_LATIN2CYR = str.maketrans({
    "a": "а", "c": "с", "e": "е", "o": "о", "p": "р",
    "x": "х", "y": "у", "k": "к", "m": "м", "t": "т",
})


def _deglyph(s):
    """Убирает латинские буквы-двойники в кириллических словах (для сравнения)."""
    return s.translate(_LATIN2CYR)


def _weight(name):
    """Вес/объём из названия: '200г' или '200мл' → 200 (магазины пишут по-разному)."""
    m = re.search(r"(\d+)\s*(?:г|мл)\b", (name or "").lower())
    return int(m.group(1)) if m else None


# Вкусовые/не-классические варианты кетчупа Heinz (только для ветки «кетчуп»).
# Pikador — отдельная линейка, по решению не берём.
_KETCHUP_VARIANTS = ["итальянск", "барбекю", "чили", "остр", "чеснок",
                     "карри", "пикант", "горчич", "горчиц", "сладк",
                     "гриль", "шашлык", "мексикан", "аргентин",
                     "маринован", "огурч", "пиклс", "стейк",
                     "pikador", "пикадор"]

# Не-продукты, которые лишь упоминают соус/кетчуп Heinz в названии
# (готовые блюда, мясо и т.п. — не наш товар).
_HEINZ_NONFOOD = ["снек", "горошек", "горошка", "кукуруз", "фунчоз",
                  "чипс", "фасол", "боб ", "шашлык", "черкизово",
                  "колбас", "сосиск", "пельмен", "котлет", "наггетс"]

# Десертные соусы Heinz — 200 г, но с кетчупом/майонезом не сравнимы.
_SAUCE_DROP = ["шоколад", "тоффи", "карамел", "десертн"]


def _heinz_keep(name):
    """Heinz: несладкие соусы 200 г + майонез 300 г + классический кетчуп.
    Вес читаем и в «г», и в «мл»; не-продукты и десертные соусы отсекаем."""
    n = (name or "").lower()
    if any(x in n for x in _HEINZ_NONFOOD):
        return False
    if re.search(r"\d\s*кг", n):        # килограммовая фасовка — это не соус/кетчуп
        return False
    w = _weight(name)
    if "майонез" in n:
        return w == 300 or w is None
    if "кетчуп" in n:
        if any(v in n for v in _KETCHUP_VARIANTS):
            return False        # вкусовой (острый/барбекю/итальянский/с горчицей и т.п.)
        if w in (25, 800):
            return False        # мелкое саше 25 и большая фасовка 800
        return True             # классический томатный (в т.ч. без слова в названии)
    if "соус" in n:
        if any(x in n for x in _SAUCE_DROP):
            return False        # десертный (шоколад/тоффи/карамель)
        if w == 25:
            return False        # саше
        return w == 200 or w is None
    return False


# Бренды: база + ключевые слова фильтра + поисковый запрос + (опц.) правило отбора.
BRANDS = {
    "Кнорр":      {"file": "prices.db",           "keywords": ["кнорр", "knorr"],                          "query": "Кнорр"},
    "Hellmann's": {"file": "prices_hellmanns.db", "keywords": ["hellmann", "хеллманн", "хелманн", "хэлманн", "хелльман"], "query": "хеллманнс"},
    # Фильтр Heinz включён: несладкие соусы 200 г + майонез 300 г + классический кетчуп.
    "Heinz":      {"file": "prices_heinz.db",     "keywords": ["heinz", "хайнц", "хейнц"],                 "query": "heinz", "rule": _heinz_keep},
    # Магги — кулинарный бренд (бульоны/приправы/на второе), берём все товары.
    "Магги":      {"file": "prices_maggi.db",     "keywords": ["магги", "maggi", "магг"],                  "query": "магги"},
}
_BRAND = "Кнорр"          # активный бренд: задаёт базу, фильтр и категории


def set_brand(brand):
    """Переключить активный бренд (для сбора и для запросов сайта).
    Невалидный бренд → сброс на дефолт «Кнорр», а НЕ наследование бренда
    предыдущего запроса (иначе глобальный _BRAND «протекает» между запросами)."""
    global _BRAND
    _BRAND = brand if brand in BRANDS else "Кнорр"
    return _BRAND


def current_brand():
    return _BRAND


def _db_file():
    return os.path.join(BASE_DIR, BRANDS[_BRAND]["file"])


# Совместимость со старым кодом, который ссылается на DB_FILE (база Кнорра).
DB_FILE = os.path.join(BASE_DIR, "prices.db")


def today_msk():
    """Сегодняшняя дата по Москве в формате YYYY-MM-DD."""
    return datetime.now(MSK).strftime("%Y-%m-%d")


def get_conn():
    # timeout=30 — при параллельном сборе (update_all) две группы могут писать
    # одновременно; ждём снятия блокировки вместо ошибки "database is locked".
    conn = sqlite3.connect(_db_file(), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def categorize(name):
    """Категория товара по названию — сравнивать цены можно только внутри неё."""
    n = _deglyph(name.lower())
    if _BRAND in ("Hellmann's", "Heinz"):
        # Соусные бренды
        if "майонез" in n:                  return "Майонез"
        if "кетчуп" in n:                   return "Кетчуп"
        if "горчиц" in n:                   return "Горчица"
        if "фасол" in n or "боб" in n:      return "Фасоль/бобы"
        if "соус" in n:                     return "Соус"
        return "Прочее"
    # Кулинарные бренды (Кнорр, Магги): супы / бульоны / приправы / на второе
    if "лапша" in n or "лапшу" in n:                return "Лапша"
    if "чашка супа" in n or "заварной" in n:        return "Чашка супа"
    if "крем-суп" in n or "крем суп" in n:          return "Крем-суп"
    if "суп-пюре" in n or "суп пюре" in n:          return "Суп-пюре"
    if "основа для супа" in n:                      return "Основа для супа"
    if "на второе" in n:                            return "Смесь на второе"
    if "бульон" in n or "кубик" in n:
        # Магги: бульоны/кубики не отслеживаем — в «Прочее». Кнорр — как есть.
        return "Прочее" if _BRAND == "Магги" else "Бульон"
    if "заправка" in n and _BRAND == "Магги":       return "Прочее"   # заправки не отслеживаем
    # «приправа», «смесь …», «делик» — приправы/смеси для блюд (после «на второе»/бульон/заправка).
    if "приправа" in n or "делик" in n or "смесь" in n: return "Приправа"
    if "попкорн" in n:                              return "Попкорн (не Кнорр)"
    if n.lstrip().startswith("суп"):                return "Чашка супа"   # голый «Суп Кнорр X»
    return "Прочее"


# Порядок категорий в выгрузке (и потенциально на сайте), по типу бренда.
CATEGORY_ORDER = {
    # Кулинарные (Кнорр, Магги): сначала супы, затем «на второе»/бульоны, потом специи.
    "culinary": ["Чашка супа", "Крем-суп", "Суп-пюре", "Основа для супа",
                 "Смесь на второе", "Бульон", "Лапша", "Приправа",
                 "Попкорн (не Кнорр)", "Прочее"],
    # Соусные (Hellmann's, Heinz): сначала кетчуп/майонез/горчица (не соус), затем соусы.
    "sauce":    ["Кетчуп", "Майонез", "Горчица", "Соус", "Фасоль/бобы", "Прочее"],
}


def category_rank(category):
    """Индекс категории в порядке для АКТИВНОГО бренда (для сортировки строк)."""
    order = CATEGORY_ORDER["sauce"] if _BRAND in ("Hellmann's", "Heinz") \
            else CATEGORY_ORDER["culinary"]
    return order.index(category) if category in order else len(order)


def init_db():
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS prices (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                date           TEXT NOT NULL,
                store          TEXT NOT NULL,
                name           TEXT NOT NULL,
                price_discount REAL,
                price_regular  REAL,
                UNIQUE(date, store, name)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_date_store ON prices(date, store)")
        # baseline — состояние каждого магазина на ПРЕДЫДУЩЕМ сборе
        # (для сравнения «что изменилось с прошлого обновления»)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS baseline (
                store          TEXT NOT NULL,
                name           TEXT NOT NULL,
                price_discount REAL,
                price_regular  REAL,
                UNIQUE(store, name)
            )
        """)
        # store_breakdown — цена товара в КАЖДОМ физическом магазине сети
        # (напр. по 46 «Магнит у дома» или 11 гиперам Ленты). На дашборд идёт
        # минимум (таблица prices), а тут храним разбивку — для разворота на сайте.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS store_breakdown (
                date           TEXT NOT NULL,
                parent         TEXT NOT NULL,   -- сеть-группа: «Магнит у дома»
                sub            TEXT NOT NULL,   -- физ-магазин: «Дубнинская, 32»
                name           TEXT NOT NULL,
                price_discount REAL,
                price_regular  REAL,
                UNIQUE(date, parent, sub, name)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_bd ON store_breakdown(date, parent)")


def is_brand(name):
    """Товар активного бренда (поиск магазинов подмешивает похожее)."""
    n = (name or "").lower()
    return any(k in n for k in BRANDS[_BRAND]["keywords"])


# Ручные исключения по бренду — конкретные позиции, которые не отслеживаем.
# Ключи-подстроки проверяются по названию (ё→е). Расширяется по решению пользователя.
BRAND_EXCLUDE = {
    "Магги": ["звездочк"],   # «Суп Магги Звёздочки» — не отслеживаем
}


def keep_product(name):
    """Брать ли товар: бренд совпал, не в исключениях И прошёл правило бренда (если есть)."""
    if not is_brand(name):
        return False
    n = (name or "").lower().replace("ё", "е")
    if any(kw in n for kw in BRAND_EXCLUDE.get(_BRAND, ())):
        return False
    rule = BRANDS[_BRAND].get("rule")
    return rule(name) if rule else True


def ensure_db():
    """
    Гарантирует таблицы, но НЕ пишет, если база уже есть.
    На сервере база приходит с Мака → init_db (запись) не вызывается,
    и сайт работает только на чтение под ограниченным пользователем.
    """
    if not os.path.exists(_db_file()):
        init_db()


def _to_float(val):
    if val is None or val == "":
        return None
    try:
        return float(str(val).replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


def save_results(results, date=None):
    """
    Сохраняет результаты сбора в базу.
    results — dict {store: [{Название, Цена со скидкой, Цена без скидки}]}.
    Повторный запуск за тот же день перезаписывает данные этого дня.
    """
    date = date or today_msk()
    init_db()
    with get_conn() as conn:
        for store in results:
            # baseline = «прошлый сбор» = последний день СТРОГО ДО сегодня.
            # Важно брать date < сегодня, а не MAX(date): иначе повторный запуск
            # за тот же день затирал бы baseline своими же утренними данными,
            # и сравнение «вчера→сегодня» (цены и появилось/пропало) терялось.
            latest = conn.execute(
                "SELECT MAX(date) FROM prices WHERE store = ? AND date < ?",
                (store, date),
            ).fetchone()[0]
            conn.execute("DELETE FROM baseline WHERE store = ?", (store,))
            if latest:
                conn.execute(
                    """INSERT OR REPLACE INTO baseline (store, name, price_discount, price_regular)
                       SELECT store, name, price_discount, price_regular
                       FROM prices WHERE store = ? AND date = ?""",
                    (store, latest),
                )
            # Перезаписываем данные магазина за сегодня
            conn.execute("DELETE FROM prices WHERE date = ? AND store = ?", (date, store))
        for store, products in results.items():
            for p in products:
                if not keep_product(p.get("Название", "")):
                    continue  # бренд + правило отбора (граммовка/тип)
                conn.execute(
                    """INSERT OR REPLACE INTO prices
                       (date, store, name, price_discount, price_regular)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        date,
                        store,
                        p["Название"].strip(),
                        _to_float(p.get("Цена со скидкой")),
                        _to_float(p.get("Цена без скидки")),
                    ),
                )
    return date


def save_breakdown(parent, sub_products, date=None):
    """
    Сохраняет разбивку сети по физическим магазинам.
    parent — сеть-группа («Магнит у дома»), sub_products — dict
    {sub_label: [{Название, Цена со скидкой, Цена без скидки}]}.
    Перезаписывает разбивку этого parent за date. Фильтр бренда — как в prices.
    """
    date = date or today_msk()
    init_db()
    with get_conn() as conn:
        conn.execute("DELETE FROM store_breakdown WHERE date=? AND parent=?", (date, parent))
        for sub, products in sub_products.items():
            for p in products:
                nm = p.get("Название", "")
                if not keep_product(nm):
                    continue
                conn.execute(
                    """INSERT OR REPLACE INTO store_breakdown
                       (date, parent, sub, name, price_discount, price_regular)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (date, parent, sub, nm.strip(),
                     _to_float(p.get("Цена со скидкой")),
                     _to_float(p.get("Цена без скидки"))),
                )
    return date


def get_breakdown(date, parent, name):
    """
    Для товара (по нормализованному ключу) — цена в каждом физ-магазине сети
    parent за дату. Возвращает список {sub, price, regular}, дешёвые сверху.
    Если у магазина несколько вариантов товара — берём минимальную цену.
    """
    target = _norm_key(name)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT sub, name, price_discount, price_regular FROM store_breakdown WHERE date=? AND parent=?",
            (date, parent)).fetchall()
    by_sub = {}
    for r in rows:
        if _norm_key(r["name"]) != target:
            continue
        p = r["price_discount"]
        if p is None:
            continue
        cur = by_sub.get(r["sub"])
        if cur is None or p < cur["price"]:
            by_sub[r["sub"]] = {"sub": r["sub"], "price": p, "regular": r["price_regular"]}
    out = sorted(by_sub.values(), key=lambda x: x["price"])
    return out


def breakdown_parents(date):
    """Список сетей, у которых есть разбивка за дату (чтобы фронт знал, что разворачивать)."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT parent FROM store_breakdown WHERE date=?", (date,)).fetchall()
    return [r["parent"] for r in rows]


def get_all_dates():
    """Список всех дат в базе, новые сверху."""
    with get_conn() as conn:
        rows = conn.execute("SELECT DISTINCT date FROM prices ORDER BY date DESC").fetchall()
    return [r["date"] for r in rows]


def get_stores(date=None):
    """Список магазинов (за дату или вообще)."""
    with get_conn() as conn:
        if date:
            rows = conn.execute(
                "SELECT DISTINCT store FROM prices WHERE date = ? ORDER BY store", (date,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT DISTINCT store FROM prices ORDER BY store").fetchall()
    return [r["store"] for r in rows]


def get_prev_date(date):
    """Предыдущая дата с данными до указанной."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT MAX(date) AS d FROM prices WHERE date < ?", (date,)
        ).fetchone()
    return row["d"] if row and row["d"] else None


def get_rows_with_change(date, store=None):
    """
    Возвращает товары за дату с ценой и изменением.
    Для последней даты сравнение идёт с ПРОШЛЫМ СБОРОМ (таблица baseline),
    для старых дат — с предыдущим календарным днём.
    Каждая строка: store, name, price_discount, price_regular,
      prev_discount, change, direction ('up'/'down'/'same'/'new').
    """
    all_dates = get_all_dates()
    latest = all_dates[0] if all_dates else None
    use_baseline = (date == latest)

    with get_conn() as conn:
        params = [date]
        sql = """SELECT store, name, price_discount, price_regular
                 FROM prices WHERE date = ?"""
        if store and store != "Все":
            sql += " AND store = ?"
            params.append(store)
        sql += " ORDER BY store, name"
        cur_rows = conn.execute(sql, params).fetchall()

        prev_map = {}
        if use_baseline:
            base_rows = conn.execute(
                "SELECT store, name, price_discount FROM baseline"
            ).fetchall()
            for r in base_rows:
                prev_map[(r["store"], r["name"])] = r["price_discount"]
            prev = "прошлым сбором" if base_rows else None
        else:
            prev = get_prev_date(date)
            if prev:
                prev_rows = conn.execute(
                    "SELECT store, name, price_discount FROM prices WHERE date = ?", (prev,)
                ).fetchall()
                for r in prev_rows:
                    prev_map[(r["store"], r["name"])] = r["price_discount"]

    out = []
    for r in cur_rows:
        cur_price = r["price_discount"]
        prev_price = prev_map.get((r["store"], r["name"]))
        direction, change = "same", None
        if prev_price is None:
            direction = "new"
        elif cur_price is None:
            direction = "same"
        elif cur_price > prev_price:
            direction, change = "up", round(cur_price - prev_price, 2)
        elif cur_price < prev_price:
            direction, change = "down", round(cur_price - prev_price, 2)
        pct = None
        if change is not None and prev_price:
            pct = round((cur_price - prev_price) / prev_price * 100, 1)
        out.append({
            "store": r["store"],
            "name": r["name"],
            "category": categorize(r["name"]),
            "price_discount": cur_price,
            "price_regular": r["price_regular"],
            "prev_discount": prev_price,
            "direction": direction,
            "change": change,
            "pct": pct,
        })
    return out, prev


def get_categories(date):
    """Список категорий за дату."""
    with get_conn() as conn:
        rows = conn.execute("SELECT name FROM prices WHERE date=?", (date,)).fetchall()
    cats = sorted({categorize(r["name"]) for r in rows})
    return cats


def get_category_bar(date, category="Все"):
    """
    Данные для бар-чарта.
    Если категория выбрана — средняя цена этой категории ПО МАГАЗИНАМ (сравнимо).
    Если «Все» — средняя цена ПО КАТЕГОРИЯМ (тоже осмысленно, без смешения).
    """
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT store, name, price_discount FROM prices WHERE date=? AND price_discount IS NOT NULL",
            (date,),
        ).fetchall()
    groups = {}  # label -> [prices]
    for r in rows:
        cat = categorize(r["name"])
        if category and category != "Все":
            if cat != category:
                continue
            key = r["store"]            # внутри категории — по магазинам
        else:
            key = cat                   # общий вид — по категориям
        groups.setdefault(key, []).append(r["price_discount"])
    data = [{"label": k, "avg": round(sum(v) / len(v), 2), "count": len(v)}
            for k, v in groups.items()]
    data.sort(key=lambda x: x["avg"])
    title = (f"Средняя цена «{category}» по магазинам" if category and category != "Все"
             else "Средняя цена по категориям")
    return {"data": data, "title": title}


_KEY_DROP = {
    # бренд / тип / служебные
    "кнорр", "knorr", "суп", "супа", "заварной", "быстрорастворимый", "смесь",
    "на", "второе", "приправа", "основа", "для", "крем", "пюре", "чашка",
    "по", "со", "из", "и", "в", "г", "гр", "грамм", "готовый", "приготовления",
    "быстрого", "без", "варки", "горячая", "горячей", "кружка", "кружке",
    # стилевые/гарнирные слова — варьируются между магазинами, товар не различают
    "французски", "домашнему", "деревенски", "вьетнамски", "азиатски", "корейски",
    "хрустящей", "корочке", "сухариками", "сухарики", "сухар", "сухарями",
    "сухарях", "гренки", "гренками", "гренка",
    # NB: «лапшой» НЕ дропаем — у «Чашка супа» лапша отличает товар от сухариков.
    # упаковка / маркетинг / описание — товар не различают (общее для всех брендов)
    "дой", "пак", "деликатесный", "основе", "растительных", "масел", "масле",
    "хайнц", "хейнц", "пакетом", "пакет", "запекания", "запекани",
    # слова-обёртки блюд «На второе» (Магги/Кнорр) — не различают блюдо
    "сухая", "сухой", "приправ", "листы", "листах", "жарки", "бумаге",
    "нежное", "нежной", "нежного", "нежная", "филе", "сочная", "сочной",
    "сочный", "сочные", "сочных", "сочного", "румяной", "румяная", "румяного",
    "приготовление", "шефа", "шеф",
}


# Пословный дроп, специфичный для бренда (дополняет общий _KEY_DROP).
# Заведён потому, что одно и то же слово у разных брендов значит разное:
# у Heinz «томатный» различает товар (оставляем), у Hellmann's — нет.
_KEY_DROP_BRAND = {
    "Heinz":      {"острый", "соевый", "стейк", "стейка"},
    "Hellmann's": {"томатный"},
}


# Каноничная граммовка по бренду+категории — когда магазин (Лавка и т.п.) не
# указал вес в названии. Так товар без веса встаёт в одну строку с весовыми
# аналогами. Задаём только там, где линейка одноразмерная и известна.
CANON_WEIGHT = {
    "Heinz":      {"Соус": "200", "Кетчуп": "320", "Майонез": "300"},
    "Hellmann's": {"Соус": "200", "Кетчуп": "320"},
}


# Лёгкий стеммер: срезаем частые русские окончания, чтобы «макарон/макароны»,
# «гороховый/гороховая», «кубик/кубики/кубиках» сходились. Минимальная длина
# основы 4 — короткие слова не трогаем. Схлопываем удвоенную согласную в конце
# («бульонн»→«бульон»). Без зависимостей; консервативно.
_STEM_END = sorted(
    ["ого", "его", "ому", "ему", "ыми", "ими", "ами", "ями", "ах", "ях",
     "ов", "ев", "ая", "яя", "ое", "ее", "ые", "ие", "ый", "ий", "ой",
     "ым", "им", "ом", "ем", "ых", "их", "ую", "юю", "ешь", "ать",
     "ам", "ям", "ы", "и", "у", "ю", "а", "я", "е", "й"],
    key=len, reverse=True)


def _stem(t):
    for e in _STEM_END:
        if t.endswith(e) and len(t) - len(e) >= 4:
            t = t[: -len(e)]
            break
    if len(t) >= 4 and t[-1] == t[-2] and t[-1] in "нмлсрктпбвг":
        t = t[:-1]
    return t


def _norm_key(name):
    """Нормализованный ключ товара — чтобы сопоставить его между магазинами."""
    low = _deglyph(name.lower()).replace("ё", "е")   # чиним латинские двойники
    # Вес берём ДО чистки пунктуации, иначе «15,5 г» рвётся запятой на «15» и «5».
    m = re.search(r"(\d+[.,]?\d*)\s*(?:г|мл)\b", low)
    gram = m.group(1).replace(",", ".") if m else ""
    n = re.sub(r"[«»\"',.()\-]", " ", low)           # для токенов пунктуацию убираем
    drop = _KEY_DROP | _KEY_DROP_BRAND.get(_BRAND, set())
    brand_kw = [_deglyph(k) for k in BRANDS[_BRAND]["keywords"]]  # любое написание бренда — не токен
    toks = sorted({_stem(t) for t in re.findall(r"[a-zа-я]+", n)
                   if t not in drop and len(t) > 2
                   and not any(k in t for k in brand_kw)})
    cat = categorize(name)
    if cat in ("Чашка супа", "Смесь на второе"):
        gram = ""                                    # матчим по вкусу/блюду, вес игнорим
    elif not gram:                                   # магазин не указал вес — канон
        gram = CANON_WEIGHT.get(_BRAND, {}).get(cat, "")
    return cat + "|" + " ".join(toks) + "|" + gram


def distinct_count(names):
    """Сколько уникальных товаров среди списка названий (по ключу сопоставления)."""
    return len({_norm_key(n) for n in names})


def dedupe_by_product(rows):
    """Схлопывает строки (по одной на магазин) в уникальные товары.
    Представитель = самый дешёвый магазин; добавляет n_stores и разброс цен.
    rows — список dict из get_rows_with_change."""
    groups = {}
    for r in rows:
        groups.setdefault(_norm_key(r["name"]), []).append(r)
    out = []
    for grp in groups.values():
        rep = min(grp, key=lambda r: (r["price_discount"] is None, r["price_discount"] or 0))
        d = dict(rep)
        d["n_stores"] = len(grp)
        prices = [r["price_discount"] for r in grp if r["price_discount"] is not None]
        d["min_price"] = min(prices) if prices else None
        d["max_price"] = max(prices) if prices else None
        out.append(d)
    out.sort(key=lambda r: (r["category"], r["name"]))
    return out


def product_avgs(date):
    """{ключ_сопоставления: {name, category, promo, reg, n}} для АКТИВНОГО бренда за дату.
    promo/reg — средние по магазинам (обычная = price_regular или, если нет, промо)."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT store, name, price_discount, price_regular FROM prices WHERE date=?",
            (date,)).fetchall()
    groups = {}
    for r in rows:
        groups.setdefault(_norm_key(r["name"]), []).append(r)
    out = {}
    for k, grp in groups.items():
        promos = [r["price_discount"] for r in grp if r["price_discount"] is not None]
        regs = [(r["price_regular"] or r["price_discount"]) for r in grp
                if (r["price_regular"] or r["price_discount"]) is not None]
        rep = max(grp, key=lambda r: len(r["name"]))     # самое описательное название
        out[k] = {"name": rep["name"], "category": categorize(rep["name"]),
                  "promo": round(sum(promos) / len(promos), 2) if promos else None,
                  "reg":   round(sum(regs) / len(regs), 2) if regs else None,
                  "n": len(grp)}
    return out


def compare_brands(brand_a, brand_b):
    """Пары ОДИНАКОВЫХ товаров двух брендов (по ключу сопоставления) с ценами и разницей.
    Сравнивает куриный суп с куриным супом и т.п. (бренд из ключа исключён).
    Возвращает список dict, отсортированный по категории и названию."""
    if not (os.path.exists(os.path.join(BASE_DIR, BRANDS[brand_a]["file"])) and
            os.path.exists(os.path.join(BASE_DIR, BRANDS[brand_b]["file"]))):
        return []
    set_brand(brand_a); da = get_all_dates()
    if not da:
        return []
    A = product_avgs(da[0])
    set_brand(brand_b); db_ = get_all_dates()
    if not db_:
        return []
    B = product_avgs(db_[0])
    out = []
    for k in set(A) & set(B):
        a, b = A[k], B[k]
        if a["promo"] is None or b["promo"] is None:
            continue
        diff = round(a["promo"] - b["promo"], 2)               # <0 → дешевле brand_a
        hi = max(a["promo"], b["promo"])
        out.append({
            "category": a["category"],
            "name_a": a["name"], "name_b": b["name"],
            "promo_a": a["promo"], "promo_b": b["promo"],
            "reg_a": a["reg"], "reg_b": b["reg"],
            "diff": diff, "cheaper": brand_a if diff < 0 else (brand_b if diff > 0 else "="),
            "pct": round(abs(diff) / hi * 100, 1) if hi else 0,
        })
    out.sort(key=lambda x: (x["category"], x["name_a"]))
    return out


def get_position_compare(date, name):
    """
    Для товара (по нормализованному ключу) — его цены во всех магазинах
    за дату + средние промо (со скидкой) и обычная (без скидки).
    """
    target = _norm_key(name)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT store, name, price_discount, price_regular FROM prices WHERE date=?",
            (date,),
        ).fetchall()
    matched = [r for r in rows if _norm_key(r["name"]) == target]

    by_store = []
    promos, regulars = [], []
    for r in matched:
        promo = r["price_discount"]
        regular = r["price_regular"] if r["price_regular"] else promo  # если без скидки нет — обычная = текущая
        by_store.append({"store": r["store"], "promo": promo, "regular": regular})
        if promo is not None:
            promos.append(promo)
        if regular is not None:
            regulars.append(regular)
    by_store.sort(key=lambda x: (x["promo"] is None, x["promo"] or 0))

    return {
        "stores": by_store,
        "count": len(by_store),
        "avg_promo":   round(sum(promos) / len(promos), 2) if promos else None,
        "avg_regular": round(sum(regulars) / len(regulars), 2) if regulars else None,
    }


STORE_ORDER = ["Магнит Доставка", "Магнит у дома", "Магнит Гипер",
               "Лента Супер", "Лента Гипер", "Лента Доставка", "Ашан", "Окей"]


def get_matrix(date, category="Все"):
    """
    Сводная матрица: строки — товары (позиции), столбцы — магазины.
    Один товар сопоставляется между магазинами по нормализованному ключу.
    Возвращает {stores:[...], rows:[{category, name, cells:{store:{promo,regular}}}]}.
    """
    rows_all, _ = get_rows_with_change(date)
    if category and category != "Все":
        rows_all = [r for r in rows_all if r["category"] == category]

    present = {r["store"] for r in rows_all}
    stores = [s for s in STORE_ORDER if s in present] + \
             sorted(present - set(STORE_ORDER))

    groups = {}
    for r in rows_all:
        k = _norm_key(r["name"])
        g = groups.setdefault(k, {"names": [], "category": r["category"], "cells": {}})
        g["names"].append(r["name"])
        promo = r["price_discount"]
        regular = r["price_regular"] if r["price_regular"] else r["price_discount"]
        # direction/pct — изменение vs прошлый сбор (для подсветки в Excel);
        # сайт (heatmap и др.) эти ключи просто игнорирует.
        g["cells"][r["store"]] = {"promo": promo, "regular": regular,
                                  "direction": r["direction"], "pct": r["pct"]}

    out = []
    for g in groups.values():
        name = max(g["names"], key=len)  # самое описательное название
        out.append({"category": g["category"], "name": name, "cells": g["cells"]})
    out.sort(key=lambda x: (x["category"], x["name"]))
    return {"stores": stores, "rows": out}


def get_heatmap(date, category="Все"):
    """
    Тепловая карта: товары × магазины. Для КАЖДОЙ строки (товара) считаем
    мин/макс цену по магазинам и долю ratio (0 = самый дешёвый магазин,
    1 = самый дорогой). Так раскраска идёт по строке — сразу видно, где
    выгоднее, без смешивания разных категорий.
    Возвращает {stores, rows:[{name, category, cells:{store:{promo,ratio,is_min}}}, ...]}.
    """
    m = get_matrix(date, category)
    stores = m["stores"]
    rows = []
    for item in m["rows"]:
        prices = {}
        for s in stores:
            cell = item["cells"].get(s)
            if cell and cell["promo"] is not None:
                prices[s] = cell["promo"]
        if not prices:
            continue
        lo, hi = min(prices.values()), max(prices.values())
        cells = {}
        for s in stores:
            if s in prices:
                p = prices[s]
                ratio = 0.0 if hi == lo else (p - lo) / (hi - lo)
                cells[s] = {"promo": p, "ratio": ratio,
                            "is_min": p == lo, "is_max": (p == hi and hi != lo)}
            else:
                cells[s] = None
        rows.append({"name": item["name"], "category": item["category"],
                     "cells": cells, "lo": lo, "hi": hi,
                     "save_pct": round((hi - lo) / hi * 100, 1) if hi else 0})
    # Сначала товары с наибольшим разбросом цен — где выбор магазина важнее
    rows.sort(key=lambda r: (-r["save_pct"], r["category"], r["name"]))
    return {"stores": stores, "rows": rows}


def get_product_history(store, name):
    """История цены товара по дням — для графика."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT date, price_discount FROM prices WHERE store=? AND name=? ORDER BY date",
            (store, name),
        ).fetchall()
    return [{"date": r["date"], "price": r["price_discount"]} for r in rows]


def get_store_daily_avg():
    """Средняя цена по каждому магазину по дням — для обзорного графика."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT date, store, AVG(price_discount) AS avg
               FROM prices WHERE price_discount IS NOT NULL
               GROUP BY date, store ORDER BY date""",
        ).fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["store"], []).append({"date": r["date"], "avg": round(r["avg"], 2)})
    return out


# ===================================================================
#  АНАЛИТИКА
# ===================================================================

def get_store_index(date):
    """
    Индекс выгодности магазина: насколько в среднем дороже самого дешёвого.
    index=100 — всегда самый дешёвый; 115 — в среднем на 15% дороже минимума.
    Плюс сколько раз магазин оказался самым дешёвым.
    """
    m = get_matrix(date, "Все")
    ratios, cheapest, counts = {}, {}, {}
    for r in m["rows"]:
        prices = {s: c["promo"] for s, c in r["cells"].items() if c["promo"]}
        if len(prices) < 2:
            continue
        mn = min(prices.values())
        cheapest[min(prices, key=prices.get)] = cheapest.get(min(prices, key=prices.get), 0) + 1
        for s, p in prices.items():
            ratios.setdefault(s, []).append(p / mn)
            counts[s] = counts.get(s, 0) + 1
    out = [{"store": s, "index": round(sum(rs) / len(rs) * 100, 1),
            "n": counts[s], "cheapest": cheapest.get(s, 0)} for s, rs in ratios.items()]
    out.sort(key=lambda x: x["index"])
    return out


def get_best_prices(date, category="Все"):
    """Для каждой позиции (2+ магазина) — где дешевле и насколько ниже среднего."""
    m = get_matrix(date, category)
    out = []
    for r in m["rows"]:
        prices = {s: c["promo"] for s, c in r["cells"].items() if c["promo"]}
        if len(prices) < 2:
            continue
        best_store = min(prices, key=prices.get)
        best = prices[best_store]
        worst = max(prices.values())
        avg = sum(prices.values()) / len(prices)
        out.append({
            "name": r["name"], "category": r["category"],
            "best_store": best_store, "best": best, "worst": round(worst, 2),
            "avg": round(avg, 2), "spread": round(worst - best, 2),
            "save_pct": round((avg - best) / avg * 100, 1) if avg else 0,
            "n": len(prices),
        })
    return out


def get_price_spread(date, category="Все", limit=12):
    """Товары с самым большим разбросом цен между магазинами."""
    best = get_best_prices(date, category)
    best.sort(key=lambda x: -x["spread"])
    return best[:limit]


def get_top_discounts(date, category="Все", limit=12):
    """Товары с самой большой скидкой сейчас (% от обычной цены)."""
    rows, _ = get_rows_with_change(date)
    if category and category != "Все":
        rows = [r for r in rows if r["category"] == category]
    out = []
    for r in rows:
        promo, reg = r["price_discount"], r["price_regular"]
        if promo and reg and reg > promo:
            out.append({"store": r["store"], "name": r["name"], "category": r["category"],
                        "promo": promo, "regular": reg,
                        "pct": round((reg - promo) / reg * 100, 1)})
    out.sort(key=lambda x: -x["pct"])
    return out[:limit]


def get_discount_depth(date):
    """По магазинам: доля товаров со скидкой и средняя глубина скидки."""
    rows, _ = get_rows_with_change(date)
    by = {}
    for r in rows:
        d = by.setdefault(r["store"], {"total": 0, "disc": 0, "pcts": []})
        d["total"] += 1
        promo, reg = r["price_discount"], r["price_regular"]
        if promo and reg and reg > promo:
            d["disc"] += 1
            d["pcts"].append((reg - promo) / reg * 100)
    out = [{"store": s, "total": d["total"], "discounted": d["disc"],
            "share": round(d["disc"] / d["total"] * 100) if d["total"] else 0,
            "avg_depth": round(sum(d["pcts"]) / len(d["pcts"]), 1) if d["pcts"] else 0}
           for s, d in by.items()]
    out.sort(key=lambda x: -x["avg_depth"])
    return out


def get_historical_lows(date, limit=15):
    """Товары на самой низкой цене за всю историю (сигнал «брать сейчас»)."""
    with get_conn() as conn:
        cur = conn.execute(
            "SELECT store, name, price_discount FROM prices WHERE date=? AND price_discount IS NOT NULL",
            (date,)).fetchall()
        out = []
        for r in cur:
            row = conn.execute(
                "SELECT MIN(price_discount) mn, COUNT(DISTINCT date) d FROM prices WHERE store=? AND name=? AND price_discount IS NOT NULL",
                (r["store"], r["name"])).fetchone()
            if row["d"] >= 2 and row["mn"] is not None and r["price_discount"] <= row["mn"]:
                out.append({"store": r["store"], "name": r["name"],
                            "price": r["price_discount"], "days": row["d"]})
    return out[:limit]


def get_period_movers(date, days=7, limit=10):
    """Подорожание/подешевение за период (~N дней)."""
    target = (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")
    with get_conn() as conn:
        base_date = conn.execute("SELECT MAX(date) FROM prices WHERE date<=?", (target,)).fetchone()[0]
        if not base_date:
            base_date = conn.execute("SELECT MIN(date) FROM prices").fetchone()[0]
        if not base_date or base_date == date:
            return [], [], None
        cur = {(r["store"], r["name"]): r["price_discount"]
               for r in conn.execute("SELECT store,name,price_discount FROM prices WHERE date=?", (date,))}
        old = {(r["store"], r["name"]): r["price_discount"]
               for r in conn.execute("SELECT store,name,price_discount FROM prices WHERE date=?", (base_date,))}
    moves = []
    for k, cp in cur.items():
        op = old.get(k)
        if op and cp and op != cp:
            moves.append({"store": k[0], "name": k[1], "old": op, "new": cp,
                          "pct": round((cp - op) / op * 100, 1)})
    ups = sorted([m for m in moves if m["pct"] > 0], key=lambda x: -x["pct"])[:limit]
    downs = sorted([m for m in moves if m["pct"] < 0], key=lambda x: x["pct"])[:limit]
    return ups, downs, base_date


def get_inflation_index():
    """Общий индекс цен Кнорр по дням (первый день = 100)."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT date, AVG(price_discount) a FROM prices WHERE price_discount IS NOT NULL GROUP BY date ORDER BY date"
        ).fetchall()
    if not rows:
        return []
    base = rows[0]["a"]
    return [{"date": r["date"], "index": round(r["a"] / base * 100, 1), "avg": round(r["a"], 2)} for r in rows]


def get_exclusives(date):
    """Товары, которые есть только в одном магазине."""
    m = get_matrix(date, "Все")
    out = []
    for r in m["rows"]:
        if len(r["cells"]) == 1:
            s = next(iter(r["cells"]))
            out.append({"name": r["name"], "category": r["category"],
                        "store": s, "price": r["cells"][s]["promo"]})
    out.sort(key=lambda x: x["store"])
    return out


def get_assortment_changes(date):
    """Появилось / пропало с прошлого сбора."""
    rows, _ = get_rows_with_change(date)
    appeared = [{"store": r["store"], "name": r["name"], "price": r["price_discount"]}
                for r in rows if r["direction"] == "new"]
    with get_conn() as conn:
        base = {(r["store"], r["name"]) for r in conn.execute("SELECT store,name FROM baseline")}
        cur = {(r["store"], r["name"]) for r in conn.execute("SELECT store,name FROM prices WHERE date=?", (date,))}
    disappeared = [{"store": s, "name": n} for (s, n) in sorted(base - cur)]
    return appeared, disappeared
