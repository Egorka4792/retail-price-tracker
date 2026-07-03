#!/usr/bin/env python3
"""
Парсер продукции Кнорр — все магазины
  • Магнит: Доставка + у дома + Гипер
  • Лента

Установка:
    pip3 install playwright pandas openpyxl
    playwright install chromium
"""

import asyncio
import json
import re
from urllib.parse import quote
import pandas as pd
from playwright.async_api import async_playwright, TimeoutError as PWTimeout

import db  # для is_brand (фильтр по активному бренду)

SEARCH_QUERY = "Кнорр"
OUTPUT_FILE  = "knorr_vse_magaziny.xlsx"

COLUMNS = ["Название", "Цена со скидкой", "Цена без скидки"]


# ===================================================================
#  ОБЩИЕ УТИЛИТЫ
# ===================================================================

def kopecks(val):
    if isinstance(val, (int, float)):
        return f"{val / 100:.2f}"
    return ""


def dedupe(lst):
    seen, out = set(), []
    for p in lst:
        k = p["Название"].lower()
        if k not in seen:
            seen.add(k); out.append(p)
    return out


async def close_popups(page):
    for sel in [
        'button:has-text("Да, всё верно")',
        'button:has-text("Продолжить")',
        'button:has-text("Хорошо")',
        'button:has-text("Принять")',
        'button:has-text("Понятно")',
        '[class*="city"] button',
        '[class*="modal"] button',
        '[class*="cookie"] button',
    ]:
        try:
            el = page.locator(sel).first
            if await el.is_visible(timeout=400):
                await el.click()
                await page.wait_for_timeout(300)
        except Exception:
            pass


# ===================================================================
#  МАГНИТ
# ===================================================================

MAGNIT_URL = "https://magnit.ru/webgate/v2/goods/search"

# Каждый формат Магнита усредняется по нескольким московским магазинам.
# store_codes — список кодов магазинов одного формата (Москва). Цена товара
# в дашборде = среднее по всем кодам формата. Чтобы добавить точки — допишите
# коды в store_codes (до 5 на формат).
MAGNIT_STORES = [
    {
        "label":        "Магнит Доставка",
        "store_type":   "dostavka",
        "catalog_type": "3",
        "x_shop_type":  None,            # у доставки нет куки x_shop_type
        "store_codes":  ["992301"],
    },
    {
        "label":        "Магнит у дома",
        "store_type":   "1",
        "catalog_type": "1",
        "x_shop_type":  "MM",
        "store_codes":  ["773735", "771919", "777878", "372493", "641954"],  # Москва
    },
    {
        "label":        "Магнит Гипер",
        "store_type":   "6",
        "catalog_type": "1",
        "x_shop_type":  "ME",
        "store_codes":  ["997753"],      # TODO: добавить московские коды (до 5)
    },
]


def magnit_cookies(code, x_shop_type):
    """Куки сессии Магнита для конкретного кода магазина."""
    if not x_shop_type:
        return []
    return [
        {"name": "shopCode",    "value": f'"{code}"',             "domain": "magnit.ru", "path": "/"},
        {"name": "x_shop_type", "value": x_shop_type,             "domain": "magnit.ru", "path": "/"},
        {"name": "nmg_dt",      "value": "DELIVERY_TYPE_OFFLINE", "domain": "magnit.ru", "path": "/"},
        {"name": "nmg_sp",      "value": "Y",                     "domain": "magnit.ru", "path": "/"},
    ]


def _price_num(s):
    """'53.99' -> 53.99, '' -> None."""
    s = str(s).replace(",", ".").strip()
    try:
        return float(s) if s else None
    except ValueError:
        return None


