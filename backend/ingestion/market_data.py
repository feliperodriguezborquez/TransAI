"""Market data integration via yfinance for Santiago Stock Exchange (.SN) and LTM multiples."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
import yfinance as yf
from sqlalchemy.orm import Session

from backend.models import Company

logger = logging.getLogger(__name__)

_USD_CLP_CACHE: Dict[str, Any] = {"rate": 950.0, "updated_at": None}
_MACRO_CACHE: Dict[str, Any] = {"data": None, "updated_at": None}
_FULL_MACRO_CACHE: Dict[str, Any] = {"data": None, "updated_at": None}


def _fetch_yf_macro_item(
    key: str,
    label: str,
    symbol: str,
    unit: str,
    decimals: int,
    short_note: str = "",
) -> Optional[Dict[str, Any]]:
    try:
        hist = yf.Ticker(symbol).history(period="5d")
        closes = hist["Close"].dropna()
        if len(closes) >= 1:
            last = float(closes.iloc[-1])
            chg = None
            if len(closes) >= 2 and float(closes.iloc[-2]) != 0:
                chg = round(((last - float(closes.iloc[-2])) / float(closes.iloc[-2])) * 100.0, 2)
            return {
                "key": key,
                "label": label,
                "symbol": symbol,
                "value": round(last, decimals),
                "unit": unit,
                "change_pct": chg,
                "decimals": decimals,
                "note": short_note,
            }
    except Exception as exc:
        logger.debug("Macro ticker %s failed: %s", symbol, exc)
    return None


def get_full_macro_panel() -> Dict[str, Any]:
    """
    Expanded live macro panel (15-min in-memory cache):
    - Chile (Banco Central via mindicador.cl + ETF IPSA / MSCI Chile)
    - Mundo y España (S&P 500, IBEX 35, EUR/CLP, USD/CLP, US 10Y, DXY, China FXI)
    - Commodities clave para acciones chilenas (Cobre, Petróleo Brent, Oro, Litio, Gas Natural)
    """
    now = datetime.now(timezone.utc)
    if (
        _FULL_MACRO_CACHE["data"]
        and _FULL_MACRO_CACHE["updated_at"]
        and (now - _FULL_MACRO_CACHE["updated_at"]).total_seconds() < 900
    ):
        return _FULL_MACRO_CACHE["data"]

    chile: List[Dict[str, Any]] = []
    world_and_spain: List[Dict[str, Any]] = []
    commodities: List[Dict[str, Any]] = []
    by_key: Dict[str, Dict[str, Any]] = {}
    uf_value: Optional[float] = None

    # 1. Official Chilean indicators from Banco Central (mindicador.cl)
    try:
        r = httpx.get("https://mindicador.cl/api", timeout=8.0)
        if r.status_code == 200:
            mj = r.json()
            bc_specs = [
                ("uf", "UF Hoy", "CLP", 2, "Indexa créditos, arriendos y contratos en Chile"),
                ("dolar", "Dólar Observado", "CLP", 2, "Tipo de cambio oficial Banco Central"),
                ("tpm", "Tasa TPM Chile", "%", 2, "Costo del dinero; clave para bancos, retail e inmobiliarias"),
                ("ipc", "IPC Mensual", "%", 2, "Inflación mensual Chile (mueve UF y tasas)"),
                ("imacec", "IMACEC (12m)", "%", 2, "Pulso mensual de actividad económica chilena"),
            ]
            for key, label, unit, dec, note in bc_specs:
                node = mj.get(key) or {}
                val = node.get("valor")
                if val is not None:
                    fval = round(float(val), dec)
                    if key == "uf":
                        uf_value = fval
                    item = {
                        "key": key,
                        "label": label,
                        "symbol": f"BCCh:{key.upper()}",
                        "value": fval,
                        "unit": unit,
                        "change_pct": None,
                        "decimals": dec,
                        "date": (node.get("fecha") or "")[:10],
                        "note": note,
                    }
                    chile.append(item)
                    by_key[key] = item
    except Exception as exc:
        logger.debug("mindicador.cl unavailable: %s", exc)

    # 2. Live yfinance benchmarks in parallel
    yf_specs = [
        # (group, key, label, symbol, unit, dec, note)
        ("chile", "ipsa_etf", "ETF IPSA", "CFMITNIPSA.SN", "CLP", 0, "Referencia directa de acciones chilenas IPSA"),
        ("chile", "msci_chile", "MSCI Chile (ECH)", "ECH", "USD", 2, "Apetito de inversionistas extranjeros por Chile"),
        ("world", "sp500", "S&P 500 (EE.UU.)", "^GSPC", "pts", 0, "Termómetro bursátil global"),
        ("world", "ibex35", "IBEX 35 (España)", "^IBEX", "pts", 0, "Bolsa española y referencia europea"),
        ("world", "eur_clp", "Euro / CLP", "EURCLP=X", "CLP", 1, "Tipo de cambio Euro vs Peso Chileno"),
        ("world", "usd_clp", "Dólar Spot", "CLP=X", "CLP", 2, "Tipo de cambio spot en tiempo real"),
        ("world", "us10y", "Bono EE.UU. 10A", "^TNX", "%", 2, "Tasa libre de riesgo global (mueve valorizaciones)"),
        ("world", "dxy", "Dólar Global (DXY)", "DX-Y.NYB", "pts", 2, "Fortaleza global del dólar vs otras monedas"),
        ("world", "china_fxi", "China (FXI)", "FXI", "USD", 2, "Pulso de demanda china (clave para cobre y celulosa)"),
        ("comm", "copper", "Cobre Comex", "HG=F", "US$/lb", 2, "Principal motor de divisas y actividad en Chile"),
        ("comm", "brent", "Petróleo Brent", "BZ=F", "US$/bbl", 2, "Impacta transporte, aerolíneas, energía y costos"),
        ("comm", "gold", "Oro", "GC=F", "US$/oz", 0, "Refugio ante inflación e incertidumbre global"),
        ("comm", "lithium", "Litio (ETF LIT)", "LIT", "USD", 2, "Referencia del ciclo global de litio y baterías"),
        ("comm", "natgas", "Gas Natural", "NG=F", "US$/MMBtu", 2, "Costo marginal clave en generación eléctrica"),
    ]

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            (grp, pool.submit(_fetch_yf_macro_item, key, label, sym, unit, dec, note))
            for grp, key, label, sym, unit, dec, note in yf_specs
        ]
        for grp, fut in futures:
            item = fut.result()
            if not item:
                continue
            by_key[item["key"]] = item
            if grp == "chile":
                chile.append(item)
            elif grp == "world":
                world_and_spain.append(item)
            else:
                commodities.append(item)

    payload = {
        "chile": chile,
        "world_and_spain": world_and_spain,
        "commodities": commodities,
        "by_key": by_key,
        "uf_value": uf_value,
        "updated_at": now.isoformat(),
    }
    _FULL_MACRO_CACHE["data"] = payload
    _FULL_MACRO_CACHE["updated_at"] = now
    return payload


def get_company_macro_drivers(
    sector: str,
    ticker: str = "",
    full_macro: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Pick the 4 most relevant macro/commodity drivers for a specific Chilean company or sector,
    explaining in plain Spanish why each variable moves its earnings.
    """
    macro = full_macro or get_full_macro_panel()
    by_key = macro.get("by_key", {})
    sec = (sector or "").lower()
    t = (ticker or "").upper()

    # Exact company overrides first (e.g. SQM, Vapores, LATAM, Copec, CMPC)
    if "SQM" in t:
        picks = [
            ("lithium", "Mueve directamente el precio realizado del carbonato de litio y márgenes de SQM."),
            ("china_fxi", "China concentra la mayor demanda mundial de baterías y vehículos eléctricos."),
            ("usd_clp", "Ingresos en USD; un dólar más alto mejora ingresos traducidos a CLP."),
            ("us10y", "Tasas globales afectan la valorización de acciones mineras de largo plazo."),
        ]
    elif "LTM" in t or "VAPORES" in t:
        picks = [
            ("brent", "El combustible es uno de los mayores costos operativos en transporte y fletes."),
            ("usd_clp", "Tarifas e ingresos ligados al dólar y comercio internacional."),
            ("china_fxi", "Marca el ritmo del comercio marítimo global y demanda de carga."),
            ("sp500", "Refleja el ciclo económico y demanda global de viajes/carga."),
        ]
    elif "COPEC" in t or "CMPC" in t:
        picks = [
            ("china_fxi", "China es el mayor comprador mundial de celulosa fibra corta y larga."),
            ("usd_clp", "Exportadores en dólares: un dólar más alto expande márgenes frente a costos locales."),
            ("brent", "Influye en el negocio de combustibles (Copec) y costos logísticos forestales."),
            ("us10y", "Impacta el costo financiero de grandes proyectos forestales e industriales."),
        ]
    elif any(k in sec for k in ("banca", "banco", "financier")):
        picks = [
            ("tpm", "Define el costo de fondeo bancario y los márgenes de interés neto (NIM)."),
            ("uf", "Los bancos chilenos suelen tener posición larga en UF: mayor inflación impulsa resultados."),
            ("ipc", "Inflación mensual mueve el reajuste de la UF y la calidad de cartera."),
            ("imacec", "Actividad económica determina el crecimiento de colocaciones y riesgo de crédito."),
        ]
    elif any(k in sec for k in ("retail", "comercio", "supermerc", "consumo")):
        picks = [
            ("tpm", "Tasas más bajas reactivan el consumo en cuotas y bajan el gasto financiero."),
            ("imacec", "Mide el dinamismo del consumo interno en Chile."),
            ("ipc", "Presiona costos laborales/arriendos en UF y el poder adquisitivo de los hogares."),
            ("usd_clp", "Impacta el costo de productos importados en tiendas y supermercados."),
        ]
    elif any(k in sec for k in ("miner", "cobre", "litio")):
        picks = [
            ("copper", "Precio del cobre impulsa ingresos y flujo de caja minero."),
            ("china_fxi", "China es el principal consumidor mundial de metales industriales."),
            ("usd_clp", "Ingresos en dólares vs costos locales en pesos chilenos."),
            ("lithium", "Referencia adicional del ciclo de metales para transición energética."),
        ]
    elif any(k in sec for k in ("energ", "eléctr", "electr", "utilit", "agua", "sanitar")):
        picks = [
            ("natgas", "Influye en costos marginales de generación eléctrica térmica."),
            ("uf", "Tarifas reguladas, peajes y concesiones sanitarias se reajustan por UF/IPC."),
            ("us10y", "Sector intensivo en deuda de largo plazo: tasas más bajas favorecen valorización."),
            ("brent", "Afecta precios de combustibles de respaldo y contratos indexados."),
        ]
    elif any(k in sec for k in ("inmobil", "mall", "construc")):
        picks = [
            ("tpm", "Tasas más bajas abaratan créditos hipotecarios y financiamiento de proyectos."),
            ("uf", "Arriendos comerciales y precios de viviendas están denominados en UF."),
            ("imacec", "Impulsa ventas de locatarios, ocupación de malls y demanda de oficinas."),
            ("us10y", "Referencia para tasas largas de bonos y cap rates inmobiliarios."),
        ]
    elif any(k in sec for k in ("forest", "celulosa", "madera")):
        picks = [
            ("china_fxi", "Principal destino de exportación para la celulosa chilena."),
            ("usd_clp", "Ingresos exportadores en USD con parte de costos en CLP."),
            ("brent", "Impacta fletes marítimos y costos de transporte forestal."),
            ("us10y", "Afecta costo de financiamiento de inversiones de capital intensivo."),
        ]
    elif any(k in sec for k in ("alimento", "bebida", "acuicult", "salm", "viña", "agro")):
        picks = [
            ("usd_clp", "Afecta competitividad exportadora (salmones/vino) y costo de insumos importados."),
            ("ipc", "Impacta precios internos, logística y márgenes de consumo masivo."),
            ("brent", "Influye en fletes aéreos/marítimos y costos de distribución."),
            ("imacec", "Marca la salud de la demanda local de alimentos y bebidas."),
        ]
    else:
        picks = [
            ("ipsa_etf", "Tendencia general de la Bolsa de Santiago."),
            ("usd_clp", "Variable transversal para costos importados, deuda e ingresos externos."),
            ("tpm", "Costo del dinero en Chile y apetito por renta variable vs depósitos."),
            ("copper", "Motor macroeconómico clave para el crecimiento chileno."),
        ]

    drivers: List[Dict[str, Any]] = []
    for key, why in picks:
        item = by_key.get(key)
        if item:
            drivers.append({**item, "why": why})
    return drivers


