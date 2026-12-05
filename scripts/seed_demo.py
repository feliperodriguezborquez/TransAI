"""
Seed realistic Chilean IPSA demo data + valid multi-page PDFs so TransAI can be tested
immediately in local mode (including PDF.js clickable page jumps) without needing an API key first.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database import SessionLocal, init_db
from backend.ingestion.cmf_fetcher import save_pdf_bytes
from backend.models import AnalysisReport, Company, MaterialEvent
from backend.schemas import (
    CashQualityAudit,
    CashQualityPoint,
    ExecutivePoint,
    ForensicAnalysisReport,
    ForensicRedFlag,
    ForwardSignal,
    MaterialEventItem,
    MetricComparison,
    NarrativeConsistencyCheck,
    OneOffItem,
    PageCitation,
)
from backend.services import ensure_ipsa_catalog


def _pdf_escape(text: str) -> str:
    # Keep ASCII-safe for minimal built-in Helvetica font in demo PDFs
    replacements = {
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n",
        "Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U", "Ñ": "N",
        "—": "-", "–": "-", "•": "*", "°": "o",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_demo_pdf_bytes(title: str, pages_lines: list[list[str]]) -> bytes:
    """Pure-Python minimal valid multi-page PDF generator for instant local UI testing."""
    objects: list[bytes] = []

    def add_obj(body: str | bytes) -> int:
        data = body.encode("latin-1") if isinstance(body, str) else body
        objects.append(data)
        return len(objects)

    catalog_id = add_obj("")  # placeholder 1
    pages_id = add_obj("")    # placeholder 2
    font_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_ids = []
    for page_idx, lines in enumerate(pages_lines, start=1):
        stream_cmds = [
            "BT",
            "/F1 15 Tf",
            "50 760 Td",
            f"({_pdf_escape(title)}) Tj",
            "/F1 10 Tf",
            "0 -22 Td",
            f"(TransAI Demo CMF Document - Pagina {page_idx} de {len(pages_lines)}) Tj",
            "0 -26 Td",
            "/F1 11 Tf",
        ]
        for line in lines:
            stream_cmds.append(f"({_pdf_escape(line)}) Tj")
            stream_cmds.append("0 -18 Td")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1")
        content_id = add_obj(
            b"<< /Length " + str(len(stream_bytes)).encode("ascii") + b" >>\nstream\n" + stream_bytes + b"\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [ {kids} ] /Count {len(page_ids)} >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def seed_demo() -> None:
    init_db()
    db = SessionLocal()
    try:
        ensure_ipsa_catalog(db)

        # Update realistic cached market snapshot for Falabella demo
        fala = db.query(Company).filter(Company.ticker == "FALABELLA.SN").first()
        if fala:
            fala.last_price = 3450.0
            fala.market_cap = 8_650_000_000_000.0  # 8.65 trillion CLP
            fala.price_change_1d_pct = 1.45

        # 1. Create 3 demo PDFs for FALABELLA.SN 2026-Q3
        ar_pdf = build_demo_pdf_bytes(
            "FALABELLA S.A. - ANALISIS RAZONADO 3T 2026 (DEMO)",
            [
                [
                    "1. RESUMEN EJECUTIVO 3T 2026 (Cifras en MMCLP)",
                    "Ingresos consolidados alcanzaron MMCLP 3.180.000 (+8.4% YoY, +4.2% QoQ).",
                    "EBITDA ajustado subio a MMCLP 412.000 (+22.5% YoY) impulsado por margen retail.",
                    "La gerencia atribuye la menor caja del trimestre a estacionalidad pre-Navidad.",
                ],
                [
                    "2. DESEMPENO POR SEGMENTO Y MARGENES",
                    "Tiendas por Departamento Chile: ventas mismas tiendas (SSS) +6.8% YoY.",
                    "Banco Falabella: cartera de colocaciones estable, gasto en riesgo cae 11% YoY.",
                    "Gastos de Administracion y Ventas (GAV) suben 5.1% YoY por tecnologia y marketing.",
                ],
                [
                    "3. PERSPECTIVAS Y CAPEX 2026-2027 (FORWARD-LOOKING)",
                    "Guidance CapEx 2026 confirmado en USD 520 millones (foco logistica y renovacion).",
                    "Plan de reciclaje de activos no estrategicos avanza conforme a metas de desapalancamiento.",
                ],
            ],
        )

        eeff_pdf = build_demo_pdf_bytes(
            "FALABELLA S.A. - ESTADOS FINANCIEROS CONSOLIDADOS 3T 2026 (DEMO)",
            [
                [
                    "ESTADO DE RESULTADOS CONSOLIDADO (MMCLP)",
                    "Ingresos de actividades ordinarias: 3.180.000 (3T25: 2.933.000 | LTM: 12.650.000)",
                    "Resultado Operacional: 295.000 (3T25: 231.000 | LTM: 1.120.000)",
                    "Ganancia atribuible a propietarios de la controladora: 148.000 (LTM: 540.000)",
                ],
                [
                    "ESTADO DE FLUJOS DE EFECTIVO CONSOLIDADO (MMCLP)",
                    "Flujo de Caja Operacional (FCO) 3T 2026: 112.000 (vs 198.000 en 2T 2026).",
                    "Incremento en inventarios de mercaderias: -94.000 MMCLP.",
                    "Incremento en deudores comerciales y otras cuentas por cobrar: -61.000 MMCLP.",
                    "CapEx (adquisicion de PPE e intangibles): -85.000 MMCLP -> FCF = +27.000 MMCLP.",
                ],
                [
                    "NOTA 14 - PROPIEDADES DE INVERSION (NIC 40)",
                    "Durante el 3T 2026 se registro una ganancia por valor razonable de propiedades",
                    "de inversion (centros comerciales) por MMCLP 46.500 (sin impacto en flujo de caja).",
                    "Excluyendo este efecto contable, la utilidad neta recurrente seria ~MMCLP 114.000.",
                ],
                [
                    "NOTA 22 - DEUDA FINANCIERA Y VENCIMIENTOS",
                    "Deuda Financiera Neta No Bancaria: MMCLP 2.410.000 (Deuda Neta/EBITDA = 2.6x).",
                    "Vencimientos de bonos y creditos bancarios a menos de 12 meses: MMCLP 540.000.",
                    "Holgura de covenants financieros: cumple con limite maximo de 4.0x DFN/EBITDA.",
                ],
            ],
        )

        he_pdf = build_demo_pdf_bytes(
            "FALABELLA S.A. - HECHOS ESENCIALES RECIENTES (DEMO)",
            [
                [
                    "HECHO ESENCIAL - 14 DE OCTUBRE DE 2026",
                    "Colocacion exitosa de bono corporativo local Serie AC por UF 5.000.000 a 10 anos",
                    "a una tasa de colocacion de UF + 3.45%, destinado integramente a refinanciar",
                    "vencimientos de deuda de corto plazo 2027, mejorando perfil de amortizaciones.",
                ],
                [
                    "HECHO ESENCIAL - 28 DE AGOSTO DE 2026",
                    "Cierre de venta de terreno no estrategico en Peru por USD 42 millones.",
                    "Fondos recibidos se destinaron a reduccion de pasivos financieros bancarios.",
                ],
            ],
        )

        doc_ar, _ = save_pdf_bytes(
            db, "FALABELLA.SN", "2026-Q3", "ANALISIS_RAZONADO",
            "Análisis Razonado 3T 2026 (Demo)", ar_pdf, published_at="2026-11-12"
        )
        doc_eeff, _ = save_pdf_bytes(
            db, "FALABELLA.SN", "2026-Q3", "EEFF",
            "Estados Financieros Consolidados 3T 2026 (Demo)", eeff_pdf, published_at="2026-11-12"
        )
        doc_he, _ = save_pdf_bytes(
            db, "FALABELLA.SN", "2026-Q3", "HECHO_ESENCIAL",
            "Compilado Hechos Esenciales 2026 (Demo)", he_pdf, published_at="2026-10-14"
        )

        # 2. Seed rich ForensicAnalysisReport for FALABELLA.SN 2026-Q3
        demo_report = ForensicAnalysisReport(
            company_name="Falabella S.A.",
            period="2026-Q3",
            reporting_currency="MMCLP",
            verdict="MIXTO",
            executive_summary=(
                "Crecimiento sólido en ingresos (+8,4% YoY) y expansión operacional en retail y Banco Falabella, "
                "pero el salto de Utilidad Neta (MMCLP 148.000) está parcialmente maquillado por una revalorización "
                "contable de propiedades de inversión (MMCLP 46.500 sin caja) mientras el FCO cayó fuerte por "
                "acumulación de inventarios y cuentas por cobrar."
            ),
            strengths=[
                ExecutivePoint(
                    text="EBITDA crece +22,5% YoY hasta MMCLP 412.000 con recuperación sostenida de márgenes en Chile.",
                    citation=PageCitation(doc_type="ANALISIS_RAZONADO", page_number=1, note_or_section="Resumen"),
                ),
                ExecutivePoint(
                    text="Banco Falabella reduce gasto en riesgo en 11% YoY con cartera estabilizada.",
                    citation=PageCitation(doc_type="ANALISIS_RAZONADO", page_number=2, note_or_section="Segmentos"),
                ),
                ExecutivePoint(
                    text="Refinanciamiento proactivo mediante bono por UF 5 MM a 10 años reduciendo presión de liquidez 2027.",
                    citation=PageCitation(doc_type="HECHO_ESENCIAL", page_number=1, note_or_section="Bono Serie AC"),
                ),
            ],
            red_flags=[
                ForensicRedFlag(
                    title="Utilidad Neta inflada por revalorización NIC 40 sin generación de caja",
                    severity="ALTA",
                    category="ONE_OFF",
                    detail="MMCLP 46.500 (31% de la utilidad del trimestre) proviene de ajuste a valor razonable de propiedades de inversión.",
                    citation=PageCitation(doc_type="EEFF", page_number=3, note_or_section="Nota 14"),
                ),
                ForensicRedFlag(
                    title="Divergencia fuerte entre Utilidad Neta y Flujo de Caja Operacional (FCO)",
                    severity="ALTA",
                    category="CALIDAD_CAJA",
                    detail="El FCO cayó -43,4% QoQ a MMCLP 112.000 por salida de MMCLP 155.000 combinados en inventarios y cuentas por cobrar.",
                    citation=PageCitation(doc_type="EEFF", page_number=2, note_or_section="Estado de Flujos"),
                ),
                ForensicRedFlag(
                    title="Vencimientos de deuda <12 meses por MMCLP 540.000 requieren ejecución continua de refinanciamiento",
                    severity="MEDIA",
                    category="DEUDA_Y_LIQUIDEZ",
                    detail="Aunque los covenants tienen holgura (2,6x vs límite 4,0x), el calendario de corto plazo exige monitorear caja libre.",
                    citation=PageCitation(doc_type="EEFF", page_number=4, note_or_section="Nota 22"),
                ),
            ],
            metrics_table=[
                MetricComparison(
                    metric_name="Ingresos",
                    unit="MMCLP",
                    current_quarter=3180000,
                    prev_quarter=3051800,
                    prev_year_quarter=2933000,
                    ltm_value=12650000,
                    delta_qoq_pct=4.2,
                    delta_yoy_pct=8.4,
                    driver_explanation="Ventas mismas tiendas (SSS +6,8% Chile) y mayor tráfico en centros comerciales.",
                    citation=PageCitation(doc_type="EEFF", page_number=1, note_or_section="EERR"),
                ),
                MetricComparison(
                    metric_name="EBITDA",
                    unit="MMCLP",
                    current_quarter=412000,
                    prev_quarter=389000,
                    prev_year_quarter=336300,
                    ltm_value=1540000,
                    delta_qoq_pct=5.9,
                    delta_yoy_pct=22.5,
                    driver_explanation="Expansión de margen bruto en retail y menor gasto de riesgo bancario.",
                    citation=PageCitation(doc_type="ANALISIS_RAZONADO", page_number=1),
                ),
                MetricComparison(
                    metric_name="Resultado Operacional",
                    unit="MMCLP",
                    current_quarter=295000,
                    prev_quarter=271000,
                    prev_year_quarter=231000,
                    ltm_value=1120000,
                    delta_qoq_pct=8.9,
                    delta_yoy_pct=27.7,
                    driver_explanation="Apalancamiento operacional parcialmente compensado por alza de 5,1% en GAV.",
                    citation=PageCitation(doc_type="EEFF", page_number=1, note_or_section="EERR"),
                ),
                MetricComparison(
                    metric_name="Utilidad Neta Controladora",
                    unit="MMCLP",
                    current_quarter=148000,
                    prev_quarter=124000,
                    prev_year_quarter=82000,
                    ltm_value=540000,
                    delta_qoq_pct=19.4,
                    delta_yoy_pct=80.5,
                    driver_explanation="Incluye MMCLP 46.500 no recurrentes por revalorización de propiedades (Nota 14).",
                    citation=PageCitation(doc_type="EEFF", page_number=3, note_or_section="Nota 14"),
                ),
                MetricComparison(
                    metric_name="Flujo de Caja Operacional (FCO)",
                    unit="MMCLP",
                    current_quarter=112000,
                    prev_quarter=198000,
                    prev_year_quarter=164000,
                    ltm_value=685000,
                    delta_qoq_pct=-43.4,
                    delta_yoy_pct=-31.7,
                    driver_explanation="Drenaje de capital de trabajo: inventarios (-94.000) y cuentas por cobrar (-61.000).",
                    citation=PageCitation(doc_type="EEFF", page_number=2, note_or_section="Flujos"),
                ),
                MetricComparison(
                    metric_name="CapEx",
                    unit="MMCLP",
                    current_quarter=85000,
                    prev_quarter=79000,
                    prev_year_quarter=72000,
                    ltm_value=320000,
                    delta_qoq_pct=7.6,
                    delta_yoy_pct=18.1,
                    driver_explanation="Inversión en centros logísticos y remodelación de tiendas.",
                    citation=PageCitation(doc_type="EEFF", page_number=2, note_or_section="Flujos"),
                ),
                MetricComparison(
                    metric_name="Flujo de Caja Libre (FCF)",
                    unit="MMCLP",
                    current_quarter=27000,
                    prev_quarter=119000,
                    prev_year_quarter=92000,
                    ltm_value=365000,
                    delta_qoq_pct=-77.3,
                    delta_yoy_pct=-70.7,
                    driver_explanation="Comprimido por capital de trabajo; clave vigilar reversión en 4T.",
                    citation=PageCitation(doc_type="EEFF", page_number=2, note_or_section="Flujos"),
                ),
                MetricComparison(
                    metric_name="Deuda Financiera Neta",
                    unit="MMCLP",
                    current_quarter=2410000,
                    prev_quarter=2520000,
                    prev_year_quarter=2890000,
                    ltm_value=2410000,
                    delta_qoq_pct=-4.4,
                    delta_yoy_pct=-16.6,
                    driver_explanation="Reducción apoyada por venta de activos no estratégicos y generación LTM.",
                    citation=PageCitation(doc_type="EEFF", page_number=4, note_or_section="Nota 22"),
                ),
            ],
            cash_quality_audit=CashQualityAudit(
                unit="MMCLP",
                quality_rating="MEDIA",
                net_income_vs_fco_analysis=(
                    "Mientras la Utilidad Neta saltó +19,4% QoQ a MMCLP 148.000, el Flujo de Caja Operacional "
                    "cayó a MMCLP 112.000 (conversión FCO/Utilidad de 0,76x). La brecha se explica por dos "
                    "factores: (1) ganancia contable NIC 40 sin caja de MMCLP 46.500 y (2) absorción de "
                    "MMCLP 155.000 en capital de trabajo (inventarios y deudores comerciales)."
                ),
                historical_series=[
                    CashQualityPoint(period="2025-Q4", net_income=142000, operating_cash_flow=215000, free_cash_flow=138000),
                    CashQualityPoint(period="2026-Q1", net_income=126000, operating_cash_flow=160000, free_cash_flow=81000),
                    CashQualityPoint(period="2026-Q2", net_income=124000, operating_cash_flow=198000, free_cash_flow=119000),
                    CashQualityPoint(period="2026-Q3", net_income=148000, operating_cash_flow=112000, free_cash_flow=27000),
                ],
                citation=PageCitation(doc_type="EEFF", page_number=2, note_or_section="Estado de Flujos"),
            ),
            one_off_items=[
                OneOffItem(
                    description="Ganancia por revalorización a valor razonable de propiedades de inversión (NIC 40)",
                    amount=46500,
                    unit="MMCLP",
                    direction="INFLA_UTILIDAD",
                    citation=PageCitation(doc_type="EEFF", page_number=3, note_or_section="Nota 14"),
                ),
            ],
            narrative_consistency=[
                NarrativeConsistencyCheck(
                    status="SESGO_OPTIMISTA",
                    management_claim="La gerencia atribuye la caída del flujo operacional únicamente a 'estacionalidad pre-Navidad'.",
                    accounting_reality="El Estado de Flujos muestra que además de inventarios (-94.000), crecieron las cuentas por cobrar (-61.000), lo cual no es puramente estacional de stock.",
                    citation=PageCitation(doc_type="EEFF", page_number=2, note_or_section="Estado de Flujos"),
                )
            ],
            forward_signals=[
                ForwardSignal(
                    category="VENCIMIENTO_DEUDA_12M",
                    signal="Vencimientos de deuda a menos de 12 meses suman MMCLP 540.000; parcialmente cubiertos tras colocación de bono UF 5 MM.",
                    horizon="Próximos 12 meses",
                    impact="NEUTRO",
                    citation=PageCitation(doc_type="EEFF", page_number=4, note_or_section="Nota 22"),
                ),
                ForwardSignal(
                    category="CAPEX_GUIDANCE",
                    signal="Guidance CapEx anual confirmado en USD 520 millones enfocado en logística y remodelaciones.",
                    horizon="2026-2027",
                    impact="NEUTRO",
                    citation=PageCitation(doc_type="ANALISIS_RAZONADO", page_number=3, note_or_section="Perspectivas"),
                ),
                ForwardSignal(
                    category="COVENANTS",
                    signal="Ratio DFN/EBITDA no bancario en 2,6x con amplia holgura frente al covenant máximo de 4,0x.",
                    horizon="2026-2027",
                    impact="POSITIVO",
                    citation=PageCitation(doc_type="EEFF", page_number=4, note_or_section="Nota 22"),
                ),
            ],
            management_promises_to_track=[
                "Verificar en 4T 2026 si el drenaje de inventarios (-MMCLP 94.000) se liquida en caja real sin castigar margen bruto.",
                "Comprobar que el gasto en GAV (+5,1% YoY en tecnología y marketing) no siga acelerando por sobre el crecimiento de ventas.",
            ],
            previous_promises_followup=(
                "En el trimestre anterior la administración prometió reducir el apalancamiento por debajo de 2,8x "
                "mediante venta de activos no estratégicos: CUMPLIDO (bajó a 2,6x apoyado por venta de terreno en Perú)."
            ),
            material_events=[
                MaterialEventItem(
                    event_date="2026-10-14",
                    title="Colocación de Bono Corporativo Serie AC por UF 5.000.000",
                    summary="Emisión a 10 años a tasa UF + 3,45% destinada a refinanciar deuda de corto plazo 2027.",
                    potential_price_impact="Positivo moderado: reduce riesgo de refinanciamiento y despeja vencimientos 2027.",
                    sentiment="POSITIVO",
                    page_number=1,
                ),
                MaterialEventItem(
                    event_date="2026-08-28",
                    title="Cierre de venta de terreno no estratégico en Perú por USD 42 millones",
                    summary="Ingreso de caja destinado íntegramente a prepagar deuda bancaria.",
                    potential_price_impact="Positivo: acelera desapalancamiento hacia meta de grado de inversión.",
                    sentiment="POSITIVO",
                    page_number=2,
                ),
            ],
        )

        existing_rep = (
            db.query(AnalysisReport)
            .filter(AnalysisReport.company_ticker == "FALABELLA.SN", AnalysisReport.period == "2026-Q3")
            .first()
        )
        if not existing_rep:
            db.add(
                AnalysisReport(
                    company_ticker="FALABELLA.SN",
                    period="2026-Q3",
                    verdict=demo_report.verdict,
                    report_json=demo_report.model_dump_json(),
                    model_used="demo-seed",
                    promises_summary="\n".join(f"- {p}" for p in demo_report.management_promises_to_track),
                )
            )

        for ev in demo_report.material_events:
            dup = (
                db.query(MaterialEvent)
                .filter(
                    MaterialEvent.company_ticker == "FALABELLA.SN",
                    MaterialEvent.event_date == ev.event_date,
                    MaterialEvent.title == ev.title,
                )
                .first()
            )
            if not dup:
                db.add(
                    MaterialEvent(
                        company_ticker="FALABELLA.SN",
                        event_date=ev.event_date,
                        title=ev.title,
                        summary=ev.summary,
                        potential_price_impact=ev.potential_price_impact,
                        sentiment=ev.sentiment,
                        doc_id=doc_he.id,
                        page_number=ev.page_number,
                    )
                )

        db.commit()
        print("Demo seed completado con exito (FALABELLA.SN 2026-Q3 + 28 empresas IPSA).")
    finally:
        db.close()


if __name__ == "__main__":
    seed_demo()