def average_products(batches):
    """
    Усредняет цену одного товара по нескольким магазинам.
    batches — список списков товаров (по одному списку на магазин).
    Возвращает один список: цена товара = среднее по всем магазинам,
    где он встретился (промо и обычная — отдельно).
    """
    agg = {}
    for batch in batches:
        for p in batch:
            name = p["Название"].strip()
            a = agg.setdefault(name, {"promo": [], "regular": []})
            pv = _price_num(p.get("Цена со скидкой"))
            rv = _price_num(p.get("Цена без скидки"))
            if pv is not None:
                a["promo"].append(pv)
            if rv is not None:
                a["regular"].append(rv)
    out = []
    for name, a in agg.items():
        if not a["promo"]:
            continue
        promo = round(sum(a["promo"]) / len(a["promo"]), 2)
        reg = round(sum(a["regular"]) / len(a["regular"]), 2) if a["regular"] else None
        out.append({
            "Название":        name,
            "Цена со скидкой": f"{promo:.2f}",
            "Цена без скидки": f"{reg:.2f}" if reg is not None else "",
        })
    return out


def magnit_parse(data):
    items = data.get("items", []) if isinstance(data, dict) else []
    out = []
    for it in items:
        name  = it.get("name", "")
        price = it.get("price")
        old   = (it.get("promotion") or {}).get("oldPrice")
        if name and price is not None:
            out.append({
                "Название":        name.strip(),
                "Цена со скидкой": kopecks(price),
                "Цена без скидки": kopecks(old),
            })
    return out


async def magnit_search(page, store_code, store_type, catalog_type, label):
    all_products = []
    offset = 0
    while True:
        body = json.dumps({
            "includeAdultGoods": True,
            "pagination": {"offset": offset, "limit": 36},
            "sort": {"order": "desc", "type": "popularity"},
            "term": SEARCH_QUERY,
            "storeCode": store_code,
            "storeType": store_type,
            "catalogType": catalog_type,
        }, ensure_ascii=False)

        js = f"""
            async () => {{
                try {{
                    const r = await fetch("{MAGNIT_URL}", {{
                        method: "POST",
                        headers: {{
                            "Content-Type": "application/json",
                            "x-client-name": "magnit",
                            "x-device-platform": "Web",
                            "x-new-magnit": "true"
                        }},
                        body: {json.dumps(body)},
                        credentials: "include"
                    }});
                    return {{ status: r.status, data: r.ok ? await r.json() : null }};
                }} catch(e) {{
                    return {{ status: 0, error: e.toString() }};
                }}
            }}
        """

        # Повтор при гонке навигации: magnit.ru иногда перезагружается во время
        # запроса → "Execution context was destroyed". Возвращаемся на сайт и пробуем снова.
        result = None
        for attempt in range(3):
            try:
                result = await page.evaluate(js)
                break
            except Exception as e:
                msg = str(e).lower()
                if "context was destroyed" in msg or "navigation" in msg:
                    try:
                        await page.goto("https://magnit.ru", wait_until="domcontentloaded", timeout=40000)
                    except Exception:
                        pass
                    await page.wait_for_timeout(1500)
                    continue
                raise
        if result is None:
            print(f"  [{label}] запрос не выполнен (навигация страницы)")
            break

        status = result.get("status", 0)
        data   = result.get("data")
        if status != 200 or not data:
            print(f"  [{label}] HTTP {status}")
            break

        batch = magnit_parse(data)
        all_products.extend(batch)
        pag   = data.get("pagination", {})
        total = pag.get("totalCount", 0)
        print(f"  [{label}] offset={offset} +{len(batch)} (всего={total})")

        if not pag.get("hasMore", False) or not batch:
            break
        offset += 36

    return dedupe(all_products)


async def run_magnit(context, page, results):
    print("\n" + "=" * 55)
    print("  МАГНИТ")
    print("=" * 55)
    try:
        await page.goto("https://magnit.ru", wait_until="domcontentloaded", timeout=40000)
    except PWTimeout:
        pass
    await page.wait_for_timeout(2000)
    await close_popups(page)

    for fmt in MAGNIT_STORES:
        label = fmt["label"]
        codes = fmt["store_codes"]
        print(f"\n>>> {label} ({len(codes)} маг.)")
        batches = []
        for code in codes:
            cookies = magnit_cookies(code, fmt["x_shop_type"])
            if cookies:
                await context.add_cookies(cookies)
            products = await magnit_search(
                page,
                store_code=code,
                store_type=fmt["store_type"],
                catalog_type=fmt["catalog_type"],
                label=f"{label}/{code}",
            )
            batches.append(products)
        averaged = average_products(batches)
        results[label] = averaged
        print(f"  Итого {label}: {len(averaged)} товаров (усреднено по {len(codes)} маг.)")


