#!/usr/bin/env python3
"""
Локальный дашборд с ценами Кнорр по магазинам.

Запуск:
    pip3 install flask
    python3 app.py
Открыть: http://localhost:5050
"""

import io
import os
from flask import Flask, render_template, request, send_file, jsonify, Response

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.chart import BarChart, Reference

import db
from db import (
    ensure_db, get_all_dates, get_stores, get_rows_with_change,
    get_product_history, get_store_daily_avg, get_categories, get_category_bar,
    get_position_compare, get_matrix, get_heatmap,
    get_store_index, get_best_prices, get_price_spread, get_top_discounts,
    get_discount_depth, get_historical_lows, get_period_movers, get_inflation_index,
    get_exclusives, get_assortment_changes,
)

app = Flask(__name__)

# -- Пароль на вход (для сервера). Локально не задан → доступ без пароля. --
KNORR_USER = os.environ.get("KNORR_USER", "knorr")
KNORR_PASSWORD = os.environ.get("KNORR_PASSWORD")  # задаётся на сервере


@app.before_request
def _require_auth():
    if not KNORR_PASSWORD:
        return  # локальный запуск — без пароля
    a = request.authorization
    if not a or a.username != KNORR_USER or a.password != KNORR_PASSWORD:
        return Response("Требуется вход", 401,
                        {"WWW-Authenticate": 'Basic realm="Knorr"'})


@app.before_request
def _set_brand():
    # Бренд берётся из ?brand= и определяет, с какой базой работать.
    db.set_brand(request.args.get("brand") or "Кнорр")


@app.context_processor
def _inject_brand():
    # brand / brands доступны во ВСЕХ шаблонах без правки каждого render_template.
    return {"brand": db.current_brand(), "brands": list(db.BRANDS.keys())}


@app.after_request
def _security_headers(resp):
    # Заголовки безопасности (defense-in-depth). Добавлено по итогам ручного
    # пентеста: SQLi/XSS не найдено, но защитные заголовки отсутствовали.
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; object-src 'none'"
    )
    return resp


@app.route("/")
def index():
    ensure_db()
    dates = get_all_dates()
    if not dates:
        return render_template("index.html", dates=[], date=None, stores=["Все"],
                               categories=["Все"], store="Все", category="Все",
                               rows=[], products=[], prev=None, stats=None, ups=[], downs=[],
                               bar={"data": [], "title": ""})

    date = request.args.get("date") or dates[0]
    if date not in dates:                 # защита от кривого ?date=
        date = dates[0]
    stores = ["Все"] + get_stores(date)
    categories = ["Все"] + get_categories(date)
    store = request.args.get("store") or "Все"
    if store not in stores:
        store = "Все"
    category = request.args.get("category") or "Все"
    if category not in categories:
        category = "Все"

    rows, prev = get_rows_with_change(date, store)
    if category != "Все":
        rows = [r for r in rows if r["category"] == category]

    # Топы — по % изменения (сравнимо между категориями)
    ups   = sorted([r for r in rows if r["direction"] == "up"],
                   key=lambda r: r["pct"] or 0, reverse=True)[:8]
    downs = sorted([r for r in rows if r["direction"] == "down"],
                   key=lambda r: r["pct"] or 0)[:8]

    prices = [r["price_discount"] for r in rows if r["price_discount"]]
    stats = {
        "total": db.distinct_count([r["name"] for r in rows]),  # уникальных товаров
        "raw":   len(rows),                                     # всего позиций по магазинам
        "up":    sum(1 for r in rows if r["direction"] == "up"),
        "down":  sum(1 for r in rows if r["direction"] == "down"),
        "new":   sum(1 for r in rows if r["direction"] == "new"),
        "avg":   round(sum(prices) / max(1, len(prices)), 2),
    }
    bar = get_category_bar(date, category)
    products = db.dedupe_by_product(rows)   # таблица — по одному ряду на уникальный товар

    return render_template("index.html", dates=dates, date=date, stores=stores,
                           categories=categories, store=store, category=category,
                           rows=rows, products=products, prev=prev, stats=stats,
                           ups=ups, downs=downs, bar=bar)


