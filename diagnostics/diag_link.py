#!/usr/bin/env python3
"""Дамп ссылок товаров /product/ (текст + HTML). python3 diag_link.py [порт]"""
import asyncio
import json
import sys
from playwright.async_api import async_playwright


async def main():
    port = sys.argv[1] if len(sys.argv) > 1 else "9230"
    async with async_playwright() as pw:
        browser = await pw.chromium.connect_over_cdp(f"http://localhost:{port}")
        page = browser.contexts[0].pages[-1]
        print("URL:", page.url)
        info = await page.evaluate(r"""
        () => {
          const links = [...document.querySelectorAll('a[href*="/product/"]')].slice(0, 4);
          return links.map(a => ({
            href: a.getAttribute('href'),
            text: (a.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 140),
            cls: '' + (a.className || ''),
            html: (a.outerHTML || '').slice(0, 1300)
          }));
        }
        """)
        print(json.dumps(info, ensure_ascii=False, indent=2)[:5000])


if __name__ == "__main__":
    asyncio.run(main())