# ===================================================================
#  ЛЕНТА
# ===================================================================

LENTA_URL = "https://lenta.com/api-gateway/v1/catalog/items"

# Адрес доставки определяет магазин (Гипер или Супер) — как shopCode у Магнита.
# Куки App_Cache_* захвачены через DevTools.
# Чтобы добавить Лента Супер — выберите адрес супермаркета на lenta.com,
# скопируйте куки App_Cache_MissionAddressMode и App_Cache_MPK и вставьте ниже.

LENTA_SUPER_MPK = "mp80-661295c9cbf9d6b2f6428414504a8deed3020641"
LENTA_SUPER_ADDRESS = (
    "%7B%22t%22%3A%22delivery%22%2C%22ids%22%3Afalse%2C%22ma%22%3A%7B%22i%22%3A%22"
    "1543545543%22%2C%22af%22%3A%22%D0%BF%D0%BE%D1%81%D1%91%D0%BB%D0%BE%D0%BA%20%D0"
    "%9A%D0%BE%D0%BC%D0%BC%D1%83%D0%BD%D0%B0%D1%80%D0%BA%D0%B0%2C%20%D1%83%D0%BB%D0"
    "%B8%D1%86%D0%B0%20%D0%90%D0%BB%D0%B5%D0%BA%D1%81%D0%B0%D0%BD%D0%B4%D1%80%D1%8B"
    "%20%D0%9C%D0%BE%D0%BD%D0%B0%D1%85%D0%BE%D0%B2%D0%BE%D0%B9%2C%20%D0%B4.%2021%D0"
    "%90%2C%20%D0%BA%D0%B2.%2012%22%2C%22st%22%3A%22%D1%83%D0%BB%D0%B8%D1%86%D0%B0"
    "%20%D0%90%D0%BB%D0%B5%D0%BA%D1%81%D0%B0%D0%BD%D0%B4%D1%80%D1%8B%20%D0%9C%D0%BE"
    "%D0%BD%D0%B0%D1%85%D0%BE%D0%B2%D0%BE%D0%B9%22%2C%22tt%22%3A%22%D0%BF%D0%BE%D1"
    "%81%D1%91%D0%BB%D0%BE%D0%BA%20%D0%9A%D0%BE%D0%BC%D0%BC%D1%83%D0%BD%D0%B0%D1%80"
    "%D0%BA%D0%B0%22%2C%22s%22%3Atrue%2C%22zt%22%3A%22common%22%2C%22f%22%3A%2212"
    "%22%2C%22la%22%3A%2255.57007%22%2C%22lo%22%3A%2237.477741%22%7D%7D"
)

# Лента Гипер — адрес Петровка обслуживается гипермаркетом (склад mp300).
# Адрес собираем из dict и кодируем (как делает сам сайт).
LENTA_GIPER_MPK = "mp300-b1de0bac2c257f3257bf5ef2eea4ecbc"
LENTA_GIPER_ADDRESS = quote(json.dumps({
    "t": "delivery", "ids": False,
    "ma": {
        "i": "1572098015",
        "af": "Москва, улица Петровка, д. 28, стр. 8, кв. 12",
        "st": "улица Петровка", "tt": "Москва",
        "s": True, "zt": "common", "f": "12",
        "la": "55.766771047", "lo": "37.61637219",
    },
}, ensure_ascii=False, separators=(",", ":")))

LENTA_STORES = [
    {
        "label": "Лента Супер",
        "cookies": [
            {"name": "App_Cache_CitySlug", "value": "moscow",              "domain": ".lenta.com", "path": "/"},
            {"name": "App_Cache_MPK",      "value": LENTA_SUPER_MPK,        "domain": ".lenta.com", "path": "/"},
            {"name": "App_Cache_MissionAddressMode", "value": LENTA_SUPER_ADDRESS, "domain": ".lenta.com", "path": "/"},
        ],
    },
    # Лента Гипер убрана из автосбора: каталог Гипера привязан к серверной
    # сессии с выбранным адресом доставки (Петровка), которого нет в свежем
    # автобраузере — он откатывается на дефолтный Супер. Гипер можно собирать
    # только через вашу реальную сессию Chrome (как Окей). См. ниже.
]


