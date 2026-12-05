"""Professional multi-sheet Excel (.xlsx) exporter using openpyxl."""

from __future__ import annotations

import io
from typing import Any, Dict, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from backend.ingestion.market_data import compute_ltm_multiples
from backend.ingestion.stock_analytics import get_multi_quarter_comparison, get_stock_fundamentals_and_book
from backend.models import AnalysisReport, Company
from backend.services import parse_report_json

NAVY_FILL = PatternFill(start_color="132D48", end_color="132D48", fill_type="solid")
SUB_FILL = PatternFill(start_color="EAF1F8", end_color="EAF1F8", fill_type="solid")
ALT_FILL = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="132D48")
SECTION_FONT = Font(name="Calibri", size=11, bold=True, color="132D48")
BOLD_FONT = Font(name="Calibri", size=10, bold=True, color="0F172A")
REG_FONT = Font(name="Calibri", size=10, color="1E293B")

THIN_BORDER = Border(
    bottom=Side(style="thin", color="CBD5E1"),
)


def _auto_fit(ws) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = str(cell.value or "")
            if len(val) > max_len:
                max_len = len(val)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 58)


def _style_header_row(ws, row_idx: int, col_count: int) -> None:
    for c in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=c)
        cell.fill = NAVY_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row_idx].height = 24


