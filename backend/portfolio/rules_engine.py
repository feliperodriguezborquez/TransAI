"""Personal Buy/Sell Trading Rules Engine (Quantitative + Free-Text AI Checklist)."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.config import settings
from backend.ingestion.market_data import compute_ltm_multiples
from backend.models import AnalysisReport, Company, PortfolioPosition, RuleAlert, TradingRule
from backend.services import parse_report_json

logger = logging.getLogger(__name__)


class AIRuleEvaluationItem(BaseModel):
    rule_id: int
    triggered: bool = Field(description="True si la acción CUMPLE la condición de alerta/compra/venta.")
    reason: str = Field(description="Explicación clara y directa en español de por qué se cumple o no la regla.")


class AIRuleEvaluationBatch(BaseModel):
    evaluations: List[AIRuleEvaluationItem] = Field(default_factory=list)


def ensure_starter_rules(db: Session) -> None:
    """Seed 3 practical starter rules if the user has no rules yet (editable/deletable)."""
    if db.query(TradingRule).count() > 0:
        return
    starters = [
        TradingRule(
            name="Oportunidad de compra por valorización (P/U LTM bajo)",
            action_type="COMPRA",
            rule_mode="CUANTITATIVA",
            metric_key="pe_ltm",
            operator="<=",
            threshold_value="12",
            rule_text="Avisar oportunidad de compra cuando el P/U LTM sea menor o igual a 12 veces.",
            is_active=True,
        ),
        TradingRule(
            name="Alerta de precio objetivo alcanzado",
            action_type="COMPRA",
            rule_mode="CUANTITATIVA",
            metric_key="target_buy",
            operator="<=",
            threshold_value="0",
            rule_text="Avisar cuando el precio actual baje hasta o por debajo de mi precio objetivo de compra.",
            is_active=True,
        ),
        TradingRule(
            name="Alerta de riesgo contable / maquillaje en CMF",
            action_type="VENTA",
            rule_mode="CUANTITATIVA",
            metric_key="red_flags_alta",
            operator=">=",
            threshold_value="2",
            rule_text="Revisar posición / considerar venta si el análisis CMF detecta 2 o más alertas forenses de severidad ALTA.",
            is_active=True,
        ),
    ]
    db.add_all(starters)
    db.commit()


def _compare_numeric(actual: float, op: str, target: float) -> bool:
    if op == "<":
        return actual < target
    if op == "<=":
        return actual <= target
    if op == ">":
        return actual > target
    if op == ">=":
        return actual >= target
    if op == "==":
        return abs(actual - target) < 1e-6
    return False


def _extract_company_metrics(
    company: Company,
    position: Optional[PortfolioPosition],
    report_data: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    multiples = {"pe_ltm": None, "ev_ebitda_ltm": None, "fcf_yield_ltm_pct": None}
    if report_data and report_data.get("metrics_table"):
        multiples = compute_ltm_multiples(company.market_cap, report_data["metrics_table"])

    red_flags_alta = 0
    delta_ingresos_yoy = None
    delta_ebitda_yoy = None
    verdict = None
    if report_data:
        verdict = report_data.get("verdict")
        red_flags_alta = sum(
            1 for f in report_data.get("red_flags", []) if (f.get("severity") or "").upper() == "ALTA"
        )
        for row in report_data.get("metrics_table", []):
            n = (row.get("metric_name") or "").lower()
            if "ingreso" in n:
                delta_ingresos_yoy = row.get("delta_yoy_pct")
            elif "ebitda" in n:
                delta_ebitda_yoy = row.get("delta_yoy_pct")

    return {
        "last_price": company.last_price,
        "pe_ltm": multiples.get("pe_ltm"),
        "ev_ebitda_ltm": multiples.get("ev_ebitda_ltm"),
        "fcf_yield_ltm_pct": multiples.get("fcf_yield_ltm_pct"),
        "verdict": verdict,
        "red_flags_alta": red_flags_alta,
        "delta_ingresos_yoy": delta_ingresos_yoy,
        "delta_ebitda_yoy": delta_ebitda_y,
        "target_buy_price": position.target_buy_price if position else None,
        "target_sell_price": position.target_sell_price if position else None,
    }


def _evaluate_quantitative_rule(
    rule: TradingRule,
    company: Company,
    metrics: Dict[str, Any],
) -> Optional[str]:
    """Return human-readable trigger reason if rule is satisfied, else None."""
    key = rule.metric_key or ""
    op = rule.operator or "<="

    if key == "target_buy":
        price = metrics.get("last_price")
        target = metrics.get("target_buy_price")
        if price is not None and target is not None and price <= target:
            return f"Precio actual (${price:,.0f}) alcanzó tu precio objetivo de compra (${target:,.0f})."
        return None

    if key == "target_sell":
        price = metrics.get("last_price")
        target = metrics.get("target_sell_price")
        if price is not None and target is not None and price >= target:
            return f"Precio actual (${price:,.0f}) alcanzó tu precio objetivo de venta (${target:,.0f})."
        return None

    if key == "verdict":
        v = metrics.get("verdict")
        if v and rule.threshold_value and v.upper() == rule.threshold_value.strip().upper():
            return f"El último análisis forense CMF marcó veredicto {v}."
        return None

    actual = metrics.get(key)
    if actual is None or rule.threshold_value is None:
        return None
    try:
        threshold = float(str(rule.threshold_value).replace(",", "."))
        actual_f = float(actual)
    except ValueError:
        return None

    if _compare_numeric(actual_f, op, threshold):
        labels = {
            "pe_ltm": "P/U LTM",
            "ev_ebitda_ltm": "EV/EBITDA LTM",
            "fcf_yield_ltm_pct": "FCF Yield LTM (%)",
            "last_price": "Precio actual (CLP)",
            "red_flags_alta": "Alertas forenses de severidad ALTA",
            "delta_ingresos_yoy": "Variación Ingresos YoY (%)",
            "delta_ebitda_yoy": "Variación EBITDA YoY (%)",
        }
        lbl = labels.get(key, key)
        return f"{lbl} actual es {actual_f:,.2f} (cumple tu regla {op} {threshold:,.2f})."
    return None


def _evaluate_ai_rules_for_company(
    company: Company,
    metrics: Dict[str, Any],
    report_data: Dict[str, Any],
    ai_rules: List[TradingRule],
) -> List[tuple[TradingRule, str]]:
    """Evaluate natural-language / uploaded trading rules using Gemini Structured Outputs."""
    api_key = settings.gemini_api_key.strip()
    if not api_key or api_key == "tu_api_key_de_google_ai_studio_aqui" or not ai_rules:
        return []

    rules_prompt = "\n".join(
        f"- rule_id={r.id} [{r.action_type}] ({r.name}): {r.rule_text}"
        for r in ai_rules
    )
    compact_context = {
        "empresa": company.name,
        "ticker": company.ticker,
        "sector": company.sector,
        "metricas_actuales": metrics,
        "veredicto_cmf": report_data.get("verdict"),
        "resumen_ejecutivo": report_data.get("executive_summary"),
        "alertas_forenses": report_data.get("red_flags", []),
        "calidad_caja": report_data.get("cash_quality_audit", {}).get("net_income_vs_fco_analysis"),
        "one_offs": report_data.get("one_off_items", []),
        "senales_futuro": report_data.get("forward_signals", []),
    }

    prompt = (
        "Evalúa estrictamente si la empresa cumple o NO cumple cada una de las reglas personales del inversionista.\n"
        "Sé conservador: marca triggered=true SOLO si los números o hechos respaldan claramente la regla.\n\n"
        f"REGLAS DEL INVERSIONISTA:\n{rules_prompt}\n\n"
        f"DATOS ACTUALES DE LA EMPRESA:\n{compact_context}"
    )

    try:
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model=settings.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=AIRuleEvaluationBatch,
                temperature=0.1,
            ),
        )
        batch = resp.parsed or AIRuleEvaluationBatch.model_validate_json(resp.text)
        rules_by_id = {r.id: r for r in ai_rules}
        hits: List[tuple[TradingRule, str]] = []
        for item in batch.evaluations:
            if item.triggered and item.rule_id in rules_by_id:
                hits.append((rules_by_id[item.rule_id], item.reason))
        return hits
    except Exception as exc:
        logger.warning("AI rule evaluation error for %s: %s", company.ticker, exc)
        return []


def evaluate_all_rules(db: Session, include_ai: bool = True) -> Dict[str, Any]:
    """Evaluate all active TradingRules against portfolio + watchlist + analyzed companies."""
    active_rules = db.query(TradingRule).filter(TradingRule.is_active.is_(True)).all()
    if not active_rules:
        return {"evaluated_companies": 0, "alerts_created": 0}

    # Gather relevant companies: in portfolio, in watchlist, or have an analysis report
    pos_map = {p.company_ticker: p for p in db.query(PortfolioPosition).all()}
    analyzed_tickers = {r[0] for r in db.query(AnalysisReport.company_ticker).distinct().all()}
    companies = (
        db.query(Company)
        .filter(
            (Company.is_watchlist.is_(True))
            | (Company.ticker.in_(list(pos_map.keys()) + list(analyzed_tickers)))
        )
        .all()
    )

    # Clear old non-dismissed alerts before regenerating fresh accurate ones
    db.query(RuleAlert).filter(RuleAlert.is_dismissed.is_(False)).delete()
    db.commit()

    alerts_created = 0
    for comp in companies:
        latest_rep = (
            db.query(AnalysisReport)
            .filter(AnalysisReport.company_ticker == comp.ticker)
            .order_by(AnalysisReport.period.desc())
            .first()
        )
        report_data = parse_report_json(latest_rep)
        position = pos_map.get(comp.ticker)
        metrics = _extract_company_metrics(comp, position, report_data)

        applicable = [r for r in active_rules if not r.company_ticker or r.company_ticker == comp.ticker]
        quant_rules = [r for r in applicable if r.rule_mode == "CUANTITATIVA"]
        ai_rules = [r for r in applicable if r.rule_mode == "TEXTO_IA"]

        for r in quant_rules:
            reason = _evaluate_quantitative_rule(r, comp, metrics)
            if reason:
                db.add(
                    RuleAlert(
                        rule_id=r.id,
                        company_ticker=comp.ticker,
                        action_type=r.action_type,
                        title=f"[{r.action_type}] {comp.ticker.replace('.SN','')} — {r.name}",
                        reason=reason,
                    )
                )
                alerts_created += 1

        if include_ai and ai_rules and report_data:
            for r, reason in _evaluate_ai_rules_for_company(comp, metrics, report_data, ai_rules):
                db.add(
                    RuleAlert(
                        rule_id=r.id,
                        company_ticker=comp.ticker,
                        action_type=r.action_type,
                        title=f"[{r.action_type}] {comp.ticker.replace('.SN','')} — {r.name}",
                        reason=reason,
                    )
                )
                alerts_created += 1

    db.commit()
    return {"evaluated_companies": len(companies), "alerts_created": alerts_created}
