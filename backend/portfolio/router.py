"""FastAPI router for Portfolio, Earnings Calendar, Personal Trading Rules & Safe Broker Receipts."""

from __future__ import annotations

import hashlib
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from pypdf import PdfReader
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import get_db
from backend.ingestion.market_data import compute_ltm_multiples, refresh_company_market_data
from backend.models import (
    AnalysisReport,
    Company,
    EarningsEvent,
    PortfolioPosition,
    PortfolioTransaction,
    RuleAlert,
    TradingRule,
)
from backend.notifier.email_sender import send_rule_alerts_email
from backend.portfolio.calendar_sync import sync_earnings_calendar
from backend.portfolio.inbox_scanner import parse_receipt_text_with_ai, scan_broker_inbox_readonly
from backend.portfolio.rules_engine import (
    ensure_starter_rules,
    evaluate_all_rules,
    evaluate_company_breakdown,
    evaluate_rules_breakdown,
)
from backend.services import parse_report_json

router = APIRouter(prefix="/api", tags=["Portfolio, Calendar & Rules"])


# --- Pydantic Request Bodies ---
class PositionUpsert(BaseModel):
    company_ticker: str
    status: str  # TENGO | QUIERO_COMPRAR | QUIERO_VENDER | OBSERVANDO
    shares: Optional[float] = None
    avg_buy_price: Optional[float] = None
    limit_buy_price: Optional[float] = None
    target_buy_price: Optional[float] = None
    target_sell_price: Optional[float] = None
    limit_sell_price: Optional[float] = None
    notes: Optional[str] = None


class AlertEmailRequest(BaseModel):
    recipient_email: Optional[str] = None


class ManualTransactionCreate(BaseModel):
    company_ticker: str
    tx_type: str  # COMPRA | VENTA | DIVIDENDO
    tx_date: str  # YYYY-MM-DD
    shares: Optional[float] = None
    price_per_share: Optional[float] = None
    total_amount: Optional[float] = None
    broker_name: Optional[str] = None
    notes: Optional[str] = None


class CalendarEventCreate(BaseModel):
    company_ticker: str
    event_type: str = "RESULTADOS"  # RESULTADOS | DIVIDENDO | JUNTA
    event_date: str  # YYYY-MM-DD
    period: Optional[str] = None
    status: str = "CONFIRMADA"
    notes: Optional[str] = None


class RuleCreate(BaseModel):
    name: str
    action_type: str = "COMPRA"  # COMPRA | VENTA | ALERTA
    rule_mode: str = "CUANTITATIVA"  # CUANTITATIVA | TEXTO_IA
    company_ticker: Optional[str] = None
    metric_key: Optional[str] = None
    operator: Optional[str] = "<="
    threshold_value: Optional[str] = None
    rule_text: Optional[str] = None


class InboxScanRequest(BaseModel):
    days_back: int = 30
    trusted_domains: Optional[List[str]] = None
    update_portfolio: bool = True


class ManualReceiptTextRequest(BaseModel):
    receipt_text: str
    update_portfolio: bool = True