def build_company_excel_bytes(
    db: Session,
    company: Company,
    period: Optional[str] = None,
) -> bytes:
    """
    Build a 4-sheet formatted Excel (.xlsx) workbook for a Chilean stock:
    1. Resumen_y_Fundamental
    2. Tabla_QoQ_YoY_LTM
    3. Comparador_MultiTrimestre
    4. Forense_y_Futuro
    """
    wb = Workbook()

    # Load latest or requested CMF analysis
    q = db.query(AnalysisReport).filter(AnalysisReport.company_ticker == company.ticker)
    if period:
        q = q.filter(AnalysisReport.period == period)
    else:
        q = q.order_by(AnalysisReport.period.desc())
    analysis = q.first()
    report_data = parse_report_json(analysis)

    fund_pack = get_stock_fundamentals_and_book(company.ticker)
    mq_pack = get_multi_quarter_comparison(db, company.ticker)

    multiples = (
        compute_ltm_multiples(company.market_cap, report_data.get("metrics_table", []))
        if report_data and report_data.get("metrics_table")
        else {"pe_ltm": None, "ev_ebitda_ltm": None, "fcf_yield_ltm_pct": None}
    )

    # =========================================================================
    # SHEET 1: RESUMEN Y FUNDAMENTAL
    # =========================================================================
    ws1 = wb.active
    ws1.title = "Resumen_y_Fundamental"
    ws1["A1"] = f"TransAI — Ficha Financiera: {company.name} ({company.ticker})"
    ws1["A1"].font = TITLE_FONT
    ws1["A2"] = f"RUT: {company.rut}-{company.rut_dv} | Sector: {company.sector} | Índice: {company.index_group} | Trimestre CMF: {analysis.period if analysis else 'N/D'}"
    ws1["A2"].font = REG_FONT

    row = 4
    ws1.cell(row=row, column=1, value="Indicador de Mercado / Fundamental").font = HEADER_FONT
    ws1.cell(row=row, column=2, value="Valor Actual").font = HEADER_FONT
    ws1.cell(row=row, column=3, value="Categoría").font = HEADER_FONT
    _style_header_row(ws1, row, 3)

    ob = fund_pack.get("order_book_level1", {})
    val = fund_pack.get("fundamentals", {}).get("valuation", {})
    prof = fund_pack.get("fundamentals", {}).get("profitability", {})
    stg = fund_pack.get("fundamentals", {}).get("strength_and_growth", {})

    kv_rows = [
        ("Precio Actual (CLP)", ob.get("price") or company.last_price, "Bolsa de Santiago"),
        ("Punta Compra (Bid)", ob.get("bid"), "Libro Nivel 1"),
        ("Punta Venta (Ask)", ob.get("ask"), "Libro Nivel 1"),
        ("Spread Bid/Ask (%)", ob.get("spread_pct"), "Libro Nivel 1"),
        ("Rango 52 Semanas (Mín)", ob.get("low_52w"), "Bolsa de Santiago"),
        ("Rango 52 Semanas (Máx)", ob.get("high_52w"), "Bolsa de Santiago"),
        ("P/U LTM (CMF / Yahoo)", multiples.get("pe_ltm") or val.get("trailing_pe"), "Valorización"),
        ("EV / EBITDA LTM", multiples.get("ev_ebitda_ltm") or val.get("ev_to_ebitda"), "Valorización"),
        ("Precio / Valor Libro (P/BV)", val.get("price_to_book"), "Valorización"),
        ("Dividend Yield (%)", val.get("dividend_yield_pct"), "Valorización"),
        ("FCF Yield LTM (%)", multiples.get("fcf_yield_ltm_pct"), "Valorización"),
        ("ROE (%)", prof.get("roe_pct"), "Rentabilidad"),
        ("Margen Bruto (%)", prof.get("gross_margin_pct"), "Rentabilidad"),
        ("Margen Operacional (%)", prof.get("operating_margin_pct"), "Rentabilidad"),
        ("Margen Neto (%)", prof.get("profit_margin_pct"), "Rentabilidad"),
        ("Deuda / Patrimonio (%)", stg.get("debt_to_equity"), "Solidez"),
        ("Razón Corriente", stg.get("current_ratio"), "Solidez"),
        ("Beta", stg.get("beta"), "Riesgo"),
    ]
    for label, v, cat in kv_rows:
        row += 1
        ws1.cell(row=row, column=1, value=label).font = BOLD_FONT
        c2 = ws1.cell(row=row, column=2, value=v if v is not None else "N/D")
        c2.font = REG_FONT
        c2.alignment = Alignment(horizontal="right")
        ws1.cell(row=row, column=3, value=cat).font = REG_FONT

    if report_data:
        row += 2
        ws1.cell(row=row, column=1, value=f"VEREDICTO FORENSE CMF: {report_data.get('verdict', '')}").font = SECTION_FONT
        row += 1
        ws1.cell(row=row, column=1, value=report_data.get("executive_summary", "")).font = REG_FONT
        ws1.cell(row=row, column=1).alignment = Alignment(wrap_text=True)

    _auto_fit(ws1)

    # =========================================================================
    # SHEET 2: TABLA QOQ / YOY / LTM (CMF)
    # =========================================================================
    ws2 = wb.create_sheet("Tabla_QoQ_YoY_LTM")
    ws2["A1"] = f"Tabla Comparativa CMF — {company.name} ({analysis.period if analysis else 'Sin análisis'})"
    ws2["A1"].font = TITLE_FONT

    headers2 = ["Métrica", "Unidad", "Trimestre Actual", "Δ QoQ (%)", "Δ YoY (%)", "LTM (12M)", "Driver Explicativo", "Fuente PDF"]
    for idx, h in enumerate(headers2, start=1):
        ws2.cell(row=3, column=idx, value=h)
    _style_header_row(ws2, 3, len(headers2))

    if report_data:
        for i, m in enumerate(report_data.get("metrics_table", []), start=4):
            cit = m.get("citation") or {}
            cit_str = f"{cit.get('doc_type', '')} p. {cit.get('page_number', '')}" if cit else ""
            vals = [
                m.get("metric_name"),
                m.get("unit"),
                m.get("current_quarter"),
                m.get("delta_qoq_pct"),
                m.get("delta_yoy_pct"),
                m.get("ltm_value"),
                m.get("driver_explanation"),
                cit_str,
            ]
            for c_idx, val_item in enumerate(vals, start=1):
                cell = ws2.cell(row=i, column=c_idx, value=val_item)
                cell.font = BOLD_FONT if c_idx == 1 else REG_FONT
                if c_idx in (3, 4, 5, 6) and isinstance(val_item, (int, float)):
                    cell.number_format = "#,##0.0"
                if i % 2 == 1:
                    cell.fill = ALT_FILL
    _auto_fit(ws2)

    # =========================================================================
    # SHEET 3: COMPARADOR MULTI-TRIMESTRE (5 TRIMESTRES LADO A LADO)
    # =========================================================================
    ws3 = wb.create_sheet("Comparador_MultiTrimestre")
    ws3["A1"] = f"Comparador Histórico Multi-Trimestre — {company.name} (Cifras en {mq_pack.get('unit', 'MMCLP')})"
    ws3["A1"].font = TITLE_FONT

    quarters = mq_pack.get("quarters", [])
    headers3 = ["Categoría", "Ítem Financiero"] + quarters + ["Δ QoQ (%)", "Δ YoY (%)"]
    for idx, h in enumerate(headers3, start=1):
        ws3.cell(row=3, column=idx, value=h)
    _style_header_row(ws3, 3, len(headers3))

    for r_idx, row_item in enumerate(mq_pack.get("rows", []), start=4):
        ws3.cell(row=r_idx, column=1, value=row_item["category"]).font = REG_FONT
        ws3.cell(row=r_idx, column=2, value=row_item["label"]).font = BOLD_FONT
        for q_i, q_lbl in enumerate(quarters, start=3):
            v = row_item["values"].get(q_lbl)
            c = ws3.cell(row=r_idx, column=q_i, value=v)
            c.font = REG_FONT
            if isinstance(v, (int, float)):
                c.number_format = "#,##0.0"
        c_qoq = ws3.cell(row=r_idx, column=3 + len(quarters), value=row_item.get("qoq_pct"))
        c_yoy = ws3.cell(row=r_idx, column=4 + len(quarters), value=row_item.get("yoy_pct"))
        for c in (c_qoq, c_yoy):
            c.font = BOLD_FONT
            if isinstance(c.value, (int, float)):
                c.number_format = "+0.0;-0.0;0.0"
        if r_idx % 2 == 1:
            for ci in range(1, len(headers3) + 1):
                ws3.cell(row=r_idx, column=ci).fill = ALT_FILL
    _auto_fit(ws3)

    # =========================================================================
    # SHEET 4: AUDITORÍA FORENSE Y SEÑALES FUTURO
    # =========================================================================
    ws4 = wb.create_sheet("Forense_y_Futuro")
    ws4["A1"] = f"Auditoría Forense y Señales Forward-Looking — {company.name}"
    ws4["A1"].font = TITLE_FONT

    r4 = 3
    if report_data:
        ws4.cell(row=r4, column=1, value="Tipo").font = HEADER_FONT
        ws4.cell(row=r4, column=2, value="Detalle").font = HEADER_FONT
        ws4.cell(row=r4, column=3, value="Severidad / Impacto").font = HEADER_FONT
        ws4.cell(row=r4, column=4, value="Cita PDF").font = HEADER_FONT
        _style_header_row(ws4, r4, 4)

        for f in report_data.get("red_flags", []):
            r4 += 1
            cit = f.get("citation") or {}
            ws4.cell(row=r4, column=1, value=f"ALERTA ({f.get('category','')})").font = BOLD_FONT
            ws4.cell(row=r4, column=2, value=f"{f.get('title','')}: {f.get('detail','')}").font = REG_FONT
            ws4.cell(row=r4, column=3, value=f.get("severity")).font = REG_FONT
            ws4.cell(row=r4, column=4, value=f"{cit.get('doc_type','')} p. {cit.get('page_number','')}").font = REG_FONT

        for o in report_data.get("one_off_items", []):
            r4 += 1
            cit = o.get("citation") or {}
            ws4.cell(row=r4, column=1, value="ONE-OFF").font = BOLD_FONT
            ws4.cell(row=r4, column=2, value=f"{o.get('description','')} ({o.get('amount','?')} {o.get('unit','')})").font = REG_FONT
            ws4.cell(row=r4, column=3, value=o.get("direction")).font = REG_FONT
            ws4.cell(row=r4, column=4, value=f"{cit.get('doc_type','')} p. {cit.get('page_number','')}").font = REG_FONT

        for fw in report_data.get("forward_signals", []):
            r4 += 1
            cit = fw.get("citation") or {}
            ws4.cell(row=r4, column=1, value=f"FUTURO ({fw.get('category','')})").font = BOLD_FONT
            ws4.cell(row=r4, column=2, value=fw.get("signal")).font = REG_FONT
            ws4.cell(row=r4, column=3, value=f"{fw.get('horizon','')} · {fw.get('impact','')}").font = REG_FONT
            ws4.cell(row=r4, column=4, value=f"{cit.get('doc_type','')} p. {cit.get('page_number','')}").font = REG_FONT
    else:
        ws4["A3"] = "Ejecuta primero el análisis CMF para poblar esta hoja."
    _auto_fit(ws4)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
