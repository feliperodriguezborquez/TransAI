"""
Real CMF Chile Document Fetcher (Estados Financieros, Análisis Razonado & Hechos Esenciales)
plus Manual PDF Ingestion with SHA-256 Deduplication.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import Company, Document, MaterialEvent
from backend.storage import compute_storage_key, upload_pdf_to_supabase

logger = logging.getLogger(__name__)

CMF_BASE_URL = "https://www.cmfchile.cl"
CMF_MARKETS_BASE = "https://www.cmfchile.cl/institucional/mercados/"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-CL,es;q=0.9,en;q=0.8",
}

# In-memory cache of (market, entity_type) -> {"updated_at": dt, "rows": {rut: row_token}}
_CMF_ROW_CACHE: Dict[Tuple[str, str], Dict[str, Any]] = {}

QUARTER_TO_MONTH = {"Q1": "03", "Q2": "06", "Q3": "09", "Q4": "12"}


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def count_pdf_pages(pdf_path: Path) -> Optional[int]:
    try:
        reader = PdfReader(str(pdf_path))
        return len(reader.pages)
    except Exception as exc:
        logger.warning("Could not count pages for %s: %s", pdf_path, exc)
        return None


def get_recent_candidate_periods(count: int = 8) -> List[str]:
    """Return recent quarter strings like ['2026-Q3', '2026-Q2', '2026-Q1', '2025-Q4', ...]."""
    now = datetime.now()
    year = now.year
    q = (now.month - 1) // 3 + 1
    periods: List[str] = []
    for _ in range(count):
        periods.append(f"{year}-Q{q}")
        q -= 1
        if q == 0:
            q = 4
            year -= 1
    return periods


def period_to_mm_aa(period: str) -> Optional[Tuple[str, str]]:
    m = re.match(r"^(20\d{2})-Q([1-4])$", period.strip().upper())
    if not m:
        return None
    year = m.group(1)
    q = f"Q{m.group(2)}"
    return QUARTER_TO_MONTH[q], year


def save_pdf_bytes(
    db: Session,
    company_ticker: str,
    period: str,
    doc_type: str,
    title: str,
    pdf_bytes: bytes,
    source_url: Optional[str] = None,
    published_at: Optional[str] = None,
) -> Tuple[Document, bool]:
    """Persist PDF bytes to disk and register in DB if SHA-256 hash does not exist."""
    file_hash = compute_sha256(pdf_bytes)
    existing = db.query(Document).filter(Document.file_hash == file_hash).first()
    if existing:
        return existing, False

    safe_ticker = re.sub(r"[^A-Za-z0-9_-]", "_", company_ticker)
    safe_period = re.sub(r"[^A-Za-z0-9_-]", "_", period)
    target_dir = settings.storage_path / safe_ticker / safe_period
    target_dir.mkdir(parents=True, exist_ok=True)

    filename = f"{doc_type.lower()}_{file_hash[:10]}.pdf"
    local_path = target_dir / filename
    local_path.write_bytes(pdf_bytes)

    # Mirror to Supabase Free Storage (1 GB) if configured (persists PDFs across Render restarts)
    upload_pdf_to_supabase(compute_storage_key(local_path), pdf_bytes)

    pages = count_pdf_pages(local_path)
    doc = Document(
        company_ticker=company_ticker,
        period=period,
        doc_type=doc_type,
        title=title[:250],
        published_at=published_at or datetime.now().strftime("%Y-%m-%d"),
        source_url=source_url,
        local_path=str(local_path),
        file_hash=file_hash,
        page_count=pages,
        is_reviewed=False,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc, True


def _get_cmf_row_token(client: httpx.Client, rut: str, market: str, entity_type: str) -> Optional[str]:
    """Lookup the live CMF internal `row` token for a RUT from CMF's public entity directory."""
    cache_key = (market, entity_type)
    now = datetime.now(timezone.utc)
    cached = _CMF_ROW_CACHE.get(cache_key)

    if not cached or (now - cached["updated_at"]).total_seconds() > 21600:
        url = f"{CMF_MARKETS_BASE}consulta.php?mercado={market}&Estado=VI&entidad={entity_type}"
        logger.info("Refreshing CMF entity directory: %s", url)
        resp = client.get(url)
        rows: Dict[str, str] = {}
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "lxml")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "entidad.php" in href and "rut=" in href and "row=" in href:
                    qs = parse_qs(urlparse(href).query)
                    r_val = (qs.get("rut") or [""])[0].strip()
                    row_val = (qs.get("row") or [""])[0].strip()
                    if r_val and row_val:
                        rows[r_val] = row_val
        _CMF_ROW_CACHE[cache_key] = {"updated_at": now, "rows": rows}
        cached = _CMF_ROW_CACHE[cache_key]

    return cached["rows"].get(re.sub(r"\D", "", rut))