# ==========================================
# 1. PORTFOLIO POSITIONS (TENGO / COMPRAR / VENDER / OBSERVANDO)
# ==========================================
@router.get("/portfolio")
def get_portfolio(db: Session = Depends(get_db)):
    ensure_starter_rules(db)
    active_rules = db.query(TradingRule).filter(TradingRule.is_active.is_(True)).order_by(TradingRule.id.asc()).all()
    positions = db.query(PortfolioPosition).order_by(PortfolioPosition.updated_at.desc()).all()
    items = []
    for p in positions:
        c = db.query(Company).filter(Company.ticker == p.company_ticker).first()
        if not c:
            continue
        latest_rep = (
            db.query(AnalysisReport)
            .filter(AnalysisReport.company_ticker == c.ticker)
            .order_by(AnalysisReport.period.desc())
            .first()
        )
        rep_data = parse_report_json(latest_rep)
        multiples = (
            compute_ltm_multiples(c.market_cap, rep_data.get("metrics_table", []))
            if rep_data and rep_data.get("metrics_table")
            else {"pe_ltm": None, "ev_ebitda_ltm": None, "fcf_yield_ltm_pct": None}
        )
        breakdown = evaluate_company_breakdown(c, p, rep_data, active_rules)

        pnl_pct = None
        market_value = None
        if c.last_price and p.avg_buy_price and p.avg_buy_price > 0:
            pnl_pct = round(((c.last_price - p.avg_buy_price) / p.avg_buy_price) * 100.0, 2)
        if c.last_price and p.shares:
            market_value = round(c.last_price * p.shares, 0)

        items.append(
            {
                "id": p.id,
                "ticker": c.ticker,
                "name": c.name,
                "sector": c.sector,
                "index_group": c.index_group,
                "status": p.status,
                "shares": p.shares,
                "avg_buy_price": p.avg_buy_price,
                "limit_buy_price": p.limit_buy_price,
                "target_buy_price": p.target_buy_price,
                "target_sell_price": p.target_sell_price,
                "limit_sell_price": p.limit_sell_price,
                "notes": p.notes,
                "last_price": c.last_price,
                "price_change_1d_pct": c.price_change_1d_pct,
                "pnl_pct": pnl_pct,
                "market_value": market_value,
                "latest_period": latest_rep.period if latest_rep else None,
                "latest_verdict": latest_rep.verdict if latest_rep else None,
                "pe_ltm": multiples.get("pe_ltm"),
                "ev_ebitda_ltm": multiples.get("ev_ebitda_ltm"),
                "fcf_yield_ltm_pct": multiples.get("fcf_yield_ltm_pct"),
                "price_zone": breakdown.get("price_zone"),
                "rules_breakdown": breakdown,
            }
        )
    return items


@router.post("/portfolio/position")
def upsert_position(req: PositionUpsert, db: Session = Depends(get_db)):
    comp = db.query(Company).filter(Company.ticker == req.company_ticker).first()
    if not comp:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    if req.status not in ("TENGO", "QUIERO_COMPRAR", "QUIERO_VENDER", "OBSERVANDO"):
        raise HTTPException(status_code=400, detail="Estado inválido.")

    pos = db.query(PortfolioPosition).filter(PortfolioPosition.company_ticker == req.company_ticker).first()
    if not pos:
        pos = PortfolioPosition(company_ticker=req.company_ticker)
        db.add(pos)

    pos.status = req.status
    pos.shares = req.shares
    pos.avg_buy_price = req.avg_buy_price
    pos.limit_buy_price = req.limit_buy_price
    pos.target_buy_price = req.target_buy_price
    pos.target_sell_price = req.target_sell_price
    pos.limit_sell_price = req.limit_sell_price
    pos.notes = req.notes

    # Keep watchlist synced automatically
    comp.is_watchlist = True
    if not comp.last_price:
        refresh_company_market_data(db, comp)

    db.commit()
    return {"status": "ok", "ticker": comp.ticker, "position_status": pos.status}


@router.delete("/portfolio/position/{ticker}")
def delete_position(ticker: str, db: Session = Depends(get_db)):
    pos = db.query(PortfolioPosition).filter(PortfolioPosition.company_ticker == ticker).first()
    if pos:
        db.delete(pos)
        db.commit()
    return {"status": "deleted", "ticker": ticker}


@router.post("/portfolio/refresh-prices")
def refresh_portfolio_prices(db: Session = Depends(get_db)):
    tickers = {p.company_ticker for p in db.query(PortfolioPosition).all()}
    tickers |= {c.ticker for c in db.query(Company).filter(Company.is_watchlist.is_(True)).all()}
    updated = 0
    for c in db.query(Company).filter(Company.ticker.in_(list(tickers))).all():
        refresh_company_market_data(db, c)
        updated += 1
    return {"updated": updated}