def lenta_parse(data):
    items = data.get("items", []) if isinstance(data, dict) else []
    out = []
    for it in items:
        name    = it.get("name", "")
        prices  = it.get("prices") or {}
        cost    = prices.get("cost")          # со скидкой (копейки)
        regular = prices.get("costRegular")   # без скидки (копейки)
        if name and cost is not None:
            no_discount = "" if regular == cost else kopecks(regular)
            out.append({
                "Название":        name.strip(),
                "Цена со скидкой": kopecks(cost),
                "Цена без скидки": no_discount,
            })
    return out


async def lenta_build_headers(context):
    """
    Собирает заголовки запроса из куков сессии браузера.
    sessiontoken / deviceid / user-session-id браузер генерирует
    автоматически при загрузке lenta.com.
    """
    cookies = {c["name"]: c["value"] for c in await context.cookies()}
    return {
        "Content-Type": "application/json",
        "client": "angular_web_0.0.2",
        "x-retail-brand": "lo",
        "x-platform": "omniweb",
        "x-delivery-mode": "delivery",
        "x-device-os": "Web",
        "x-device-web-platform": "pwa",
        "x-domain": cookies.get("App_Cache_CitySlug", "moscow"),
        "deviceid": cookies.get("Utk_DvcGuid", ""),
        "x-device-id": cookies.get("Utk_DvcGuid", ""),
        "sessiontoken": cookies.get("Utk_SessionToken", ""),
        "x-user-session-id": cookies.get("UserSessionId", ""),
    }


async def lenta_search(page, headers, label):
    # Дождёмся, пока страница перестанет навигироваться — иначе page.evaluate
    # может упасть с "Execution context was destroyed" (страница в этот момент
    # перезагружается или редиректит).
    try:
        await page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass

    all_products = []
    offset = 0
    while True:
        body = json.dumps({
            "query": SEARCH_QUERY,
            "filters": {"checkbox": [], "multicheckbox": [], "range": []},
            "limit": 40,
            "offset": offset,
            "sort": {"type": "popular", "order": "desc"},
        }, ensure_ascii=False)

        js = f"""
            async () => {{
                try {{
                    const r = await fetch("{LENTA_URL}", {{
                        method: "POST",
                        headers: {json.dumps(headers)},
                        body: {json.dumps(body)},
                        credentials: "include"
                    }});
                    if (!r.ok) {{
                        return {{ status: r.status, data: null, text: (await r.text()).slice(0, 200) }};
                    }}
                    return {{ status: r.status, data: await r.json() }};
                }} catch(e) {{
                    return {{ status: 0, error: e.toString() }};
                }}
            }}
        """

        # Повтор при гонке навигации: если страница перезагрузилась во время
        # запроса, контекст исполнения исчезает — ждём и пробуем снова.
        result = None
        for attempt in range(3):
            try:
                result = await page.evaluate(js)
                break
            except Exception as e:
                msg = str(e).lower()
                if "context was destroyed" in msg or "navigation" in msg:
                    try:
                        await page.wait_for_load_state("domcontentloaded", timeout=15000)
                    except Exception:
                        pass
                    await page.wait_for_timeout(1500)
                    continue
                raise
        if result is None:
            print(f"  [{label}] запрос не выполнен (страница навигировалась)")
            break

        status = result.get("status", 0)
        data   = result.get("data")
        if status != 200 or not data:
            snippet = result.get("text") or result.get("error") or ""
            print(f"  [{label}] HTTP {status} {snippet}")
            break

        batch = lenta_parse(data)
        all_products.extend(batch)
        total = data.get("total", 0)
        print(f"  [{label}] offset={offset} +{len(batch)} (всего={total})")

        offset += 40
        if offset >= total or not batch:
            break

    return dedupe(all_products)


