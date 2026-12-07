"""
Stock Analytics Engine for Chilean IPSA / IGPA Equities (.SN):
1. Historical OHLCV + Technical Curves (SMA 20/50/200, EMA 21, Bollinger Bands, Custom MA, RSI 14, MACD)
2. Bolsa de Santiago Level-1 Quote / Bid-Ask / Liquidity + Complete Fundamental Scorecard
3. Multi-Quarter Income Statement & Cash Flow Comparator (merges yfinance 5Q + CMF AI Reports)
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import yfinance as yf
from sqlalchemy.orm import Session

from backend.models import AnalysisReport, Company, PortfolioPosition
from backend.services import parse_report_json

logger = logging.getLogger(__name__)

# Simple 10-minute in-memory caches to keep UI blazing fast
_FUND_CACHE: Dict[str, Tuple[datetime, Dict[str, Any]]] = {}
_MQ_CACHE: Dict[str, Tuple[datetime, Dict[str, Any]]] = {}


def _clean_float(val: Any, decimals: int = 2) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, decimals)
    except Exception:
        return None


def _sma(values: List[float], window: int) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    running = 0.0
    for i, v in enumerate(values):
        running += v
        if i >= window:
            running -= values[i - window]
        if i >= window - 1:
            out.append(round(running / window, 2))
        else:
            out.append(None)
    return out


def _ema(values: List[float], window: int) -> List[Optional[float]]:
    if not values or window <= 1:
        return [round(v, 2) for v in values]
    out: List[Optional[float]] = [None] * len(values)
    if len(values) < window:
        return out
    k = 2.0 / (window + 1)
    ema_val = sum(values[:window]) / window
    out[window - 1] = round(ema_val, 2)
    for i in range(window, len(values)):
        ema_val = values[i] * k + ema_val * (1.0 - k)
        out[i] = round(ema_val, 2)
    return out


def _bollinger(values: List[float], window: int = 20, num_std: float = 2.0) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    upper: List[Optional[float]] = []
    lower: List[Optional[float]] = []
    for i in range(len(values)):
        if i < window - 1:
            upper.append(None)
            lower.append(None)
        else:
            slice_v = values[i - window + 1 : i + 1]
            mean = sum(slice_v) / window
            var = sum((x - mean) ** 2 for x in slice_v) / window
            std = math.sqrt(var)
            upper.append(round(mean + num_std * std, 2))
            lower.append(round(mean - num_std * std, 2))
    return upper, lower


def _rsi(values: List[float], period: int = 14) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(values)
    if len(values) <= period:
        return out
    gains: List[float] = []
    losses: List[float] = []
    for i in range(1, len(values)):
        diff = values[i] - values[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    out[period] = 100.0 if avg_loss == 0 else round(100.0 - (100.0 / (1.0 + avg_gain / avg_loss)), 2)

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i + 1] = 100.0 if avg_loss == 0 else round(100.0 - (100.0 / (1.0 + avg_gain / avg_loss)), 2)
    return out


def _macd(values: List[float]) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    e12 = _ema(values, 12)
    e26 = _ema(values, 26)
    macd_line: List[Optional[float]] = [
        round(a - b, 2) if (a is not None and b is not None) else None
        for a, b in zip(e12, e26)
    ]
    valid_macd = [x for x in macd_line if x is not None]
    sig_raw = _ema(valid_macd, 9) if len(valid_macd) >= 9 else [None] * len(valid_macd)

    signal_line: List[Optional[float]] = []
    hist_line: List[Optional[float]] = []
    v_idx = 0
    for m in macd_line:
        if m is None:
            signal_line.append(None)
            hist_line.append(None)
        else:
            s = sig_raw[v_idx]
            v_idx += 1
            signal_line.append(s)
            hist_line.append(round(m - s, 2) if s is not None else None)
    return macd_line, signal_line, hist_line


def get_stock_chart_and_technicals(
    db: Session,
    ticker: str,
    period: str = "1y",
    custom_ma_type: Optional[str] = None,
    custom_ma_period: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Fetch historical daily prices from Yahoo Finance (.SN) and compute full technical indicators
    (SMA 20/50/200, EMA 21, Bollinger Bands, Custom MA, RSI 14, MACD) + Portfolio reference lines.
    """
    valid_periods = {"1mo": 22, "3mo": 66, "6mo": 132, "1y": 252, "3y": 756, "5y": 1260}
    if period not in valid_periods:
        period = "1y"
    display_bars = valid_periods[period]

    # Always pull extra history so SMA 200 is warm even on 1M/3M/6M views!
    fetch_period = "5y" if period in ("3y", "5y") else "2y"
    hist = yf.Ticker(ticker).history(period=fetch_period, interval="1d")

    if hist.empty:
        return {"ticker": ticker, "period": period, "dates": [], "error": "Sin historial de precios disponible."}

    hist = hist.dropna(subset=["Close"])
    all_dates = [idx.strftime("%Y-%m-%d") for idx in hist.index]
    all_close = [float(x) for x in hist["Close"].tolist()]
    all_high = [float(x) for x in hist["High"].tolist()]
    all_low = [float(x) for x in hist["Low"].tolist()]
    all_vol = [int(x) if not math.isnan(float(x)) else 0 for x in hist["Volume"].tolist()]

    sma20 = _sma(all_close, 20)
    sma50 = _sma(all_close, 50)
    sma200 = _sma(all_close, 200)
    ema21 = _ema(all_close, 21)
    bb_up, bb_low = _bollinger(all_close, 20, 2.0)
    rsi14 = _rsi(all_close, 14)
    macd_l, macd_s, macd_h = _macd(all_close)

    custom_curve = None
    custom_label = None
    if custom_ma_type and custom_ma_period and 3 <= custom_ma_period <= 300:
        ctype = custom_ma_type.upper()
        custom_label = f"{ctype} {custom_ma_period}"
        custom_curve = _ema(all_close, custom_ma_period) if ctype == "EMA" else _sma(all_close, custom_ma_period)

    # Slice to requested timeframe
    n = len(all_close)
    start_idx = max(0, n - display_bars)

    last_price = all_close[-1]
    period_start_price = all_close[start_idx]
    period_return_pct = round(((last_price - period_start_price) / period_start_price) * 100.0, 2) if period_start_price else None

    # Annualized volatility (last 60 trading days)
    recent = all_close[max(0, n - 61) :]
    vol_ann = None
    if len(recent) >= 10:
        rets = [(recent[i] - recent[i - 1]) / recent[i - 1] for i in range(1, len(recent)) if recent[i - 1] > 0]
        if rets:
            m_r = sum(rets) / len(rets)
            std_r = math.sqrt(sum((r - m_r) ** 2 for r in rets) / len(rets))
            vol_ann = round(std_r * math.sqrt(252) * 100.0, 1)

    # Recent Support & Resistance (60-day range)
    win60_low = min(all_low[max(0, n - 60) :])
    win60_high = max(all_high[max(0, n - 60) :])

    # Technical Diagnosis (plain Spanish for investor decision making)
    last_s50 = sma50[-1]
    last_s200 = sma200[-1]
    last_rsi = rsi14[-1]
    last_mh = macd_h[-1]

    trend = "LATERAL"
    trend_detail = "Sin tendencia definida respecto a medias móviles."
    if last_s50 and last_s200:
        if last_price > last_s50 > last_s200:
            trend = "ALCISTA"
            trend_detail = "Precio por sobre SMA 50 y SMA 200 (estructura alcista saludable / Cruce Dorado)."
        elif last_price < last_s50 < last_s200:
            trend = "BAJISTA"
            trend_detail = "Precio bajo SMA 50 y SMA 200 (tendencia bajista / cautela en entradas)."
        elif last_price > last_s200:
            trend = "ALCISTA MODERADA"
            trend_detail = "Sobre tendencia de largo plazo (SMA 200), consolidando cerca de SMA 50."
        else:
            trend = "DEBILIDAD"
            trend_detail = "Bajo la media de 200 días; esperar confirmación de volumen."

    rsi_status = "NEUTRO"
    if last_rsi is not None:
        if last_rsi >= 70:
            rsi_status = "SOBRECOMPRA (Posible toma de utilidades)"
        elif last_rsi <= 30:
            rsi_status = "SOBREVENTA (Posible zona de rebote)"
        elif last_rsi >= 55:
            rsi_status = "IMPULSO COMPRADOR"
        elif last_rsi <= 45:
            rsi_status = "PRESIÓN VENDEDORA"

    macd_status = "NEUTRO"
    if last_mh is not None:
        macd_status = "SESGO ALCISTA (MACD > Señal)" if last_mh > 0 else "SESGO BAJISTA (MACD < Señal)"

    # Portfolio reference lines (avg buy, 4-price bands: limit buy, target buy, target sell, limit sell)
    pos = db.query(PortfolioPosition).filter(PortfolioPosition.company_ticker == ticker).first()
    portfolio_lines = {
        "avg_buy_price": pos.avg_buy_price if pos else None,
        "limit_buy_price": pos.limit_buy_price if pos else None,
        "target_buy_price": pos.target_buy_price if pos else None,
        "target_sell_price": pos.target_sell_price if pos else None,
        "limit_sell_price": pos.limit_sell_price if pos else None,
        "status": pos.status if pos else None,
    }

    return {
        "ticker": ticker,
        "period": period,
        "dates": all_dates[start_idx:],
        "close": [round(x, 2) for x in all_close[start_idx:]],
        "volume": all_vol[start_idx:],
        "curves": {
            "sma20": sma20[start_idx:],
            "sma50": sma50[start_idx:],
            "sma200": sma200[start_idx:],
            "ema21": ema21[start_idx:],
            "bb_upper": bb_up[start_idx:],
            "bb_lower": bb_low[start_idx:],
            "custom": custom_curve[start_idx:] if custom_curve else None,
            "custom_label": custom_label,
        },
        "oscillators": {
            "rsi14": rsi14[start_idx:],
            "macd": macd_l[start_idx:],
            "macd_signal": macd_s[start_idx:],
            "macd_hist": macd_h[start_idx:],
        },
        "summary": {
            "last_price": round(last_price, 2),
            "period_return_pct": period_return_pct,
            "trend": trend,
            "trend_detail": trend_detail,
            "rsi_current": last_rsi,
            "rsi_status": rsi_status,
            "macd_status": macd_status,
            "volatility_ann_pct": vol_ann,
            "support_60d": round(win60_low, 2),
            "resistance_60d": round(win60_high, 2),
            "sma50_current": last_s50,
            "sma200_current": last_s200,
        },
        "portfolio_lines": portfolio_lines,
    }