# ==========================================
# 2. EARNINGS & DIVIDEND CALENDAR
# ==========================================
@router.get("/calendar")
def get_calendar(only_mine: bool = False, db: Session = Depends(get_db)):
    mine_tickers = {p.company_ticker for p in db.query(PortfolioPosition).all()}
    mine_tickers |= {c.ticker for c in db.query(Company).filter(Company.is_watchlist.is_(True)).all()}

    query = db.query(EarningsEvent).order_by(EarningsEvent.event_date.asc())
    if only_mine and mine_tickers:
        query = query.filter(EarningsEvent.company_ticker.in_(list(mine_tickers)))

    events = query.all()
    comp_map = {c.ticker: c for c in db.query(Company).all()}
    pos_map = {p.company_ticker: p.status for p in db.query(PortfolioPosition).all()}

    return [
        {
            "id": e.id,
            "ticker": e.company_ticker,
            "company_name": comp_map[e.company_ticker].name if e.company_ticker in comp_map else e.company_ticker,
            "sector": comp_map[e.company_ticker].sector if e.company_ticker in comp_map else "",
            "is_mine": e.company_ticker in mine_tickers,
            "portfolio_status": pos_map.get(e.company_ticker),
            "event_type": e.event_type,
            "event_date": e.event_date,
            "period": e.period,
            "status": e.status,
            "source": e.source,
            "notes": e.notes,
        }
        for e in events
    ]


@router.post("/calendar/sync")
def trigger_calendar_sync(db: Session = Depends(get_db)):
    return sync_earnings_calendar(db, ipsa_only=True)


@router.post("/calendar/event")
def create_calendar_event(req: CalendarEventCreate, db: Session = Depends(get_db)):
    comp = db.query(Company).filter(Company.ticker == req.company_ticker).first()
    if not comp:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")

    existing = (
        db.query(EarningsEvent)
        .filter(
            EarningsEvent.company_ticker == req.company_ticker,
            EarningsEvent.event_type == req.event_type,
            EarningsEvent.event_date == req.event_date,
        )
        .first()
    )
    if existing:
        existing.period = req.period
        existing.status = req.status
        existing.notes = req.notes
        existing.source = "MANUAL"
    else:
        db.add(
            EarningsEvent(
                company_ticker=req.company_ticker,
                event_type=req.event_type,
                event_date=req.event_date,
                period=req.period,
                status=req.status,
                source="MANUAL",
                notes=req.notes,
            )
        )
    db.commit()
    return {"status": "ok"}


@router.delete("/calendar/event/{event_id}")
def delete_calendar_event(event_id: int, db: Session = Depends(get_db)):
    ev = db.query(EarningsEvent).filter(EarningsEvent.id == event_id).first()
    if ev:
        db.delete(ev)
        db.commit()
    return {"status": "deleted"}


# ==========================================
# 3. PERSONAL BUY/SELL RULES & ALERTS
# ==========================================
@router.get("/rules")
def list_rules_and_alerts(db: Session = Depends(get_db)):
    ensure_starter_rules(db)
    rules = db.query(TradingRule).order_by(TradingRule.created_at.desc()).all()
    alerts = (
        db.query(RuleAlert)
        .filter(RuleAlert.is_dismissed.is_(False))
        .order_by(RuleAlert.triggered_at.desc())
        .all()
    )
    comp_map = {c.ticker: c.name for c in db.query(Company).all()}
    return {
        "rules": [
            {
                "id": r.id,
                "name": r.name,
                "action_type": r.action_type,
                "rule_mode": r.rule_mode,
                "company_ticker": r.company_ticker,
                "metric_key": r.metric_key,
                "operator": r.operator,
                "threshold_value": r.threshold_value,
                "rule_text": r.rule_text,
                "is_active": bool(r.is_active),
            }
            for r in rules
        ],
        "alerts": [
            {
                "id": a.id,
                "rule_id": a.rule_id,
                "ticker": a.company_ticker,
                "company_name": comp_map.get(a.company_ticker, a.company_ticker),
                "action_type": a.action_type,
                "title": a.title,
                "reason": a.reason,
                "triggered_at": a.triggered_at.isoformat() if a.triggered_at else None,
            }
            for a in alerts
        ],
    }