async def run_lenta(context, page, results):
    print("\n" + "=" * 55)
    print("  ЛЕНТА")
    print("=" * 55)

    for store in LENTA_STORES:
        label = store["label"]
        print(f"\n>>> {label}")

        # Ставим куки адреса ДО загрузки страницы,
        # чтобы сессия привязалась к нужному магазину.
        if store["cookies"]:
            await context.add_cookies(store["cookies"])

        search_url = f"https://lenta.com/search/{SEARCH_QUERY.lower()}/"
        try:
            await page.goto(search_url, wait_until="domcontentloaded", timeout=40000)
        except PWTimeout:
            pass
        await page.wait_for_timeout(6000)
        await close_popups(page)
        await page.wait_for_timeout(1000)

        headers = await lenta_build_headers(context)
        products = await lenta_search(page, headers, label)
        results[label] = products
        print(f"  Итого: {len(products)}")


# ===================================================================
#  ОКЕЙ (okeydostavka.ru) — парсим карточки прямо со страницы
# ===================================================================
# Движок WebSphere Commerce: цены/наличие размазаны по разным XHR,
# поэтому проще считать готовые карточки с отрендеренной страницы.
# Защита debugger срабатывает только при открытом DevTools — Playwright
# его не открывает, поэтому страница грузится нормально.

OKEY_SEARCH_URL = (
    "https://www.okeydostavka.ru/webapp/wcs/stores/servlet/SearchDisplay"
    "?storeId=10151&catalogId=10551&langId=-20&sType=SimpleSearch"
    "&resultCatEntryType=2&showResultsPage=true&searchSource=Q"
    "&beginIndex={begin}&pageSize={size}&searchTerm={term}"
)

# JS вытаскивает карточки товаров: имя + текущая и старая цена.
# Перебирает несколько вариантов вёрстки.
OKEY_EXTRACT_JS = """
() => {
    const out = [];
    const tiles = document.querySelectorAll(
        '.product, li.product, [class*="product_listing"] [class*="product"], ' +
        '[class*="ItemThumb"], [id^="product_"]'
    );
    const seen = new Set();
    tiles.forEach(tile => {
        const nameEl = tile.querySelector(
            '.product_name, .name, [class*="ProductName"], [class*="product-name"], ' +
            'a[href*="/product/"], a[title]'
        );
        let name = nameEl ? (nameEl.getAttribute('title') || nameEl.textContent).trim() : '';
        if (!name || seen.has(name)) return;

        const curEl = tile.querySelector(
            '.product_price, .price, [class*="ProductPrice"], [class*="price_now"], ' +
            '[class*="current"], [class*="sale"], .price_value'
        );
        const oldEl = tile.querySelector(
            '.old_price, .was_price, [class*="oldPrice"], [class*="price_old"], ' +
            's, del, strike, [class*="strike"]'
        );

        const cur = curEl ? curEl.textContent.trim() : '';
        const old = oldEl ? oldEl.textContent.trim() : '';
        if (!cur && !old) return;

        seen.add(name);
        out.push({ name, cur, old });
    });
    return out;
}
"""


def okey_price(text):
    """'92,99 ₽' → '92.99'. Берём только цифры и разделитель."""
    if not text:
        return ""
    m = re.search(r"(\d[\d\s]*[.,]?\d*)", text.replace("\xa0", " "))
    if not m:
        return ""
    return m.group(1).replace(" ", "").replace(",", ".").rstrip(".")