@app.route("/analytics")
def analytics():
    ensure_db()
    dates = get_all_dates()
    if not dates:
        return render_template("analytics.html", dates=[], date=None,
                               categories=["Все"], category="Все")

    date = request.args.get("date") or dates[0]
    if date not in dates:                 # защита от кривого ?date=
        date = dates[0]
    categories = ["Все"] + get_categories(date)
    category = request.args.get("category") or "Все"
    if category not in categories:
        category = "Все"

    best = get_best_prices(date, category)
    best_savings = sorted(best, key=lambda x: -x["save_pct"])[:12]
    ups, downs, period_base = get_period_movers(date, 7)

    return render_template(
        "analytics.html",
        dates=dates, date=date, categories=categories, category=category,
        store_index=get_store_index(date),
        top_discounts=get_top_discounts(date, category),
        discount_depth=get_discount_depth(date),
        spread=get_price_spread(date, category),
        best_savings=best_savings,
        hist_lows=get_historical_lows(date),
        period_ups=ups, period_downs=downs, period_base=period_base,
        inflation=get_inflation_index(),
        exclusives=get_exclusives(date),
        appeared=get_assortment_changes(date)[0],
        disappeared=get_assortment_changes(date)[1],
    )


def _heat_color(ratio):
    """0 (дёшево) → зелёный, 0.5 → янтарный, 1 (дорого) → красный."""
    g0, a0 = (0x15, 0x80, 0x3d), (0xb4, 0x53, 0x09)   # green-700 → amber-700
    a1, r1 = (0xb4, 0x53, 0x09), (0xb9, 0x1c, 0x1c)   # amber-700 → red-700
    if ratio <= 0.5:
        t = ratio / 0.5; c0, c1 = g0, a0
    else:
        t = (ratio - 0.5) / 0.5; c0, c1 = a1, r1
    r = int(c0[0] + (c1[0] - c0[0]) * t)
    g = int(c0[1] + (c1[1] - c0[1]) * t)
    b = int(c0[2] + (c1[2] - c0[2]) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


@app.route("/heatmap")
def heatmap():
    ensure_db()
    dates = get_all_dates()
    if not dates:
        return render_template("heatmap.html", dates=[], date=None,
                               categories=["Все"], category="Все", stores=[], rows=[])

    date = request.args.get("date") or dates[0]
    if date not in dates:
        date = dates[0]
    categories = ["Все"] + get_categories(date)
    category = request.args.get("category") or "Все"
    if category not in categories:
        category = "Все"

    data = get_heatmap(date, category)
    for row in data["rows"]:
        for cell in row["cells"].values():
            if cell:
                cell["color"] = _heat_color(cell["ratio"])
    return render_template("heatmap.html", dates=dates, date=date,
                           categories=categories, category=category,
                           stores=data["stores"], rows=data["rows"])


@app.route("/api/history")
def api_history():
    store = request.args.get("store", "")
    name = request.args.get("name", "")
    return jsonify(get_product_history(store, name))


@app.route("/api/overview")
def api_overview():
    return jsonify(get_store_daily_avg())


@app.route("/api/position")
def api_position():
    date = request.args.get("date") or (get_all_dates() or [None])[0]
    name = request.args.get("name", "")
    res = get_position_compare(date, name)
    # какие сети можно развернуть по физическим магазинам (Магнит у дома, Лента…)
    res["breakdown"] = db.breakdown_parents(date) if date else []
    return jsonify(res)


@app.route("/api/breakdown")
def api_breakdown():
    date = request.args.get("date") or (get_all_dates() or [None])[0]
    store = request.args.get("store", "")
    name = request.args.get("name", "")
    return jsonify(db.get_breakdown(date, store, name) if date else [])


# Только СТАНДАРТНЫЕ цвета Excel (из базовой палитры color-picker'а).
XL_BLUE   = "0070C0"   # Standard: синий  (шапка)
XL_GREEN  = "00B050"   # Standard: зелёный (шапка магазинов)
XL_PURPLE = "7030A0"   # Standard: фиолетовый (шапка средних)
XL_LGREEN = "E2EFDA"   # тема Lighter 80%: светло-зелёный (промо)
XL_LGRAY  = "F2F2F2"   # тема Darker 5%: светло-серый (обычная)
XL_PEACH  = "FCE4D6"   # тема Lighter 80%: бежево-персиковый (разделитель)
XL_GOOD   = "C6E0B4"   # тема: светло-зелёный (подсветка выгодного)
# Встроенные стили Excel «Плохой/Хороший» — для подсветки изменений цен
XL_UP_FILL,   XL_UP_FONT   = "FFC7CE", "9C0006"   # подорожало: светло-красный
XL_DOWN_FILL, XL_DOWN_FONT = "A9D08E", "1F4E1F"   # подешевело: зелёный (потемнее — заметнее)
XL_NEW_FILL,  XL_NEW_FONT  = "DDEBF7", "1F4E78"   # появилось: светло-синий
XL_GONE_FILL, XL_GONE_FONT = "F2F2F2", "595959"   # пропало: серый


def _write_matrix_sheet(ws, m):
    """Заполняет лист матрицей цен: товары × магазины (промо/обычная)."""
    stores, rows = m["stores"], m["rows"]

    hdr_font   = Font(bold=True, color="FFFFFF", size=11)
    sub_font   = Font(bold=True, size=10)
    name_font  = Font(size=10)
    center     = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left       = Alignment(horizontal="left", vertical="center", wrap_text=True)
    store_fill = PatternFill("solid", fgColor=XL_GREEN)
    promo_fill = PatternFill("solid", fgColor=XL_LGREEN)
    reg_fill   = PatternFill("solid", fgColor=XL_LGRAY)
    corner_fill= PatternFill("solid", fgColor=XL_BLUE)
    beige_fill = PatternFill("solid", fgColor=XL_PEACH)   # разделитель между категориями
    avg_hdr_fill = PatternFill("solid", fgColor=XL_PURPLE) # шапка столбцов средних
    avg_p_fill = PatternFill("solid", fgColor=XL_LGREEN)
    avg_r_fill = PatternFill("solid", fgColor=XL_LGRAY)
    up_fill    = PatternFill("solid", fgColor=XL_UP_FILL)    # подорожало
    down_fill  = PatternFill("solid", fgColor=XL_DOWN_FILL)  # подешевело
    up_font    = Font(size=10, bold=True, color=XL_UP_FONT)
    down_font  = Font(size=10, bold=True, color=XL_DOWN_FONT)
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    avgcol = 3 + len(stores) * 2                          # первый столбец средних

    # -- Шапка --
    ws.merge_cells("A1:A2"); ws.merge_cells("B1:B2")
    ws["A1"] = "Категория"; ws["B1"] = "Товар"
    for cell in ("A1", "B1"):
        ws[cell].font = hdr_font; ws[cell].alignment = center
        ws[cell].fill = corner_fill; ws[cell].border = border

    col = 3
    for s in stores:
        c1 = get_column_letter(col); c2 = get_column_letter(col + 1)
        ws.merge_cells(f"{c1}1:{c2}1")
        top = ws[f"{c1}1"]; top.value = s
        top.font = hdr_font; top.alignment = center; top.fill = store_fill; top.border = border
        ws[f"{c2}1"].border = border; ws[f"{c2}1"].fill = store_fill
        p = ws[f"{c1}2"]; p.value = "промо"; p.font = sub_font; p.alignment = center; p.fill = promo_fill; p.border = border
        r = ws[f"{c2}2"]; r.value = "обычная"; r.font = sub_font; r.alignment = center; r.fill = reg_fill; r.border = border
        col += 2

    # -- Столбцы средних по строке (крайние справа): Ср. промо | Ср. обычная --
    for j, label in enumerate(("Ср. промо", "Ср. обычная")):
        cl = get_column_letter(avgcol + j)
        ws.merge_cells(f"{cl}1:{cl}2")
        h = ws[f"{cl}1"]; h.value = label; h.font = hdr_font; h.alignment = center
        h.fill = avg_hdr_fill; h.border = border
        ws[f"{cl}2"].border = border; ws[f"{cl}2"].fill = avg_hdr_fill

    # -- Данные (с бежевой пустой строкой-разделителем между категориями) --
    ncols = 2 + len(stores) * 2 + 2
    row = 3
    prev_cat = None
    for item in rows:
        if prev_cat is not None and item["category"] != prev_cat:
            for c in range(1, ncols + 1):
                ws.cell(row, c).fill = beige_fill
            ws.row_dimensions[row].height = 10
            row += 1
        a = ws.cell(row, 1, item["category"]); a.font = name_font; a.alignment = left; a.border = border
        b = ws.cell(row, 2, item["name"]);     b.font = name_font; b.alignment = left; b.border = border
        col = 3
        for s in stores:
            cell = item["cells"].get(s)
            pm = rg = None
            if cell:
                pm, rg = cell["promo"], cell["regular"]
                if pm is not None and rg is not None and abs(pm - rg) < 0.005:
                    pm = None          # нет скидки → цена только в «обычная», «промо» пусто
            cp = ws.cell(row, col, pm)
            cr = ws.cell(row, col + 1, rg)
            for cc, fill in ((cp, promo_fill), (cr, reg_fill)):
                cc.alignment = center; cc.border = border; cc.fill = fill
                cc.number_format = "0.00 ₽"
            # Подсветка изменения vs прошлый сбор: красим ячейку с ТЕКУЩЕЙ
            # ценой (промо, если есть скидка, иначе обычную).
            if cell and cell.get("direction") in ("up", "down"):
                target = cp if pm is not None else cr
                if cell["direction"] == "up":
                    target.fill = up_fill; target.font = up_font
                else:
                    target.fill = down_fill; target.font = down_font
            col += 2
        # средние по строке — ФОРМУЛАМИ (видно и можно менять в Excel).
        # промо-ячейки строки: столбцы 3,5,7,… ; обычная: 4,6,8,…
        promo_refs = ",".join(f"{get_column_letter(3 + 2 * i)}{row}" for i in range(len(stores)))
        reg_refs   = ",".join(f"{get_column_letter(4 + 2 * i)}{row}" for i in range(len(stores)))
        cap = ws.cell(row, avgcol,     f'=IFERROR(AVERAGE({promo_refs}),"")')
        car = ws.cell(row, avgcol + 1, f'=IFERROR(AVERAGE({reg_refs}),"")')
        for cc, fill in ((cap, avg_p_fill), (car, avg_r_fill)):
            cc.alignment = center; cc.border = border; cc.fill = fill
            cc.font = sub_font; cc.number_format = "0.00 ₽"
        prev_cat = item["category"]
        row += 1

    # -- Легенда подсветки --
    lg = ws.cell(row + 1, 2, "Заливка цены:  красная — подорожало,  зелёная — подешевело  (vs прошлый сбор)")
    lg.font = Font(italic=True, size=9, color="808080")

    # -- Размеры и заморозка --
    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 46
    for i in range(3, avgcol + 2):
        ws.column_dimensions[get_column_letter(i)].width = 11
    ws.freeze_panes = "C3"  # шапка + первые два столбца зафиксированы
    ws.row_dimensions[1].height = 24


def _write_compare_sheet(ws, a, b, pairs):
    """Лист попарного сравнения двух брендов по ОДИНАКОВЫМ товарам + диаграмма."""
    hdr_font = Font(bold=True, color="FFFFFF", size=11)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor=XL_BLUE)
    good_fill = PatternFill("solid", fgColor=XL_GOOD)    # подсветка более дешёвого

    ws["A1"] = f"{a} vs {b} — по одинаковым товарам (средняя промо-цена по магазинам)"
    ws["A1"].font = Font(bold=True, size=13)

    r0 = 3
    headers = ["Категория", "Товар", f"{a}, ₽", f"{b}, ₽", "Разница, ₽", "Выгоднее", "Экономия, %"]
    for j, h in enumerate(headers):
        c = ws.cell(r0, j + 1, h); c.font = hdr_font; c.alignment = center
        c.fill = head_fill; c.border = border

    # цены (C,D) — значения; разница/выгоднее/экономия — ФОРМУЛАМИ по C и D.
    a_esc = a.replace('"', '""'); b_esc = b.replace('"', '""')
    row = r0 + 1
    for p in pairs:
        rr = row
        c1 = ws.cell(rr, 1, p["category"]);  c1.border = border; c1.alignment = left
        c2 = ws.cell(rr, 2, p["name_a"]);    c2.border = border; c2.alignment = left
        cA = ws.cell(rr, 3, p["promo_a"]);   cA.number_format = "0.00 ₽"
        cB = ws.cell(rr, 4, p["promo_b"]);   cB.number_format = "0.00 ₽"
        cD = ws.cell(rr, 5, f"=C{rr}-D{rr}"); cD.number_format = "+0.00 ₽;-0.00 ₽"
        cW = ws.cell(rr, 6, f'=IF(C{rr}<D{rr},"{a_esc}",IF(C{rr}>D{rr},"{b_esc}","="))')
        cP = ws.cell(rr, 7, f"=IFERROR(ABS(C{rr}-D{rr})/MAX(C{rr},D{rr})*100,0)")
        cP.number_format = "0.0"
        for c in (cA, cB, cD, cW, cP):
            c.border = border; c.alignment = center
        cW.alignment = left
        if p["cheaper"] == a:
            cA.fill = good_fill
        elif p["cheaper"] == b:
            cB.fill = good_fill
        row += 1

    # -- сводка --
    ca = [p["pct"] for p in pairs if p["cheaper"] == a]
    cb = [p["pct"] for p in pairs if p["cheaper"] == b]
    row += 1
    ws.cell(row, 1, "ИТОГО").font = Font(bold=True)
    summ = (f"{a} дешевле в {len(ca)} товарах (в ср. на {round(sum(ca)/len(ca),1) if ca else 0}%); "
            f"{b} дешевле в {len(cb)} (в ср. на {round(sum(cb)/len(cb),1) if cb else 0}%); "
            f"всего сопоставлено {len(pairs)}.")
    ws.cell(row, 2, summ).font = Font(italic=True)

    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 46
    for col in "CDEFG":
        ws.column_dimensions[col].width = 12
    ws.freeze_panes = "A4"

    # -- диаграмма: промо-цена по товарам, два бренда --
    if pairs:
        chart = BarChart(); chart.type = "col"; chart.height = 9; chart.width = 26
        chart.title = f"{a} vs {b}: промо-цена по товарам"
        chart.y_axis.title = "₽"
        data = Reference(ws, min_col=3, max_col=4, min_row=r0, max_row=r0 + len(pairs))
        cats = Reference(ws, min_col=2, min_row=r0 + 1, max_row=r0 + len(pairs))
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        ws.add_chart(chart, "I3")