def _build_entity_base_url(rut: str, market: str, entity_type: str, row_token: str) -> str:
    return (
        f"{CMF_MARKETS_BASE}entidad.php?mercado={market}&rut={rut}&grupo="
        f"&tipoentidad={entity_type}&vig=VI&row={row_token}&control=svs"
    )


def _fetch_quarter_ifrs_links(
    client: httpx.Client,
    entity_base_url: str,
    mm: str,
    aa: str,
) -> List[Tuple[str, str, str]]:
    """
    POST to CMF pestania=3 (Información Financiera) and return list of
    (doc_type, label, absolute_pdf_url) for EEFF and Análisis Razonado.
    """
    url = f"{entity_base_url}&pestania=3"
    found: List[Tuple[str, str, str]] = []

    for tipo in ("C", "I"):  # Consolidado first, fallback Individual
        resp = client.post(
            url,
            data={"forma": "P", "mm": mm, "aa": aa, "tipo": tipo, "tipo_norma": "IFRS"},
        )
        if resp.status_code != 200:
            continue

        soup = BeautifulSoup(resp.text, "lxml")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "safec_ifrs_verarchivo.php" not in href:
                continue
            label = a.get_text(" ", strip=True)
            low = label.lower()
            full_url = urljoin(url, href)

            if "razonado" in low:
                found.append(("ANALISIS_RAZONADO", label, full_url))
            elif "estados financieros" in low and "pdf" in low:
                found.append(("EEFF", label, full_url))

        if found:
            break

    return found


def _fetch_recent_hechos_esenciales(
    db: Session,
    client: httpx.Client,
    company: Company,
    entity_base_url: str,
    period_for_doc: str,
    days_back: int = 240,
    max_events: int = 5,
) -> List[Dict[str, Any]]:
    """POST to CMF pestania=25 (Hechos Esenciales) and download the most recent real PDFs."""
    url = f"{entity_base_url}&pestania=25"
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=days_back)

    resp = client.post(
        url,
        data={
            "dd": start_dt.strftime("%d"),
            "mm": start_dt.strftime("%m"),
            "aa": start_dt.strftime("%Y"),
            "dd2": end_dt.strftime("%d"),
            "mm2": end_dt.strftime("%m"),
            "aa2": end_dt.strftime("%Y"),
            "dias": str(days_back),
            "entidad": company.name.upper(),
            "rut": f"{re.sub(r'\\D', '', company.rut)} ",
            "formulario": "1",
        },
    )
    if resp.status_code != 200:
        return []

    soup = BeautifulSoup(resp.text, "lxml")
    table = soup.find("table")
    if not table:
        return []

    results: List[Dict[str, Any]] = []
    rows = table.find_all("tr")[1:]  # skip header
    for tr in rows[:max_events]:
        tds = tr.find_all("td")
        if len(tds) < 4:
            continue
        raw_date = tds[0].get_text(" ", strip=True)  # DD/MM/YYYY HH:MM:SS
        doc_num = tds[1].get_text(" ", strip=True)
        materia = tds[3].get_text(" ", strip=True)
        link_el = tr.find("a", href=True)
        if not link_el or "ver_sgd.php" not in link_el["href"]:
            continue

        # Parse date to YYYY-MM-DD
        event_date = datetime.now().strftime("%Y-%m-%d")
        m_date = re.search(r"(\d{2})/(\d{2})/(\d{4})", raw_date)
        if m_date:
            event_date = f"{m_date.group(3)}-{m_date.group(2)}-{m_date.group(1)}"

        pdf_url = urljoin(CMF_BASE_URL, link_el["href"])
        try:
            pdf_resp = client.get(pdf_url)
            if pdf_resp.status_code == 200 and pdf_resp.content[:4] == b"%PDF":
                title = f"Hecho Esencial ({event_date}): {materia}"
                doc, is_new = save_pdf_bytes(
                    db=db,
                    company_ticker=company.ticker,
                    period=period_for_doc,
                    doc_type="HECHO_ESENCIAL",
                    title=title,
                    pdf_bytes=pdf_resp.content,
                    source_url=pdf_url,
                    published_at=event_date,
                )

                # Register into MaterialEvent timeline if not present
                dup = (
                    db.query(MaterialEvent)
                    .filter(
                        MaterialEvent.company_ticker == company.ticker,
                        MaterialEvent.event_date == event_date,
                        MaterialEvent.title == title[:250],
                    )
                    .first()
                )
                if not dup:
                    db.add(
                        MaterialEvent(
                            company_ticker=company.ticker,
                            event_date=event_date,
                            title=title[:250],
                            summary=f"Documento oficial CMF N° {doc_num} — Materia: {materia}.",
                            potential_price_impact="Revisar PDF oficial adjunto o ejecutar análisis con Gemini para evaluar impacto.",
                            sentiment="NEUTRO",
                            doc_id=doc.id,
                            page_number=1,
                        )
                    )
                    db.commit()

                results.append(
                    {
                        "doc_id": doc.id,
                        "is_new": is_new,
                        "event_date": event_date,
                        "title": title,
                    }
                )
        except Exception as exc:
            logger.warning("Failed downloading Hecho Esencial %s: %s", pdf_url, exc)

    return results