def get_stock_fundamentals_and_book(ticker: str) -> Dict[str, Any]:
    """
    Return Bolsa de Santiago Level-1 quote (Bid, Ask, Spread, Day Range, Volume Ratio, 52W Range)
    plus a complete Fundamental Scorecard (Valuation, Profitability, Strength & Dividends).
    """
    now = datetime.now(timezone.utc)
    cached = _FUND_CACHE.get(ticker)
    if cached and (now - cached[0]).total_seconds() < 600:
        return cached[1]

    nemo = ticker.replace(".SN", "").upper()
    t = yf.Ticker(ticker)
    info: Dict[str, Any] = {}
    try:
        info = t.info or {}
    except Exception as exc:
        logger.warning("yfinance .info failed for %s: %s", ticker, exc)

    price = _clean_float(info.get("currentPrice") or info.get("regularMarketPrice"))
    prev_close = _clean_float(info.get("previousClose") or info.get("regularMarketPreviousClose"))
    bid = _clean_float(info.get("bid"))
    ask = _clean_float(info.get("ask"))
    spread_pct = None
    if bid and ask and bid > 0 and ask >= bid:
        spread_pct = round(((ask - bid) / bid) * 100.0, 2)

    vol = info.get("volume") or info.get("regularMarketVolume")
    avg_vol = info.get("averageVolume") or info.get("averageDailyVolume10Day")
    vol_ratio = round(float(vol) / float(avg_vol), 2) if (vol and avg_vol and avg_vol > 0) else None

    low52 = _clean_float(info.get("fiftyTwoWeekLow"))
    high52 = _clean_float(info.get("fiftyTwoWeekHigh"))
    pos52_pct = None
    if price and low52 and high52 and high52 > low52:
        pos52_pct = round(((price - low52) / (high52 - low52)) * 100.0, 1)

    # Helper to format ratio % cleanly (yfinance gives margins/ROE as 0.18 -> 18.0%)
    def pct_100(key: str) -> Optional[float]:
        v = _clean_float(info.get(key), 4)
        if v is None:
            return None
        # dividendYield in newer yfinance is already in % (e.g. 1.45), whereas ROE/margins are decimals (0.18)
        return round(v * 100.0, 2) if abs(v) <= 2.5 else round(v, 2)

    div_yield_raw = _clean_float(info.get("dividendYield"), 3)
    div_yield = None
    if div_yield_raw is not None:
        div_yield = round(div_yield_raw * 100.0, 2) if div_yield_raw < 0.35 else round(div_yield_raw, 2)

    payload = {
        "ticker": ticker,
        "nemo": nemo,
        "bolsa_url": f"https://www.bolsadesantiago.com/resumen_instrumento/{nemo}",
        "order_book_level1": {
            "price": price,
            "previous_close": prev_close,
            "open": _clean_float(info.get("open") or info.get("regularMarketOpen")),
            "day_low": _clean_float(info.get("dayLow") or info.get("regularMarketDayLow")),
            "day_high": _clean_float(info.get("dayHigh") or info.get("regularMarketDayHigh")),
            "bid": bid,
            "ask": ask,
            "bid_size": info.get("bidSize") or None,
            "ask_size": info.get("askSize") or None,
            "spread_pct": spread_pct,
            "volume": vol,
            "avg_volume": avg_vol,
            "volume_ratio": vol_ratio,
            "low_52w": low52,
            "high_52w": high52,
            "position_52w_pct": pos52_pct,
        },
        "fundamentals": {
            "valuation": {
                "market_cap": _clean_float(info.get("marketCap"), 0),
                "enterprise_value": _clean_float(info.get("enterpriseValue"), 0),
                "trailing_pe": _clean_float(info.get("trailingPE")),
                "forward_pe": _clean_float(info.get("forwardPE")),
                "ev_to_ebitda": _clean_float(info.get("enterpriseToEbitda")),
                "ev_to_revenue": _clean_float(info.get("enterpriseToRevenue")),
                "price_to_book": _clean_float(info.get("priceToBook")),
                "dividend_yield_pct": div_yield,
                "dividend_rate": _clean_float(info.get("dividendRate")),
            },
            "profitability": {
                "roe_pct": pct_100("returnOnEquity"),
                "roa_pct": pct_100("returnOnAssets"),
                "gross_margin_pct": pct_100("grossMargins"),
                "operating_margin_pct": pct_100("operatingMargins"),
                "ebitda_margin_pct": pct_100("ebitdaMargins"),
                "profit_margin_pct": pct_100("profitMargins"),
            },
            "strength_and_growth": {
                "revenue_growth_yoy_pct": pct_100("revenueGrowth"),
                "earnings_growth_yoy_pct": pct_100("earningsGrowth"),
                "debt_to_equity": _clean_float(info.get("debtToEquity")),
                "current_ratio": _clean_float(info.get("currentRatio")),
                "total_cash": _clean_float(info.get("totalCash"), 0),
                "total_debt": _clean_float(info.get("totalDebt"), 0),
                "beta": _clean_float(info.get("beta")),
                "shares_outstanding": _clean_float(info.get("sharesOutstanding"), 0),
            },
        },
    }
    _FUND_CACHE[ticker] = (now, payload)
    return payload


