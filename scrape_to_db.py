#!/usr/bin/env python3
"""
Ежедневный сбор цен в базу.
Запускается вручную или по расписанию (launchd) каждый день в 9:00.

Собирает Магнит + Лента + Ашан и пишет в prices.db с сегодняшней датой (МСК).
Окей обновляется отдельно через okey_parser.py (нужен реальный Chrome).
"""

import asyncio
import db
from magnit_knorr_parser import scrape_all
from db import save_results

# Окей не входит в автосбор — блокирует автобраузер.
# headless=False надёжнее против защиты Ленты/Ашана.
HEADLESS = False


# Какие бренды собирать автоматически (Магнит + Ашан).
# Heinz — с правилом отбора (см. db._heinz_keep); Hellmann's — все товары бренда.
COLLECT_BRANDS = ["Кнорр", "Heinz", "Hellmann's", "Магги"]


async def main():
    # Собираем Магнит + Ашан по выбранным брендам (своя база на бренд).
    for brand in COLLECT_BRANDS:
        info = db.BRANDS[brand]
        db.set_brand(brand)
        print(f"\n##### Бренд: {brand} (поиск: {info['query']}) #####")
        results = await scrape_all(headless=HEADLESS, query=info["query"])
        date = save_results(results)
        total = sum(len(v) for v in results.values())
        print(f"  Сохранено {total} товаров ({brand}) за {date}")
        for store, items in results.items():
            print(f"    {store}: {len(items)}")
    # Сброс бренда на Кнорр — чтобы следующие шаги update_all (Окей/Лента,
    # тот же процесс) писали в базу Кнорра, а не в базу последнего бренда.
    db.set_brand("Кнорр")


if __name__ == "__main__":
    asyncio.run(main())
