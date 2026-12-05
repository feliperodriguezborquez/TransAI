"""Pydantic schemas for Gemini Structured Outputs and API responses."""

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


DocType = Literal["EEFF", "ANALISIS_RAZONADO", "HECHO_ESENCIAL"]
VerdictType = Literal["POSITIVO", "NEUTRO", "MIXTO", "ALERTA"]
SeverityType = Literal["ALTA", "MEDIA", "BAJA"]
SentimentType = Literal["POSITIVO", "NEGATIVO", "NEUTRO"]


class PageCitation(BaseModel):
    doc_type: DocType = Field(
        description="Tipo de documento PDF fuente: EEFF, ANALISIS_RAZONADO o HECHO_ESENCIAL."
    )
    page_number: int = Field(
        ge=1,
        description="Número de página exacto (base 1) dentro del PDF donde aparece el dato o nota.",
    )
    note_or_section: Optional[str] = Field(
        default=None,
        description="Referencia corta opcional, ej. 'Nota 21' o 'Estado de Flujos'.",
    )


class ExecutivePoint(BaseModel):
    text: str = Field(description="Punto concreto y cuantificado para un inversionista bursátil.")
    citation: PageCitation


class MetricComparison(BaseModel):
    metric_name: str = Field(
        description=(
            "Nombre de la métrica: Ingresos, EBITDA, Resultado Operacional, "
            "Utilidad Neta Controladora, Flujo de Caja Operacional (FCO), CapEx, "
            "Flujo de Caja Libre (FCF), Deuda Financiera Neta."
        )
    )
    unit: str = Field(description="Unidad monetaria reportada, ej. 'MMCLP', 'MUSD', 'MMUSD'.")
    current_quarter: Optional[float] = Field(
        default=None, description="Valor numérico del trimestre reportado."
    )
    prev_quarter: Optional[float] = Field(
        default=None, description="Valor numérico del trimestre inmediatamente anterior (QoQ)."
    )
    prev_year_quarter: Optional[float] = Field(
        default=None, description="Valor numérico del mismo trimestre del año anterior (YoY)."
    )
    ltm_value: Optional[float] = Field(
        default=None, description="Valor acumulado últimos 12 meses (LTM) si es calculable o reportado."
    )
    delta_qoq_pct: Optional[float] = Field(
        default=None, description="Variación porcentual QoQ (ej. -12.4 para -12.4%)."
    )
    delta_yoy_pct: Optional[float] = Field(
        default=None, description="Variación porcentual YoY (ej. 18.5 para +18.5%)."
    )
    driver_explanation: str = Field(
        description="Qué ítem específico explica la variación principal (sin generalidades)."
    )
    citation: PageCitation


class CashQualityPoint(BaseModel):
    period: str = Field(description="Trimestre, ej. '2025-Q4', '2026-Q1', '2026-Q2', '2026-Q3'.")
    net_income: Optional[float] = Field(default=None, description="Utilidad Neta Controladora.")
    operating_cash_flow: Optional[float] = Field(default=None, description="Flujo de Caja Operacional (FCO).")
    free_cash_flow: Optional[float] = Field(default=None, description="Flujo de Caja Libre (FCF = FCO - CapEx).")


class CashQualityAudit(BaseModel):
    unit: str = Field(description="Unidad monetaria de la serie histórica, ej. 'MMCLP' o 'MUSD'.")
    quality_rating: Literal["ALTA", "MEDIA", "BAJA", "ALERTA_CONTABLE"] = Field(
        description="Evaluación de si las utilidades contables se convierten en caja real."
    )
    net_income_vs_fco_analysis: str = Field(
        description=(
            "Diagnóstico forense de divergencias entre Utilidad Neta y Flujo de Caja Operacional "
            "(cuentas por cobrar, inventarios, ingresos devengados no cobrados)."
        )
    )
    historical_series: List[CashQualityPoint] = Field(
        default_factory=list,
        description="Serie trimestral (idealmente últimos 2 a 4 trimestres visibles en el reporte) para graficar.",
    )
    citation: PageCitation