def _write_analytics_sheet(ws, brand_cat_avg, brands, brand_avg_col):
    """Средняя промо-цена по категориям для каждого бренда + сгруппированная диаграмма.
    Значения — ФОРМУЛАМИ AVERAGEIF со ссылкой на столбец «Ср. промо» листа бренда."""
    hdr_font = Font(bold=True, color="FFFFFF", size=11)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor=XL_GREEN)

    ws["A1"] = "Средняя цена (обычная) по категориям — по брендам"
    ws["A1"].font = Font(bold=True, size=13)

    cats = sorted({c for m in brand_cat_avg.values() for c in m})
    r0 = 3
    ws.cell(r0, 1, "Категория").font = hdr_font
    ws.cell(r0, 1).fill = head_fill; ws.cell(r0, 1).alignment = center; ws.cell(r0, 1).border = border
    for j, br in enumerate(brands):
        c = ws.cell(r0, j + 2, br); c.font = hdr_font; c.fill = head_fill
        c.alignment = center; c.border = border
    for i, cat in enumerate(cats):
        rr = r0 + 1 + i
        a = ws.cell(rr, 1, cat); a.border = border
        for j, br in enumerate(brands):
            col = brand_avg_col.get(br)
            if col and cat in brand_cat_avg.get(br, {}):
                sheet = "'" + br.replace("'", "''") + "'"   # экранируем имя листа
                val = (f"=IFERROR(AVERAGEIF({sheet}!$A:$A,$A{rr},"
                       f"{sheet}!${col}:${col}),\"\")")
            else:
                val = None
            c = ws.cell(rr, j + 2, val); c.border = border; c.alignment = center
            c.number_format = "0.00 ₽"
    ws.column_dimensions["A"].width = 20
    for j in range(len(brands)):
        ws.column_dimensions[get_column_letter(j + 2)].width = 13

    if cats:
        chart = BarChart(); chart.type = "col"; chart.height = 11; chart.width = 26
        chart.title = "Средняя цена (обычная) по категориям"
        chart.y_axis.title = "₽"
        data = Reference(ws, min_col=2, max_col=1 + len(brands), min_row=r0, max_row=r0 + len(cats))
        catref = Reference(ws, min_col=1, min_row=r0 + 1, max_row=r0 + len(cats))
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(catref)
        ws.add_chart(chart, get_column_letter(len(brands) + 4) + "3")