def get_chilean_macro_strip() -> Dict[str, Any]:
    """
    Fetch live Chilean market & macro benchmarks (15-min in-memory cache)
    derived from the full macro panel so we never double-fetch.
    """
    now = datetime.now(timezone.utc)
    if _MACRO_CACHE["data"] and _MACRO_CACHE["updated_at"] and (now - _MACRO_CACHE["updated_at"]).total_seconds() < 900:
        return _MACRO_CACHE["data"]

    full = get_full_macro_panel()
    by_key = full.get("by_key", {})
    strip_order = [
        ("uf", "UF HOY"),
        ("ipsa_etf", "ETF IPSA"),
        ("usd_clp", "USD / CLP"),
        ("copper", "COBRE"),
        ("sp500", "S&P 500"),
        ("ibex35", "IBEX 35"),
    ]
    items: List[Dict[str, Any]] = []
    for key, short_lbl in strip_order:
        src = by_key.get(key)
        if src:
            items.append(
                {
                    "label": short_lbl,
                    "value": src["value"],
                    "unit": src["unit"],
                    "change_pct": src.get("change_pct"),
                    "decimals": src.get("decimals", 2),
                }
            )

    payload = {"items": items, "uf_value": full.get("uf_value"), "updated_at": full.get("updated_at", now.isoformat())}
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