@router.post("/rules")
def create_rule(req: RuleCreate, db: Session = Depends(get_db)):
    r = TradingRule(
        name=req.name.strip(),
        action_type=req.action_type,
        rule_mode=req.rule_mode,
        company_ticker=req.company_ticker or None,
        metric_key=req.metric_key,
        operator=req.operator,
        threshold_value=req.threshold_value,
        rule_text=req.rule_text,
        is_active=True,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return {"id": r.id, "status": "created"}


@router.post("/rules/upload")
async def upload_rules_document(
    name: str = Form(...),
    action_type: str = Form("ALERTA"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Upload a .xlsx, .csv, .txt, .md, or .pdf file with the user's personal investing rules."""
    import io

    raw = await file.read()
    fname = (file.filename or "").lower()
    extracted = ""
    if fname.endswith(".pdf") or raw[:4] == b"%PDF":
        reader = PdfReader(io.BytesIO(raw))
        extracted = "\n".join((p.extract_text() or "") for p in reader.pages[:15]).strip()
    elif fname.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
        lines = []
        for sheet_name in wb.sheetnames[:10]:
            ws = wb[sheet_name]
            sheet_lines = []
            for row in ws.iter_rows(max_row=250, values_only=True):
                cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
                if cells:
                    sheet_lines.append(" | ".join(cells))
            if sheet_lines:
                lines.append(f"[Hoja: {sheet_name}]\n" + "\n".join(sheet_lines))
        wb.close()
        extracted = "\n\n".join(lines).strip()
    else:
        extracted = raw.decode("utf-8", errors="replace").strip()

    if not extracted:
        raise HTTPException(status_code=400, detail="No se pudo leer texto del archivo subido.")

    r = TradingRule(
        name=name.strip(),
        action_type=action_type,
        rule_mode="TEXTO_IA",
        rule_text=extracted[:8000],
        is_active=True,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return {"id": r.id, "chars": len(extracted)}


@router.get("/rules/breakdown")
def get_rules_breakdown(db: Session = Depends(get_db)):
    """Exact rule-by-rule breakdown (passes/fails + by how much) across portfolio/watchlist stocks."""
    return evaluate_rules_breakdown(db)


@router.get("/rules/breakdown/{ticker}")
def get_company_rules_breakdown(ticker: str, db: Session = Depends(get_db)):
    rows = evaluate_rules_breakdown(db, ticker=ticker)
    if not rows:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    return rows[0]


@router.post("/rules/send-alerts-email")
def trigger_alerts_email(req: AlertEmailRequest, db: Session = Depends(get_db)):
    """Send current active Buy/Sell rule & price-zone alerts with rule-by-rule breakdown via email."""
    evaluate_all_rules(db, include_ai=False)
    active_alerts = (
        db.query(RuleAlert)
        .filter(RuleAlert.is_dismissed.is_(False))
        .order_by(RuleAlert.triggered_at.desc())
        .all()
    )
    if not active_alerts:
        return {"sent": False, "message": "No hay alertas de compra/venta activas en este momento."}

    alerts_payload = [
        {
            "ticker": a.company_ticker,
            "action_type": a.action_type,
            "title": a.title,
            "reason": a.reason,
        }
        for a in active_alerts
    ]
    breakdowns = evaluate_rules_breakdown(db)
    try:
        return send_rule_alerts_email(alerts_payload, breakdowns, recipient_override=req.recipient_email)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/rules/{rule_id}/toggle")
def toggle_rule(rule_id: int, db: Session = Depends(get_db)):
    r = db.query(TradingRule).filter(TradingRule.id == rule_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Regla no encontrada.")
    r.is_active = not bool(r.is_active)
    db.commit()
    return {"id": r.id, "is_active": r.is_active}


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(get_db)):
    r = db.query(TradingRule).filter(TradingRule.id == rule_id).first()
    if r:
        db.delete(r)
        db.commit()
    return {"status": "deleted"}


@router.post("/rules/evaluate")
def run_rules_evaluation(include_ai: bool = True, db: Session = Depends(get_db)):
    return evaluate_all_rules(db, include_ai=include_ai)


@router.post("/alerts/{alert_id}/dismiss")
def dismiss_alert(alert_id: int, db: Session = Depends(get_db)):
    a = db.query(RuleAlert).filter(RuleAlert.id == alert_id).first()
    if a:
        a.is_dismissed = True
        db.commit()
    return {"status": "dismissed"}


# ==========================================
# 4. SAFE BROKER RECEIPTS & TRANSACTIONS
# ==========================================
@router.get("/inbox/config")
def get_inbox_config():
    return {
        "email_configured": settings.email_configured,
        "imap_configured": settings.imap_configured,
        "notify_email_to": settings.notify_email_to.strip() or None,
        "imap_user": settings.effective_imap_user or None,
        "trusted_broker_domains": settings.broker_domains_list,
    }


@router.get("/transactions")
def list_transactions(db: Session = Depends(get_db)):
    txs = db.query(PortfolioTransaction).order_by(PortfolioTransaction.tx_date.desc(), PortfolioTransaction.id.desc()).limit(100).all()
    return [
        {
            "id": t.id,
            "ticker": t.company_ticker or t.raw_symbol,
            "tx_type": t.tx_type,
            "tx_date": t.tx_date,
            "shares": t.shares,
            "price_per_share": t.price_per_share,
            "total_amount": t.total_amount,
            "currency": t.currency,
            "broker_name": t.broker_name,
            "source": t.source,
            "notes": t.notes,
        }
        for t in txs
    ]


@router.post("/transactions/manual")
def add_manual_transaction(req: ManualTransactionCreate, db: Session = Depends(get_db)):
    from backend.portfolio.inbox_scanner import _apply_transaction_to_portfolio

    tx = PortfolioTransaction(
        company_ticker=req.company_ticker,
        raw_symbol=req.company_ticker.replace(".SN", ""),
        tx_type=req.tx_type,
        tx_date=req.tx_date,
        shares=req.shares,
        price_per_share=req.price_per_share,
        total_amount=req.total_amount or ((req.shares or 0) * (req.price_per_share or 0) or None),
        broker_name=req.broker_name,
        source="MANUAL",
        notes=req.notes,
    )
    db.add(tx)
    _apply_transaction_to_portfolio(db, tx)
    db.commit()
    return {"id": tx.id, "status": "created"}


@router.post("/inbox/scan-receipts")
def scan_inbox(req: InboxScanRequest, db: Session = Depends(get_db)):
    try:
        return scan_broker_inbox_readonly(
            db=db,
            days_back=req.days_back,
            custom_domains=req.trusted_domains,
            update_portfolio=req.update_portfolio,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/inbox/parse-text")
def parse_manual_receipt_text(req: ManualReceiptTextRequest, db: Session = Depends(get_db)):
    text = req.receipt_text.strip()
    if len(text) < 15:
        raise HTTPException(status_code=400, detail="Pega el texto completo del comprobante de tu corredora.")
    ref = f"text:{hashlib.sha256(text.encode('utf-8')).hexdigest()[:24]}"
    try:
        txs = parse_receipt_text_with_ai(
            db=db,
            text_content=text,
            source="COMPROBANTE_TEXTO",
            source_ref=ref,
            update_portfolio=req.update_portfolio,
        )
        return {"imported_count": len(txs)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/inbox/parse-pdf")
async def parse_manual_receipt_pdf(
    update_portfolio: bool = Form(True),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    raw = await file.read()
    if not raw or raw[:4] != b"%PDF":
        raise HTTPException(status_code=400, detail="Sube un comprobante en formato PDF válido.")
    ref = f"pdf:{hashlib.sha256(raw).hexdigest()[:24]}"
    try:
        txs = parse_receipt_text_with_ai(
            db=db,
            text_content=f"Archivo: {file.filename}",
            source="PDF_COMPROBANTE",
            source_ref=ref,
            pdf_bytes=raw,
            update_portfolio=update_portfolio,
        )
        return {"imported_count": len(txs)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