def _write_changes_sheet(ws, data):
    """Лист «Изменения»: по каждому бренду — подорожало / подешевело /
    появилось / пропало (vs прошлый сбор). data — список dict по брендам."""
    center = Alignment(horizontal="center", vertical="center")
    left   = Alignment(horizontal="left", vertical="center", wrap_text=True)
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    brand_fill = PatternFill("solid", fgColor=XL_BLUE)

    ws["A1"] = "Изменения цен и ассортимента — по сравнению с прошлым сбором"
    ws["A1"].font = Font(bold=True, size=13)
    row = 3

    def _section(title, fill_hex, font_hex, headers):
        nonlocal row
        c = ws.cell(row, 1, title)
        c.font = Font(bold=True, size=11, color=font_hex)
        c.fill = PatternFill("solid", fgColor=fill_hex)
        for j in range(2, 6):
            ws.cell(row, j).fill = PatternFill("solid", fgColor=fill_hex)
        row += 1
        for j, h in enumerate(headers):
            hc = ws.cell(row, j + 1, h)
            hc.font = Font(bold=True, size=10); hc.border = border; hc.alignment = center
        row += 1

    def _empty():
        nonlocal row
        ws.cell(row, 1, "— нет").font = Font(italic=True, size=10, color="808080")
        row += 1

    for d in data:
        # -- заголовок бренда --
        b = ws.cell(row, 1, d["brand"])
        b.font = Font(bold=True, size=12, color="FFFFFF"); b.fill = brand_fill
        for j in range(2, 6):
            ws.cell(row, j).fill = brand_fill
        ws.cell(row, 5, d["date"]).font = Font(size=10, color="FFFFFF")
        row += 1

        # -- подорожало --
        _section(f"▲ Подорожало ({len(d['ups'])})", XL_UP_FILL, XL_UP_FONT,
                 ["Магазин", "Товар", "Было, ₽", "Стало, ₽", "Изм. %"])
        for r in d["ups"]:
            ws.cell(row, 1, r["store"]).border = border
            n = ws.cell(row, 2, r["name"]); n.border = border; n.alignment = left
            c1 = ws.cell(row, 3, r["prev_discount"]); c2 = ws.cell(row, 4, r["price_discount"])
            # процент — ФОРМУЛОЙ по «Было»/«Стало»: видно, что и откуда считается
            c3 = ws.cell(row, 5, f'=IFERROR((D{row}-C{row})/C{row}*100,"")')
            for cc in (c1, c2): cc.number_format = "0.00 ₽"; cc.border = border; cc.alignment = center
            c3.number_format = '+0.0"%";-0.0"%"'; c3.border = border; c3.alignment = center
            c3.font = Font(bold=True, color=XL_UP_FONT)
            row += 1
        if not d["ups"]: _empty()
        row += 1

        # -- подешевело --
        _section(f"▼ Подешевело ({len(d['downs'])})", XL_DOWN_FILL, XL_DOWN_FONT,
                 ["Магазин", "Товар", "Было, ₽", "Стало, ₽", "Изм. %"])
        for r in d["downs"]:
            ws.cell(row, 1, r["store"]).border = border
            n = ws.cell(row, 2, r["name"]); n.border = border; n.alignment = left
            c1 = ws.cell(row, 3, r["prev_discount"]); c2 = ws.cell(row, 4, r["price_discount"])
            # процент — ФОРМУЛОЙ по «Было»/«Стало»: видно, что и откуда считается
            c3 = ws.cell(row, 5, f'=IFERROR((D{row}-C{row})/C{row}*100,"")')
            for cc in (c1, c2): cc.number_format = "0.00 ₽"; cc.border = border; cc.alignment = center
            c3.number_format = '+0.0"%";-0.0"%"'; c3.border = border; c3.alignment = center
            c3.font = Font(bold=True, color=XL_DOWN_FONT)
            row += 1
        if not d["downs"]: _empty()
        row += 1

        # -- появилось --
        _section(f"● Появилось ({len(d['appeared'])})", XL_NEW_FILL, XL_NEW_FONT,
                 ["Магазин", "Товар", "Цена, ₽", "", ""])
        for r in d["appeared"]:
            ws.cell(row, 1, r["store"]).border = border
            n = ws.cell(row, 2, r["name"]); n.border = border; n.alignment = left
            c = ws.cell(row, 3, r["price"]); c.number_format = "0.00 ₽"; c.border = border; c.alignment = center
            row += 1
        if not d["appeared"]: _empty()
        row += 1

        # -- пропало --
        _section(f"○ Пропало ({len(d['disappeared'])})", XL_GONE_FILL, XL_GONE_FONT,
                 ["Магазин", "Товар", "", "", ""])
        for r in d["disappeared"]:
            ws.cell(row, 1, r["store"]).border = border
            n = ws.cell(row, 2, r["name"]); n.border = border; n.alignment = left
            row += 1
        if not d["disappeared"]: _empty()
        row += 2   # отступ перед следующим брендом

    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 56
    for col in "CDE":
        ws.column_dimensions[col].width = 11
    ws.freeze_panes = "A2"


