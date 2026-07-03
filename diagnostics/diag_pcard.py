#!/usr/bin/env python3
"""Дамп карточки товара, цепляясь за ссылку /product/. python3 diag_pcard.py [порт]"""
import asyncio
import json
import sys
from playwright.async_api import async_playwright


async def main():
    port = sys.argv[1] if len(sys.argv) > 1 else "9230"
    async with async_playwright() as pw:
        browser = await pw.chromium.connect_over_cdp(f"http://localhost:{port}")
        ctx = browser.contexts[0]
        page = ctx.pages[-1]
        print("URL:", page.url)
        info = await page.evaluate(r"""
        () => {
          const links = [...document.querySelectorAll('a[href*="/product/"], a[href*="/p/"]')];
          const res = {productLinks: links.length};
          if (!links.length) return res;
          let el = links[0];
          for (let i = 0; i < 7 && el.parentElement; i++) {
            el = el.parentElement;
            if (/card|product|item|tile|catalog/i.test('' + (el.className || ''))) break;
          }
          res.cardClass = '' + (el.className || '');
          res.cardHtml = (el.outerHTML || '').slice(0, 2200);
          res.leaves = [...el.querySelectorAll('*')]
            .filter(e => e.children.length === 0 && (e.textContent || '').trim())
            .map(e => ({cls: ('' + (e.className || '')).slice(0, 50),
                        text: (e.textContent || '').trim().slice(0, 45)}));
          return res;
        }
        """)
        print(json.dumps(info, ensure_ascii=False, indent=2)[:5000])


if __name__ == "__main__":
    asyncio.run(main())
