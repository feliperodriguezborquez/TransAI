"""Multimodal forensic financial analysis using Google Gemini (google-genai SDK)."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from google import genai
from google.genai import types

from backend.config import settings
from backend.schemas import ForensicAnalysisReport

logger = logging.getLogger(__name__)

INLINE_PDF_MAX_BYTES = 15 * 1024 * 1024  # 15 MB threshold; larger PDFs use Files API


SECTOR_FORENSIC_HINTS: Dict[str, str] = {
    "Bancos": (
        "Sector Bancario chileno (normativa CMF): audita margen de interés neto (NIM), "
        "gasto en provisiones por riesgo de crédito, morosidad >90 días, efecto de la UF/inflación "
        "en reajustes netos, y razón de eficiencia. No confundas provisiones adicionales voluntarias "
        "con deterioro estructural sin revisarlo en las notas."
    ),
    "Retail": (
        "Sector Retail chileno: audita variación de inventarios y cuentas por cobrar (cartera tarjeta/crédito), "
        "margen bruto por país, y separa estrictamente la revalorización de propiedades de inversión (NIC 40) "
        "de la ganancia operacional real."
    ),
    "Inmobiliaria / Malls": (
        "Sector Inmobiliario / Malls chileno: separa explícitamente el FFO / NOI recurrente de las "
        "ganancias o pérdidas contables por revalorización de propiedades de inversión (valor razonable NIC 40), "
        "que NO generan caja real."
    ),
    "Forestal / Celulosa": (
        "Sector Forestal chileno: separa el resultado operacional recurrente (EBITDA celulosa/maderas) "
        "de la variación de valor razonable de activos biológicos (NIC 41) y diferencias de cambio."
    ),
    "Minería / Litio": (
        "Sector Minero / Litio: audita volumen vendido vs. precio promedio realizado, cash cost unitario, "
        "pagos de arrendamiento/royalties (ej. CORFO) y CapEx de expansión vs. mantención."
    ),
}


def _build_system_prompt(company_name: str, sector: str, period: str, previous_promises: Optional[str]) -> str:
    sector_hint = ""
    for key, hint in SECTOR_FORENSIC_HINTS.items():
        if key.lower() in sector.lower():
            sector_hint = f"\n- **Enfoque sectorial ({sector}):** {hint}"
            break

    prev_block = ""
    if previous_promises:
        prev_block = (
            f"\n\n### MEMORIA DEL TRIMESTRE ANTERIOR (AUDITAR CUMPLIMIENTO)\n"
            f"En el reporte anterior la gerencia comprometió o justificó lo siguiente:\n"
            f"{previous_promises}\n"
            f"Debes contrastar explícitamente en `previous_promises_followup` si esas explicaciones "
            f"'puntuales' se resolvieron o si el problema persiste."
        )

    return f"""Eres un Analista Financiero Forense Senior especializado en acciones de la Bolsa de Santiago (IPSA / IGPA) y normativa IFRS/CMF de Chile.
Tu usuario es un inversionista autónomo experimentado que compra y vende acciones chilenas: NO quiere resúmenes genéricos ni relleno corporativo; quiere detectar rápido qué mueve el precio, si las utilidades son caja real o maquillaje contable, y verificar cada cifra en 2 segundos en el PDF original.

Empresa: **{company_name}** (Sector: {sector})
Período objetivo: **{period}**

### REGLAS OBLIGATORIAS DE AUDITORÍA FORENSE
1. **Semáforo Ejecutivo (30 segundos):** Entrega un veredicto claro (`POSITIVO`, `NEUTRO`, `MIXTO`, `ALERTA`), 3 puntos fuertes concretos y las alertas rojas más relevantes.
2. **Tabla Comparativa QoQ, YoY y LTM:** Extrae exactamente: Ingresos, EBITDA, Resultado Operacional, Utilidad Neta Controladora, Flujo de Caja Operacional (FCO), CapEx, Flujo de Caja Libre (FCF = FCO - CapEx) y Deuda Financiera Neta. Calcula o reporta `delta_qoq_pct`, `delta_yoy_pct` y `ltm_value` cuando sea posible. Explica el ítem específico detrás de cada variación.
3. **Auditoría de Calidad de Caja (Detección de Camuflaje):**
   - Contrasta Utilidad Neta vs. Flujo de Caja Operacional (FCO) y FCF. Si la utilidad sube pero el FCO cae, levanta alerta e investiga cuentas por cobrar, inventarios o ingresos devengados no cobrados.
   - Aísla efectos no recurrentes (*One-offs*): diferencias de cambio, revalorización de propiedades de inversión o activos biológicos, venta de activos, indemnizaciones o créditos tributarios extraordinarios.
   - Chequeo de consistencia narrativa: contrasta el tono del Análisis Razonado frente a los números duros de las Notas Explicativas (ej. gastos de administración, partes relacionadas).
