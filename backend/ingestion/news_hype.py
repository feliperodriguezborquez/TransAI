"""
Objective Media Hype Thermometer & Contrarian News Feed (100% Free via Google News RSS).
Prioritizes Diario Financiero (DF), Emol, Pulso/La Tercera for Chilean stocks,
plus NYT, El País & El Mundo for Global/Spain macro news.

Always reports OBJECTIVE hype metrics first (article volume spike 7d vs 30d, exact
positive/neutral/negative headline breakdown, source mix), keeping the Contrarian reading separate.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

import httpx

logger = logging.getLogger(__name__)

_NEWS_CACHE: Dict[str, Tuple[datetime, Dict[str, Any]]] = {}

# Transparent, auditable Spanish & English financial headline sentiment lexicon
POSITIVE_WORDS = {
    "sube", "alza", "récord", "record", "dispara", "repunta", "ganancia", "utilidad",
    "supera", "crece", "crecimiento", "expansión", "dividendo", "recomienda", "comprar",
    "oportunidad", "sólido", "mejora", "upgrade", "positiva", "positivo", "impulsa",
    "lidera", "fuerte", "avance", "avanza", "optimismo", "histórico", "rally", "rebote",
    "éxito", "rentabilidad", "sobresale", "destaca", "gana", "alcanza máximo",
}
NEGATIVE_WORDS = {
    "cae", "caída", "desploma", "desplome", "pérdida", "pérdidas", "crisis", "riesgo",
    "multa", "sanción", "demanda", "alerta", "baja", "recorte", "recorta", "debilidad",
    "caen", "desacelera", "deuda", "quiebra", "investigación", "fraude", "deterioro",
    "preocupación", "temor", "pánico", "despidos", "cierre", "huelga", "retrocede",
    "golpea", "castiga", "desafío", "incertidumbre", "downgrade", "rebaja", "negativo",
    "cae fuerte", "mínimo", "colapsa", "problemas", "presión",
}

PREFERRED_CHILE_SOURCES = ["diario financiero", "df", "emol", "la tercera", "pulso", "mercurio", "chócale", "bloomberg", "reuters"]


def _score_headline(title: str) -> str:
    low = (title or "").lower()
    pos_hits = sum(1 for w in POSITIVE_WORDS if w in low)
    neg_hits = sum(1 for w in NEGATIVE_WORDS if w in low)
    if pos_hits > neg_hits:
        return "POSITIVO"
    if neg_hits > pos_hits:
        return "NEGATIVO"
    return "NEUTRO"


def _fetch_google_news_rss(query: str, hl: str = "es-419", gl: str = "CL", ceid: str = "CL:es-419", max_items: int = 20) -> List[Dict[str, Any]]:
    url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl={hl}&gl={gl}&ceid={ceid}"
    items: List[Dict[str, Any]] = []
    try:
        resp = httpx.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            timeout=12.0,
            follow_redirects=True,
        )
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.text)
        for item in root.findall(".//item")[:max_items]:
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            source_el = item.find("source")
            source = (source_el.text or "").strip() if source_el is not None else ""

            # Clean " - Source" suffix from Google News title
            clean_title = raw_title
            if source and raw_title.endswith(f" - {source}"):
                clean_title = raw_title[: -len(f" - {source}")].strip()

            pub_dt: Optional[datetime] = None
            pub_iso = ""
            if pub_raw:
                try:
                    pub_dt = parsedate_to_datetime(pub_raw)
                    if pub_dt.tzinfo is None:
                        pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                    pub_iso = pub_dt.strftime("%Y-%m-%d")
                except Exception:
                    pub_iso = pub_raw[:16]

            tone = _score_headline(clean_title)
            is_preferred = any(s in source.lower() for s in PREFERRED_CHILE_SOURCES)

            items.append(
                {
                    "title": clean_title,
                    "source": source or "Prensa",
                    "link": link,
                    "published_at": pub_iso,
                    "pub_ts": pub_dt.timestamp() if pub_dt else 0.0,
                    "tone": tone,
                    "is_preferred_source": is_preferred,
                }
            )
    except Exception as exc:
        logger.warning("Google News RSS error for '%s': %s", query, exc)

    items.sort(key=lambda x: x["pub_ts"], reverse=True)
    return items


def get_company_hype_thermometer(company_name: str, ticker: str) -> Dict[str, Any]:
    """
    Compute OBJECTIVE Media Hype metrics for a Chilean stock (prioritizing DF, Emol, Pulso):
    - Coverage velocity (last 7 days vs weekly average over last 30 days)
    - Exact headline tone distribution (% positive / % neutral / % negative)
    - Objective Hype Index (0-100) + Separate Contrarian interpretation
    """
    cache_key = f"stock:{ticker}"
    now = datetime.now(timezone.utc)
    cached = _NEWS_CACHE.get(cache_key)
    if cached and (now - cached[0]).total_seconds() < 1200:
        return cached[1]

    # Build clean search name (strip S.A., Sociedad, etc.)
    short_name = re.sub(r"\b(S\.A\.|S\.A|Sociedad|Empresas|Compañía|Corp|Group|Inversiones)\b", "", company_name, flags=re.IGNORECASE)
    short_name = re.sub(r"\(.*?\)", "", short_name).strip()
    nemo = ticker.replace(".SN", "").split("-")[0]
    query = f'("{short_name}" OR "{nemo}") (acción OR bolsa OR resultados OR CMF OR utilidades OR Chile)'

    articles = _fetch_google_news_rss(query, max_items=24)

    cutoff_7d = (now - timedelta(days=7)).timestamp()
    cutoff_30d = (now - timedelta(days=30)).timestamp()

    count_7d = sum(1 for a in articles if a["pub_ts"] >= cutoff_7d)
    count_30d = sum(1 for a in articles if a["pub_ts"] >= cutoff_30d)
    weekly_avg_30d = round(count_30d / 4.28, 2) if count_30d > 0 else 0.0
    volume_spike_x = round(count_7d / weekly_avg_30d, 2) if weekly_avg_30d > 0 else (1.0 if count_7d > 0 else 0.0)

    total = len(articles)
    pos_n = sum(1 for a in articles if a["tone"] == "POSITIVO")
    neg_n = sum(1 for a in articles if a["tone"] == "NEGATIVO")
    neu_n = total - pos_n - neg_n

    pos_pct = round((pos_n / total) * 100, 1) if total else 0.0
    neg_pct = round((neg_n / total) * 100, 1) if total else 0.0
    neu_pct = round((neu_n / total) * 100, 1) if total else 0.0

    # Objective Hype Score (0 = pure panic/negative consensus, 50 = neutral/quiet, 100 = intense euphoria)
    if total == 0:
        hype_score = 50
        objective_state = "BAJA COBERTURA (Sin ruido mediático)"
        contrarian_note = "Poca atención en prensa: el precio se mueve más por fundamentos silenciosos que por euforia o pánico."
    else:
        tone_balance = (pos_n - neg_n) / total  # -1.0 to +1.0
        # Amplify slightly if 7-day media coverage is spiking
        intensity = min(1.35, 0.85 + 0.25 * volume_spike_x)
        hype_score = int(max(0, min(100, round(50 + tone_balance * 42 * intensity))))

        if hype_score >= 70:
            objective_state = "ALTA EUFORIA / HYPE POSITIVO"
            contrarian_note = (
                f"Lectura Contrarian: consenso muy optimista ({pos_pct}% titulares positivos, {count_7d} notas en 7d). "
                "Ojo con comprar caro por moda; verificar si ya superó tu precio objetivo de venta."
            )
        elif hype_score >= 58:
            objective_state = "OPTIMISMO MODERADO"
            contrarian_note = (
                f"Lectura Contrarian: prensa inclinada al optimismo ({pos_pct}% positivos vs {neg_pct}% negativos). "
                "Revisar múltiplos vs rubro antes de sumar posición."
            )
        elif hype_score <= 30:
            objective_state = "PÁNICO / PESIMISMO MEDIÁTICO"
            contrarian_note = (
                f"Lectura Contrarian: fuerte negatividad en titulares ({neg_pct}% negativos, {count_7d} notas en 7d). "
                "Si la caja operativa (FCO) y la deuda en la CMF siguen sanas, puede haber sobrerreacción y oportunidad de compra."
            )
        elif hype_score <= 42:
            objective_state = "PESIMISMO MODERADO"
            contrarian_note = (
                f"Lectura Contrarian: ruido negativo ({neg_pct}% negativos vs {pos_pct}% positivos). "
                "Vale la pena mirar si el precio se acerca a tu banda objetivo de compra."
            )
        else:
            objective_state = "CONSENSO NEUTRO / EQUILIBRADO"
            contrarian_note = (
                f"Lectura Contrarian: sin extremos emocionales ({pos_pct}% pos / {neu_pct}% neu / {neg_pct}% neg). "
                "Mandan los fundamentos puros."
            )

    # Sort preferred sources (DF, Emol, Pulso) slightly higher among recent articles for display
    display_articles = sorted(articles, key=lambda x: (x["pub_ts"] + (86400 if x["is_preferred_source"] else 0)), reverse=True)[:12]
    for a in display_articles:
        a.pop("pub_ts", None)

    sources_breakdown: Dict[str, int] = {}
    for a in articles:
        src = a["source"]
        sources_breakdown[src] = sources_breakdown.get(src, 0) + 1
    top_sources = sorted(sources_breakdown.items(), key=lambda x: x[1], reverse=True)[:5]

    payload = {
        "ticker": ticker,
        "objective_metrics": {
            "hype_score_0_100": hype_score,
            "objective_state": objective_state,
            "articles_analyzed": total,
            "articles_last_7d": count_7d,
            "articles_last_30d": count_30d,
            "weekly_avg_30d": weekly_avg_30d,
            "coverage_spike_x": volume_spike_x,
            "positive_count": pos_n,
            "neutral_count": neu_n,
            "negative_count": neg_n,
            "positive_pct": pos_pct,
            "neutral_pct": neu_pct,
            "negative_pct": neg_pct,
            "top_sources": [{"source": s, "count": c} for s, c in top_sources],
        },
        "contrarian_note": contrarian_note,
        "articles": display_articles,
    }
    _NEWS_CACHE[cache_key] = (now, payload)
    return payload


def get_curated_macro_news() -> Dict[str, Any]:
    """
    Fetch curated headlines from his favorite sources:
    - Chile (DF + Emol Economía)
    - España y Mundo (El País, El Mundo, New York Times)
    """
    cache_key = "macro:curated"
    now = datetime.now(timezone.utc)
    cached = _NEWS_CACHE.get(cache_key)
    if cached and (now - cached[0]).total_seconds() < 1200:
        return cached[1]

    chile_news = _fetch_google_news_rss(
        "(site:df.cl OR site:emol.com) (bolsa OR IPSA OR Banco Central OR economía OR dólar OR cobre)",
        hl="es-419", gl="CL", ceid="CL:es-419", max_items=8,
    )
    spain_world_news = _fetch_google_news_rss(
        "(site:elpais.com OR site:elmundo.es OR site:nytimes.com) (economía OR bolsa OR mercados OR inflación OR tipos OR markets)",
        hl="es", gl="ES", ceid="ES:es", max_items=8,
    )

    for lst in (chile_news, spain_world_news):
        for a in lst:
            a.pop("pub_ts", None)

    payload = {
        "chile": chile_news[:6],
        "spain_and_world": spain_world_news[:6],
        "updated_at": now.isoformat(),
    }
    _NEWS_CACHE[cache_key] = (now, payload)
    return payload
