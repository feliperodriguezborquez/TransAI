"""
Hybrid PDF Storage Layer: Local Disk + Optional Supabase Free Cloud Storage (1 GB Free Tier).
Uses lightweight httpx REST calls (no heavy SDK) so Render Free Tier stays well under 512 MB RAM.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import httpx

from backend.config import settings

logger = logging.getLogger(__name__)


def _object_url(storage_key: str) -> str:
    base = settings.supabase_url.strip().rstrip("/")
    bucket = settings.supabase_bucket.strip()
    clean_key = storage_key.lstrip("/")
    return f"{base}/storage/v1/object/{bucket}/{clean_key}"


def _auth_headers(content_type: Optional[str] = None) -> dict:
    key = settings.supabase_key.strip()
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def upload_pdf_to_supabase(storage_key: str, pdf_bytes: bytes) -> bool:
    """Upload PDF bytes to Supabase Storage if configured. Returns True on success."""
    if not settings.supabase_storage_configured:
        return False
    url = _object_url(storage_key)
    try:
        headers = _auth_headers("application/pdf")
        headers["x-upsert"] = "true"
        resp = httpx.post(url, content=pdf_bytes, headers=headers, timeout=45.0)
        if resp.status_code in (200, 201):
            logger.info("Uploaded PDF to Supabase Storage: %s", storage_key)
            return True
        logger.warning("Supabase Storage upload returned %s: %s", resp.status_code, resp.text[:200])
    except Exception as exc:
        logger.warning("Supabase Storage upload failed for %s: %s", storage_key, exc)
    return False


def download_pdf_from_supabase(storage_key: str) -> Optional[bytes]:
    """Fetch PDF bytes from Supabase Storage (used if ephemeral local disk was cleared on Render)."""
    if not settings.supabase_storage_configured:
        return None
    url = _object_url(storage_key)
    try:
        resp = httpx.get(url, headers=_auth_headers(), timeout=45.0)
        if resp.status_code == 200 and resp.content[:4] == b"%PDF":
            return resp.content
    except Exception as exc:
        logger.warning("Supabase Storage download failed for %s: %s", storage_key, exc)
    return None


def compute_storage_key(local_path: Path) -> str:
    """Convert local path under storage_path into a clean relative cloud key like FALABELLA_SN/2026-Q3/file.pdf."""
    try:
        rel = local_path.resolve().relative_to(settings.storage_path.resolve())
        return rel.as_posix()
    except Exception:
        return local_path.name


def ensure_local_pdf(local_path_str: str) -> Optional[Path]:
    """
    Return local Path to PDF. If missing on disk (e.g. Render Free container restart),
    transparently restore it from Supabase Storage if configured.
    """
    p = Path(local_path_str)
    if p.exists():
        return p

    if settings.supabase_storage_configured:
        key = compute_storage_key(p)
        raw = download_pdf_from_supabase(key)
        if raw:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(raw)
            logger.info("Restored PDF from Supabase Storage into local cache: %s", key)
            return p

    return None
