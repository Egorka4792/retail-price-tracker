#!/usr/bin/env python3
"""
Снифер API Ленты: показывает запросы И ОТВЕТЫ к api-gateway.

Ищем запрос со списком точек самовывоза (адрес + storeId вместе),
чтобы сопоставить адреса ПрайсТюнера со storeId автоматически.

Запуск:
    python3 lenta_sniff.py [порт]

Ответы, где встречаются адреса/storeId, сохраняются в /tmp/lenta_resp_*.json
"""
import asyncio
import sys
from playwright.async_api import async_playwright

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9226
SKIP = ("catalog/items", "/pages/", "trackingevent", "clickstream", "otel", "traces")


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.connect_over_cdp(f"http://localhost:{PORT}")
        ctx = b.contexts[0] if b.contexts else await b.new_context()
        page = ctx.pages[-1] if ctx.pages else await ctx.new_page()

        print("=" * 60)
        print(f"  Слушаю запросы+ответы api-gateway на порту {PORT}.")
        print("  Открой/переоткрой список точек самовывоза.")
        print("=" * 60, flush=True)

        n = [0]

        def on_request(req):
            url = req.url
            if "lenta" not in url or "api-gateway" not in url:
                return
            if any(s in url.lower() for s in SKIP):
                return
            body = req.post_data or ""
            print(f"\n>>> {req.method} {url.split('lenta.com')[-1][:110]}", flush=True)
            if body:
                print(f"    тело: {body[:300]}", flush=True)

        async def on_response(resp):
            url = resp.url
            if "lenta" not in url or "api-gateway" not in url:
                return
            if any(s in url.lower() for s in SKIP):
                return
            try:
                text = await resp.text()
            except Exception:
                return
            # интересны ответы, где есть признаки адреса/списка точек
            low = text.lower()
            if any(w in low for w in ('"address"', '"storeid"', 'улиц', 'шоссе', 'проспект',
                                       'бульвар', '"stores"', '"points"', '"pickup"')) and len(text) > 60:
                n[0] += 1
                path = f"/tmp/lenta_resp_{n[0]}.json"
                open(path, "w").write(text)
                print(f"\n### ОТВЕТ с адресами/store: {url.split('lenta.com')[-1][:90]}", flush=True)
                print(f"    len={len(text)} → сохранён {path}", flush=True)
                print(f"    начало: {text[:200]}", flush=True)

        page.on("request", on_request)
        page.on("response", lambda r: asyncio.create_task(on_response(r)))
        while True:
            await asyncio.sleep(1)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nГотово.")