async def run_okey(context, page, results):
    print("\n" + "=" * 55)
    print("  ОКЕЙ")
    print("=" * 55)

    # «Прогреваем» сессию — сначала заходим на главную, чтобы пройти
    # серверную проверку и получить куки, и только потом в поиск.
    print("  [Окей] Захожу на главную для прохождения защиты...")
    try:
        await page.goto("https://www.okeydostavka.ru/", wait_until="domcontentloaded", timeout=40000)
    except PWTimeout:
        pass
    await page.wait_for_timeout(8000)
    await close_popups(page)
    await page.wait_for_timeout(2000)

    all_products = []
    page_size = 36
    begin = 0
    first = True

    while begin < page_size * 20:
        url = OKEY_SEARCH_URL.format(
            begin=begin, size=page_size, term=SEARCH_QUERY.lower()
        )
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=40000)
        except PWTimeout:
            pass
        await page.wait_for_timeout(3000)
        await close_popups(page)

        # На первой странице ждём пока пользователь пройдёт проверку на бота.
        # Опрашиваем страницу до 2 минут, пока не появятся карточки.
        raw = []
        if first:
            print("  [Окей] Если появилась проверка на бота —")
            print("         пройдите её в открытом окне браузера.")
            print("         Скрипт ждёт появления товаров (до 2 минут)...")
        max_wait = 120 if first else 12
        waited = 0
        while waited < max_wait:
            await close_popups(page)
            raw = await page.evaluate(OKEY_EXTRACT_JS)
            if raw:
                break
            await page.wait_for_timeout(2000)
            waited += 2

        # На первой странице сохраняем HTML для отладки селекторов
        if first:
            first = False
            try:
                with open("debug_okey.html", "w", encoding="utf-8") as f:
                    f.write(await page.content())
            except Exception:
                pass

        batch = []
        for it in raw:
            cur = okey_price(it.get("cur", ""))
            old = okey_price(it.get("old", ""))
            if not old or old == cur:
                batch.append({"Название": it["name"], "Цена со скидкой": cur, "Цена без скидки": ""})
            else:
                batch.append({"Название": it["name"], "Цена со скидкой": cur, "Цена без скидки": old})

        all_products.extend(batch)
        print(f"  [Окей] beginIndex={begin} +{len(batch)}")

        if len(batch) < page_size:
            break
        begin += page_size

    products = dedupe(all_products)
    results["Окей"] = products
    print(f"  Итого: {len(products)}")


# ===================================================================
#  АШАН (auchan.ru)
# ===================================================================

AUCHAN_HOME        = "https://www.auchan.ru/"
AUCHAN_SEARCH_PAGE = "https://www.auchan.ru/search/?query={term}"

# Ашан перешёл на Next.js и рендерит товары на сервере — отдельного JSON
# /v3/search больше нет. Поэтому читаем карточки прямо со страницы (как Окей):
#   • название — [class*="ContentPanel_name"]
#   • цена     — [class*="ContentPanel_price"]  (текст вида "53,99 ₽")
#   • старая (зачёркнутая) цена — несколько вариантов классов / <s>/<del>
AUCHAN_EXTRACT_JS = r"""
() => {
    const cards = [...document.querySelectorAll('[data-testid="productCard-container"]')];
    return cards.map(card => {
        const nameEl = card.querySelector('[class*="ContentPanel_name"]');
        const name = nameEl ? nameEl.textContent.trim() : '';
        const priceEl = [...card.querySelectorAll('[class*="ContentPanel_price"]')]
            .find(e => !/old/i.test('' + e.className));
        const cur = priceEl ? priceEl.textContent.trim() : '';
        const oldEl = card.querySelector(
            '[class*="oldPrice"],[class*="OldPrice"],[class*="old_price"],' +
            '[class*="priceOld"],[class*="PriceOld"],[class*="crossed"],' +
            '[class*="Crossed"],[class*="discountPrice"],s,del,strike'
        );
        const old = oldEl ? oldEl.textContent.trim() : '';
        return { name, cur, old };
    });
}
"""


def auchan_price(text):
    """'53,99 ₽' → '53.99'. Берём первое число (целое или с копейками)."""
    if not text:
        return ""
    t = text.replace("\xa0", " ").replace(" ", " ")
    m = re.search(r"(\d[\d\s]*[.,]\d{1,2}|\d[\d\s]*)", t)
    if not m:
        return ""
    return m.group(1).replace(" ", "").replace(",", ".").rstrip(".")


