#!/usr/bin/env python3
"""
Ищет товары внутри __NEXT_DATA__ (Next.js) на текущей странице debug-Chrome.
Для магазинов на Next.js (Глобус и т.п.), где товары встроены в JSON страницы.

Использование:
  открой поиск бренда в debug-Chrome (порт 9230), потом:
  python3 diag_next.py [порт]
Выведет путь до массива товаров, его размер, ключи и 2 примера.
"""
import asyncio
import json
import sys
from playwright.async_api import async_playwright


async def main():
    port = sys.argv[1] if len(sys.argv) > 1 else "9230"
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(f"http://localhost:{port}")
        except Exception as e:
            print(f"Не удалось подключиться к Chrome на :{port}: {e}")
            return
        ctx = browser.contexts[0] if browser.contexts else None
        if not ctx or not ctx.pages:
            print("Нет открытых вкладок.")
            return
        page = ctx.pages[-1]
        print("URL:", page.url)

        info = await page.evaluate(r"""
        () => {
          const el = document.getElementById('__NEXT_DATA__');
          if (!el) return {error: 'нет __NEXT_DATA__ (не Next.js?)'};
          let data;
          try { data = JSON.parse(el.textContent); }
          catch (e) { return {error: 'JSON parse: ' + e}; }

          const found = [];
          function looksProduct(o) {
            if (!o || typeof o !== 'object') return false;
            const k = Object.keys(o);
            const name = k.some(x => /name|title|наимен/i.test(x));
            const price = k.some(x => /price|цена|cost/i.test(x));
            return name && price;
          }
          function walk(obj, path) {
            if (found.length >= 4) return;
            if (Array.isArray(obj)) {
              if (obj.length && looksProduct(obj[0])) {
                found.push({ path, count: obj.length,
                             keys: Object.keys(obj[0]), sample: obj.slice(0, 2) });
                return;
              }
              for (let i = 0; i < obj.length; i++) walk(obj[i], path + '[' + i + ']');
            } else if (obj && typeof obj === 'object') {
              for (const k in obj) walk(obj[k], path + '.' + k);
            }
          }
          walk(data, '');
          return { found, topKeys: Object.keys(data.props?.pageProps || data.props || data) };
        }
        """)
        print(json.dumps(info, ensure_ascii=False, indent=2)[:6000])


if __name__ == "__main__":
    asyncio.run(main())
