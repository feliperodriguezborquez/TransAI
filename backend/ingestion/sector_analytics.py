"""
Chilean Sector / Rubro Joint Analysis Engine:
Aggregates all IGPA/IPSA companies in a sector and computes:
- Market-Cap Weighted Multiples (P/U, EV/EBITDA, P/BV, ROE, Dividend Yield, 1D Return)
- Volume-Weighted Multiples (weighted by real daily CLP traded volume!)
- Median benchmarks & each company's Discount / Premium % vs. its own sector!
- Optional 1-click Gemini AI Sector Briefing.
"""

from __future__ import annotations

import logging
import math
import statistics
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import yfinance as yf
from google import genai
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import Company

logger = logging.getLogger(__name__)

# Normalized top-level Chilean market sectors (Rubros)
SECTOR_GROUPS: List[Dict[str, Any]] = [
    {"key": "retail", "label": "Retail y Supermercados", "keywords": ["retail", "supermercado", "vestuario"]},
    {"key": "bancos", "label": "Bancos y Financiero", "keywords": ["banco", "financiero", "afp", "seguros", "salud"]},
    {"key": "energia", "label": "Utilities, Energía y Gas", "keywords": ["utilities", "energía", "gas", "sanitaria"]},
    {"key": "malls", "label": "Inmobiliaria y Malls", "keywords": ["malls", "logística"]},
    {"key": "mineria", "label": "Minería, Litio y Acero", "keywords": ["minería", "litio", "acero", "cobre", "metales"]},
    {"key": "forestal", "label": "Forestal y Celulosa", "keywords": ["forestal", "celulosa"]},
    {"key": "consumo", "label": "Consumo, Bebidas y Alimentos", "keywords": ["consumo", "bebidas", "vitivinícola", "alimentos"]},
    {"key": "construccion", "label": "Construcción e Inmobiliaria", "keywords": ["construcción"]},
    {"key": "transporte", "label": "Transporte, Aerolíneas y Puertos", "keywords": ["transporte", "aerolíneas", "naviero", "puertos"]},
    {"key": "acuicultura", "label": "Acuicultura y Pesca", "keywords": ["acuicultura", "pesca"]},
    {"key": "holding_tech", "label": "Holdings, Industrial y Telecom/TI", "keywords": ["holding", "telecom", "tecnología", "industrial", "conglomerado"]},
]

_SECTOR_CACHE: Dict[str, Tuple[datetime, Dict[str, Any]]] = {}


def _clean(val: Any, dec: int = 2) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, dec)
    except Exception:
        return None


def _weighted_avg(pairs: List[Tuple[Optional[float], Optional[float]]], min_val: float = -1000.0, max_val: float = 1000.0) -> Optional[float]:
    num = 0.0
    den = 0.0
    for val, w in pairs:
        if val is None or w is None or w <= 0:
            continue
        if val < min_val or val > max_val:
            continue
        num += val * w
        den += w
    return round(num / den, 2) if den > 0 else None


def _median(vals: List[Optional[float]], min_val: float = -1000.0, max_val: float = 1000.0) -> Optional[float]:
    clean = [v for v in vals if v is not None and min_val <= v <= max_val]
    return round(statistics.median(clean), 2) if clean else None


def list_sector_definitions(db: Session) -> List[Dict[str, Any]]:
    companies = db.query(Company).all()
    out = []
    for grp in SECTOR_GROUPS:
        matched = [
            c.ticker for c in companies
            if any(kw in (c.sector or "").lower() for kw in grp["keywords"])
        ]
        out.append({"key": grp["key"], "label": grp["label"], "count": len(matched), "tickers": matched})
    return out


