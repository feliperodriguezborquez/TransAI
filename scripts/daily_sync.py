"""
Daily CMF & Market Data Sync Pipeline (GitHub Actions / Local Cron).
Checks watched IGPA/IPSA companies on cmfchile.cl, downloads new PDFs, runs Gemini 2.5 Flash
forensic analysis (with Free Tier rate-limiting), and automatically emails new reports + PDFs!
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import settings
from backend.database import SessionLocal, init_db
from backend.ingestion.cmf_fetcher import fetch_cmf_documents_for_company
from backend.ingestion.market_data import compute_ltm_multiples, refresh_company_market_data
from backend.models import Company, Document, RuleAlert
from backend.notifier.email_sender import send_analysis_email, send_rule_alerts_email
from backend.portfolio.rules_engine import evaluate_all_rules, evaluate_rules_breakdown
from backend.services import ensure_ipsa_catalog, parse_report_json, run_forensic_analysis_for_period

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("daily_sync")


def run_sync(
    tickers: list[str] | None = None,
    watchlist_only: bool = True,
    skip_ai: bool = False,
    send_email: bool = True,
) -> None:
    init_db()
    db = SessionLocal()
    try:
        ensure_ipsa_catalog(db)
        query = db.query(Company).order_by(Company.ticker.asc())
        if tickers:
            query = query.filter(Company.ticker.in_(tickers))
        elif watchlist_only:
            query = query.filter(Company.is_watchlist.is_(True))
        companies = query.all()

        logger.info("Starting daily CMF sync for %d companies...", len(companies))
        gemini_ready = bool(
            settings.gemini_api_key.strip()
            and settings.gemini_api_key.strip() != "tu_api_key_de_google_ai_studio_aqui"
        )

        for idx, company in enumerate(companies, start=1):
            logger.info("[%d/%d] Checking CMF for %s (%s)...", idx, len(companies), company.ticker, company.name)
            refresh_company_market_data(db, company)

            cmf_res = fetch_cmf_documents_for_company(db, company, target_period="auto")
            new_downloads = cmf_res.get("downloaded", [])
            resolved_period = cmf_res.get("resolved_period")

            if not new_downloads:
                logger.info("No new quarterly PDFs on CMF for %s.", company.ticker)
                continue

            logger.info("Found %d NEW CMF PDF(s) for %s (%s)!", len(new_downloads), company.ticker, resolved_period)

            if skip_ai or not gemini_ready or not resolved_period:
                continue

            try:
                saved = run_forensic_analysis_for_period(db, company, resolved_period)
                logger.info("Forensic analysis completed for %s %s -> %s", company.ticker, resolved_period, saved.verdict)

                if send_email and settings.email_configured:
                    report_data = parse_report_json(saved)
                    docs = (
                        db.query(Document)
                        .filter(Document.company_ticker == company.ticker, Document.period == resolved_period)
                        .all()
                    )
                    multiples = compute_ltm_multiples(company.market_cap, report_data.get("metrics_table", []))
                    send_analysis_email(company, resolved_period, report_data, multiples, docs)

                time.sleep(settings.gemini_rate_limit_sleep)
            except Exception as exc:
                logger.error("Failed analysis/email for %s %s: %s", company.ticker, resolved_period, exc)

        # Evaluate personal Buy/Sell rules & 4-price bands across all followed & portfolio stocks
        try:
            rule_res = evaluate_all_rules(db, include_ai=not skip_ai)
            logger.info("Rules evaluated: %s", rule_res)
            if send_email and settings.email_configured and rule_res.get("alerts_created", 0) > 0:
                active_alerts = (
                    db.query(RuleAlert)
                    .filter(RuleAlert.is_dismissed.is_(False))
                    .order_by(RuleAlert.triggered_at.desc())
                    .all()
                )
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
                send_rule_alerts_email(alerts_payload, breakdowns)
        except Exception as exc:
            logger.error("Rule evaluation / alert email failed: %s", exc)

        logger.info("Daily CMF sync finished.")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TransAI Daily CMF Sync & Email Alerts")
    parser.add_argument("--tickers", nargs="*", help="Specific tickers (e.g. FALABELLA.SN SQM-B.SN)")
    parser.add_argument("--all", action="store_true", help="Sync all IPSA/IGPA companies instead of watchlist only")
    parser.add_argument("--skip-ai", action="store_true", help="Only download CMF PDFs")
    parser.add_argument("--no-email", action="store_true", help="Disable email notifications")
    args = parser.parse_args()
    run_sync(
        tickers=args.tickers,
        watchlist_only=not args.all,
        skip_ai=args.skip_ai,
        send_email=not args.no_email,
    )
