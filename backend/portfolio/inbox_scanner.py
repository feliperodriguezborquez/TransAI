"""
Security-First Read-Only Broker Receipt Scanner (IMAP + Manual Receipt Parser).

Strict Security Guarantees:
1. Opens IMAP mailbox strictly in READ-ONLY mode (`readonly=True`) — cannot delete or alter emails.
2. Enforces an explicit whitelist of trusted Chilean broker sender domains (`TRUSTED_BROKER_DOMAINS`).
   Personal emails are NEVER opened, fetched, or sent to any AI model.
3. Further filters by financial receipt subject keywords (comprobante, operación, compra, venta, dividendo, cartola).
4. Deduplicates every imported movement by email Message-ID / SHA-256 hash.
"""

from __future__ import annotations

import email
import hashlib
import imaplib
import logging
import re
from datetime import datetime, timedelta
from email.header import decode_header
from typing import Any, Dict, List, Literal, Optional

from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import Company, PortfolioPosition, PortfolioTransaction

logger = logging.getLogger(__name__)

RECEIPT_SUBJECT_KEYWORDS = [
    "comprobante",
    "operaci",
    "compra",
    "venta",
    "cartola",
    "factura",
    "dividendo",
    "liquidaci",
    "orden ejecutada",
    "confirmaci",
    "acciones",
]


class ExtractedTrade(BaseModel):
    tx_type: Literal["COMPRA", "VENTA", "DIVIDENDO"]
    tx_date: str = Field(description="Fecha en formato YYYY-MM-DD.")
    symbol_or_company: str = Field(description="Nemotécnico o nombre de acción chilena, ej. FALABELLA, SQM-B, CHILE.")
    shares: Optional[float] = Field(default=None, description="Cantidad de acciones compradas o vendidas.")
    price_per_share: Optional[float] = Field(default=None, description="Precio unitario por acción.")
    total_amount: Optional[float] = Field(default=None, description="Monto total de la operación o dividendo.")
    currency: str = Field(default="CLP")
    broker_name: Optional[str] = Field(default=None, description="Nombre de la corredora, ej. LarrainVial, Banchile, Racional.")
    notes: Optional[str] = Field(default=None, description="Detalle breve de la operación.")


class BrokerReceiptBatch(BaseModel):
    is_stock_transaction: bool = Field(
        description="True solo si el texto corresponde a una compra/venta real de acciones o pago de dividendos."
    )
    transactions: List[ExtractedTrade] = Field(default_factory=list)


def _decode_mime_header(raw_val: Optional[str]) -> str:
    if not raw_val:
        return ""
    parts = decode_header(raw_val)
    decoded = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            decoded.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(str(chunk))
    return "".join(decoded)


def _extract_sender_domain(from_header: str) -> str:
    m = re.search(r"@([A-Za-z0-9.-]+)", from_header or "")
    return m.group(1).lower() if m else ""


def _is_trusted_sender(from_header: str, allowed_domains: List[str]) -> bool:
    domain = _extract_sender_domain(from_header)
    if not domain:
        return False
    return any(domain == d or domain.endswith("." + d) for d in allowed_domains)


def _match_chilean_ticker(db: Session, symbol_or_company: str) -> Optional[str]:
    """Match an extracted Chilean stock symbol or name to our IGPA/IPSA Company table."""
    clean = re.sub(r"[^A-Z0-9-]", "", (symbol_or_company or "").upper())
    companies = db.query(Company).all()
    for c in companies:
        base = c.ticker.replace(".SN", "").upper()
        if clean == base or clean == c.ticker.upper():
            return c.ticker
    low = (symbol_or_company or "").lower().strip()
    if low:
        for c in companies:
            if low in c.name.lower() or c.ticker.replace(".SN", "").lower() in low:
                return c.ticker
    return None