def fetch_cmf_documents_for_company(
    db: Session,
    company: Company,
    target_period: str = "auto",
    timeout: float = 35.0,
) -> Dict[str, Any]:
    """
    Download REAL official CMF PDFs (Análisis Razonado, EE.FF. and recent Hechos Esenciales)
    for a Chilean IPSA/IGPA company.
    If target_period == 'auto', searches from most recent quarter backwards until it finds filings.
    """
    rut_num = re.sub(r"\D", "", company.rut)
    market = company.cmf_market or "V"
    entity_type = company.cmf_entity_type or "RVEMI"

    summary: Dict[str, Any] = {
        "ticker": company.ticker,
        "resolved_period": None,
        "downloaded": [],
        "existing": [],
        "hechos_esenciales": [],
        "warnings": [],
    }

    with httpx.Client(headers=DEFAULT_HEADERS, timeout=timeout, follow_redirects=True) as client:
        row_token = _get_cmf_row_token(client, rut_num, market, entity_type)
        if not row_token:
            summary["warnings"].append(
                f"No se encontró el token CMF vigente para RUT {rut_num} ({market}/{entity_type})."
            )
            return summary

        entity_base_url = _build_entity_base_url(rut_num, market, entity_type, row_token)

        candidate_periods = (
            get_recent_candidate_periods(8) if target_period == "auto" else [target_period]
        )

        # 1. Fetch EE.FF. + Análisis Razonado (RVEMI issuers)
        if entity_type == "RVEMI":
            for cand in candidate_periods:
                mm_aa = period_to_mm_aa(cand)
                if not mm_aa:
                    continue
                mm, aa = mm_aa
                links = _fetch_quarter_ifrs_links(client, entity_base_url, mm, aa)
                if not links:
                    continue

                summary["resolved_period"] = cand
                for doc_type, label, pdf_url in links:
                    try:
                        pdf_resp = client.get(pdf_url)
                        if pdf_resp.status_code == 200 and pdf_resp.content[:4] == b"%PDF":
                            doc, is_new = save_pdf_bytes(
                                db=db,
                                company_ticker=company.ticker,
                                period=cand,
                                doc_type=doc_type,
                                title=f"{label} {cand} ({company.ticker.replace('.SN', '')})",
                                pdf_bytes=pdf_resp.content,
                                source_url=pdf_url,
                            )
                            entry = {
                                "id": doc.id,
                                "doc_type": doc.doc_type,
                                "title": doc.title,
                                "page_count": doc.page_count,
                                "period": cand,
                            }
                            if is_new:
                                summary["downloaded"].append(entry)
                            else:
                                summary["existing"].append(entry)
                    except Exception as dl_exc:
                        summary["warnings"].append(f"Error descargando {label}: {dl_exc}")
                break

            if not summary["resolved_period"]:
                summary["warnings"].append(
                    f"La CMF no mostró EE.FF./Análisis Razonado IFRS para {company.ticker} en {target_period}."
                )
        else:
            # Banks report EEFF in SBIF format; still fetch their real Hechos Esenciales!
            summary["resolved_period"] = candidate_periods[0]
            summary["warnings"].append(
                "Los bancos reportan sus EE.FF. en el portal bancario de la CMF. "
                "Se descargaron sus Hechos Esenciales oficiales; para el balance trimestral puedes subir el PDF manual."
            )

        # 2. Fetch real recent Hechos Esenciales (works for BOTH RVEMI and BANCO!)
        he_period = summary["resolved_period"] or candidate_periods[0]
        he_list = _fetch_recent_hechos_esenciales(
            db=db,
            client=client,
            company=company,
            entity_base_url=entity_base_url,
            period_for_doc=he_period,
        )
        summary["hechos_esenciales"] = he_list

    return summary
