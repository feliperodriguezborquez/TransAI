"""Market data integration via yfinance for Santiago Stock Exchange (.SN) and LTM multiples."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
import yfinance as yf
from sqlalchemy.orm import Session

from backend.models import Company

logger = logging.getLogger(__name__)

_USD_CLP_CACHE: Dict[str, Any] = {"rate": 950.0, "updated_at": None}
_MACRO_CACHE: Dict[str, Any] = {"data": None, "updated_at": None}


def get_chilean_macro_strip() -> Dict[str, Any]:
    """
    Fetch live Chilean market & macro benchmarks (15-min in-memory cache):
    - UF & Dólar Observado (Banco Central via mindicador.cl)
    - ETF IPSA Chile (CFMITNIPSA.SN)
    - MSCI Chile (ECH)
    - USD/CLP Spot (CLP=X)
    - Cobre Comex (HG=F)
    - S&P 500 (^GSPC)
    """
    now = datetime.now(timezone.utc)
    if _MACRO_CACHE["data"] and _MACRO_CACHE["updated_at"] and (now - _MACRO_CACHE["updated_at"]).total_seconds() < 900:
        return _MACRO_CACHE["data"]

    items: List[Dict[str, Any]] = []
    uf_value: Optional[float] = None

    # 1. Official Chilean UF & Dólar Observado from Banco Central (mindicador.cl)
    try:
        r = httpx.get("https://mindicador.cl/api", timeout=8.0)
        if r.status_code == 200:
            mj = r.json()
            uf_val = mj.get("uf", {}).get("valor")
            if uf_val:
                uf_value = float(uf_val)
                items.append({"label": "UF HOY", "value": uf_value, "unit": "CLP", "change_pct": None, "decimals": 2})
    except Exception as exc:
        logger.debug("mindicador.cl unavailable: %s", exc)

    # 2. Live market benchmarks via yfinance
    benchmarks = [
        ("ETF IPSA", "CFMITNIPSA.SN", "CLP", 0),
        ("MSCI CHILE", "ECH", "USD", 2),
        ("USD / CLP", "CLP=X", "CLP", 2),
        ("COBRE", "HG=F", "US$/lb", 2),
        ("S&P 500", "^GSPC", "pts", 0),
    ]
    for label, sym, unit, dec in benchmarks:
        try:
            hist = yf.Ticker(sym).history(period="5d")
            closes = hist["Close"].dropna()
            if len(closes) >= 1:
                last = float(closes.iloc[-1])
                chg = None
                if len(closes) >= 2 and float(closes.iloc[-2]) != 0:
                    chg = round(((last - float(closes.iloc[-2])) / float(closes.iloc[-2])) * 100.0, 2)
                items.append({"label": label, "value": round(last, dec), "unit": unit, "change_pct": chg, "decimals": dec})
        except Exception as exc:
            logger.debug("Macro ticker %s failed: %s", sym, exc)

    payload = {"items": items, "uf_value": uf_value, "updated_at": now.isoformat()}
    _MACRO_CACHE["data"] = payload
    _MACRO_CACHE["updated_at"] = now
    return payload


def get_usd_clp_rate() -> float:
    """Fetch current USD/CLP exchange rate with 1-hour in-memory cache."""
    now = datetime.now(timezone.utc)
    if _USD_CLP_CACHE["updated_at"] and (now - _USD_CLP_CACHE["updated_at"]).total_seconds() < 3600:
        return float(_USD_CLP_CACHE["rate"])
    try:
        fx = yf.Ticker("CLP=X")
        hist = fx.history(period="5d")
        if not hist.empty:
            rate = float(hist["Close"].dropna().iloc[-1])
            if 500 < rate < 2000:
                _USD_CLP_CACHE["rate"] = rate
                _USD_CLP_CACHE["updated_at"] = now
                return rate
    except Exception as exc:
        logger.warning("Could not fetch USD/CLP from yfinance: %s", exc)
    return float(_USD_CLP_CACHE["rate"])


def refresh_company_market_data(db: Session, company: Company) -> Dict[str, Any]:
    """Fetch current price, 1D change, and market cap for a .SN ticker and cache in DB."""
    result: Dict[str, Any] = {
        "ticker": company.ticker,
        "last_price": company.last_price,
        "market_cap": company.market_cap,
        "price_change_1d_pct": company.price_change_1d_pct,
        "currency": "CLP",
        "usd_clp": get_usd_clp_rate(),
    }
    try:
        t = yf.Ticker(company.ticker)
        hist = t.history(period="5d")
        if not hist.empty and len(hist["Close"].dropna()) >= 1:
            closes = hist["Close"].dropna()
            last_price = float(closes.iloc[-1])
            change_1d = None
            if len(closes) >= 2 and float(closes.iloc[-2]) != 0:
                change_1d = round(((last_price - float(closes.iloc[-2])) / float(closes.iloc[-2])) * 100.0, 2)

            company.last_price = round(last_price, 2)
            company.price_change_1d_pct = change_1d
            company.price_updated_at = datetime.now(timezone.utc)

        fast_info = getattr(t, "fast_info", None)
        if fast_info is not None:
            mcap = getattr(fast_info, "market_cap", None)
            if mcap and mcap > 0:
                company.market_cap = float(mcap)

        db.commit()
        db.refresh(company)

        result["last_price"] = company.last_price
        result["market_cap"] = company.market_cap
        result["price_change_1d_pct"] = company.price_change_1d_pct
    except Exception as exc:
        logger.warning("yfinance error for %s: %s", company.ticker, exc)

    return result


def get_post_earnings_reaction(ticker: str, published_at: Optional[str], days: int = 5) -> Optional[float]:
    """Return % price change in the N trading days after a filing date."""
    if not published_at:
        return None
    try:
        start_dt = datetime.strptime(published_at[:10], "%Y-%m-%d")
        end_dt = start_dt + timedelta(days=days + 5)
        hist = yf.Ticker(ticker).history(
            start=start_dt.strftime("%Y-%m-%d"),
            end=end_dt.strftime("%Y-%m-%d"),
        )
        closes = hist["Close"].dropna()
        if len(closes) >= 2 and float(closes.iloc[0]) != 0:
            return round(((float(closes.iloc[-1]) - float(closes.iloc[0])) / float(closes.iloc[0])) * 100.0, 2)
    except Exception:
        return None
    return None


def _unit_to_clp_multiplier(unit: str, usd_clp: float) -> float:
    """Convert reported financial unit (MMCLP, MCLP, MUSD, MMUSD) into raw CLP."""
    u = (unit or "MMCLP").upper().replace(" ", "").replace("$", "")
    if "MMUSD" in u or "MUSD" in u:
        # In Chile CMF filings, MUSD usually means Thousands of USD (Miles de USD),
        # while MMUSD means Millions of USD.
        if "MMUSD" in u:
            return 1_000_000.0 * usd_clp
        return 1_000.0 * usd_clp
    if "USD" in u:
        return 1.0 * usd_clp
    if "MMCLP" in u or "MM$" in u:
        return 1_000_000.0
    if "MCLP" in u or "M$" in u:
        return 1_000.0
    return 1_000_000.0


def compute_ltm_multiples(
    market_cap_clp: Optional[float],
    metrics_table: list[dict],
) -> Dict[str, Optional[float]]:
    """
    Compute P/U LTM and EV/EBITDA LTM from market cap (CLP) and extracted LTM metrics.
    """
    if not market_cap_clp or market_cap_clp <= 0:
        return {"pe_ltm": None, "ev_ebitda_ltm": None, "fcf_yield_ltm_pct": None}

    usd_clp = get_usd_clp_rate()
    ltm_net_income_clp = None
    ltm_ebitda_clp = None
    ltm_fcf_clp = None
    net_debt_clp = 0.0

    for row in metrics_table:
        name = (row.get("metric_name") or "").lower()
        unit = row.get("unit") or "MMCLP"
        mult = _unit_to_clp_multiplier(unit, usd_clp)
        ltm_val = row.get("ltm_value")
        cur_val = row.get("current_quarter")

        if "utilidad neta" in name and ltm_val is not None:
            ltm_net_income_clp = float(ltm_val) * mult
        elif "ebitda" in name and ltm_val is not None:
            ltm_ebitda_clp = float(ltm_val) * mult
        elif ("flujo de caja libre" in name or "fcf" in name) and ltm_val is not None:
            ltm_fcf_clp = float(ltm_val) * mult
        elif "deuda financiera neta" in name or "deuda neta" in name:
            val = cur_val if cur_val is not None else ltm_val
            if val is not None:
                net_debt_clp = float(val) * mult

    pe_ltm = None
    if ltm_net_income_clp and ltm_net_income_clp > 0:
        pe_ltm = round(market_cap_clp / ltm_net_income_clp, 2)

    ev_ebitda_ltm = None
    if ltm_ebitda_clp and ltm_ebitda_clp > 0:
        ev_clp = market_cap_clp + net_debt_clp
        ev_ebitda_ltm = round(ev_clp / ltm_ebitda_clp, 2)

    fcf_yield_ltm_pct = None
    if ltm_fcf_clp is not None:
        fcf_yield_ltm_pct = round((ltm_fcf_clp / market_cap_clp) * 100.0, 2)

    return {
        "pe_ltm": pe_ltm,
        "ev_ebitda_ltm": ev_ebitda_ltm,
        "fcf_yield_ltm_pct": fcf_yield_ltm_pct,
    }
