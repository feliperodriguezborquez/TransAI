"""Shared business logic for seeding IPSA/IGPA catalog, running Gemini analysis, and storing results."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from backend.analyzer.gemini_analyzer import analyze_pdfs_with_gemini
from backend.config import settings
from backend.ingestion.ipsa_companies import IPSA_COMPANIES
from backend.models import AnalysisReport, Company, Document, MaterialEvent
from backend.schemas import ForensicAnalysisReport
from backend.storage import ensure_local_pdf

logger = logging.getLogger(__name__)


def ensure_ipsa_catalog(db: Session) -> int:
    """Insert missing IPSA/IGPA companies and sync metadata fields. Returns count added."""
    existing_map = {c.ticker: c for c in db.query(Company).all()}
    added = 0
    for item in IPSA_COMPANIES:
        existing = existing_map.get(item["ticker"])
        if not existing:
            db.add(
                Company(
                    ticker=item["ticker"],
                    name=item["name"],
                    rut=item["rut"],
                    rut_dv=item["rut_dv"],
                    cmf_entity_code=item["cmf_entity_code"],
                    cmf_market=item["cmf_market"],
                    cmf_entity_type=item["cmf_entity_type"],
                    index_group=item["index_group"],
                    sector=item["sector"],
                    currency=item["currency"],
                    is_watchlist=item["default_watchlist"],
                )
            )
            added += 1
        else:
            existing.cmf_market = item["cmf_market"]
            existing.cmf_entity_type = item["cmf_entity_type"]
            existing.index_group = item["index_group"]
    db.commit()
    return added


def get_previous_promises(db: Session, company_ticker: str, current_period: str) -> Optional[str]:
    """Fetch management promises from the most recent prior period for narrative tracking."""
    prior = (
        db.query(AnalysisReport)
        .filter(
            AnalysisReport.company_ticker == company_ticker,
            AnalysisReport.period < current_period,
            AnalysisReport.promises_summary.isnot(None),
        )
        .order_by(AnalysisReport.period.desc())
        .first()
    )
    return prior.promises_summary if prior else None


def run_forensic_analysis_for_period(
    db: Session,
    company: Company,
    period: str,
) -> AnalysisReport:
    """
    Collect stored PDFs for (company, period), send them natively to Gemini 2.5 Flash,
    persist the ForensicAnalysisReport and any extracted MaterialEvents.
    """
    docs: List[Document] = (
        db.query(Document)
        .filter(Document.company_ticker == company.ticker, Document.period == period)
        .order_by(Document.created_at.asc())
        .all()
    )
    if not docs:
        raise ValueError(f"No hay PDFs cargados para {company.ticker} en el período {period}.")

    # Prioritize ANALISIS_RAZONADO + EEFF + up to 2 recent HECHO_ESENCIAL to stay fast and accurate
    doc_pairs: List[Tuple[str, Path]] = []
    hecho_doc_id: Optional[int] = None
    hecho_count = 0

    for d in docs:
        p = ensure_local_pdf(d.local_path)
        if not p:
            continue
        if d.doc_type == "HECHO_ESENCIAL":
            if hecho_count >= 2:
                continue
            hecho_count += 1
            hecho_doc_id = d.id
        doc_pairs.append((d.doc_type, p))

    if not doc_pairs:
        raise FileNotFoundError("Los archivos PDF registrados no se encuentran en disco ni en Supabase Storage.")

    # For Chilean Banks (whose EE.FF. live on SBIF portal rather than RVEMI PDFs),
    # automatically attach real 5-quarter financials so Gemini can audit margins, earnings & trends!
    extra_ctx: Optional[str] = None
    has_eeff_pdf = any(dt in ("EEFF", "ANALISIS_RAZONADO") for dt, _ in doc_pairs)
    if not has_eeff_pdf:
        try:
            from backend.ingestion.stock_analytics import get_multi_quarter_comparison
            mq = get_multi_quarter_comparison(db, company.ticker)
            if mq.get("rows"):
                extra_ctx = json.dumps(mq, ensure_ascii=False)
        except Exception as exc:
            logger.debug("Optional multi-quarter context skipped: %s", exc)

    previous_promises = get_previous_promises(db, company.ticker, period)
    report: ForensicAnalysisReport = analyze_pdfs_with_gemini(
        company_name=company.name,
        sector=company.sector,
        period=period,
        documents=doc_pairs,
        previous_promises=previous_promises,
        extra_financial_context=extra_ctx,
    )

    promises_text = (
        "\n".join(f"- {p}" for p in report.management_promises_to_track)
        if report.management_promises_to_track
        else None
    )

    existing = (
        db.query(AnalysisReport)
        .filter(AnalysisReport.company_ticker == company.ticker, AnalysisReport.period == period)
        .first()
    )
    report_json = report.model_dump_json()

    if existing:
        existing.verdict = report.verdict
        existing.report_json = report_json
        existing.model_used = settings.gemini_model
        existing.promises_summary = promises_text
        saved_report = existing
    else:
        saved_report = AnalysisReport(
            company_ticker=company.ticker,
            period=period,
            verdict=report.verdict,
            report_json=report_json,
            model_used=settings.gemini_model,
            promises_summary=promises_text,
        )
        db.add(saved_report)

    if report.material_events:
        for ev in report.material_events:
            dup = (
                db.query(MaterialEvent)
                .filter(
                    MaterialEvent.company_ticker == company.ticker,
                    MaterialEvent.event_date == ev.event_date,
                    MaterialEvent.title == ev.title[:250],
                )
                .first()
            )
            if not dup:
                db.add(
                    MaterialEvent(
                        company_ticker=company.ticker,
                        event_date=ev.event_date,
                        title=ev.title[:250],
                        summary=ev.summary,
                        potential_price_impact=ev.potential_price_impact,
                        sentiment=ev.sentiment,
                        doc_id=hecho_doc_id or docs[0].id,
                        page_number=ev.page_number,
                    )
                )

    db.commit()
    db.refresh(saved_report)
    return saved_report


def parse_report_json(report: Optional[AnalysisReport]) -> Optional[dict]:
    if not report:
        return None
    try:
        return json.loads(report.report_json)
    except Exception:
        return None