@app.route("/export")
def export():
    req_date = request.args.get("date")

    wb = Workbook()
    wb.remove(wb.active)          # уберём дефолтный лист — добавим по листу на бренд
    used_date = None
    brand_cat_avg = {}           # {бренд: {категория: средняя промо}} — для аналитики
    brand_avg_col = {}           # {бренд: буква столбца «Ср. промо» на его листе}
    changes_data = []            # по брендам: подорожало/подешевело/появилось/пропало

    # Каждый бренд — на свой лист, со своей матрицей (все категории, все магазины).
    for brand in db.BRANDS:
        db.set_brand(brand)
        ensure_db()
        dates = get_all_dates()
        if not dates:
            continue             # у бренда ещё нет данных — лист не создаём
        d = req_date if req_date in dates else dates[0]
        used_date = used_date or d
        ws = wb.create_sheet(title=brand[:31])
        m = get_matrix(d, "Все")
        # Порядок категорий под бренд: у Кнорр/Магги супы→специи,
        # у Hellmann's/Heinz кетчуп/майонез→соусы (см. db.CATEGORY_ORDER).
        m["rows"].sort(key=lambda r: (db.category_rank(r["category"]), r["name"]))
        _write_matrix_sheet(ws, m)
        brand_avg_col[brand] = get_column_letter(3 + 2 * len(m["stores"]) + 1)  # столбец «Ср. обычная»
        # средняя промо-цена по категориям (для листа аналитики)
        agg = {}
        for v in db.product_avgs(d).values():
            if v["promo"] is not None:
                agg.setdefault(v["category"], []).append(v["promo"])
        brand_cat_avg[brand] = {c: round(sum(x) / len(x), 2) for c, x in agg.items()}
        # изменения vs прошлый сбор — для листа «Изменения»
        rows_ch, _prev = get_rows_with_change(d)
        appeared, disappeared = get_assortment_changes(d)
        changes_data.append({
            "brand": brand, "date": d,
            "ups":   sorted([r for r in rows_ch if r["direction"] == "up"],
                            key=lambda r: -(r["pct"] or 0)),
            "downs": sorted([r for r in rows_ch if r["direction"] == "down"],
                            key=lambda r: (r["pct"] or 0)),
            "appeared": appeared, "disappeared": disappeared,
        })

    # -- Лист «Изменения» (подорожало/подешевело/появилось/пропало) --
    if changes_data:
        _write_changes_sheet(wb.create_sheet("Изменения"), changes_data)

    # -- Лист аналитики + попарные сравнения брендов --
    present = [b for b in db.BRANDS if b in brand_cat_avg]
    if present:
        _write_analytics_sheet(wb.create_sheet("Аналитика"), brand_cat_avg, present, brand_avg_col)
    for a, b in (("Кнорр", "Магги"), ("Hellmann's", "Heinz")):
        pairs = db.compare_brands(a, b)
        if pairs:
            _write_compare_sheet(wb.create_sheet(f"{a} vs {b}"[:31]), a, b, pairs)

    if not wb.sheetnames:        # совсем нет данных ни по одному бренду
        ws = wb.create_sheet("Нет данных")
        ws["A1"] = "Нет данных для выгрузки"

    db.set_brand("Кнорр")        # сброс активного бренда после выгрузки

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    fname = f"prices_{used_date or 'export'}.xlsx".replace(" ", "_")
    return send_file(buf, as_attachment=True, download_name=fname,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


if __name__ == "__main__":
    PORT = 5050  # 5000 на macOS занят AirPlay
    DEBUG = bool(os.environ.get("KNORR_DEBUG"))  # отладчик только по явному запросу
    print(f"Сайт запущен: http://localhost:{PORT}")
    app.run(host="127.0.0.1", port=PORT, debug=DEBUG)
