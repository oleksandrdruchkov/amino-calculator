"""
AminoCalc — Protein Quality, Amino Acid Score & Complete Micronutrient Profiler.
WHO/FAO/UNU 2007 reference standard • 7 integrated world databases.
"""

import html
import io
import json
import re
from xml.sax.saxutils import escape as xml_escape

import altair as alt
import libsql_client
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from presets import PRESETS
from ui_state import keep_calculator_state

# ---------------------------------------------------------
# 1. PAGE CONFIGURATION & MOBILE-FIRST ADAPTIVE STYLES
# ---------------------------------------------------------
st.set_page_config(
    page_title="AminoCalc",
    page_icon="🥗",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
<style>
    .block-container {
        padding-top: 3.5rem !important;
        padding-bottom: 2.0rem !important;
        padding-left: 0.8rem !important;
        padding-right: 0.8rem !important;
    }
    div[data-testid="stMetric"] {
        background: rgba(125, 125, 125, 0.08) !important;
        border-radius: 8px !important;
        padding: 10px 14px !important;
        border: 1px solid rgba(125, 125, 125, 0.2) !important;
        margin-bottom: 8px !important;
    }
    div[data-testid="stMetricValue"] { font-size: 1.35rem !important; }
    div[data-testid="stMetricLabel"] { font-size: 0.85rem !important; opacity: 0.85; }
    .stButton button { width: 100% !important; border-radius: 6px !important; }
    .st-key-article_link a {
        justify-content: center;
        border: 1px solid rgba(125, 125, 125, 0.4);
        border-radius: 6px;
        padding: 0.5rem 1rem;
    }
    video { border-radius: 16px; background: #1a1917; }
</style>
""",
    unsafe_allow_html=True,
)

# Еталонний амінокислотний профіль ВООЗ/ФАО 2007, дорослі (мг на 1 г білка)
WHO_REFERENCE = {
    "Histidine": 15.0,
    "Isoleucine": 30.0,
    "Leucine": 59.0,
    "Lysine": 45.0,
    "Met + Cys": 22.0,
    "Phe + Tyr": 38.0,
    "Threonine": 23.0,
    "Tryptophan": 6.0,
    "Valine": 39.0,
}

# Добова потреба (мг/кг/день, WHO/FAO 2007)
WHO_DAILY_REQ_PER_KG = {
    "Histidine": 10.0,
    "Isoleucine": 20.0,
    "Leucine": 39.0,
    "Lysine": 30.0,
    "Met + Cys": 15.0,
    "Phe + Tyr": 25.0,
    "Threonine": 15.0,
    "Tryptophan": 4.0,
    "Valine": 26.0,
}

AA_GROUP_COLS = {
    "Histidine": ["histidine"],
    "Isoleucine": ["isoleucine"],
    "Leucine": ["leucine"],
    "Lysine": ["lysine"],
    "Met + Cys": ["methionine", "cystine"],
    "Phe + Tyr": ["phenylalanine", "tyrosine"],
    "Threonine": ["threonine"],
    "Tryptophan": ["tryptophan"],
    "Valine": ["valine"],
}
AA_COLS = [c for cols in AA_GROUP_COLS.values() for c in cols]

# Добові стандарти (DRI / RDA / AI та безпечні верхні межі UL)
# target = цільовий мінімум споживання (RDA/AI)
# ul = допустима верхня безпечна межа споживання (Tolerable Upper Intake Level), None якщо не встановлено
# is_ceiling = нутрієнт є суто межею обмеження (наприклад, натрій)
NUTRIENT_STANDARDS = {
    # Мінерали
    "calcium": {"target": 1000.0, "ul": 2500.0, "unit": "mg"},
    "iron": {"target": 14.0, "ul": 45.0, "unit": "mg"},
    "magnesium": {"target": 400.0, "ul": None, "unit": "mg"},  # UL 350 мг лише для фарм. добавок
    "phosphorus": {"target": 700.0, "ul": 4000.0, "unit": "mg"},
    "potassium": {"target": 3500.0, "ul": None, "unit": "mg"},  # Немає UL з їжі
    "sodium": {"target": None, "ul": 2000.0, "unit": "mg", "is_ceiling": True},
    "zinc": {"target": 11.0, "ul": 40.0, "unit": "mg"},
    "copper": {"target": 0.9, "ul": 10.0, "unit": "mg"},
    "selenium": {"target": 55.0, "ul": 400.0, "unit": "mcg"},
    # Вітаміни
    "vitamin_c": {"target": 90.0, "ul": 2000.0, "unit": "mg"},
    "thiamin_b1": {"target": 1.2, "ul": None, "unit": "mg"},  # Немає UL
    "riboflavin_b2": {"target": 1.3, "ul": None, "unit": "mg"},  # Немає UL
    "niacin_b3": {"target": 16.0, "ul": 35.0, "unit": "mg"},
    "vitamin_b6": {"target": 1.7, "ul": 100.0, "unit": "mg"},
    "folate_b9": {"target": 400.0, "ul": 1000.0, "unit": "mcg"},
    "vitamin_b12": {"target": 2.4, "ul": None, "unit": "mcg"},  # Немає UL
    "vitamin_a_rae": {"target": 900.0, "ul": 3000.0, "unit": "mcg"},
    "vitamin_e": {"target": 15.0, "ul": 1000.0, "unit": "mg"},
    "vitamin_d": {"target": 15.0, "ul": 100.0, "unit": "mcg"},
    "vitamin_k": {"target": 120.0, "ul": None, "unit": "mcg"},  # Немає UL
    # Клітковина
    "fiber": {"target": 30.0, "ul": None, "unit": "g"},  # Немає UL
}


def fmt(value, nd=1, unit=""):
    return "—" if value is None else f"{value:.{nd}f}{unit}"


# ---------------------------------------------------------
# 1b. ЕКСПОРТ: СТАТУСИ, ДРУК НА ОДИН АРКУШ A4 ТА PDF
# ---------------------------------------------------------
def shown_pct(pct):
    """Відсоток так, як він показаний у таблиці (без десяткових).

    Колір клітинки рахуємо від цього ж числа, щоб 99.9% не показувалось
    як «100%» з підсвіткою «Below 100%».
    """
    return int(f"{pct:.0f}")


def limit_explanation(limiting_aa, aas_ratio, adjusted_ratio, total_protein):
    """Пояснення простими словами, що саме обмежує лімітуюча амінокислота."""
    if total_protein <= 0:
        return ""
    if aas_ratio >= 1.0:
        return (
            "No limiting amino acid: every essential amino acid meets the WHO pattern, "
            "so the amino acid profile does not cap how much of this protein can be used. "
            "The last column then shows only the surplus above the WHO proportions."
        )
    usable = total_protein * adjusted_ratio
    dig_note = "" if abs(adjusted_ratio - aas_ratio) < 0.005 else " (digestibility included)"
    return (
        f"What the limit means: {limiting_aa} is at {aas_ratio * 100:.0f}% of the WHO "
        f"pattern. WHO requirements are daily, so this matters only if {limiting_aa} is "
        f"not topped up by other foods during the day: in that case about {usable:.1f} g "
        f"of the {total_protein:.1f} g of protein can be used to build body "
        f"protein{dig_note}, and the remaining {total_protein - usable:.1f} g is burned "
        f"as energy."
    )


def burned_share(score_ratio, aas_ratio):
    """Частка амінокислоти понад те, що дозволяє використати лімітуюча.

    Модель «бочки Лібіха»: на побудову білка йде кожна амінокислота лише в
    пропорції шаблону ВООЗ, помноженій на амінокислотний скор набору. Усе, що
    вище, у цій спрощеній моделі вважається спаленим на енергію.
    Повертає частку 0..1 від спожитої кількості цієї амінокислоти.
    """
    if not score_ratio or score_ratio <= 0:
        return 0.0
    return max(0.0, 1.0 - min(aas_ratio, 1.0) / score_ratio)


def last_col_texts(aas_ratio):
    """Заголовок і пояснення останньої колонки: є лімітуюча амінокислота чи ні."""
    if aas_ratio < 1.0:
        return (
            "Burned as energy if not balanced, %",
            "Burned as energy if not balanced",
            "share of this amino acid that cannot be used for building protein and is "
            "burned as energy if the limiting amino acid is not topped up by other foods "
            "during the day (WHO requirements are daily; simplified model).",
        )
    return (
        "Surplus above WHO pattern, %",
        "Surplus above WHO pattern",
        "share of this amino acid above the WHO proportions; there is no limiting amino "
        "acid here, so nothing needs to be topped up (simplified model).",
    )


def limiting_label(limiting_aa, aas_ratio):
    """Підпис лімітуючої амінокислоти для підсумку.

    Якщо скор 100% і більше, лімітуючої немає: показуємо лише ту, що має
    найнижчий показник.
    """
    if aas_ratio >= 1.0:
        return f"none (lowest: {limiting_aa})"
    return str(limiting_aa)


def quality_status(aa, score_pct, limiting_aa, aas_ratio):
    """Якість: не залежить від розміру порції."""
    if aa == limiting_aa and aas_ratio < 1.0:
        return "lim"
    return "low" if shown_pct(score_pct) < 100 else "ok"


def quantity_status(met_pct):
    """Кількість: % від добової норми для вашої ваги."""
    return "ok" if shown_pct(met_pct) >= 100 else "low"


def build_print_html(
    cart,
    aa_totals_mg,
    scores,
    limiting_aa,
    totals,
    weight_kg,
    target_protein,
    aas_ratio,
    weighted_dig,
    adjusted_ratio,
    auto_print=False,
):
    """Самодостатня HTML-сторінка формату A4."""
    e = html.escape

    food_rows = "".join(
        f"<tr><td>{e(str(it['name']))}</td>"
        f"<td class='n'>{it['grams']}</td>"
        f"<td class='n'>{(it.get('protein') or 0) * it['grams'] / 100:.1f}</td>"
        f"<td class='n'>{(it.get('calories') or 0) * it['grams'] / 100:.0f}</td>"
        f"<td class='n'>{it.get('dig', 1.0):.2f}</td></tr>"
        for it in cart
    )

    last_col_head, last_col_name, last_col_note = last_col_texts(aas_ratio)
    _head_words = last_col_head.split(" ")
    last_col_head_html = (
        e(" ".join(_head_words[:3])) + "<br>" + e(" ".join(_head_words[3:]))
        if aas_ratio < 1.0
        else e(" ".join(_head_words[:2])) + "<br>" + e(" ".join(_head_words[2:]))
    )

    aa_rows = ""
    for aa in WHO_REFERENCE:
        daily_mg = WHO_DAILY_REQ_PER_KG[aa] * weight_kg
        actual = aa_totals_mg[aa]
        met = actual / daily_mg * 100 if daily_mg else 0
        score = scores.get(aa, 0) * 100
        q_stat = quality_status(aa, score, limiting_aa, aas_ratio)
        n_stat = quantity_status(met)
        row_cls = "r-lim" if q_stat == "lim" else ""
        aa_rows += (
            f"<tr class='{row_cls}'><td>{e(aa)}</td>"
            f"<td class='n'>{actual:.0f}</td>"
            f"<td class='n'>{daily_mg:.0f}</td>"
            f"<td class='n'>{actual - daily_mg:+.0f}</td>"
            f"<td class='n s-{n_stat}'>{met:.0f}%</td>"
            f"<td class='n s-{q_stat}'>{score:.0f}%</td>"
            f"<td class='n'>{burned_share(scores.get(aa, 0), aas_ratio) * 100:.0f}%</td></tr>"
        )

    total_grams = sum(it["grams"] for it in cart)
    auto = (
        "window.addEventListener('load', function(){"
        " setTimeout(function(){ window.print(); }, 300); });"
        if auto_print
        else ""
    )

    return f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<title>AminoCalc — meal plan</title>
<style>
  @page {{ size: A4 portrait; margin: 10mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: Arial, sans-serif; color:#111; margin:0; font-size:11px; }}
  @media screen {{ body {{ margin:16px; }} }}
  #page {{ width:190mm; }}
  h1 {{ font-size:17px; margin:0 0 2px; }}
  h2 {{ font-size:12px; margin:10px 0 4px; border-bottom:1px solid #999; padding-bottom:2px; }}
  table {{ border-collapse:collapse; width:100%; }}
  th, td {{ border:1px solid #bbb; padding:2px 6px; text-align:left; }}
  th {{ background:#eee; }}
  td.n, th.n {{ text-align:right; }}
  tr.r-lim td {{ font-weight:bold; }}
  td.s-lim {{ background:#ef9a9a !important; }}
  td.s-low {{ background:#ffe082 !important; }}
  td.s-ok  {{ background:#a5d6a7 !important; }}
  .legend span {{ display:inline-block; padding:1px 8px; margin-right:8px; border:1px solid #999; }}
  .legend .l1 {{ background:#ef9a9a; }} .legend .l2 {{ background:#ffe082; }} .legend .l3 {{ background:#a5d6a7; }}
  .sum {{ display:flex; gap:18px; flex-wrap:wrap; margin:6px 0; }}
  .sum div b {{ display:block; font-size:13px; }}
  .foot {{ margin-top:10px; font-size:9px; color:#555; }}
  @media print {{
    * {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
  }}
</style></head><body><div id="page">
<h1>AminoCalc — meal plan</h1>
<div>WHO/FAO/UNU 2007 adult pattern • body weight {weight_kg:.1f} kg •
daily protein target {target_protein:.1f} g</div>

<h2>Foods</h2>
<table><tr><th>Food</th><th class='n'>g</th><th class='n'>Protein, g</th>
<th class='n'>kcal</th><th class='n'>Digest.</th></tr>
{food_rows}
<tr><th>Total</th><th class='n'>{total_grams}</th>
<th class='n'>{totals['protein']:.1f}</th><th class='n'>{totals['cal']:.0f}</th><th></th></tr>
</table>

<div class="sum">
  <div>Amino acid score<b>{aas_ratio * 100:.0f}%</b></div>
  <div>Limiting AA<b>{e(limiting_label(limiting_aa, aas_ratio))}</b></div>
  <div>Avg. digestibility<b>{weighted_dig * 100:.0f}%</b></div>
  <div>Digestibility-adjusted<b>{adjusted_ratio * 100:.0f}%</b></div>
  <div>Fat / Carbs / Fiber<b>{totals['fat']:.0f} / {totals['carbs']:.0f} / {totals['fiber']:.0f} g</b></div>
</div>
<div style="font-size:10px;margin:4px 0 2px 0">{e(limit_explanation(limiting_aa, aas_ratio, adjusted_ratio, totals['protein']))}</div>

<h2>Essential amino acids</h2>
<table>
  <tr>
    <th>Amino acid</th>
    <th class='n'>Intake, mg</th>
    <th class='n'>Daily target, mg</th>
    <th class='n'>Surplus / deficit<br>vs daily target, mg</th>
    <th class='n'>Quantity<br>% of daily target</th>
    <th class='n'>Quality<br>score vs WHO pattern</th>
    <th class='n'>{last_col_head_html}</th>
  </tr>
  {aa_rows}
</table>
<div class="legend" style="margin-top:6px">
  <span class="l1">Limiting</span><span class="l2">Below 100%</span><span class="l3">100% or more</span>
</div>
<div style="font-size:9px;color:#444;margin-top:4px">
  <b>Quantity</b> = intake / daily target for your body weight; it grows with the portion.
  <b>Surplus / deficit</b> = intake minus the target for the whole day, not for one meal.
  <b>Quality</b> = amino acid per g of protein / WHO pattern; it does not depend on portion size.
  <b>Limiting</b> = the lowest quality score; it caps how much of the protein is fully used.
  <b>{e(last_col_name)}</b> = {e(last_col_note)}
</div>

<div class="foot">Educational tool, not medical advice. Values come from open food
composition databases and may be incomplete or estimated.</div>
</div>
<script>
  function fit() {{
    var p = document.getElementById('page');
    p.style.zoom = 1;
    var maxH = 277 / 25.4 * 96;
    var h = p.offsetHeight;
    if (h > maxH) {{ p.style.zoom = (maxH / h) * 0.97; }}
  }}
  window.addEventListener('load', fit);
  window.addEventListener('beforeprint', fit);
  {auto}
</script>
</body></html>"""


_PUNCT_MAP = str.maketrans(
    {"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "×": "x", "°": " deg"}
)


def pdf_name(name):
    """Назва продукту для PDF зі стандартним шрифтом (Latin-1)."""
    s = str(name).translate(_PUNCT_MAP)
    prev = None
    while prev != s:
        prev = s
        s = re.sub(
            r"\([^()]*\)",
            lambda m: m.group(0) if re.search(r"[A-Za-z]", m.group(0)) else "",
            s,
        )
    s = s.encode("latin-1", "ignore").decode("latin-1")
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s+([,;)\]])", r"\1", s)
    s = re.sub(r"([(\[])\s+", r"\1", s)
    s = re.sub(r"(,\s*)+$", "", s).strip()
    return s or "(name not printable)"


def build_pdf_bytes(
    cart,
    aa_totals_mg,
    scores,
    limiting_aa,
    totals,
    weight_kg,
    target_protein,
    aas_ratio,
    weighted_dig,
    adjusted_ratio,
):
    """PDF формату A4 на одну сторінку."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        KeepInFrame,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    def t(s):
        return str(s).encode("latin-1", "replace").decode("latin-1")

    styles = getSampleStyleSheet()
    h1, h2, small = styles["Title"], styles["Heading3"], styles["BodyText"]
    h1.fontSize, h1.alignment = 16, 0
    small.fontSize = 8

    cell = ParagraphStyle("cell", parent=small, fontSize=8, leading=9.5)

    def make_table(data, col_w, row_colors=None, cell_colors=None, text_left_cols=(0,)):
        tbl = Table(data, colWidths=[w * mm for w in col_w], repeatRows=1)
        style = [
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]
        for col in text_left_cols:
            style.append(("ALIGN", (col, 0), (col, -1), "LEFT"))
        for row_i, (bg, bold) in (row_colors or {}).items():
            if bg:
                style.append(("BACKGROUND", (0, row_i), (-1, row_i), colors.HexColor(bg)))
            if bold:
                style.append(("FONTNAME", (0, row_i), (-1, row_i), "Helvetica-Bold"))
        for (col_i, row_i), bg in (cell_colors or {}).items():
            style.append(("BACKGROUND", (col_i, row_i), (col_i, row_i), colors.HexColor(bg)))
        tbl.setStyle(TableStyle(style))
        return tbl

    foods = [["Food", "g", "Protein, g", "kcal", "Digest."]]
    for it in cart:
        foods.append(
            [
                Paragraph(xml_escape(pdf_name(it["name"])), cell),
                it["grams"],
                f"{(it.get('protein') or 0) * it['grams'] / 100:.1f}",
                f"{(it.get('calories') or 0) * it['grams'] / 100:.0f}",
                f"{it.get('dig', 1.0):.2f}",
            ]
        )
    foods.append(
        [
            "Total",
            sum(it["grams"] for it in cart),
            f"{totals['protein']:.1f}",
            f"{totals['cal']:.0f}",
            "",
        ]
    )

    aa_rows = [
        [
            "Amino acid",
            "Intake, mg",
            "Daily target, mg",
            "Surplus/deficit\nvs daily target, mg",
            "Quantity,\n% of daily target",
            "Quality,\n% pattern",
            (
                "Burned as energy\nif not balanced, %"
                if aas_ratio < 1.0
                else "Surplus above\nWHO pattern, %"
            ),
        ]
    ]
    row_colors, cell_colors = {}, {}
    cell_palette = {"lim": "#ef9a9a", "low": "#ffe082", "ok": "#a5d6a7"}
    for i, aa in enumerate(WHO_REFERENCE, start=1):
        daily = WHO_DAILY_REQ_PER_KG[aa] * weight_kg
        actual = aa_totals_mg[aa]
        met = actual / daily * 100 if daily else 0
        score = scores.get(aa, 0) * 100
        q_stat = quality_status(aa, score, limiting_aa, aas_ratio)
        n_stat = quantity_status(met)
        aa_rows.append(
            [
                t(aa),
                f"{actual:.0f}",
                f"{daily:.0f}",
                f"{actual - daily:+.0f}",
                f"{met:.0f}%" if daily else "-",
                f"{score:.0f}%",
                f"{burned_share(scores.get(aa, 0), aas_ratio) * 100:.0f}%",
            ]
        )
        row_colors[i] = (None, q_stat == "lim")
        cell_colors[(4, i)] = cell_palette[n_stat]
        cell_colors[(5, i)] = cell_palette[q_stat]

    story = [
        Paragraph("AminoCalc - meal plan", h1),
        Paragraph(
            f"WHO/FAO/UNU 2007 adult pattern | body weight {weight_kg:.1f} kg | "
            f"daily protein target {target_protein:.1f} g",
            small,
        ),
        Spacer(1, 4),
        Paragraph("Foods", h2),
        make_table(foods, [100, 18, 24, 20, 20]),
        Spacer(1, 6),
        Paragraph(
            f"<b>Amino acid score:</b> {aas_ratio * 100:.0f}% &nbsp; "
            f"<b>Limiting:</b> {t(limiting_label(limiting_aa, aas_ratio))} &nbsp; "
            f"<b>Avg. digestibility:</b> {weighted_dig * 100:.0f}% &nbsp; "
            f"<b>Digestibility-adjusted:</b> {adjusted_ratio * 100:.0f}%",
            small,
        ),
        Paragraph(
            f"<b>Fat / Carbs / Fiber:</b> {totals['fat']:.0f} / {totals['carbs']:.0f} / "
            f"{totals['fiber']:.0f} g",
            small,
        ),
        Paragraph(
            xml_escape(
                t(limit_explanation(limiting_aa, aas_ratio, adjusted_ratio, totals["protein"]))
            ),
            small,
        ),
        Paragraph("Essential amino acids", h2),
        make_table(
            aa_rows,
            [26, 21, 27, 31, 30, 26, 29],
            row_colors,
            cell_colors,
            text_left_cols=(0,),
        ),
        Spacer(1, 4),
        Paragraph(
            '<font backColor="#ef9a9a">&nbsp;Limiting&nbsp;</font> &nbsp; '
            '<font backColor="#ffe082">&nbsp;Below 100%&nbsp;</font> &nbsp; '
            '<font backColor="#a5d6a7">&nbsp;100% or more&nbsp;</font>',
            small,
        ),
        Spacer(1, 3),
        Paragraph(
            "<b>Quantity</b> = intake / daily target for your body weight; it grows "
            "with the portion. <b>Surplus/deficit</b> = intake minus the target for "
            "the whole day, not for one meal. <b>Quality</b> = amino acid per g of protein / WHO "
            "pattern; it does not depend on portion size. <b>Limiting</b> = the lowest "
            "quality score; it caps how much of the protein is fully used. "
            f"<b>{last_col_texts(aas_ratio)[1]}</b> = {last_col_texts(aas_ratio)[2]}",
            small,
        ),
        Spacer(1, 8),
        Paragraph(
            "Educational tool, not medical advice. Values come from open food "
            "composition databases and may be incomplete or estimated.",
            small,
        ),
    ]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
        title="AminoCalc meal plan",
    )
    doc.build([KeepInFrame(doc.width, doc.height, story, mode="shrink")])
    return buf.getvalue()


# ---------------------------------------------------------
# 2. ПІДКЛЮЧЕННЯ ДО TURSO ТА КАТАЛОГ
# ---------------------------------------------------------
@st.cache_resource
def get_db():
    return libsql_client.create_client_sync(
        url=st.secrets["TURSO_DATABASE_URL"],
        auth_token=st.secrets["TURSO_READONLY_TOKEN"],
    )


def db_rows(sql, params=None):
    res = get_db().execute(sql, params or [])
    return [dict(zip(res.columns, row)) for row in res.rows]


def is_complete(row):
    if not (row.get("protein") or 0) > 0:
        return False
    return any((row.get(c) or 0) > 0 for c in AA_COLS)


@st.cache_data(ttl=3600)
def load_food_catalog():
    rows = db_rows(
        """
        SELECT fdc_id, name, calories, protein, fat, carbs, fiber,
               COALESCE(source_db, 'unknown') AS source_db,
               COALESCE(quality_grade, 'unknown') AS quality_grade,
               histidine, isoleucine, leucine, lysine, methionine, cystine,
               phenylalanine, tyrosine, threonine, tryptophan, valine
        FROM foods
        """
    )
    total = len(rows)
    complete = [r for r in rows if is_complete(r)]
    return complete, total


def fetch_full_item(fdc_id):
    rows = db_rows("SELECT * FROM foods WHERE fdc_id = ?", [fdc_id])
    return rows[0] if rows else None


def fetch_items_by_ids(ids):
    ids = [i for i in ids if i is not None and not isinstance(i, (dict, list, tuple))]
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    rows = db_rows(f"SELECT * FROM foods WHERE fdc_id IN ({placeholders})", ids)
    return {r["fdc_id"]: r for r in rows}


def make_cart_item(item, grams):
    st.session_state.uid_counter = st.session_state.get("uid_counter", 0) + 1
    item["grams"] = grams
    item["dig"] = float(item.get("digestibility") or 1.0)
    item["uid"] = st.session_state.uid_counter
    return item


_QUERY_STOPWORDS = {"or", "and", "in", "with", "of", "from", "the", "a", "to", "for"}


def _word_matches(token, word):
    if token == word or token in (word + "s", word + "es"):
        return True
    if word.endswith("y") and token == word[:-1] + "ies":
        return True
    return len(word) >= 6 and token.startswith(word)


@st.cache_data(ttl=3600)
def resolve_food_query(query):
    raw = [w for w in re.split(r"[\s,;()]+", query.lower()) if w]
    exc = [w[1:] for w in raw if w.startswith("-") and len(w) > 1]
    inc = [w for w in raw if not w.startswith("-") and w not in _QUERY_STOPWORDS]
    inc = [p for w in inc for p in re.findall(r"\w+", w)]
    if not inc:
        return None
    required, optional = inc[0], inc[1:]

    candidates = db_rows(
        """
        SELECT fdc_id, name, source_db, quality_grade, lysine FROM foods
        WHERE LOWER(name) LIKE ?
        ORDER BY LENGTH(name) LIMIT 2000
        """,
        [f"%{required}%"],
    )

    best_key, best_id = None, None
    for r in candidates:
        tokens = re.findall(r"\w+", str(r["name"]).lower())
        if not any(_word_matches(t, required) for t in tokens):
            continue
        if any(any(_word_matches(t, w) for t in tokens) for w in exc):
            continue
        score = sum(1 for w in optional if any(_word_matches(t, w) for t in tokens))
        if optional and score == 0:
            continue
        key = (
            -score,
            0 if (r.get("lysine") or 0) > 0 else 1,
            0 if r["source_db"] == "usda_sr_legacy" else 1,
            {"A": 0, "B": 1}.get(r["quality_grade"], 2),
            len(str(r["name"])),
        )
        if best_key is None or key < best_key:
            best_key, best_id = key, r["fdc_id"]
    return best_id


def load_preset(key, servings=1.0, replace=True):
    resolved = []
    for ref, grams, label in PRESETS[key]["items"]:
        if isinstance(ref, str):
            query_text = ref
            ref = resolve_food_query(ref)
            if ref is None:
                label = f"{label} (query: {query_text})"
        resolved.append((ref, grams, label))
    found = fetch_items_by_ids(
        [r for r, _, _ in resolved if r is not None and not isinstance(r, dict)]
    )
    new_items, missing = [], []
    for ref, grams, label in resolved:
        portion = max(1, round(grams * servings))
        if isinstance(ref, dict):
            row = {"name": label, "source_db": "custom", "quality_grade": "manual", **ref}
            new_items.append(make_cart_item(row, portion))
            continue
        row = found.get(ref) if ref is not None else None
        if row is None:
            missing.append(label)
        else:
            new_items.append(make_cart_item(dict(row), portion))
    if replace:
        st.session_state.cart = new_items
    else:
        st.session_state.cart.extend(new_items)
    return missing


try:
    foods_catalog, catalog_total = load_food_catalog()
except Exception as exc:  # noqa: BLE001
    st.error(f"Could not load the food database: {exc}")
    st.stop()

# ---------------------------------------------------------
# 3. ШАПКА ТА ПРОФІЛЬ
# ---------------------------------------------------------
keep_calculator_state()

col_video, col_head = st.columns([2, 5], vertical_alignment="center")
with col_video:
    # the video carries the app name, so there is no separate st.title
    st.video("assets/amino20.mp4", autoplay=True, loop=True, muted=True)
with col_head:
    st.caption(
        "Amino Acid Score & Micronutrient Profiler • WHO/FAO 2007 adult reference"
        " pattern (>18 y) • 7 open food composition databases"
    )

    with st.expander("⚙️ Your Profile & Targets", expanded=False):
        col_w, col_p = st.columns(2)
        with col_w:
            body_weight = st.number_input(
                "Body Weight (kg)", min_value=30.0, max_value=200.0, step=0.5,
                key="body_weight",
            )
        with col_p:
            protein_target_per_kg = st.number_input(
                "Target Protein (g/kg)", min_value=0.8, max_value=3.5, step=0.1,
                key="protein_target_per_kg",
            )
        target_protein_total = body_weight * protein_target_per_kg
        st.info(
            f"Daily Target: **{target_protein_total:.1f} g** ({protein_target_per_kg} g/kg)"
        )

if "cart" not in st.session_state:
    st.session_state.cart = []

# ---------------------------------------------------------
# 5. ВИБІР БАЗИ ТА ПОШУК
# ---------------------------------------------------------
st.subheader("1. Add Food Item")

st.markdown("##### 📋 Sample meals")
pc_serv, pc_mode = st.columns([1, 2])
with pc_serv:
    servings = st.number_input(
        "Servings", min_value=0.5, max_value=5.0, value=1.0, step=0.5, key="preset_servings"
    )
with pc_mode:
    preset_mode = st.radio(
        "When loading a meal:",
        ["Replace plan", "Add to plan"],
        horizontal=True,
        key="preset_mode",
    )

for _pkey, _pdata in PRESETS.items():
    if st.button(_pdata["title"], key=f"preset_btn_{_pkey}", use_container_width=True):
        st.session_state.preset_missing = load_preset(
            _pkey, servings, replace=(preset_mode == "Replace plan")
        )
        st.session_state.last_preset = _pkey
        st.session_state.last_preset_servings = servings
        st.rerun()

_last = st.session_state.get("last_preset")
if _last in PRESETS:
    _p = PRESETS[_last]
    _s = st.session_state.get("last_preset_servings", 1.0)
    st.caption(f"**{_p['title']}** — {_p['note']}")
    st.caption(
        " • ".join(f"{label} {max(1, round(grams * _s))} g" for _, grams, label in _p["items"])
    )

_missing = st.session_state.pop("preset_missing", None)
if _missing:
    st.warning("Not found in the database: " + ", ".join(_missing))

db_choices = {
    "all": "🌐 All Sources",
    "bls_de_4_0": "🇩🇪 BLS 4.0 (Germany)",
    "usda_sr_legacy": "🇺🇸 USDA Legacy (USA)",
    "kfct_kr": "🇰🇷 KFCT 10.4 (South Korea)",
    "mext_jp": "🇯🇵 MEXT 2023 (Japan)",
    "frida_dk": "🇩🇰 Frida 5.5 (Denmark)",
    "ifct_india": "🇮🇳 IFCT 2017 (India)",
    "fao_upulses": "🌐 FAO uPulses (UN FAO)",
}
flag_map = {
    "bls_de_4_0": "🇩🇪",
    "usda_sr_legacy": "🇺🇸",
    "kfct_kr": "🇰🇷",
    "mext_jp": "🇯🇵",
    "frida_dk": "🇩🇰",
    "ifct_india": "🇮🇳",
    "fao_upulses": "🌐",
}

RELIABILITY_LABELS = {
    "all": f"🌐 All grades ({len(foods_catalog):,} items)",
    "standard": "🟡 Grades A & B",
    "lab_only": "🟢 Grade A only",
}

col_grade, col_db = st.columns(2)
with col_grade:
    selected_reliability = st.selectbox(
        "Data quality grade:",
        options=list(RELIABILITY_LABELS.keys()),
        format_func=lambda x: RELIABILITY_LABELS[x],
        index=0,
        help=(
            "Grades are assigned in the database and are not re-verified by this app. "
            "Grade C generally means estimated or imputed values."
        ),
    )
with col_db:
    selected_db = st.selectbox(
        "Source DB:", options=list(db_choices.keys()), format_func=lambda x: db_choices[x]
    )

if selected_reliability == "lab_only":
    filtered_by_grade = [r for r in foods_catalog if r["quality_grade"] == "A"]
elif selected_reliability == "standard":
    filtered_by_grade = [r for r in foods_catalog if r["quality_grade"] in ("A", "B")]
else:
    filtered_by_grade = foods_catalog

if selected_db == "all":
    active_catalog = filtered_by_grade
else:
    active_catalog = [r for r in filtered_by_grade if r["source_db"] == selected_db]

st.caption(
    f"Showing foods with verified amino acid data: {len(active_catalog):,} of"
    f" {catalog_total:,} records."
)

query = st.text_input(
    "Search food item:",
    placeholder=f"Type part of a name ({len(active_catalog):,} foods available)...",
)

terms = [t for t in query.lower().split() if t]
matches = (
    [r for r in active_catalog if all(t in r["name"].lower() for t in terms)][:50]
    if terms
    else []
)
by_id = {r["fdc_id"]: r for r in matches}


def food_label(fdc_id):
    r = by_id[fdc_id]
    return (
        f"{flag_map.get(r['source_db'], '📍')} {r['name']} [{r['quality_grade']}]"
        f" ({fmt(r['calories'], 0)} kcal | P: {fmt(r['protein'])}g)"
    )


def add_to_cart(fdc_id, grams):
    item = fetch_full_item(fdc_id)
    if item is None:
        st.warning("Food not found in the database.")
        return
    st.session_state.cart.append(make_cart_item(item, grams))
    st.toast(f"Added {grams}g of {item['name'][:25]}...")
    st.rerun()


if terms and not matches:
    st.caption("No foods match this search (or they lack complete amino acid data).")
elif matches:
    selected_id = st.selectbox(
        "Results (showing up to 50):",
        options=[None] + list(by_id.keys()),
        format_func=lambda x: "" if x is None else food_label(x),
    )
    if selected_id is not None:
        sel = by_id[selected_id]
        with st.container(border=True):
            st.markdown(f"**{sel['name']}**")
            st.caption(
                f"Grade: **{sel['quality_grade']}** | Source: **{sel['source_db']}** |"
                f" Per 100g: **{fmt(sel['calories'], 0)} kcal** | P:"
                f" **{fmt(sel['protein'])}g** | F: **{fmt(sel['fat'])}g** | C:"
                f" **{fmt(sel['carbs'])}g**"
            )
            c_portion, c_btn = st.columns([2, 1])
            with c_portion:
                portion = st.number_input(
                    "Portion (g)",
                    min_value=1,
                    max_value=2000,
                    value=100,
                    step=5,
                    key=f"inp_{selected_id}",
                )
            with c_btn:
                st.write("")
                if st.button("➕ Add", key=f"btn_{selected_id}", use_container_width=True):
                    add_to_cart(selected_id, portion)

# ---------------------------------------------------------
# 6. РАЦІОН ТА РОЗРАХУНКИ
# ---------------------------------------------------------
cart = st.session_state.cart

if cart:
    st.divider()
    st.subheader(f"2. Current Meal Plan ({len(cart)})")

    item_to_remove = None
    for idx, it in enumerate(cart):
        c_it, c_dig, c_del = st.columns([5, 2, 1])
        with c_it:
            st.write(
                f"• **{it['name']}** — {it['grams']}g"
                f" ({(it.get('protein') or 0) * it['grams'] / 100:.1f}g P)"
                f" [{it.get('quality_grade') or 'unknown'}]"
            )
        with c_dig:
            it["dig"] = st.number_input(
                "Digestibility",
                min_value=0.3,
                max_value=1.0,
                value=float(it.get("dig", 1.0)),
                step=0.01,
                key=f"dig_{it.get('uid', idx)}",
                help="1.00 = no correction (also used when the database has no value).",
            )
        with c_del:
            if st.button("✕", key=f"del_{it.get('uid', idx)}", help="Remove"):
                item_to_remove = idx

    if item_to_remove is not None:
        cart.pop(item_to_remove)
        st.rerun()

    if st.button("🗑️ Clear Plan", use_container_width=True):
        st.session_state.cart = []
        st.rerun()

    def sum_nutrient(col):
        return sum((it.get(col) or 0.0) * it["grams"] / 100 for it in cart)

    def coverage(col):
        return sum(1 for it in cart if (it.get(col) or 0.0) > 0), len(cart)

    total_cals = sum_nutrient("calories")
    total_protein = sum_nutrient("protein")
    total_fat = sum_nutrient("fat")
    total_carbs = sum_nutrient("carbs")
    total_fiber = sum_nutrient("fiber")

    aa_totals_mg = {
        group: sum(sum_nutrient(c) for c in cols) * 1000
        for group, cols in AA_GROUP_COLS.items()
    }

    scores = {}
    if total_protein > 0:
        for aa, ref in WHO_REFERENCE.items():
            scores[aa] = (aa_totals_mg[aa] / total_protein) / ref

    weighted_dig = (
        sum(
            (it.get("protein") or 0) * it["grams"] / 100 * it.get("dig", 1.0)
            for it in cart
        )
        / total_protein
        if total_protein > 0
        else 1.0
    )

    limiting_aa = min(scores, key=scores.get) if scores else "N/A"
    min_score = scores[limiting_aa] if scores else 0.0
    aas_ratio = min(min_score, 1.0)
    adjusted_ratio = aas_ratio * weighted_dig

    # ---------------------------------------------------------
    # 7. МЕТРИКИ
    # ---------------------------------------------------------
    st.divider()
    st.subheader("3. Protein Quality")

    use_dig = st.toggle(
        "Use digestibility-adjusted score for the usable-protein estimate", value=False
    )
    usable_ratio = adjusted_ratio if use_dig else aas_ratio
    est_usable = total_protein * usable_ratio
    est_fuel = total_protein - est_usable

    r1c1, r1c2 = st.columns(2)
    with r1c1:
        st.metric(
            "Total Protein",
            f"{total_protein:.1f} g",
            f"Daily target: {target_protein_total:.1f} g",
        )
    with r1c2:
        st.metric(
            "Amino Acid Score",
            f"{aas_ratio * 100:.0f}%",
            f"Limiting: {limiting_label(limiting_aa, aas_ratio)}",
            delta_color="normal" if aas_ratio >= 1.0 else "inverse",
        )

    r2c1, r2c2 = st.columns(2)
    with r2c1:
        st.metric("Avg. digestibility", f"{weighted_dig * 100:.0f}%", "protein-weighted")
    with r2c2:
        st.metric("Digestibility-adjusted score", f"{adjusted_ratio * 100:.0f}%")

    r3c1, r3c2 = st.columns(2)
    with r3c1:
        st.metric("Est. usable protein", f"{est_usable:.1f} g")
    with r3c2:
        st.metric(
            "Est. oxidized (model)",
            f"{est_fuel:.1f} g",
            "simplified estimate",
            delta_color="off",
        )

    # ---------------------------------------------------------
    # 7b. ДРУК (A4, 1 аркуш) ТА PDF
    # ---------------------------------------------------------
    export_totals = {
        "protein": total_protein,
        "cal": total_cals,
        "fat": total_fat,
        "carbs": total_carbs,
        "fiber": total_fiber,
    }
    export_args = (
        cart,
        aa_totals_mg,
        scores,
        limiting_aa,
        export_totals,
        body_weight,
        target_protein_total,
        aas_ratio,
        weighted_dig,
        adjusted_ratio,
    )

    print_html = build_print_html(*export_args, auto_print=True)
    print_js = json.dumps(print_html).replace("</", "<\\/")

    pr1, pr2 = st.columns(2)
    with pr1:
        components.html(
            f"""
            <button id="p" style="width:100%;padding:8px;border-radius:6px;
              border:1px solid #888;background:transparent;color:inherit;
              font-size:14px;cursor:pointer;">🖨️ Print (A4, 1 page)</button>
            <script>
              const doc = {print_js};
              document.getElementById('p').onclick = function() {{
                const w = window.open('', '_blank');
                if (!w) {{ alert('Pop-up blocked — use the PDF button.'); return; }}
                w.document.open();
                w.document.write(doc);
                w.document.close();
              }};
            </script>
            """,
            height=48,
        )
    with pr2:
        try:
            pdf_bytes = build_pdf_bytes(*export_args)
            st.download_button(
                "📄 Download PDF (A4)",
                data=pdf_bytes,
                file_name="aminocalc_meal_plan.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
        except Exception as exc:  # noqa: BLE001
            st.caption(f"PDF unavailable: {exc}")

    if total_protein <= 0:
        st.info("The meal plan contains no protein, so no amino acid score can be computed.")
    elif aas_ratio < 1.0:
        st.markdown(
            f"""
            <div style="background: rgba(239, 83, 80, 0.15); border-left: 4px solid #ef5350; padding: 12px 14px; border-radius: 6px; margin: 12px 0;">
                <b style="color: #ef5350; font-size: 1.0rem;">Deficit in {limiting_aa} ({min_score * 100:.0f}% of the reference pattern)</b><br>
                <span style="opacity: 0.9; font-size: 0.88rem;">
                    WHO requirements are daily, so this matters only if {limiting_aa} is not
                    topped up by other foods during the day. In that case the limiting amino
                    acid caps protein use at <b>{min_score * 100:.0f}%</b>: about
                    <b>{total_protein * adjusted_ratio:.1f} g</b> of the
                    {total_protein:.1f} g of protein can be used to build body protein;
                    the remaining {total_protein * (1 - adjusted_ratio):.1f} g is burned
                    as energy.
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        CATEGORY_PATTERNS = [
            (
                "🌱 Legumes & Soy",
                r"\b(soy|soya|soybeans?|tofu|beans?|lentils?|chickpeas?|peas?|edamame|lupin\w*|tempeh|miso)\b",
            ),
            (
                "🐟 Fish & Seafood",
                r"\b(fish|salmon|tuna|cod|shrimps?|prawns?|crabs?|mackerel|sardines?|seafood|algae)\b",
            ),
            ("🧀 Dairy & Eggs", r"\b(milk|cheese|yogh?urt|eggs?|curd|whey|casein)\b"),
            (
                "🥩 Meat & Poultry",
                r"\b(chicken|turkey|beef|pork|meat|lamb|duck|veal)\b",
            ),
            (
                "🥜 Seeds & Nuts",
                r"\b(seeds?|nuts?|almonds?|peanuts?|walnuts?|sesame|chia|cashews?)\b",
            ),
        ]

        def get_food_category(name):
            n = name.lower()
            for label, pattern in CATEGORY_PATTERNS:
                if re.search(pattern, n):
                    return label
            return "🌾 Grains & Other"

        target_cols = AA_GROUP_COLS.get(limiting_aa, ["lysine"])
        ref_mg_per_g = WHO_REFERENCE.get(limiting_aa, 45.0)

        def mg_per_g_protein(row):
            prot = row.get("protein") or 0
            if prot <= 0:
                return 0.0
            return sum(row.get(c) or 0.0 for c in target_cols) * 1000 / prot

        candidates = [
            r
            for r in active_catalog
            if (r.get("protein") or 0) >= 5
            and 0 < mg_per_g_protein(r) <= 3 * ref_mg_per_g
        ]
        candidates.sort(key=mg_per_g_protein, reverse=True)

        diversified = {}
        for item in candidates:
            cat = get_food_category(item["name"])
            if cat not in diversified:
                diversified[cat] = item
            if len(diversified) >= 5:
                break

        with st.container(border=True):
            st.markdown(f"💡 **Foods dense in {limiting_aa} (by mg per g of protein)**")
            st.caption(
                "One pick per food group; only foods with at least 5 g protein per"
                " 100 g and plausible values are listed."
            )
            for cat_label, cand in diversified.items():
                rec1, rec2 = st.columns([4, 1])
                with rec1:
                    st.write(f"**{cat_label}**: {cand['name'][:42]}")
                    st.caption(
                        f"⭐ **{mg_per_g_protein(cand):.0f} mg {limiting_aa}/g protein**"
                        f" (reference {ref_mg_per_g:.0f}) | {fmt(cand['protein'])}g protein"
                        f" | {fmt(cand['calories'], 0)} kcal (per 100g)"
                    )
                with rec2:
                    if st.button("➕ 100g", key=f"rec_add_{cand['fdc_id']}_{cat_label}"):
                        add_to_cart(cand["fdc_id"], 100)
    else:
        st.markdown(
            """
            <div style="background: rgba(76, 175, 80, 0.15); border-left: 4px solid #4caf50; padding: 12px 14px; border-radius: 6px; margin: 12px 0;">
                <b style="color: #4caf50; font-size: 1.0rem;">Amino acid score 100%+</b><br>
                <span style="opacity: 0.9; font-size: 0.88rem;">All essential amino acid groups meet the reference pattern.</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # ---------------------------------------------------------
    # 8. ВКЛАДКИ З АНАЛІТИКОЮ
    # ---------------------------------------------------------
    tab_aa, tab_macros, tab_min, tab_vit, tab_fats = st.tabs(
        ["🥩 Aminos", "🍞 Macros", "⚡ Minerals", "💊 Vitamins", "🥑 Lipids"]
    )

    def value_with_coverage(col, nd=1, unit=""):
        have, n = coverage(col)
        if have == 0:
            return "no data"
        mark = "*" if have < n else ""
        return f"{sum_nutrient(col):.{nd}f}{unit}{mark}"

    with tab_aa:
        st.info(
            "**Quantity** — how much of your daily target you got (depends on portion size).  \n"
            "**Quality** — amino acids per g of protein vs the WHO pattern (does not depend "
            "on portion size). The lowest quality score is the **limiting** amino acid.  \n"
            f"**{last_col_texts(aas_ratio)[1]}** — {last_col_texts(aas_ratio)[2]}"
        )

        QTY_DOT = {"low": "🟡", "ok": "🟢"}
        QUAL_DOT = {"lim": "🔴", "low": "🟡", "ok": "🟢"}
        STAT_LABEL = {"lim": "Limiting", "low": "Below 100%", "ok": "100% or more"}
        COLOR_MAP = {"Limiting": "#ef5350", "Below 100%": "#ffb300", "100% or more": "#4caf50"}

        table_rows, chart_rows = [], []
        for aa in WHO_REFERENCE:
            daily_req_mg = WHO_DAILY_REQ_PER_KG[aa] * body_weight
            actual_mg = aa_totals_mg[aa]
            met_pct = actual_mg / daily_req_mg * 100 if daily_req_mg > 0 else 0
            score_pct = scores.get(aa, 0) * 100
            q_stat = quality_status(aa, score_pct, limiting_aa, aas_ratio)
            n_stat = quantity_status(met_pct)

            table_rows.append(
                {
                    "Amino Acid": aa,
                    "Intake (mg)": f"{actual_mg:.0f}",
                    "Daily target (mg)": f"{daily_req_mg:.0f}",
                    "Quantity (% of daily target)": f"{QTY_DOT[n_stat]} {met_pct:.0f}%",
                    "Quality (score vs pattern)": f"{QUAL_DOT[q_stat]} {score_pct:.0f}%",
                    last_col_texts(aas_ratio)[1]: (
                        f"{burned_share(scores.get(aa, 0), aas_ratio) * 100:.0f}%"
                    ),
                }
            )
            chart_rows.append(
                {
                    "Amino Acid": aa,
                    "qty": met_pct,
                    "qty_status": STAT_LABEL[n_stat],
                    "qual": score_pct,
                    "qual_status": STAT_LABEL[q_stat],
                }
            )

        st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)
        st.caption("🔴 Limiting | 🟡 Below 100% | 🟢 100% or more")

        chart_df = pd.DataFrame(chart_rows)

        def aa_chart(value_col, status_col, axis_title):
            max_v = max(120.0, float(chart_df[value_col].max()) * 1.08)
            bars = (
                alt.Chart(chart_df)
                .mark_bar()
                .encode(
                    y=alt.Y(
                        "Amino Acid:N",
                        sort=None,
                        title=None,
                        axis=alt.Axis(
                            labelOverlap=False,
                            labelLimit=220,
                            labelFontSize=12,
                            labelPadding=6,
                        ),
                    ),
                    x=alt.X(
                        f"{value_col}:Q",
                        title=axis_title,
                        scale=alt.Scale(domain=[0, max_v]),
                    ),
                    color=alt.Color(
                        f"{status_col}:N",
                        legend=None,
                        scale=alt.Scale(
                            domain=list(COLOR_MAP), range=list(COLOR_MAP.values())
                        ),
                    ),
                    tooltip=[
                        "Amino Acid",
                        alt.Tooltip(f"{value_col}:Q", format=".0f", title=axis_title),
                    ],
                )
            )
            line = (
                alt.Chart(pd.DataFrame({"x": [100.0]}))
                .mark_rule(color="#1e88e5", strokeWidth=2, strokeDash=[6, 4])
                .encode(x="x:Q")
            )
            label = (
                alt.Chart(pd.DataFrame({"x": [100.0], "t": ["100%"]}))
                .mark_text(
                    color="#1e88e5", align="left", dx=4, baseline="top", fontWeight="bold"
                )
                .encode(x="x:Q", y=alt.value(0), text="t:N")
            )
            return (bars + line + label).properties(height=32 * len(chart_df))

        st.markdown("##### Quantity: % of your daily target")
        st.altair_chart(
            aa_chart("qty", "qty_status", "% of daily target (100% = target met)"),
            use_container_width=True,
        )

        st.markdown("##### Quality: score vs WHO pattern")
        st.altair_chart(
            aa_chart("qual", "qual_status", "% of WHO pattern (100% = pattern met)"),
            use_container_width=True,
        )
        st.caption("Dashed blue line = 100%.")

        AA_EXTRA_GROUPS = {
            "Conditionally essential": [
                ("Arginine", "arginine"),
                ("Glycine", "glycine"),
                ("Proline", "proline"),
            ],
            "Non-essential": [
                ("Alanine", "alanine"),
                ("Aspartic acid", "aspartic_acid"),
                ("Glutamic acid", "glutamic_acid"),
                ("Serine", "serine"),
            ],
        }

        with st.expander("Other amino acids (no WHO target)"):
            for group, items in AA_EXTRA_GROUPS.items():
                st.markdown(f"**{group}**")
                for label, col in items:
                    have, n = coverage(col)
                    if have == 0:
                        st.write(f"- {label}: no data")
                    else:
                        mark = "*" if have < n else ""
                        st.write(f"- {label}: {sum_nutrient(col) * 1000:.0f} mg{mark}")
            st.caption("* = value missing for some foods in the plan.")

    with tab_macros:
        mc1, mc2 = st.columns(2)
        with mc1:
            st.metric("Calories", value_with_coverage("calories", 0, " kcal"))
            st.metric("Total Fat", value_with_coverage("fat", 1, " g"))
        with mc2:
            st.metric("Carbohydrates", value_with_coverage("carbs", 1, " g"))
            fiber_have, _ = coverage("fiber")
            fiber_target = NUTRIENT_STANDARDS["fiber"]["target"]
            st.metric(
                "Dietary Fiber",
                value_with_coverage("fiber", 1, " g"),
                (
                    f"{min(total_fiber / fiber_target * 100, 100):.0f}% RDA"
                    if fiber_have
                    else None
                ),
            )
        st.caption("* = value missing for some foods in the plan; real total may be higher.")

    def render_micro_table(items, name_header):
        rows = []
        for label, key in items:
            spec = NUTRIENT_STANDARDS[key]
            unit = spec["unit"]
            target = spec.get("target")
            ul = spec.get("ul")
            is_ceiling = spec.get("is_ceiling", False)

            # Формування стовпчика цілей / меж
            if is_ceiling:
                ref_str = f"max {ul:.0f} {unit}"
            elif ul is not None:
                ref_str = f"{target:.1f} – {ul:.0f} {unit}"
            else:
                ref_str = f"min {target:.1f} {unit} (no UL)"

            have, n = coverage(key)
            if have == 0:
                rows.append(
                    {
                        "": "⚪",
                        name_header: label,
                        "Intake": "no data",
                        "Daily Reference": ref_str,
                        "Status / Met": "—",
                    }
                )
                continue

            val = sum_nutrient(key)
            mark = "*" if have < n else ""

            # Динамічне визначення точності: якщо ціль або поточна вага < 5.0, показуємо 2 знаки
            threshold = target if target is not None else ul
            decimals = 2 if (threshold is not None and threshold < 5.0) or val < 1.0 else 1

            if is_ceiling:
                # Виключно межа обмеження (натрій)
                pct_ul = (val / ul) * 100
                if val <= ul:
                    dot = "🟢"
                    status_text = f"{pct_ul:.0f}% of max"
                else:
                    dot = "🔴"
                    status_text = f"⚠️ {pct_ul:.0f}% (Over limit)"
            else:
                # Звичайний нутрієнт із цільовою нормою
                pct_target = (val / target) * 100 if target else 0
                if ul is not None and val > ul:
                    dot = "🔴"
                    status_text = f"⚠️ >UL ({val:.{decimals}f}/{ul:.0f} {unit})"
                elif pct_target >= 100:
                    dot = "🟢"
                    status_text = f"{pct_target:.0f}%"
                elif pct_target >= 70:
                    dot = "🟡"
                    status_text = f"{pct_target:.0f}%"
                else:
                    dot = "🔴"
                    status_text = f"{pct_target:.0f}%"

            rows.append(
                {
                    "": dot,
                    name_header: label,
                    "Intake": f"{val:.{decimals}f} {unit}{mark}",
                    "Daily Reference": ref_str,
                    "Status / Met": status_text,
                }
            )

        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        st.caption(
            "⚪ no data for any food in the plan | * partial data | "
            "**Reference:** Target – Upper Limit (UL) where applicable; 'no UL' indicates no adverse limit from food."
        )

    with tab_min:
        st.caption(
            "ℹ️ **Note on minerals:** Secondary metrics. National databases vary in"
            " testing breadth (e.g. German BLS omits Selenium). 'No data' means no"
            " laboratory assay was performed in that country's database, not a dietary"
            " deficiency."
        )
        render_micro_table(
            [
                ("Calcium", "calcium"),
                ("Iron", "iron"),
                ("Magnesium", "magnesium"),
                ("Phosphorus", "phosphorus"),
                ("Potassium", "potassium"),
                ("Sodium", "sodium"),
                ("Zinc", "zinc"),
                ("Copper", "copper"),
                ("Selenium", "selenium"),
            ],
            "Mineral",
        )

    with tab_vit:
        st.caption(
            "ℹ️ **Note on vitamins:** Secondary metrics. Testing coverage differs"
            " across national tables. Amino acid analysis is 100% complete across all"
            " foods, while missing vitamins default to unmeasured ('no data')."
        )
        render_micro_table(
            [
                ("Vitamin C", "vitamin_c"),
                ("Thiamin (B1)", "thiamin_b1"),
                ("Riboflavin (B2)", "riboflavin_b2"),
                ("Niacin (B3)", "niacin_b3"),
                ("Vitamin B6", "vitamin_b6"),
                ("Folate (B9)", "folate_b9"),
                ("Vitamin B12", "vitamin_b12"),
                ("Vitamin A (RAE)", "vitamin_a_rae"),
                ("Vitamin E", "vitamin_e"),
                ("Vitamin D", "vitamin_d"),
                ("Vitamin K", "vitamin_k"),
            ],
            "Vitamin",
        )

    with tab_fats:
        st.write(f"- Saturated: **{value_with_coverage('fat_saturated', 1, ' g')}**")
        st.write(f"- Monounsaturated: **{value_with_coverage('fat_monounsaturated', 1, ' g')}**")
        st.write(f"- Polyunsaturated: **{value_with_coverage('fat_polyunsaturated', 1, ' g')}**")
        st.write(f"- Cholesterol: **{value_with_coverage('cholesterol', 0, ' mg')}**")

        sat = sum_nutrient("fat_saturated")
        mono = sum_nutrient("fat_monounsaturated")
        poly = sum_nutrient("fat_polyunsaturated")
        if (sat + mono + poly) > 0:
            fat_df = pd.DataFrame(
                {"Fat Type": ["SFA", "MUFA", "PUFA"], "Grams": [sat, mono, poly]}
            ).set_index("Fat Type")
            st.bar_chart(fat_df)

# ---------------------------------------------------------
# ПІДВАЛ (ВІДОБРАЖАЄТЬСЯ ЗАВЖДИ)
# ---------------------------------------------------------
st.divider()
with st.container(key="article_link"):
    st.page_link(
        "pages/amino_acids.py",
        label="About amino acids · Про амінокислоти",
        icon="📖",
        width="stretch",
    )
st.caption(
    "Educational tool, not medical advice. Values come from open food composition"
    " databases and may be incomplete or estimated. Built with Python and Streamlit."
)
st.markdown(
    "Suggestions and feedback: "
    "[tributylborane@gmail.com](mailto:tributylborane@gmail.com)"
)
