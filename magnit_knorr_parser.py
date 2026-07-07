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
from playwright.async_api import async_playwright, TimeoutError as PWTimeout

import db  # для is_brand (фильтр по активному бренду)
from scraper_common import dedupe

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

# Каждый формат Магнита объединяется по нескольким московским магазинам.
# store_codes — список кодов магазинов одного формата (Москва). Цена товара
# в дашборде = МИНИМАЛЬНАЯ по всем кодам формата. Чтобы добавить точки — допишите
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
        # 46 магазинов «у дома» — те же точки, что мониторит ПрайсТюнер (Москва).
        # Коды найдены через API magnit.ru/webgate/v1/stores-facade/search/detail
        # (поиск по адресу). Цена товара = МИНИМАЛЬНАЯ по этим магазинам.
        "store_codes":  [
            "080771", "162517", "318089", "347904", "612375", "633555",
            "641954", "649190", "699510", "759366", "770194", "770271",
            "770306", "770377", "770407", "770434", "771735", "771752",
            "771797", "772087", "773060", "773067", "773068", "773078",
            "773094", "773096", "773324", "773392", "774821", "774909",
            "774929", "774946", "774986", "777771", "777792", "777829",
            "777849", "777918", "777935", "777950", "777992", "778065",
            "778144", "778168", "779575", "857114",
        ],
    },
    {
        "label":        "Магнит Гипер",
        "store_type":   "6",
        "catalog_type": "1",
        "x_shop_type":  "ME",
        "store_codes":  ["997753"],      # TODO: добавить московские коды (до 5)
    },
]


# Адреса магазинов «у дома» по коду — для разбивки на сайте (человекочитаемо).
MAGNIT_ADDR = dict([
    ("080771", "Кустанайская, 5к4"), ("162517", "Старый Петровско-Разумовский пр., 2"),
    ("318089", "Малая Пироговская, 17"), ("347904", "Виктора Маслова, 2"),
    ("612375", "Волоколамское ш., 95/2"), ("633555", "1-й Котляковский пер., 2Ак2"),
    ("641954", "Олонецкая, 4А"), ("649190", "Лескова, 14"), ("699510", "Перерва, 38"),
    ("759366", "Филёвский бул., 6А"), ("770194", "Одоевского пр., 7к7"),
    ("770271", "Молдагуловой, 12А"), ("770306", "Сухонская, 7А"),
    ("770377", "Херсонская, 20к1"), ("770407", "Бакинская, 6"),
    ("770434", "Судостроительная, 9"), ("771735", "Будайский пр., 7к1"),
    ("771752", "Нежинская, 17к2"), ("771797", "Липецкая, 32"),
    ("772087", "Рублёвское ш., 91к1"), ("773060", "9-я ул. Соколиной Горы, 3"),
    ("773067", "2-я Филёвская, 7к7"), ("773068", "Архитектора Власова, 41"),
    ("773078", "Красного Маяка, 10"), ("773094", "Кировоградская, 42"),
    ("773096", "3-я Парковая, 53"), ("773324", "Маршала Захарова, 2"),
    ("773392", "Исаковского, 33к3"), ("774821", "Ферганский пр., 14к3"),
    ("774909", "26 Бакинских Комиссаров, 7к4"), ("774929", "Беловежская, 15к2"),
    ("774946", "Большая Спасская, 6/1"), ("774986", "Профсоюзная, 128к3"),
    ("777771", "Магнитогорская, 7"), ("777792", "Уссурийская, 9"),
    ("777829", "Просторная, 4"), ("777849", "Совхозная, 16"),
    ("777918", "Дубнинская, 32к1"), ("777935", "Зеленодольская, 28к1"),
    ("777950", "Звёздный бул., 40"), ("777992", "Ленинградский пр-т, 77к2"),
    ("778065", "Фабрициуса, 22с1"), ("778144", "Кронштадтский бул., 30Б"),
    ("778168", "Винокурова, 24к4"), ("779575", "Кусковская, 1с3"),
    ("857114", "Дыбенко, 44"),
])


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


