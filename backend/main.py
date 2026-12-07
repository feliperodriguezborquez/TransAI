"""TransAI FastAPI Application - Automatic CMF Chile Fetcher, Forensic Analyzer, PDF Exporter & Email Alerts."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.analyzer.balance_chat import ask_balance_chatbot
from backend.auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    create_session_token,
    get_authenticated_user,
)
from backend.config import BASE_DIR, settings
from backend.database import SessionLocal, get_db, init_db
from backend.exporter.excel_exporter import build_company_excel_bytes
from backend.ingestion.cmf_fetcher import (
    fetch_cmf_documents_for_company,
    get_recent_candidate_periods,
    save_pdf_bytes,
)
from backend.ingestion.insiders import fetch_cmf_insider_transactions
from backend.ingestion.market_data import (
    compute_ltm_multiples,
    get_chilean_macro_strip,
    get_company_macro_drivers,
    get_full_macro_panel,
    get_post_earnings_reaction,
    refresh_company_market_data,
)
from backend.ingestion.news_hype import (
    get_company_hype_thermometer,
    get_curated_macro_news,
)
from backend.ingestion.sector_analytics import (
    analyze_sector_joint,
    generate_sector_ai_briefing,
    list_sector_definitions,
)
from backend.ingestion.stock_analytics import (
    get_multi_quarter_comparison,
    get_stock_chart_and_technicals,
    get_stock_fundamentals_and_book,
)
from backend.models import AnalysisReport, Company, Document, MaterialEvent, QuarterNote
from backend.notifier.email_sender import build_forensic_email_html, send_analysis_email
from backend.portfolio.router import router as portfolio_router
from backend.portfolio.rules_engine import ensure_starter_rules
from backend.services import ensure_ipsa_catalog, parse_report_json, run_forensic_analysis_for_period
from backend.storage import ensure_local_pdf

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

FRONTEND_DIR = BASE_DIR / "frontend"


class FetchRequest(BaseModel):
    period: str = "auto"  # 'auto' or '2026-Q3', '2025-Q4', etc.
    run_ai: bool = True
    send_email: bool = False
    recipient_email: Optional[str] = None


class EmailRequest(BaseModel):
    recipient_email: Optional[str] = None


class BalanceChatRequest(BaseModel):
    question: str
    period: Optional[str] = None
    history: List[dict] = []
    deep_full_pdf: bool = False


class LoginRequest(BaseModel):
    email: Optional[str] = None
    password: Optional[str] = None


class QuarterNoteUpsert(BaseModel):
    what_they_showed: str = ""
    what_they_hid: str = ""


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        added = ensure_ipsa_catalog(db)
        ensure_starter_rules(db)
        if added:
            logger.info("Initialized %d IPSA/IGPA companies in database.", added)
    finally:
        db.close()
    yield


app = FastAPI(
    title="TransAI — Asistente Bursátil CMF / IGPA",
    version="3.0.0",
    lifespan=lifespan,
)

app.include_router(portfolio_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


PUBLIC_API_PATHS = {"/api/health", "/api/auth/me", "/api/auth/login", "/api/auth/logout"}


@app.middleware("http")
async def auth_gate_middleware(request: Request, call_next):
    """Protect all /api/* routes when ALLOWED_EMAILS or APP_PASSWORD is configured."""
    path = request.url.path
    if settings.auth_enabled and path.startswith("/api/") and path not in PUBLIC_API_PATHS:
        user = get_authenticated_user(request)
        if not user:
            return JSONResponse(status_code=401, content={"detail": "Acceso privado. Inicia sesión con tu correo autorizado."})
    return await call_next(request)


@app.get("/api/auth/me")
def auth_me(request: Request):
    user = get_authenticated_user(request)
    return {
        "auth_enabled": settings.auth_enabled,
        "authenticated": bool(user),
        "email": user if (user and user != "local_open") else None,
        "email_allowlist_enabled": bool(settings.allowed_emails_list),
        "password_enabled": bool(settings.app_password.strip()),
    }


@app.post("/api/auth/login")
def auth_login(req: LoginRequest, request: Request):
    email_clean = (req.email or "").strip().lower()
    pw_clean = (req.password or "").strip()

    authenticated_as: Optional[str] = None
    if email_clean and email_clean in settings.allowed_emails_list:
        authenticated_as = email_clean
    elif settings.app_password.strip() and pw_clean and pw_clean == settings.app_password.strip():
        authenticated_as = email_clean or "password_user"

    if not authenticated_as:
        raise HTTPException(
            status_code=403,
            detail="Este correo no está en la lista de acceso autorizado.",
        )

    token = create_session_token(authenticated_as)
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp = JSONResponse({"status": "ok", "email": authenticated_as})
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_https,
    )
    return resp


@app.post("/api/auth/logout")
def auth_logout():
    resp = JSONResponse({"status": "logged_out"})
    resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "model": settings.gemini_model,
        "gemini_configured": bool(
            settings.gemini_api_key.strip()
            and settings.gemini_api_key.strip() != "tu_api_key_de_google_ai_studio_aqui"
        ),
        "email_configured": settings.email_configured,
        "supabase_storage_configured": settings.supabase_storage_configured,
        "notify_email_to": settings.notify_email_to.strip() or None,
        "password_protected": bool(settings.app_password.strip()),
        "candidate_periods": get_recent_candidate_periods(8),
    }


@app.get("/api/market/macro")
def get_market_macro():
    """Live Chilean market & macro strip (UF, ETF IPSA, USD/CLP, Copper, S&P 500, IBEX 35)."""
    return get_chilean_macro_strip()


@app.get("/api/market/macro-full")
def get_market_macro_full():
    """Full Macro Panel (Chile + World/Spain + Commodities) + curated DF/Emol/El País/El Mundo/NYT headlines."""
    macro = get_full_macro_panel()
    news = get_curated_macro_news()
    return {
        "chile": macro.get("chile", []),
        "world_and_spain": macro.get("world_and_spain", []),
        "commodities": macro.get("commodities", []),
        "updated_at": macro.get("updated_at"),
        "news": news,
    }


@app.get("/api/companies")
def list_companies(db: Session = Depends(get_db)):
    companies: List[Company] = db.query(Company).order_by(Company.ticker.asc()).all()
    result = []

    for c in companies:
        unreviewed_count = (
            db.query(Document)
            .filter(Document.company_ticker == c.ticker, Document.is_reviewed.is_(False))
            .count()
        )
        latest_analysis = (
            db.query(AnalysisReport)
            .filter(AnalysisReport.company_ticker == c.ticker)
            .order_by(AnalysisReport.period.desc())
            .first()
        )
        doc_count = db.query(Document).filter(Document.company_ticker == c.ticker).count()

        result.append(
            {
                "ticker": c.ticker,
                "name": c.name,
                "rut": f"{c.rut}-{c.rut_dv}" if c.rut_dv else c.rut,
                "index_group": c.index_group,
                "cmf_entity_type": c.cmf_entity_type,
                "sector": c.sector,
                "currency": c.currency,
                "is_watchlist": bool(c.is_watchlist),
                "last_price": c.last_price,
                "market_cap": c.market_cap,
                "price_change_1d_pct": c.price_change_1d_pct,
                "unreviewed_count": unreviewed_count,
                "doc_count": doc_count,
                "latest_period": latest_analysis.period if latest_analysis else None,
                "latest_verdict": latest_analysis.verdict if latest_analysis else None,
            }
        )

    # Sort watchlist + analyzed first, then IPSA, then IGPA
    result.sort(
        key=lambda x: (
            0 if x["is_watchlist"] else 1,
            0 if x["latest_period"] else 1,
            0 if x["index_group"] == "IPSA" else 1,
            x["ticker"],
        )
    )
    return result


@app.post("/api/companies/{ticker}/watchlist")
def toggle_watchlist(ticker: str, db: Session = Depends(get_db)):
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    company.is_watchlist = not bool(company.is_watchlist)
    db.commit()
    return {"ticker": ticker, "is_watchlist": company.is_watchlist}


@app.get("/api/companies/{ticker}/periods")
def list_company_periods(ticker: str, db: Session = Depends(get_db)):
    doc_periods = {
        r[0]
        for r in db.query(Document.period).filter(Document.company_ticker == ticker).distinct().all()
    }
    ana_periods = {
        r[0]
        for r in db.query(AnalysisReport.period)
        .filter(AnalysisReport.company_ticker == ticker)
        .distinct()
        .all()
    }
    saved_periods = sorted(doc_periods | ana_periods, reverse=True)
    return {
        "ticker": ticker,
        "periods": saved_periods,
        "candidate_periods": get_recent_candidate_periods(8),
    }


@app.get("/api/companies/{ticker}/analysis/{period}")
def get_company_analysis(ticker: str, period: str, db: Session = Depends(get_db)):
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail=f"Empresa {ticker} no encontrada.")

    docs = (
        db.query(Document)
        .filter(Document.company_ticker == ticker, Document.period == period)
        .order_by(Document.created_at.desc())
        .all()
    )
    analysis = (
        db.query(AnalysisReport)
        .filter(AnalysisReport.company_ticker == ticker, AnalysisReport.period == period)
        .first()
    )
    report_data = parse_report_json(analysis)

    multiples = {"pe_ltm": None, "ev_ebitda_ltm": None, "fcf_yield_ltm_pct": None}
    if report_data and report_data.get("metrics_table"):
        multiples = compute_ltm_multiples(company.market_cap, report_data["metrics_table"])

    post_reaction = None
    if docs and docs[0].published_at:
        post_reaction = get_post_earnings_reaction(company.ticker, docs[0].published_at)

    note_row = (
        db.query(QuarterNote)
        .filter(QuarterNote.company_ticker == ticker, QuarterNote.period == period)
        .first()
    )
    try:
        drivers = get_company_macro_drivers(company.sector, company.ticker)
    except Exception:
        drivers = []

    return {
        "company": {
            "ticker": company.ticker,
            "name": company.name,
            "rut": f"{company.rut}-{company.rut_dv}" if company.rut_dv else company.rut,
            "index_group": company.index_group,
            "cmf_entity_type": company.cmf_entity_type,
            "sector": company.sector,
            "currency": company.currency,
            "is_watchlist": bool(company.is_watchlist),
            "last_price": company.last_price,
            "market_cap": company.market_cap,
            "price_change_1d_pct": company.price_change_1d_pct,
            "post_earnings_5d_pct": post_reaction,
        },
        "period": period,
        "multiples_ltm": multiples,
        "macro_drivers": drivers,
        "quarter_note": {
            "what_they_showed": note_row.what_they_showed if note_row else "",
            "what_they_hid": note_row.what_they_hid if note_row else "",
            "updated_at": note_row.updated_at.isoformat() if note_row and note_row.updated_at else None,
        },
        "documents": [
            {
                "id": d.id,
                "doc_type": d.doc_type,
                "title": d.title,
                "published_at": d.published_at,
                "page_count": d.page_count,
                "is_reviewed": d.is_reviewed,
                "pdf_url": f"/api/documents/{d.id}/pdf",
                "download_url": f"/api/documents/{d.id}/download",
            }
            for d in docs
        ],
        "analysis": report_data,
        "analysis_meta": {
            "model_used": analysis.model_used,
            "updated_at": analysis.updated_at.isoformat() if analysis and analysis.updated_at else None,
        }
        if analysis
        else None,
    }


@app.get("/api/companies/{ticker}/events")
def get_company_events(ticker: str, db: Session = Depends(get_db)):
    events = (
        db.query(MaterialEvent)
        .filter(MaterialEvent.company_ticker == ticker)
        .order_by(MaterialEvent.event_date.desc())
        .all()
    )
    return [
        {
            "id": e.id,
            "event_date": e.event_date,
            "title": e.title,
            "summary": e.summary,
            "potential_price_impact": e.potential_price_impact,
            "sentiment": e.sentiment,
            "doc_id": e.doc_id,
            "page_number": e.page_number,
            "download_url": f"/api/documents/{e.doc_id}/download" if e.doc_id else None,
        }
        for e in events
    ]


@app.post("/api/companies/{ticker}/fetch-and-analyze")
def fetch_from_cmf_and_analyze(
    ticker: str,
    req: FetchRequest,
    db: Session = Depends(get_db),
):
    """
    One-click REAL CMF pipeline:
    1. Downloads official EE.FF., Análisis Razonado & recent Hechos Esenciales from cmfchile.cl
    2. Refreshes current Bolsa de Santiago price & Market Cap (yfinance)
    3. Runs Gemini 2.5 Flash forensic audit
    4. Optionally emails the report + official PDFs
    """
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail=f"Empresa {ticker} no encontrada.")

    # 1. Fetch real CMF PDFs
    cmf_res = fetch_cmf_documents_for_company(db, company, target_period=req.period)
    resolved_period = cmf_res.get("resolved_period")

    # 2. Refresh market data
    market_data = refresh_company_market_data(db, company)

    # 3. Run Gemini analysis if requested & documents exist for resolved_period
    analysis_status = "skipped"
    analysis_error = None
    verdict = None

    if req.run_ai and resolved_period:
        period_docs = (
            db.query(Document)
            .filter(Document.company_ticker == ticker, Document.period == resolved_period)
            .all()
        )
        if period_docs:
            try:
                saved = run_forensic_analysis_for_period(db, company, resolved_period)
                analysis_status = "completed"
                verdict = saved.verdict
            except Exception as exc:
                logger.error("Gemini analysis error for %s %s: %s", ticker, resolved_period, exc)
                analysis_status = "error"
                analysis_error = str(exc)
        else:
            analysis_status = "no_pdfs"

    # 4. Optional email send
    email_result = None
    email_error = None
    if req.send_email and analysis_status == "completed" and resolved_period:
        try:
            analysis_row = (
                db.query(AnalysisReport)
                .filter(AnalysisReport.company_ticker == ticker, AnalysisReport.period == resolved_period)
                .first()
            )
            report_data = parse_report_json(analysis_row)
            docs = (
                db.query(Document)
                .filter(Document.company_ticker == ticker, Document.period == resolved_period)
                .all()
            )
            multiples = compute_ltm_multiples(company.market_cap, report_data.get("metrics_table", []))
            email_result = send_analysis_email(
                company=company,
                period=resolved_period,
                report=report_data,
                multiples=multiples,
                documents=docs,
                recipient_override=req.recipient_email,
            )
        except Exception as exc:
            email_error = str(exc)

    return {
        "ticker": ticker,
        "resolved_period": resolved_period,
        "cmf": cmf_res,
        "market_data": market_data,
        "analysis_status": analysis_status,
        "analysis_error": analysis_error,
        "verdict": verdict,
        "email_result": email_result,
        "email_error": email_error,
    }


@app.post("/api/companies/{ticker}/send-email/{period}")
def send_period_email(
    ticker: str,
    period: str,
    req: EmailRequest,
    db: Session = Depends(get_db),
):
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")

    analysis = (
        db.query(AnalysisReport)
        .filter(AnalysisReport.company_ticker == ticker, AnalysisReport.period == period)
        .first()
    )
    if not analysis:
        raise HTTPException(status_code=400, detail="Primero genera el análisis para este trimestre antes de enviarlo por correo.")

    docs = (
        db.query(Document)
        .filter(Document.company_ticker == ticker, Document.period == period)
        .all()
    )
    report_data = parse_report_json(analysis)
    multiples = compute_ltm_multiples(company.market_cap, report_data.get("metrics_table", []))

    try:
        res = send_analysis_email(
            company=company,
            period=period,
            report=report_data,
            multiples=multiples,
            documents=docs,
            recipient_override=req.recipient_email,
        )
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/companies/{ticker}/export-html/{period}")
def export_printable_html(ticker: str, period: str, db: Session = Depends(get_db)):
    """Download a clean standalone printable HTML report for offline/manual filing."""
    company = db.query(Company).filter(Company.ticker == ticker).first()
    analysis = (
        db.query(AnalysisReport)
        .filter(AnalysisReport.company_ticker == ticker, AnalysisReport.period == period)
        .first()
    )
    if not company or not analysis:
        raise HTTPException(status_code=404, detail="Análisis no encontrado.")

    report_data = parse_report_json(analysis)
    multiples = compute_ltm_multiples(company.market_cap, report_data.get("metrics_table", []))
    html = build_forensic_email_html(company, period, report_data, multiples, [], [])
    filename = f"TransAI_{ticker.replace('.SN','')}_{period}.html"
    return HTMLResponse(
        content=html,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/companies/{ticker}/chart")
def get_company_chart(
    ticker: str,
    period: str = "1y",
    custom_ma_type: Optional[str] = None,
    custom_ma_period: Optional[int] = None,
    db: Session = Depends(get_db),
):
    """Historical OHLCV + technical curves (SMA 20/50/200, EMA 21, Bollinger, Custom MA, RSI, MACD)."""
    return get_stock_chart_and_technicals(
        db=db,
        ticker=ticker,
        period=period,
        custom_ma_type=custom_ma_type,
        custom_ma_period=custom_ma_period,
    )


@app.get("/api/companies/{ticker}/fundamentals")
def get_company_fundamentals(ticker: str):
    """Live Bolsa de Santiago Level-1 quote (Bid/Ask/Spread/52W) + complete Fundamental Scorecard."""
    return get_stock_fundamentals_and_book(ticker)


@app.get("/api/companies/{ticker}/multi-quarter")
def get_company_multi_quarter(ticker: str, db: Session = Depends(get_db)):
    """Side-by-side 5+ quarter Income Statement, Cash Flow & Balance Sheet comparator."""
    return get_multi_quarter_comparison(db, ticker)


@app.get("/api/companies/{ticker}/insiders")
def get_company_insiders(ticker: str, days: int = 365, db: Session = Depends(get_db)):
    """Real CMF Chile Art. 20 Ley 18.045 Insider Transactions (directors, executives, controllers)."""
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    return fetch_cmf_insider_transactions(company.rut, company.name, days=days)


@app.get("/api/companies/{ticker}/news-hype")
def get_company_news_hype(ticker: str, db: Session = Depends(get_db)):
    """Objective media hype thermometer (7d vs 30d volume, % tone, DF/Emol headlines) + contrarian note."""
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    return get_company_hype_thermometer(company.name, company.ticker)


@app.get("/api/companies/{ticker}/drivers")
def get_company_drivers(ticker: str, db: Session = Depends(get_db)):
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    return {"ticker": ticker, "sector": company.sector, "drivers": get_company_macro_drivers(company.sector, company.ticker)}


@app.get("/api/companies/{ticker}/notes/{period}")
def get_quarter_note(ticker: str, period: str, db: Session = Depends(get_db)):
    row = (
        db.query(QuarterNote)
        .filter(QuarterNote.company_ticker == ticker, QuarterNote.period == period)
        .first()
    )
    return {
        "ticker": ticker,
        "period": period,
        "what_they_showed": row.what_they_showed if row else "",
        "what_they_hid": row.what_they_hid if row else "",
        "updated_at": row.updated_at.isoformat() if row and row.updated_at else None,
    }


@app.post("/api/companies/{ticker}/notes/{period}")
def save_quarter_note(ticker: str, period: str, req: QuarterNoteUpsert, db: Session = Depends(get_db)):
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    row = (
        db.query(QuarterNote)
        .filter(QuarterNote.company_ticker == ticker, QuarterNote.period == period)
        .first()
    )
    if not row:
        row = QuarterNote(company_ticker=ticker, period=period)
        db.add(row)
    row.what_they_showed = (req.what_they_showed or "").strip()
    row.what_they_hid = (req.what_they_hid or "").strip()
    db.commit()
    db.refresh(row)
    return {
        "status": "saved",
        "ticker": ticker,
        "period": period,
        "what_they_showed": row.what_they_showed,
        "what_they_hid": row.what_they_hid,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@app.post("/api/companies/{ticker}/notes/{period}/ai-draft")
def draft_quarter_note_with_ai(ticker: str, period: str, db: Session = Depends(get_db)):
    """Optional AI helper: drafts bullet suggestions for 'Qué quisieron mostrar vs Qué escondieron' without saving/overwriting."""
    from google import genai
    from google.genai import types

    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    analysis = (
        db.query(AnalysisReport)
        .filter(AnalysisReport.company_ticker == ticker, AnalysisReport.period == period)
        .first()
    )
    if not analysis:
        raise HTTPException(status_code=400, detail="Primero ejecuta el análisis CMF de este trimestre para sugerir un borrador.")

    api_key = settings.gemini_api_key.strip()
    if not api_key or api_key == "tu_api_key_de_google_ai_studio_aqui":
        raise HTTPException(status_code=400, detail="GEMINI_API_KEY no configurada.")

    rep = parse_report_json(analysis)

    class NoteDraftSchema(BaseModel):
        what_they_showed: str
        what_they_hid: str

    prompt = (
        f"Eres un analista fundamental escéptico leyendo el trimestre {period} de {company.name} ({company.ticker}).\n"
        "Con base SOLO en este resumen forense CMF, redacta dos borradores breves (3 viñetas cortas cada uno, lenguaje simple chileno):\n"
        "1) what_they_showed: Qué cifras o narrativa quiso destacar la administración.\n"
        "2) what_they_hid: Qué matices, alertas, efectos no recurrentes o presiones de caja quedaron en letra chica.\n\n"
        f"DATOS:\n"
        f"Resumen: {rep.get('executive_summary')}\n"
        f"Fortalezas: {rep.get('strengths')}\n"
        f"Alertas forenses: {rep.get('red_flags')}\n"
        f"Calidad de caja: {rep.get('cash_quality_audit')}\n"
        f"No recurrentes: {rep.get('one_off_items')}\n"
    )
    try:
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model=settings.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=NoteDraftSchema,
                temperature=0.2,
            ),
        )
        parsed = resp.parsed or NoteDraftSchema.model_validate_json(resp.text)
        return {
            "what_they_showed": parsed.what_they_showed,
            "what_they_hid": parsed.what_they_hid,
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Error generando borrador IA: {exc}")


@app.post("/api/companies/{ticker}/chat")
def chat_with_company_balance(ticker: str, req: BalanceChatRequest, db: Session = Depends(get_db)):
    """Token-efficient chatbot over company PDFs, forensic report & multi-quarter numbers."""
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Escribe una pregunta.")
    try:
        return ask_balance_chatbot(
            db=db,
            company=company,
            question=req.question.strip(),
            period=req.period,
            history=req.history,
            deep_full_pdf=req.deep_full_pdf,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/sectors")
def get_sectors(db: Session = Depends(get_db)):
    return list_sector_definitions(db)


@app.get("/api/sectors/{sector_key}")
def get_sector_analysis(sector_key: str, db: Session = Depends(get_db)):
    try:
        return analyze_sector_joint(db, sector_key)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/sectors/{sector_key}/ai-briefing")
def get_sector_ai_thesis(sector_key: str, db: Session = Depends(get_db)):
    try:
        payload = analyze_sector_joint(db, sector_key)
        briefing = generate_sector_ai_briefing(payload)
        return {"sector_key": sector_key, "briefing": briefing}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/companies/{ticker}/export-excel")
def export_company_excel(ticker: str, period: Optional[str] = None, db: Session = Depends(get_db)):
    """Download formatted 4-sheet institutional Excel (.xlsx) workbook."""
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    xlsx_bytes = build_company_excel_bytes(db, company, period=period)
    safe_nemo = ticker.replace(".SN", "")
    fname = f"TransAI_{safe_nemo}_{period or 'Resumen'}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/documents/{doc_id}/pdf")
def serve_document_pdf(doc_id: int, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    pdf_path = ensure_local_pdf(doc.local_path)
    if not pdf_path:
        raise HTTPException(status_code=404, detail="Archivo PDF no encontrado.")
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=pdf_path.name,
        headers={"Content-Disposition": f'inline; filename="{pdf_path.name}"'},
    )


@app.get("/api/documents/{doc_id}/download")
def download_document_pdf(doc_id: int, db: Session = Depends(get_db)):
    """Force browser download of the official CMF PDF with a readable filename."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    pdf_path = ensure_local_pdf(doc.local_path)
    if not pdf_path:
        raise HTTPException(status_code=404, detail="Archivo PDF no encontrado.")
    nice_name = f"{doc.company_ticker.replace('.SN','')}_{doc.period}_{doc.doc_type}.pdf"
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=nice_name,
        headers={"Content-Disposition": f'attachment; filename="{nice_name}"'},
    )


@app.post("/api/documents/{doc_id}/mark-reviewed")
def mark_document_reviewed(doc_id: int, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    doc.is_reviewed = True
    db.commit()
    return {"id": doc.id, "is_reviewed": True}


@app.post("/api/companies/{ticker}/refresh-market")
def refresh_market(ticker: str, db: Session = Depends(get_db)):
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    return refresh_company_market_data(db, company)


@app.post("/api/upload-and-analyze")
async def upload_and_analyze(
    ticker: str = Form(...),
    period: str = Form(...),
    doc_type: str = Form(...),
    title: Optional[str] = Form(None),
    run_ai: bool = Form(True),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail=f"Empresa {ticker} no encontrada.")

    if doc_type not in ("EEFF", "ANALISIS_RAZONADO", "HECHO_ESENCIAL"):
        raise HTTPException(status_code=400, detail="doc_type inválido.")

    pdf_bytes = await file.read()
    if not pdf_bytes or pdf_bytes[:4] != b"%PDF":
        raise HTTPException(status_code=400, detail="El archivo no es un PDF válido.")

    doc_title = title.strip() if title and title.strip() else (file.filename or f"{doc_type} {period}")
    doc, is_new = save_pdf_bytes(
        db=db,
        company_ticker=ticker,
        period=period.strip(),
        doc_type=doc_type,
        title=doc_title,
        pdf_bytes=pdf_bytes,
    )

    analysis_status = "skipped"
    analysis_error = None
    if run_ai:
        try:
            run_forensic_analysis_for_period(db, company, period.strip())
            analysis_status = "completed"
        except Exception as exc:
            logger.error("Gemini analysis error: %s", exc)
            analysis_status = "error"
            analysis_error = str(exc)

    return {
        "document": {
            "id": doc.id,
            "is_new": is_new,
            "doc_type": doc.doc_type,
            "period": doc.period,
            "title": doc.title,
            "page_count": doc.page_count,
        },
        "analysis_status": analysis_status,
        "analysis_error": analysis_error,
    }


@app.post("/api/companies/{ticker}/analyze/{period}")
def trigger_period_analysis(ticker: str, period: str, db: Session = Depends(get_db)):
    company = db.query(Company).filter(Company.ticker == ticker).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada.")
    try:
        saved = run_forensic_analysis_for_period(db, company, period)
        return {"status": "ok", "verdict": saved.verdict, "period": period}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    def serve_index():
        return FileResponse(str(FRONTEND_DIR / "index.html"))
