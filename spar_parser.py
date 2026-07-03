#!/usr/bin/env python3
"""
СПАР (myspar.ru) — сбор цен через публичный поисковый API. Браузер не нужен.

API: GET https://search-myspar.ext-geoprod.1221sys.ru/?query=<бренд>&location=<магазин>&isWeb=true&limit=<n>
Ответ — JSON со списком products (name / price / price_old / brand).

Запуск:
    python3 spar_parser.py
Собирает Кнорр + Heinz + Hellmann's, пишет в базы брендов под магазином «СПАР».
ВАЖНО: нужен российский IP (VPN выкл).
"""
import json
import re
import urllib.parse
import urllib.request

import db
from db import save_results

SPAR_API      = "https://search-myspar.ext-geoprod.1221sys.ru/"
SPAR_LOCATION = "1508"        # магазин СПАР (location). Уточнить, что это Москва.
SPAR_LABEL    = "СПАР"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36")


def _price(s):
    """'139.9 ₽' -> '139.9'; '' -> ''."""
    if not s:
        return ""
    m = re.search(r"(\d[\d\s]*[.,]?\d*)", str(s).replace("\xa0", " "))
    return m.group(1).replace(" ", "").replace(",", ".").rstrip(".") if m else ""


def spar_search(query, location=SPAR_LOCATION, limit=100):
    params = urllib.parse.urlencode({
        "query": query, "location": location, "isWeb": "true", "limit": limit,
    })
    req = urllib.request.Request(
        SPAR_API + "?" + params,
        headers={"User-Agent": UA, "Origin": "https://myspar.ru",
                 "Referer": "https://myspar.ru/", "Accept": "*/*"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    out = []
    for p in data.get("products", []):
        out.append({
            "Название":        (p.get("name") or "").strip(),
            "Цена со скидкой": _price(p.get("price")),
            "Цена без скидки": _price(p.get("price_old")),
        })
    return out


def main():
    print("=" * 55)
    print("  СПАР × все бренды")
    print("=" * 55)
    for brand in db.BRANDS:
        db.set_brand(brand)
        q = db.BRANDS[brand]["query"]
        try:
            prods = spar_search(q)
        except Exception as e:
            print(f"  {brand}: ошибка запроса: {e}")
            continue
        kept = sum(1 for p in prods if db.keep_product(p["Название"]))
        date = save_results({SPAR_LABEL: prods})
        print(f"  {brand}: найдено {len(prods)}, подходит {kept} → записано за {date}")
        for p in prods[:6]:
            mark = "+" if db.keep_product(p["Название"]) else " "
            print(f"   {mark} {p['Цена со скидкой']} - {p['Название']}")
    db.set_brand("Кнорр")
    print("  Готово.")


if __name__ == "__main__":
    main()