async def run_auchan(context, page, results):
    print("\n" + "=" * 55)
    print("  АШАН")
    print("=" * 55)

    # Прогрев на главной — Ашан показывает анти-бот на «холодный» прямой заход
    # в поиск; после визита на главную карточки отдаются нормально.
    print("  [Ашан] Прогрев на главной...")
    try:
        await page.goto(AUCHAN_HOME, wait_until="domcontentloaded", timeout=40000)
    except PWTimeout:
        pass
    await page.wait_for_timeout(6000)
    await close_popups(page)

    url = AUCHAN_SEARCH_PAGE.format(term=SEARCH_QUERY.lower())
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=40000)
    except PWTimeout:
        pass

    # Ждём появления карточек и докручиваем, пока их число не перестанет расти.
    raw = []
    prev = -1
    stable = 0
    for _ in range(40):  # до ~80 сек
        await close_popups(page)
        await page.mouse.wheel(0, 2200)
        await page.wait_for_timeout(2000)
        raw = await page.evaluate(AUCHAN_EXTRACT_JS)
        if raw and len(raw) == prev:
            stable += 1
            if stable >= 2:
                break
        else:
            stable = 0
        prev = len(raw)

    all_products = []
    for it in raw:
        name = (it.get("name") or "").strip()
        if not name:
            continue
        # Бренд + правило отбора (для Heinz: соус 200г / майонез 300г / класс. кетчуп)
        if not db.keep_product(name):
            continue
        cur = auchan_price(it.get("cur", ""))
        old = auchan_price(it.get("old", ""))
        if not cur:
            continue
        no_discount = old if (old and old != cur) else ""
        all_products.append({
            "Название":        name,
            "Цена со скидкой": cur,
            "Цена без скидки": no_discount,
        })

    products = dedupe(all_products)
    if not products:
        print("  [Ашан] Карточки не найдены (возможна проверка на бота)")
    results["Ашан"] = products
    print(f"  Итого: {len(products)}")


# ===================================================================
#  ГЛАВНАЯ ФУНКЦИЯ
# ===================================================================

async def scrape_all(headless=False, query=None):
    """
    Собирает товары со всех (автоматических) магазинов.
    query — поисковый запрос бренда (по умолчанию SEARCH_QUERY = "Кнорр").
    Возвращает dict {название_магазина: [{Название, Цена со скидкой, Цена без скидки}]}.
    """
    global SEARCH_QUERY
    if query:
        SEARCH_QUERY = query
    results = {}
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=headless,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/148.0.0.0 Safari/537.36"
            ),
            locale="ru-RU",
            viewport={"width": 1280, "height": 900},
        )
        page = await context.new_page()

        # Каждый магазин использует свои cookie/сессии,
        # поэтому запускаем последовательно на одной странице
        await run_magnit(context, page, results)
        # Лента отключена в автосборе — сайт блокирует автобраузер (401/Qrator)
        # и больше не отдаёт каталог по кукам адреса. Обе Ленты собираются
        # через реальный Chrome: lenta_giper_parser.py и lenta_multi.py.
        # await run_lenta(context, page, results)
        await run_auchan(context, page, results)
        # Окей (okeydostavka) пока отключён — сайт блокирует автобраузер.
        # Обновляется отдельным скриптом okey_parser.py через реальный Chrome.
        # await run_okey(context, page, results)

        await browser.close()
    return results


async def main():
    print("=" * 55)
    print("  Парсер Кнорр — Магнит + Лента + Ашан")
    print("=" * 55)

    results = await scrape_all(headless=False)

    # -- Сохраняем всё в один Excel, каждый магазин — отдельный лист --
    print("\n" + "=" * 55)
    with pd.ExcelWriter(OUTPUT_FILE, engine="openpyxl") as writer:
        for label, products in results.items():
            df = pd.DataFrame(products or [], columns=COLUMNS)
            # Имя листа в Excel — максимум 31 символ
            sheet = label[:31]
            df.to_excel(writer, sheet_name=sheet, index=False)
            print(f"[{label}] {len(df)} товаров")

    total = sum(len(p) for p in results.values())
    print(f"\nВсего товаров: {total}")
    print(f"Файл сохранён: {OUTPUT_FILE}")


if __name__ == "__main__":
    asyncio.run(main())