def analyze_sector_joint(db: Session, sector_key: str) -> Dict[str, Any]:
    """Compute Market-Cap Weighted, Volume-Weighted, and Median sector benchmarks for all stocks in a Rubro."""
    now = datetime.now(timezone.utc)
    cached = _SECTOR_CACHE.get(sector_key)
    if cached and (now - cached[0]).total_seconds() < 900:
        return cached[1]

    grp = next((g for g in SECTOR_GROUPS if g["key"] == sector_key), None)
    if not grp:
        raise ValueError(f"Rubro '{sector_key}' no encontrado.")

    all_companies = db.query(Company).order_by(Company.ticker.asc()).all()
    members = [c for c in all_companies if any(kw in (c.sector or "").lower() for kw in grp["keywords"])]

    rows: List[Dict[str, Any]] = []
    total_mcap = 0.0
    total_vol_clp = 0.0

    for c in members:
        try:
            t = yf.Ticker(c.ticker)
            info = t.info or {}
            price = _clean(info.get("currentPrice") or info.get("regularMarketPrice") or c.last_price, 2)
            prev = _clean(info.get("previousClose") or info.get("regularMarketPreviousClose"), 2)
            chg_1d = round(((price - prev) / prev) * 100.0, 2) if (price and prev and prev > 0) else c.price_change_1d_pct
            mcap = _clean(info.get("marketCap") or c.market_cap, 0) or 0.0
            vol_shares = _clean(info.get("averageVolume") or info.get("volume"), 0) or 0.0
            vol_clp = round(vol_shares * (price or 0.0), 0)

            pe = _clean(info.get("trailingPE"), 2)
            ev_ebitda = _clean(info.get("enterpriseToEbitda"), 2)
            pbv = _clean(info.get("priceToBook"), 2)
            roe_raw = _clean(info.get("returnOnEquity"), 4)
            roe = round(roe_raw * 100.0, 2) if (roe_raw is not None and abs(roe_raw) <= 2.5) else roe_raw
            opm_raw = _clean(info.get("operatingMargins"), 4)
            op_margin = round(opm_raw * 100.0, 2) if (opm_raw is not None and abs(opm_raw) <= 2.5) else opm_raw
            div_raw = _clean(info.get("dividendYield"), 3)
            div_yield = (
                round(div_raw * 100.0, 2)
                if (div_raw is not None and div_raw < 0.35)
                else div_raw
            )

            total_mcap += mcap
            total_vol_clp += vol_clp

            rows.append(
                {
                    "ticker": c.ticker,
                    "nemo": c.ticker.replace(".SN", ""),
                    "name": c.name,
                    "index_group": c.index_group,
                    "price": price,
                    "change_1d_pct": chg_1d,
                    "market_cap": mcap,
                    "avg_daily_vol_clp": vol_clp,
                    "pe": pe if (pe and 0 < pe < 120) else None,
                    "ev_ebitda": ev_ebitda if (ev_ebitda and 0 < ev_ebitda < 80) else None,
                    "pbv": pbv if (pbv and 0 < pbv < 25) else None,
                    "roe_pct": roe,
                    "op_margin_pct": op_margin,
                    "div_yield_pct": div_yield,
                }
            )
        except Exception as exc:
            logger.debug("Sector member %s failed: %s", c.ticker, exc)

    # Sort by Market Cap descending
    rows.sort(key=lambda r: r["market_cap"], reverse=True)

    # Compute Cap-weighted, Volume-weighted, and Median benchmarks
    cap_weighted = {
        "pe": _weighted_avg([(r["pe"], r["market_cap"]) for r in rows], 0.1, 120),
        "ev_ebitda": _weighted_avg([(r["ev_ebitda"], r["market_cap"]) for r in rows], 0.1, 80),
        "pbv": _weighted_avg([(r["pbv"], r["market_cap"]) for r in rows], 0.05, 25),
        "roe_pct": _weighted_avg([(r["roe_pct"], r["market_cap"]) for r in rows], -100, 150),
        "div_yield_pct": _weighted_avg([(r["div_yield_pct"], r["market_cap"]) for r in rows], 0, 30),
        "change_1d_pct": _weighted_avg([(r["change_1d_pct"], r["market_cap"]) for r in rows], -30, 30),
    }
    vol_weighted = {
        "pe": _weighted_avg([(r["pe"], r["avg_daily_vol_clp"]) for r in rows], 0.1, 120),
        "ev_ebitda": _weighted_avg([(r["ev_ebitda"], r["avg_daily_vol_clp"]) for r in rows], 0.1, 80),
        "pbv": _weighted_avg([(r["pbv"], r["avg_daily_vol_clp"]) for r in rows], 0.05, 25),
        "roe_pct": _weighted_avg([(r["roe_pct"], r["avg_daily_vol_clp"]) for r in rows], -100, 150),
        "div_yield_pct": _weighted_avg([(r["div_yield_pct"], r["avg_daily_vol_clp"]) for r in rows], 0, 30),
        "change_1d_pct": _weighted_avg([(r["change_1d_pct"], r["avg_daily_vol_clp"]) for r in rows], -30, 30),
    }
    medians = {
        "pe": _median([r["pe"] for r in rows], 0.1, 120),
        "ev_ebitda": _median([r["ev_ebitda"] for r in rows], 0.1, 80),
        "pbv": _median([r["pbv"] for r in rows], 0.05, 25),
        "roe_pct": _median([r["roe_pct"] for r in rows], -100, 150),
        "div_yield_pct": _median([r["div_yield_pct"] for r in rows], 0, 30),
    }

    # Add weights and Discount/Premium vs Volume-Weighted Sector P/U
    ref_pe = vol_weighted["pe"] or cap_weighted["pe"] or medians["pe"]
    for r in rows:
        r["weight_mcap_pct"] = round((r["market_cap"] / total_mcap) * 100.0, 1) if total_mcap > 0 else 0.0
        r["weight_vol_pct"] = round((r["avg_daily_vol_clp"] / total_vol_clp) * 100.0, 1) if total_vol_clp > 0 else 0.0
        if r["pe"] and ref_pe and ref_pe > 0:
            r["pe_vs_sector_pct"] = round(((r["pe"] - ref_pe) / ref_pe) * 100.0, 1)
        else:
            r["pe_vs_sector_pct"] = None

    payload = {
        "sector_key": sector_key,
        "sector_label": grp["label"],
        "company_count": len(rows),
        "total_market_cap_clp": round(total_mcap, 0),
        "total_daily_vol_clp": round(total_vol_clp, 0),
        "cap_weighted": cap_weighted,
        "vol_weighted": vol_weighted,
        "medians": medians,
        "companies": rows,
    }
    _SECTOR_CACHE[sector_key] = (now, payload)
    return payload