def _apply_transaction_to_portfolio(db: Session, tx: PortfolioTransaction) -> None:
    """Update PortfolioPosition shares & weighted average cost when importing a trade."""
    if not tx.company_ticker:
        return
    pos = db.query(PortfolioPosition).filter(PortfolioPosition.company_ticker == tx.company_ticker).first()
    if tx.tx_type == "COMPRA":
        if not pos:
            pos = PortfolioPosition(
                company_ticker=tx.company_ticker,
                status="TENGO",
                shares=tx.shares,
                avg_buy_price=tx.price_per_share,
            )
            db.add(pos)
        else:
            pos.status = "TENGO"
            if tx.shares and tx.shares > 0:
                old_shares = pos.shares or 0.0
                old_avg = pos.avg_buy_price or 0.0
                new_shares = old_shares + tx.shares
                if tx.price_per_share and new_shares > 0:
                    pos.avg_buy_price = round(
                        ((old_shares * old_avg) + (tx.shares * tx.price_per_share)) / new_shares, 2
                    )
                pos.shares = new_shares
        # Also automatically follow the company in watchlist!
        comp = db.query(Company).filter(Company.ticker == tx.company_ticker).first()
        if comp:
            comp.is_watchlist = True

    elif tx.tx_type == "VENTA" and pos and tx.shares:
        remaining = max(0.0, (pos.shares or 0.0) - tx.shares)
        pos.shares = remaining
        if remaining == 0:
            pos.status = "OBSERVANDO"


def parse_receipt_text_with_ai(
    db: Session,
    text_content: str,
    source: str,
    source_ref: str,
    pdf_bytes: Optional[bytes] = None,
    update_portfolio: bool = True,
) -> List[PortfolioTransaction]:
    """Extract stock buy/sell/dividend movements from a broker receipt text or PDF using Gemini."""
    existing = db.query(PortfolioTransaction).filter(PortfolioTransaction.source_ref == source_ref).first()
    if existing:
        return []

    api_key = settings.gemini_api_key.strip()
    if not api_key or api_key == "tu_api_key_de_google_ai_studio_aqui":
        raise ValueError("GEMINI_API_KEY no configurada en .env.")

    client = genai.Client(api_key=api_key)
    contents: list[Any] = [
        "Extrae los movimientos de compra, venta o pago de dividendos de acciones chilenas presentes en este comprobante de corredora. "
        "Si NO corresponde a una operación bursátil real (ej. es solo publicidad o boletín), devuelve is_stock_transaction=false."
    ]
    if pdf_bytes:
        contents.append(types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"))
    if text_content:
        contents.append(text_content[:12000])

    resp = client.models.generate_content(
        model=settings.gemini_model,
        contents=contents,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=BrokerReceiptBatch,
            temperature=0.0,
        ),
    )
    batch = resp.parsed or BrokerReceiptBatch.model_validate_json(resp.text)
    if not batch.is_stock_transaction or not batch.transactions:
        return []

    saved: List[PortfolioTransaction] = []
    for idx, item in enumerate(batch.transactions):
        ref = source_ref if idx == 0 else f"{source_ref}#{idx}"
        if db.query(PortfolioTransaction).filter(PortfolioTransaction.source_ref == ref).first():
            continue
        matched_ticker = _match_chilean_ticker(db, item.symbol_or_company)
        tx = PortfolioTransaction(
            company_ticker=matched_ticker,
            raw_symbol=item.symbol_or_company[:60],
            tx_type=item.tx_type,
            tx_date=item.tx_date[:10],
            shares=item.shares,
            price_per_share=item.price_per_share,
            total_amount=item.total_amount,
            currency=item.currency[:10],
            broker_name=(item.broker_name or "")[:80] or None,
            source=source,
            source_ref=ref,
            notes=item.notes,
        )
        db.add(tx)
        if update_portfolio:
            _apply_transaction_to_portfolio(db, tx)
        saved.append(tx)

    db.commit()
    return saved


