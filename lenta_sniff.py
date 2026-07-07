#!/usr/bin/env python3
"""
Снифер API Ленты: ловит запрос, которым сайт ВЫБИРАЕТ магазин.

Зачем: магазин Лента держит в серверной сессии (не в куке) — подмена
куки каталог не переключает. Значит есть API-вызов «выбрать магазин».
Ловим его один раз, дальше сможем переключать магазины программно.

Запуск:
    python3 lenta_sniff.py          # порт 9226 по умолчанию
    python3 lenta_sniff.py 9227

Открой lenta.com в этом окне и РУКАМИ смени магазин/адрес.
Ловим ВСЕ запросы с телом (POST/PUT/PATCH) на любой домен Ленты,
кроме шумных (аналитика/catalog). Скинь вывод.
"""
import asyncio
import sys
from playwright.async_api import async_playwright

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9226

# домены-шумелки, которые точно не про выбор магазина
SKIP = ("google", "yandex", "mail.ru", "criteo", "flocktory", "mindbox",
        "gstatic", "doubleclick", "vk.com", "facebook", "sentry",
        "growthbook", "catalog/items", ".png", ".jpg", ".svg", ".css",
        ".woff", "/metric", "/collect", "/batch")


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.connect_over_cdp(f"http://localhost:{PORT}")
        ctx = b.contexts[0] if b.contexts else await b.new_context()
        page = ctx.pages[-1] if ctx.pages else await ctx.new_page()

        print("=" * 60)
        print(f"  Слушаю ВСЕ запросы с телом на порту {PORT}.")
        print("  Смени магазин/адрес на lenta.com руками.")
        print("=" * 60, flush=True)

        seen = set()

        def on_request(req):
            if req.method not in ("POST", "PUT", "PATCH"):
                return
            url = req.url
            if any(s in url.lower() for s in SKIP):
                return
            key = (req.method, url.split("?")[0])
            if key in seen:
                return
            seen.add(key)
            body = req.post_data or ""
            print(f"\n>>> {req.method} {url}", flush=True)
            if body:
                print(f"    тело: {body[:600]}", flush=True)
            # для запроса выбора магазина печатаем ВСЕ заголовки
            if "delivery/mode/set" in url or "/delivery/mode" in url:
                print("    --- ЗАГОЛОВКИ ---", flush=True)
                for k, v in req.headers.items():
                    print(f"    {k}: {v}", flush=True)

        page.on("request", on_request)
        while True:
            await asyncio.sleep(1)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nГотово.")