def generate_sector_ai_briefing(sector_payload: Dict[str, Any]) -> str:
    """Generate a concise institutional Chilean sector thesis using Gemini."""
    api_key = settings.gemini_api_key.strip()
    if not api_key or api_key == "tu_api_key_de_google_ai_studio_aqui":
        raise ValueError("GEMINI_API_KEY no configurada en .env.")

    prompt = (
        f"Eres un Estratega Jefe de Renta Variable Chilena (Bolsa de Santiago / IPSA / IGPA). "
        f"Analiza este panorama conjunto del rubro **{sector_payload['sector_label']}** "
        f"(ponderado por Capitalización y por Volumen diario transado) y entrega un diagnóstico directo en español en 4 puntos breves:\n"
        f"1. **Foto del Rubro:** ¿Está caro o barato en conjunto (comparando ponderado por volumen vs capitalización)?\n"
        f"2. **Mejor relación Valorización / Rentabilidad (ROE + Dividendos):** qué acción destaca por descuento frente a su rubro y por qué.\n"
        f"3. **Dónde está concentrada la liquidez (flujo real):** qué acciones mueven el volumen del sector.\n"
        f"4. **Riesgo principal del rubro hoy en Chile.**\n\n"
        f"DATOS DEL RUBRO:\n{sector_payload}"
    )
    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(model=settings.gemini_model, contents=prompt)
    return resp.text or "Sin respuesta generada."
