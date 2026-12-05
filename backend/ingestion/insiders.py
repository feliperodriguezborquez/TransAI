"""
Real CMF Chile Art. 20 Ley 18.045 Insider Transactions Scraper (pestania=50 / art_20.php).
Tracks director, executive & controlling shareholder buys/sells directly from cmfchile.cl.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

CMF_ART20_URL = "https://www.cmfchile.cl/institucional/inc/tra/art_20.php"
_INSIDERS_CACHE: Dict[Tuple[str, int], Tuple[datetime, Dict[str, Any]]] = {}

RELATION_LABELS = {
    "EJ": "Ejecutivo Principal",
    "DI": "Director",
    "GG": "Gerente General",
    "CO": "Controlador",
    "AM": "Accionista Mayoritario",
    "PR": "Persona Relacionada",
    "GE": "Gerente",
    "OT": "Otro Relacionado",
}


def _parse_num(raw: str) -> Optional[float]:
    if not raw:
        return None
    s = raw.strip().replace(" ", "")
    # CMF art_20 uses dot as decimal or plain integers like '6553.33' or '99880014'
    s = re.sub(r"[^0-9.,-]", "", s)
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _parse_cmf_date(raw: str) -> str:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", raw or "")
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return (raw or "").strip()


def fetch_cmf_insider_transactions(rut: str, company_name: str, days: int = 365) -> Dict[str, Any]:
    """Fetch real Art. 20 insider transactions from cmfchile.cl with 15-min cache."""
    rut_num = re.sub(r"\D", "", rut or "")
    cache_key = (rut_num, days)
    now = datetime.now(timezone.utc)
    cached = _INSIDERS_CACHE.get(cache_key)
    if cached and (now - cached[0]).total_seconds() < 900:
        return cached[1]

    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=days)
    params = {
        "soc": rut_num,
        "desde": start_dt.strftime("%d/%m/%Y"),
        "hasta": end_dt.strftime("%d/%m/%Y"),
        "dias": "",
    }

    transactions: List[Dict[str, Any]] = []
    total_buy_clp = 0.0
    total_sell_clp = 0.0
    buy_count = 0
    sell_count = 0

    try:
        resp = httpx.get(
            CMF_ART20_URL,
            params=params,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            timeout=20.0,
            follow_redirects=True,
        )
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "lxml")
            tbl = soup.find("table")
            if tbl:
                rows = tbl.find_all("tr")
                for tr in rows:
                    tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                    # Real data rows have >= 19 columns
                    if len(tds) < 19:
                        continue
                    # Skip header rows if any
                    if "tipo de persona" in tds[0].lower() or "sociedad que informa" in tds[0].lower():
                        continue

                    person_type = tds[0]
                    ap_pat = tds[4]
                    ap_mat = tds[5]
                    nombre = tds[6]
                    full_name = " ".join(x for x in [nombre, ap_pat, ap_mat] if x).strip() or "No informado"
                    rel_code = tds[7].upper()
                    rel_label = RELATION_LABELS.get(rel_code, tds[8] or rel_code or "Relacionado")
                    tx_date = _parse_cmf_date(tds[9])
                    tx_code = tds[11].upper()  # A = Adquisición (Compra), E = Enajenación (Venta)
                    if tx_code == "A":
                        tx_type = "COMPRA"
                    elif tx_code == "E":
                        tx_type = "VENTA"
                    else:
                        tx_type = tds[12] or "OTRO"

                    shares = _parse_num(tds[16])
                    unit_price = _parse_num(tds[17])
                    amount = _parse_num(tds[18])
                    obs = tds[20] if len(tds) > 20 else ""

                    if tx_type == "COMPRA":
                        buy_count += 1
                        if amount:
                            total_buy_clp += amount
                    elif tx_type == "VENTA":
                        sell_count += 1
                        if amount:
                            total_sell_clp += amount

                    transactions.append(
                        {
                            "date": tx_date,
                            "person": full_name,
                            "person_type": person_type,
                            "relation": rel_label,
                            "tx_type": tx_type,
                            "shares": shares,
                            "unit_price": unit_price,
                            "amount": amount,
                            "notes": obs,
                        }
                    )
    except Exception as exc:
        logger.warning("CMF Art. 20 fetch error for RUT %s: %s", rut_num, exc)

    # Sort newest first
    transactions.sort(key=lambda x: x["date"], reverse=True)
    net_flow = total_buy_clp - total_sell_clp
    if buy_count == 0 and sell_count == 0:
        signal = "SIN MOVIMIENTOS"
    elif net_flow > 0 and total_buy_clp > total_sell_clp * 1.15:
        signal = "COMPRADORES NETOS"
    elif net_flow < 0 and total_sell_clp > total_buy_clp * 1.15:
        signal = "VENDEDORES NETOS"
    else:
        signal = "EQUILIBRADO"

    payload = {
        "company_name": company_name,
        "rut": rut_num,
        "days": days,
        "summary": {
            "total_transactions": len(transactions),
            "buy_count": buy_count,
            "sell_count": sell_count,
            "total_buy_clp": round(total_buy_clp, 0),
            "total_sell_clp": round(total_sell_clp, 0),
            "net_flow_clp": round(net_flow, 0),
            "signal": signal,
        },
        "transactions": transactions[:80],
    }
    _INSIDERS_CACHE[cache_key] = (now, payload)
    return payload