class OneOffItem(BaseModel):
    description: str = Field(
        description="Efecto no recurrente aislado (revalorización propiedades, activos biológicos, tipo de cambio, venta de activos, créditos tributarios)."
    )
    amount: Optional[float] = Field(default=None, description="Monto estimado en la unidad del reporte.")
    unit: str = Field(default="MMCLP", description="Unidad monetaria.")
    direction: Literal["INFLA_UTILIDAD", "DEPRIME_UTILIDAD", "NEUTRO"] = Field(
        description="Si el efecto maquilla/infla artificialmente la utilidad o la deprime puntualmente."
    )
    citation: PageCitation


class ForensicRedFlag(BaseModel):
    title: str = Field(description="Título breve y directo de la alerta.")
    severity: SeverityType
    category: Literal[
        "CALIDAD_CAJA",
        "ONE_OFF",
        "DEUDA_Y_LIQUIDEZ",
        "CONSISTENCIA_NARRATIVA",
        "PARTES_RELACIONADAS",
    ]
    detail: str = Field(description="Explicación concreta del hallazgo y por qué importa para el precio de la acción.")
    citation: PageCitation


class NarrativeConsistencyCheck(BaseModel):
    status: Literal["CONSISTENTE", "SESGO_OPTIMISTA", "CONTRADICCION_DETECTADA"]
    management_claim: str = Field(description="Qué dice la gerencia en el Análisis Razonado.")
    accounting_reality: str = Field(description="Qué muestran realmente las Notas Explicativas o flujos.")
    citation: PageCitation


class ForwardSignal(BaseModel):
    category: Literal[
        "VENCIMIENTO_DEUDA_12M",
        "COVENANTS",
        "CAPEX_GUIDANCE",
        "BACKLOG_DEMANDA",
        "MARGENES_PRECIOS",
    ]
    signal: str = Field(description="Señal concreta hacia adelante para los próximos trimestres.")
    horizon: str = Field(description="Horizonte temporal, ej. 'Próximos 12 meses', '2027', 'Próximo trimestre'.")
    impact: SentimentType
    citation: PageCitation


class MaterialEventItem(BaseModel):
    event_date: str = Field(description="Fecha en formato YYYY-MM-DD.")
    title: str = Field(description="Título corto del hecho esencial.")
    summary: str = Field(description="Resumen concreto del evento.")
    potential_price_impact: str = Field(description="Posible impacto en valoración o flujo de la acción.")
    sentiment: SentimentType
    page_number: int = Field(ge=1, default=1)


class ForensicAnalysisReport(BaseModel):
    company_name: str
    period: str = Field(description="Período analizado, ej. '2026-Q3'.")
    reporting_currency: str = Field(description="Moneda principal de reporte, ej. 'MMCLP' o 'MUSD'.")

    # 1. Semáforo Ejecutivo (30 segundos)
    verdict: VerdictType = Field(description="Veredicto global para el inversionista.")
    executive_summary: str = Field(
        description="Resumen ejecutivo directo en 3-4 líneas sin relleno, enfocado en drivers de precio."
    )
    strengths: List[ExecutivePoint] = Field(
        default_factory=list, description="Exactamente 3 puntos fuertes concretos con cita de página."
    )
    red_flags: List[ForensicRedFlag] = Field(
        default_factory=list, description="Alertas rojas forenses concretas con cita de página."
    )

    # 2. Tabla Comparativa QoQ / YoY / LTM
    metrics_table: List[MetricComparison] = Field(
        default_factory=list,
        description="Tabla con Ingresos, EBITDA, Resultado Operacional, Utilidad Neta, FCO, CapEx, FCF y Deuda Neta.",
    )

    # 3. Auditoría de Calidad de Caja & Detección de Camuflaje
    cash_quality_audit: CashQualityAudit
    one_off_items: List[OneOffItem] = Field(default_factory=list)
    narrative_consistency: List[NarrativeConsistencyCheck] = Field(default_factory=list)

    # 4. Señales Forward-Looking y Memoria de Promesas
    forward_signals: List[ForwardSignal] = Field(default_factory=list)
    management_promises_to_track: List[str] = Field(
        default_factory=list,
        description="Compromisos o explicaciones 'puntuales' de la gerencia para auditar el próximo trimestre.",
    )
    previous_promises_followup: Optional[str] = Field(
        default=None,
        description="Contraste con lo prometido en el trimestre anterior si existía historial previo.",
    )

    # 5. Hechos Esenciales extraídos (si se incluyó PDF de Hechos Esenciales o menciones en Notas)
    material_events: List[MaterialEventItem] = Field(default_factory=list)