def scan_broker_inbox_readonly(
    db: Session,
    days_back: int = 30,
    custom_domains: Optional[List[str]] = None,
    update_portfolio: bool = True,
) -> Dict[str, Any]:
    """
    Safely connect via READ-ONLY IMAP to scan ONLY emails from whitelisted broker domains
    whose subject matches receipt keywords. Never touches personal emails.
    """
    if not settings.imap_configured:
        raise ValueError(
            "Correo IMAP no configurado. Agrega SMTP_USER/SMTP_PASSWORD (o IMAP_USER/IMAP_PASSWORD) en .env."
        )

    allowed_domains = [d.strip().lower() for d in (custom_domains or settings.broker_domains_list) if d.strip()]
    if not allowed_domains:
        raise ValueError("Por seguridad debes especificar al menos un dominio de corredora permitido.")

    since_str = (datetime.now() - timedelta(days=days_back)).strftime("%d-%b-%Y")
    scanned_headers = 0
    matched_broker_emails = 0
    imported_txs: List[Dict[str, Any]] = []

    mail = imaplib.IMAP4_SSL(settings.imap_host, settings.imap_port)
    try:
        mail.login(settings.effective_imap_user, settings.effective_imap_password)
        # STRICTLY READ-ONLY MODE!
        mail.select("INBOX", readonly=True)

        status, data = mail.search(None, f'(SINCE "{since_str}")')
        if status != "OK" or not data or not data[0]:
            return {
                "scanned_headers": 0,
                "matched_broker_emails": 0,
                "imported_count": 0,
                "transactions": [],
                "allowed_domains": allowed_domains,
            }

        msg_ids = data[0].split()[-150:]  # inspect up to 150 most recent headers
        for mid in reversed(msg_ids):
            scanned_headers += 1
            # Fetch ONLY headers first (From, Subject, Message-ID) so personal email bodies are NEVER even downloaded!
            st, hdr_data = mail.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID DATE)])")
            if st != "OK" or not hdr_data or not isinstance(hdr_data[0], tuple):
                continue

            hdr_msg = email.message_from_bytes(hdr_data[0][1])
            from_hdr = _decode_mime_header(hdr_msg.get("From"))
            subj_hdr = _decode_mime_header(hdr_msg.get("Subject"))
            msg_id_hdr = (hdr_msg.get("Message-ID") or "").strip()

            if not _is_trusted_sender(from_hdr, allowed_domains):
                continue

            subj_low = subj_hdr.lower()
            if not any(kw in subj_low for kw in RECEIPT_SUBJECT_KEYWORDS):
                continue

            source_ref = f"imap:{msg_id_hdr or hashlib.sha256((from_hdr + subj_hdr).encode()).hexdigest()[:24]}"
            if db.query(PortfolioTransaction).filter(PortfolioTransaction.source_ref == source_ref).first():
                continue

            matched_broker_emails += 1
            # Now fetch full body ONLY for this verified broker receipt
            st_full, full_data = mail.fetch(mid, "(BODY.PEEK[])")
            if st_full != "OK" or not full_data or not isinstance(full_data[0], tuple):
                continue

            full_msg = email.message_from_bytes(full_data[0][1])
            body_text = f"De: {from_hdr}\nAsunto: {subj_hdr}\nFecha: {hdr_msg.get('Date')}\n\n"
            pdf_bytes: Optional[bytes] = None

            if full_msg.is_multipart():
                for part in full_msg.walk():
                    ctype = part.get_content_type()
                    if ctype == "text/plain" and not part.get("Content-Disposition"):
                        payload = part.get_payload(decode=True)
                        if payload:
                            body_text += payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                    elif ctype == "application/pdf" and pdf_bytes is None:
                        payload = part.get_payload(decode=True)
                        if payload and payload[:4] == b"%PDF" and len(payload) < 5 * 1024 * 1024:
                            pdf_bytes = payload
            else:
                payload = full_msg.get_payload(decode=True)
                if payload:
                    body_text += payload.decode(full_msg.get_content_charset() or "utf-8", errors="replace")

            new_txs = parse_receipt_text_with_ai(
                db=db,
                text_content=body_text,
                source="CORREO_RECIBO",
                source_ref=source_ref,
                pdf_bytes=pdf_bytes,
                update_portfolio=update_portfolio,
            )
            for tx in new_txs:
                imported_txs.append(
                    {
                        "id": tx.id,
                        "company_ticker": tx.company_ticker or tx.raw_symbol,
                        "tx_type": tx.tx_type,
                        "tx_date": tx.tx_date,
                        "shares": tx.shares,
                        "price_per_share": tx.price_per_share,
                        "total_amount": tx.total_amount,
                        "broker_name": tx.broker_name,
                    }
                )
    finally:
        try:
            mail.logout()
        except Exception:
            pass

    return {
        "scanned_headers": scanned_headers,
        "matched_broker_emails": matched_broker_emails,
        "imported_count": len(imported_txs),
        "transactions": imported_txs,
        "allowed_domains": allowed_domains,
    }