def merge_products(batches):
    """
    Объединяет один товар по нескольким магазинам, беря МИНИМАЛЬНУЮ цену
    (где дешевле всего нашли). batches — список списков товаров (по магазину).
    Для товара берём запись с наименьшей ценой со скидкой; «цена без скидки» —
    из той же (самой дешёвой) записи.
    """
    best = {}   # name -> (promo, regular_str)
    for batch in batches:
        for p in batch:
            name = p["Название"].strip()
            pv = _price_num(p.get("Цена со скидкой"))
            if pv is None:
                continue
            if name not in best or pv < best[name][0]:
                best[name] = (pv, p.get("Цена без скидки", ""))
    out = []
    for name, (promo, reg) in best.items():
        out.append({
            "Название":        name,
            "Цена со скидкой": f"{promo:.2f}",
            "Цена без скидки": reg or "",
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
        sub = {}   # адрес-магазин -> товары (для разбивки на сайте)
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
            if products:
                sub[MAGNIT_ADDR.get(code, code)] = products
        merged = merge_products(batches)
        results[label] = merged
        # Разбивку по магазинам храним, только если их несколько (у дома — 46).
        if len(sub) > 1:
            db.save_breakdown(label, sub)
        print(f"  Итого {label}: {len(merged)} товаров (минимум по {len(codes)} маг.)")


# ===================================================================
#  ЛЕНТА
# ===================================================================

LENTA_URL = "https://lenta.com/api-gateway/v1/catalog/items"

# Каталог Ленты привязан к адресу доставки в сессии, автобраузер блокируется
# (401/Qrator) — поэтому обе Ленты собираются через РЕАЛЬНЫЙ Chrome:
# lenta_giper_parser.py (порт 9222) и lenta_multi.py (9223–9225).
# Здесь остаются только функции запросов (lenta_search и др.) — их
# импортируют оба этих скрипта.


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


async def lenta_build_headers(context, mode=None):
    """
    Собирает заголовки запроса из куков сессии браузера.
    sessiontoken / deviceid / user-session-id браузер генерирует
    автоматически при загрузке lenta.com.
    x-delivery-mode берём ИЗ СЕССИИ (cookie MissionAddressMode, поле "t"):
    доставка → "delivery", самовывоз из магазина → "pickup". Это важно
    для Ленты Гипер: полочные цены гипермаркета отдаются только в pickup.
    """
    import urllib.parse as _up, json as _json
    cookies = {c["name"]: c["value"] for c in await context.cookies()}
    if mode is None:                       # не задан явно — берём из сессии
        mode = "delivery"
        try:
            t = _json.loads(_up.unquote(cookies.get("App_Cache_MissionAddressMode", ""))).get("t")
            if t:
                mode = t
        except Exception:
            pass
    return {
        "Content-Type": "application/json",
        "accept": "application/json",
        "client": "angular_web_0.0.2",
        "x-retail-brand": "lo",
        "x-platform": "omniweb",
        "x-delivery-mode": mode,
        "x-device-os": "Web",
        "x-device-web-platform": "desktop_web",
        "x-domain": cookies.get("App_Cache_CitySlug", "moscow"),
        "deviceid": cookies.get("Utk_DvcGuid", ""),
        "x-device-id": cookies.get("Utk_DvcGuid", ""),
        "sessiontoken": cookies.get("Utk_SessionToken", ""),
        "x-user-session-id": cookies.get("UserSessionId", ""),
    }


# Эндпоинт выбора магазина в серверной сессии (перехвачен снифером).
# Магазин Лента держит по sessiontoken, не в куке — переключаем этим запросом.
LENTA_SET_URL = "https://lenta.com/api-gateway/v1/delivery/mode/set"


async def lenta_set_store(page, headers, store_id, mode="pickup"):
    """Переключает магазин в серверной сессии Ленты (в ОДНОМ окне).
    Возвращает HTTP-статус (200 = переключилось). headers — из lenta_build_headers.
    После успешного вызова lenta_search отдаёт каталог этого магазина."""
    hdr = dict(headers); hdr["x-delivery-mode"] = mode
    body = json.dumps({"type": mode, "storeId": int(store_id)})
    js = f"""
        async () => {{
            try {{
                const r = await fetch("{LENTA_SET_URL}", {{
                    method: "POST", headers: {json.dumps(hdr)},
                    body: {json.dumps(body)}, credentials: "include"
                }});
                return r.status;
            }} catch(e) {{ return 0; }}
        }}
    """
    for _ in range(3):
        try:
            return await page.evaluate(js)
        except Exception as e:
            if "context was destroyed" in str(e).lower() or "navigation" in str(e).lower():
                await page.wait_for_timeout(1500)
                continue
            raise
    return 0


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
    throttle_retry = 0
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
        # 429/503 — троттлинг Ленты при массовом сборе (много магазинов подряд).
        # Ждём с нарастающей паузой и повторяем этот же offset (до 4 раз).
        if status in (429, 503):
            if throttle_retry < 3:
                throttle_retry += 1
                # rate-limit Ленты снимается окном ~минута — ждём сразу подольше,
                # мелкими паузами (2-8с) его не пересидеть.
                print(f"  [{label}] HTTP {status} — пауза 15с, повтор {throttle_retry}/3")
                await page.wait_for_timeout(15000)
                continue
            print(f"  [{label}] HTTP {status} — лимит не спал, пропускаю")
            break
        if status != 200 or not data:
            snippet = result.get("text") or result.get("error") or ""
            print(f"  [{label}] HTTP {status} {snippet}")
            break
        throttle_retry = 0

        batch = lenta_parse(data)
        all_products.extend(batch)
        total = data.get("total", 0)
        print(f"  [{label}] offset={offset} +{len(batch)} (всего={total})")

        offset += 40
        if offset >= total or not batch:
            break

    return dedupe(all_products)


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
        # поэтому запускаем последовательно на одной странице.
        # Лента и Окей блокируют автобраузер — собираются через реальный
        # Chrome отдельными скриптами (lenta_*_parser, okey_parser).
        await run_magnit(context, page, results)
        await run_auchan(context, page, results)

        await browser.close()
    return results


async def main():
    print("=" * 55)
    print("  Парсер Кнорр — Магнит + Лента + Ашан")
    print("=" * 55)

    results = await scrape_all(headless=False)

    # -- Сохраняем всё в один Excel, каждый магазин — отдельный лист --
    # pandas нужен только здесь (ручной запуск) — импортируем лениво,
    # чтобы конвейер и сервер без pandas работали.
    import pandas as pd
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
