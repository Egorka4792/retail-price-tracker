#!/usr/bin/env python3
"""
Дамп структуры карточек товара на ТЕКУЩЕЙ странице debug-Chrome.
Нужен для магазинов с анти-ботом (читаем DOM реального браузера, как у Окея).

Использование:
  1) открой магазин + поиск бренда в debug-Chrome (см. команду запуска ниже),
     пройди проверку на бота руками, чтобы на странице были видны товары;
  2) python3 diag_cards.py [порт]      (по умолчанию 9230)

По выводу (классы карточек, цены, ссылки) я напишу парсер магазина.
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
            print("Нет открытых вкладок в этом Chrome.")
            return
        page = ctx.pages[-1]   # последняя активная вкладка
        print("URL:", page.url)

        info = await page.evaluate(r"""
        () => {
          const res = {url: location.href};
          // листовые элементы с ценой (₽ или руб)
          const rub = [...document.querySelectorAll('*')].filter(e =>
            e.children.length === 0 && /\d[\d\s.,]*\s*(₽|руб)/i.test(e.textContent || ''));
          res.priceCount = rub.length;
          res.priceSample = rub.slice(0, 6).map(e => ({
            cls: ('' + (e.className || '')).slice(0, 55),
            text: (e.textContent || '').trim().slice(0, 40)
          }));
          // ссылки на товары
          const links = [...document.querySelectorAll('a[href]')]
            .filter(a => /product|tovar|\/p\/|catalog|goods/i.test(a.getAttribute('href') || ''));
          res.productLinks = links.length;
          res.linkSample = links.slice(0, 5).map(a => a.getAttribute('href'));
          // карточка: от первой цены вверх к контейнеру со ссылкой
          let cardClass = '', cardHtml = '';
          if (rub.length) {
            let el = rub[0];
            for (let i = 0; i < 8 && el.parentElement; i++) {
              el = el.parentElement;
              if (el.querySelector('a[href]') &&
                  /card|product|item|tile|catalog|goods/i.test('' + (el.className || ''))) break;
            }
            cardClass = '' + (el.className || '');
            cardHtml = (el.outerHTML || '').slice(0, 1600);
          }
          res.cardClass = cardClass;
          res.cardHtml = cardHtml;
          return res;
        }
        """)
        print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