4. **Radar Forward-Looking (Próximos Trimestres):** Extrae vencimientos de deuda a <12 meses, covenants, guidance de CapEx, backlog y perspectivas de precios/márgenes.{sector_hint}
5. **Trazabilidad Estricta por Página (Cero Acto de Fe):**
   - Cada hallazgo, métrica, alerta o señal DEBE incluir `doc_type` (`EEFF`, `ANALISIS_RAZONADO` o `HECHO_ESENCIAL`) y el número exacto de página `page_number` (entero >= 1) del PDF correspondiente donde el usuario puede verificar el dato.
   - Si solo recibes un tipo de documento (por ejemplo solo `ANALISIS_RAZONADO`), todas las citas deben referenciar ese `doc_type` y la página exacta de ese PDF.
6. **Idioma y Precisión:** Responde 100% en español financiero chileno claro. Si un dato no está presente en los PDFs adjuntos, usa `null` en los campos numéricos en vez de inventar cifras.{prev_block}"""


def analyze_pdfs_with_gemini(
    company_name: str,
    sector: str,
    period: str,
    documents: List[Tuple[str, Path]],  # List of (doc_type, pdf_path)
    previous_promises: Optional[str] = None,
    extra_financial_context: Optional[str] = None,
    max_retries: int = 4,
) -> ForensicAnalysisReport:
    """
    Send one or more CMF PDFs natively to Gemini 2.5 Flash and return a validated
    ForensicAnalysisReport (Pydantic Structured Output).
    Handles HTTP 429 rate limits with exponential backoff for Free Tier safety.
    """
    api_key = settings.gemini_api_key.strip()
    if not api_key or api_key == "tu_api_key_de_google_ai_studio_aqui":
        raise ValueError(
            "GEMINI_API_KEY no está configurada. Crea tu archivo .env con una API Key gratuita de Google AI Studio."
        )

    if not documents:
        raise ValueError("Se requiere al menos un documento PDF para ejecutar el análisis.")

    client = genai.Client(api_key=api_key)
    uploaded_files = []
    contents = []

    try:
        for doc_type, pdf_path in documents:
            if not pdf_path.exists():
                raise FileNotFoundError(f"PDF no encontrado: {pdf_path}")

            size_bytes = pdf_path.stat().st_size
            contents.append(
                f"=== INICIO DOCUMENTO: {doc_type} (archivo: {pdf_path.name}) ==="
            )
            if size_bytes <= INLINE_PDF_MAX_BYTES:
                contents.append(
                    types.Part.from_bytes(
                        data=pdf_path.read_bytes(),
                        mime_type="application/pdf",
                    )
                )
            else:
                logger.info("Uploading large PDF (%s MB) via Gemini Files API...", round(size_bytes / 1e6, 1))
                uploaded = client.files.upload(file=str(pdf_path))
                uploaded_files.append(uploaded)
                contents.append(uploaded)

        if extra_financial_context:
            contents.append(
                "=== DATOS FINANCIEROS TRIMESTRALES COMPLEMENTARIOS (FUENTE MERCADO / BANCOS) ===\n"
                + extra_financial_context
            )

        contents.append(
            f"Analiza integralmente los documentos adjuntos de {company_name} correspondientes al período {period} "
            f"y genera el reporte estructurado de auditoría financiera forense respetando los números de página exactos."
        )

        system_instruction = _build_system_prompt(company_name, sector, period, previous_promises)
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=ForensicAnalysisReport,
            temperature=0.1,
        )

        last_exc: Optional[Exception] = None
        for attempt in range(1, max_retries + 1):
            try:
                logger.info(
                    "Calling Gemini (%s) for %s %s (attempt %d/%d)...",
                    settings.gemini_model,
                    company_name,
                    period,
                    attempt,
                    max_retries,
                )
                response = client.models.generate_content(
                    model=settings.gemini_model,
                    contents=contents,
                    config=config,
                )

                if getattr(response, "parsed", None) is not None:
                    return response.parsed

                if response.text:
                    return ForensicAnalysisReport.model_validate_json(response.text)

                raise RuntimeError("Gemini devolvió una respuesta vacía.")

            except Exception as exc:
                last_exc = exc
                err_str = str(exc).lower()
                is_rate_limit = any(
                    k in err_str for k in ["429", "resource_exhausted", "quota", "rate limit", "too many requests"]
                )
                if is_rate_limit and attempt < max_retries:
                    backoff = 15 * (2 ** (attempt - 1))
                    logger.warning(
                        "Rate limit (429) hit on attempt %d. Sleeping %ds before retry...",
                        attempt,
                        backoff,
                    )
                    time.sleep(backoff)
                    continue
                raise

        raise RuntimeError(f"Error tras {max_retries} intentos en Gemini: {last_exc}")

    finally:
        for uf in uploaded_files:
            try:
                client.files.delete(name=uf.name)
            except Exception as cleanup_exc:
                logger.debug("Could not delete temporary Gemini file %s: %s", uf.name, cleanup_exc)