def _ts_to_quarter(ts: Any) -> str:
    dt = ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else ts
    q = (dt.month - 1) // 3 + 1
    return f"{dt.year}-Q{q}"


def get_multi_quarter_comparison(db: Session, ticker: str) -> Dict[str, Any]:
    """
    Build a unified Multi-Quarter Income Statement & Cash Flow matrix across the last 5+ quarters,
    combining real Yahoo Finance quarterly statements with any forensic CMF AI reports stored in DB.
    Allows instant side-by-side comparison of every financial line item across quarters!
    """
    comp = db.query(Company).filter(Company.ticker == ticker).first()
    currency = comp.currency if comp else "CLP"
    unit_label = "MMUSD" if currency == "USD" else "MMCLP"
    scale_div = 1_000_000.0  # Convert raw CLP/USD to Millions (MMCLP / MMUSD)

    # 1. Pull real 5-quarter financials from yfinance (cached 10 min)
    now = datetime.now(timezone.utc)
    cached_yf = _MQ_CACHE.get(ticker)
    if cached_yf and (now - cached_yf[0]).total_seconds() < 600:
        yf_matrix = cached_yf[1]
    else:
        yf_matrix = {"quarters": [], "data": {}}
        try:
            t = yf.Ticker(ticker)
            qf = t.quarterly_financials
            qcf = t.quarterly_cashflow
            qbs = t.quarterly_balance_sheet

            def extract_row(df: Any, candidates: List[str]) -> Dict[str, float]:
                if df is None or df.empty:
                    return {}
                for cand in candidates:
                    if cand in df.index:
                        res: Dict[str, float] = {}
                        for col in df.columns:
                            v = _clean_float(df.loc[cand, col], 2)
                            if v is not None:
                                res[_ts_to_quarter(col)] = round(v / scale_div, 1)
                        return res
                return {}

            line_defs = [
                ("ingresos", "Ingresos Totales", "Estado de Resultados", qf, ["Total Revenue", "Operating Revenue"]),
                ("ganancia_bruta", "Utilidad Bruta", "Estado de Resultados", qf, ["Gross Profit"]),
                ("resultado_operacional", "Resultado Operacional (EBIT)", "Estado de Resultados", qf, ["Operating Income", "EBIT"]),
                ("ebitda", "EBITDA", "Estado de Resultados", qf, ["EBITDA", "Normalized EBITDA"]),
                ("gastos_financieros", "Gastos Financieros", "Estado de Resultados", qf, ["Interest Expense", "Interest Expense Non Operating"]),
                ("utilidad_neta", "Utilidad Neta Controladora", "Estado de Resultados", qf, ["Net Income Common Stockholders", "Net Income", "Net Income Continuous Operations"]),
                ("fco", "Flujo de Caja Operacional (FCO)", "Flujo de Efectivo", qcf, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"]),
                ("capex", "CapEx (Inversión en Activos)", "Flujo de Efectivo", qcf, ["Capital Expenditure"]),
                ("fcf", "Flujo de Caja Libre (FCF)", "Flujo de Efectivo", qcf, ["Free Cash Flow"]),
                ("caja", "Caja y Equivalentes", "Balance", qbs, ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"]),
                ("deuda_total", "Deuda Financiera Total", "Balance", qbs, ["Total Debt"]),
                ("deuda_neta", "Deuda Financiera Neta", "Balance", qbs, ["Net Debt"]),
                ("patrimonio", "Patrimonio Controladores", "Balance", qbs, ["Stockholders Equity", "Common Stock Equity"]),
            ]

            q_set = set()
            data_map: Dict[str, Dict[str, Any]] = {}
            for key, label, cat, df, cands in line_defs:
                vals = extract_row(df, cands)
                if vals:
                    q_set.update(vals.keys())
                    data_map[key] = {"label": label, "category": cat, "values": vals}

            yf_matrix = {"quarters": sorted(q_set), "data": data_map}
        except Exception as exc:
            logger.warning("Multi-quarter yfinance failed for %s: %s", ticker, exc)
        _MQ_CACHE[ticker] = (now, yf_matrix)

    # 2. Overlay any CMF forensic reports already stored in DB (marks which quarters have full AI audit!)
    cmf_reports = (
        db.query(AnalysisReport)
        .filter(AnalysisReport.company_ticker == ticker)
        .order_by(AnalysisReport.period.asc())
        .all()
    )
    cmf_periods = [r.period for r in cmf_reports]
    all_quarters = sorted(set(yf_matrix["quarters"]) | set(cmf_periods))

    # Build final structured rows with QoQ and YoY deltas on the latest available quarter
    rows_out: List[Dict[str, Any]] = []
    for key, info_row in yf_matrix["data"].items():
        vals: Dict[str, Optional[float]] = {q: info_row["values"].get(q) for q in all_quarters}
        non_null_qs = [q for q in all_quarters if vals.get(q) is not None]
        qoq_pct = None
        yoy_pct = None
        if len(non_null_qs) >= 2:
            cur_v = vals[non_null_qs[-1]]
            prev_v = vals[non_null_qs[-2]]
            if cur_v is not None and prev_v and prev_v != 0:
                qoq_pct = round(((cur_v - prev_v) / abs(prev_v)) * 100.0, 1)
        if non_null_qs:
            last_q = non_null_qs[-1]
            # Look for same quarter last year (e.g. 2026-Q3 -> 2025-Q3)
            try:
                y_str, q_str = last_q.split("-")
                yoy_q = f"{int(y_str) - 1}-{q_str}"
                if vals.get(yoy_q) and vals[yoy_q] != 0 and vals.get(last_q) is not None:
                    yoy_pct = round(((vals[last_q] - vals[yoy_q]) / abs(vals[yoy_q])) * 100.0, 1)
            except Exception:
                pass

        rows_out.append(
            {
                "key": key,
                "label": info_row["label"],
                "category": info_row["category"],
                "unit": unit_label,
                "values": vals,
                "qoq_pct": qoq_pct,
                "yoy_pct": yoy_pct,
            }
        )

    # Also build CMF-only forensic comparison if multiple CMF AI reports exist
    cmf_verdicts = {r.period: r.verdict for r in cmf_reports}

    return {
        "ticker": ticker,
        "company_name": comp.name if comp else ticker,
        "unit": unit_label,
        "quarters": all_quarters,
        "cmf_audited_quarters": cmf_periods,
        "cmf_verdicts": cmf_verdicts,
        "rows": rows_out,
    }
