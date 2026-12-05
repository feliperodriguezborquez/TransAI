"""Earnings & Dividend Calendar Sync for Chilean IPSA/IGPA companies."""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Dict, List

import yfinance as yf
from sqlalchemy.orm import Session

from backend.models import Company, Document, EarningsEvent

logger = logging.getLogger(__name__)


def _infer_upcoming_quarter_label(ev_date: date) -> str:
    """Map an earnings release date in Chile to the quarter being reported."""
    m = ev_date.month
    y = ev_date.year
    if m in (1, 2, 3):
        return f"{y - 1}-Q4"
    if m in (4, 5, 6):
        return f"{y}-Q1"
    if m in (7, 8, 9):
        return f"{y}-Q2"
    return f"{y}-Q3"


def _upsert_event(
    db: Session,
    ticker: str,
    event_type: str,
    event_date: str,
    period: str | None,
    status: str,
    source: str,
    notes: str | None = None,
) -> bool:
    existing = (
        db.query(EarningsEvent)
        .filter(
            EarningsEvent.company_ticker == ticker,
            EarningsEvent.event_type == event_type,
            EarningsEvent.event_date == event_date,
        )
        .first()
    )
    if existing:
        if existing.source != "MANUAL":
            existing.status = status
            existing.period = period or existing.period
            if notes:
                existing.notes = notes
        return False

    db.add(
        EarningsEvent(
            company_ticker=ticker,
            event_type=event_type,
            event_date=event_date,
            period=period,
            status=status,
            source=source,
            notes=notes,
        )
    )
    return True


def sync_earnings_calendar(
    db: Session,
    tickers: List[str] | None = None,
    ipsa_only: bool = True,
) -> Dict[str, Any]:
    """
    Fetch real upcoming Earnings Dates and Ex-Dividend Dates from Yahoo Finance (.SN)
    and register already-published CMF filings into the earnings calendar.
    """
    query = db.query(Company)
    if tickers:
        query = query.filter(Company.ticker.in_(tickers))
    elif ipsa_only:
        query = query.filter((Company.is_watchlist.is_(True)) | (Company.index_group == "IPSA"))

    companies = query.order_by(Company.ticker.asc()).all()
    added = 0
    checked = 0

    for comp in companies:
        checked += 1
        # 1. Add already-published CMF filings from our Document table
        cmf_docs = (
            db.query(Document)
            .filter(
                Document.company_ticker == comp.ticker,
                Document.doc_type.in_(["ANALISIS_RAZONADO", "EEFF"]),
                Document.published_at.isnot(None),
            )
            .all()
        )
        seen_periods = set()
        for doc in cmf_docs:
            if doc.period in seen_periods:
                continue
            seen_periods.add(doc.period)
            if _upsert_event(
                db=db,
                ticker=comp.ticker,
                event_type="RESULTADOS",
                event_date=doc.published_at[:10],
                period=doc.period,
                status="PUBLICADO",
                source="CMF",
                notes="Estados Financieros / Análisis Razonado ya disponible en CMF",
            ):
                added += 1

        # 2. Fetch live upcoming Earnings & Ex-Dividend dates from yfinance
        try:
            cal = yf.Ticker(comp.ticker).calendar
            if isinstance(cal, dict):
                e_dates = cal.get("Earnings Date") or []
                if isinstance(e_dates, (date, datetime)):
                    e_dates = [e_dates]
                for ed in e_dates[:1]:
                    if isinstance(ed, datetime):
                        ed = ed.date()
                    if isinstance(ed, date):
                        period_lbl = _infer_upcoming_quarter_label(ed)
                        if _upsert_event(
                            db=db,
                            ticker=comp.ticker,
                            event_type="RESULTADOS",
                            event_date=ed.isoformat(),
                            period=period_lbl,
                            status="ESTIMADA",
                            source="YFINANCE",
                            notes=f"Entrega estimada de resultados {period_lbl}",
                        ):
                            added += 1

                ex_div = cal.get("Ex-Dividend Date")
                if isinstance(ex_div, datetime):
                    ex_div = ex_div.date()
                if isinstance(ex_div, date):
                    if _upsert_event(
                        db=db,
                        ticker=comp.ticker,
                        event_type="DIVIDENDO",
                        event_date=ex_div.isoformat(),
                        period=None,
                        status="CONFIRMADA",
                        source="YFINANCE",
                        notes="Fecha corte dividendo (Ex-Dividend)",
                    ):
                        added += 1
        except Exception as exc:
            logger.debug("yfinance calendar unavailable for %s: %s", comp.ticker, exc)

    db.commit()
    return {"checked_companies": checked, "new_events_added": added}
