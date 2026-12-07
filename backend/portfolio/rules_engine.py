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
        "limit_buy_price": position.limit_buy_price if position else None,
        "target_buy_price": position.target_buy_price if position else None,
        "target_sell_price": position.target_sell_price if position else None,
        "limit_sell_price": position.limit_sell_price if position else None,
    }


def evaluate_price_zone(
    last_price: Optional[float],
    limit_buy: Optional[float],
    target_buy: Optional[float],
    target_sell: Optional[float],
    limit_sell: Optional[float],
) -> Dict[str, Any]:
    """Classify where the live price sits across the investor's 4 price levels."""
    has_any = any(v is not None and v > 0 for v in (limit_buy, target_buy, target_sell, limit_sell))
    if last_price is None or last_price <= 0 or not has_any:
        return {
            "zone": "SIN_PRECIOS",
            "label": "Sin precios objetivo",
            "signal": None,
            "summary": "Define tus precios objetivo/límite para ver la regla visual.",
        }

    def _pct(target: Optional[float]) -> Optional[float]:
        if not target or target <= 0:
            return None
        return round(((target - last_price) / last_price) * 100.0, 1)

    if limit_buy and last_price <= limit_buy:
        diff = last_price - limit_buy
        pct = round((diff / limit_buy) * 100.0, 1)
        return {
            "zone": "LIMITE_COMPRA",
            "label": "¡Ganga / Límite Compra!",
            "signal": "COMPRA",
            "summary": f"Precio (${last_price:,.0f}) en o bajo tu límite final de compra (${limit_buy:,.0f}, {pct:+.1f}%).",
            "dist_to_target_buy_pct": _pct(target_buy),
            "dist_to_limit_buy_pct": _pct(limit_buy),
            "dist_to_target_sell_pct": _pct(target_sell),
            "dist_to_limit_sell_pct": _pct(limit_sell),
        }

    if target_buy and last_price <= target_buy:
        diff = last_price - target_buy
        pct = round((diff / target_buy) * 100.0, 1)
        return {
            "zone": "OBJETIVO_COMPRA",
            "label": "Zona de Compra",
            "signal": "COMPRA",
            "summary": f"Precio (${last_price:,.0f}) en zona de compra objetivo (≤ ${target_buy:,.0f}, {pct:+.1f}%).",
            "dist_to_target_buy_pct": _pct(target_buy),
            "dist_to_limit_buy_pct": _pct(limit_buy),
            "dist_to_target_sell_pct": _pct(target_sell),
            "dist_to_limit_sell_pct": _pct(limit_sell),
        }

    if limit_sell and last_price >= limit_sell:
        diff = last_price - limit_sell
        pct = round((diff / limit_sell) * 100.0, 1)
        return {
            "zone": "LIMITE_VENTA",
            "label": "¡Techo / Límite Venta!",
            "signal": "VENTA",
            "summary": f"Precio (${last_price:,.0f}) alcanzó tu límite final de venta (${limit_sell:,.0f}, {pct:+.1f}%).",
            "dist_to_target_buy_pct": _pct(target_buy),
            "dist_to_limit_buy_pct": _pct(limit_buy),
            "dist_to_target_sell_pct": _pct(target_sell),
            "dist_to_limit_sell_pct": _pct(limit_sell),
        }

    if target_sell and last_price >= target_sell:
        diff = last_price - target_sell
        pct = round((diff / target_sell) * 100.0, 1)
        return {
            "zone": "OBJETIVO_VENTA",
            "label": "Zona de Venta",
            "signal": "VENTA",
            "summary": f"Precio (${last_price:,.0f}) en zona de venta objetivo (≥ ${target_sell:,.0f}, {pct:+.1f}%).",
            "dist_to_target_buy_pct": _pct(target_buy),
            "dist_to_limit_buy_pct": _pct(limit_buy),
            "dist_to_target_sell_pct": _pct(target_sell),
            "dist_to_limit_sell_pct": _pct(limit_sell),
        }

    parts = []
    if target_buy:
        p = _pct(target_buy)
        parts.append(f"{p:+.1f}% a Obj. Compra")
    if target_sell:
        p = _pct(target_sell)
        parts.append(f"{p:+.1f}% a Obj. Venta")
    return {
        "zone": "EN_RANGO",
        "label": "En rango",
        "signal": None,
        "summary": " · ".join(parts) if parts else "Precio dentro de tus rangos.",
        "dist_to_target_buy_pct": _pct(target_buy),
        "dist_to_limit_buy_pct": _pct(limit_buy),
        "dist_to_target_sell_pct": _pct(target_sell),
        "dist_to_limit_sell_pct": _pct(limit_sell),
    }


def _fmt_metric_value(key: str, val: float) -> str:
    if key in ("pe_ltm", "ev_ebitda_ltm"):
        return f"{val:,.1f}x"
    if key in ("fcf_yield_ltm_pct", "delta_ingresos_yoy", "delta_ebitda_yoy"):
        return f"{val:+.1f}%"
    if key == "red_flags_alta":
        return f"{int(round(val))} alertas"
    if key in ("last_price", "target_buy", "limit_buy", "target_sell", "limit_sell"):
        return f"${val:,.0f}"
    return f"{val:,.2f}"


def evaluate_rule_detail(
    rule: TradingRule,
    company: Company,
    metrics: Dict[str, Any],
) -> Dict[str, Any]:
    """Evaluate a single rule and ALWAYS return whether it passes or fails AND BY HOW MUCH."""
    base = {
        "rule_id": rule.id,
        "name": rule.name,
        "action_type": rule.action_type,
        "rule_mode": rule.rule_mode,
        "metric_key": rule.metric_key,
        "status": "SIN_DATO",
        "passed": False,
        "actual_display": "Sin dato",
        "target_display": "—",
        "gap_display": "Sin dato suficiente",
        "explanation": "",
    }

    if rule.rule_mode == "TEXTO_IA":
        base["status"] = "TEXTO_IA"
        base["target_display"] = "Regla escrita (IA)"
        base["gap_display"] = "Se evalúa al pulsar «Evaluar Reglas»"
        base["explanation"] = (rule.rule_text or "")[:160]
        return base

    key = rule.metric_key or ""
    op = rule.operator or "<="

    price_map = {
        "limit_buy": ("limit_buy_price", "<=", "Límite Final Compra (Ganga)"),
        "target_buy": ("target_buy_price", "<=", "Precio Obj. Compra"),
        "target_sell": ("target_sell_price", ">=", "Precio Obj. Venta"),
        "limit_sell": ("limit_sell_price", ">=", "Límite Final Venta (Techo)"),
    }
    if key in price_map:
        m_field, p_op, p_label = price_map[key]
        price = metrics.get("last_price")
        target = metrics.get(m_field)
        base["actual_display"] = f"${price:,.0f}" if price is not None else "Sin precio"
        base["target_display"] = f"{p_op} ${target:,.0f}" if target is not None else f"{p_label} no definido"
        if price is None or target is None or target <= 0:
            base["status"] = "SIN_DATO"
            base["gap_display"] = f"Define tu {p_label} en Portafolio"
            base["explanation"] = base["gap_display"]
            return base

        diff = price - target
        pct_from_price = ((target - price) / price) * 100.0 if price > 0 else 0.0
        pct_vs_target = ((price - target) / target) * 100.0
        passed = _compare_numeric(price, p_op, target)
        base["passed"] = passed
        base["status"] = "CUMPLE" if passed else "NO_CUMPLE"

        if p_op == "<=":
            if passed:
                base["gap_display"] = f"Bajo objetivo por ${abs(diff):,.0f} ({pct_vs_target:+.1f}%)"
                base["explanation"] = f"Precio (${price:,.0f}) cumplió {p_label} (${target:,.0f})."
            else:
                base["gap_display"] = f"Falta bajar ${abs(diff):,.0f} ({pct_from_price:+.1f}%)"
                base["explanation"] = f"Precio (${price:,.0f}) está ${abs(diff):,.0f} arriba de {p_label} (${target:,.0f})."
        else:
            if passed:
                base["gap_display"] = f"Sobre objetivo por +${abs(diff):,.0f} ({pct_vs_target:+.1f}%)"
                base["explanation"] = f"Precio (${price:,.0f}) cumplió {p_label} (${target:,.0f})."
            else:
                base["gap_display"] = f"Falta subir ${abs(diff):,.0f} ({pct_from_price:+.1f}%)"
                base["explanation"] = f"Precio (${price:,.0f}) está ${abs(diff):,.0f} abajo de {p_label} (${target:,.0f})."
        return base

    if key == "verdict":
        v = metrics.get("verdict")
        target_v = (rule.threshold_value or "").strip().upper()
        base["actual_display"] = v or "Sin análisis CMF"
        base["target_display"] = f"= {target_v}" if target_v else "—"
        if not v or not target_v:
            base["status"] = "SIN_DATO"
            base["gap_display"] = "Falta análisis CMF"
            return base
        passed = v.upper() == target_v
        base["passed"] = passed
        base["status"] = "CUMPLE" if passed else "NO_CUMPLE"
        base["gap_display"] = f"Coincide ({v})" if passed else f"Actual es {v} (esperado {target_v})"
        base["explanation"] = f"El último análisis forense CMF marcó veredicto {v}."
        return base

    actual = metrics.get(key)
    if rule.threshold_value is None:
        return base
    try:
        threshold = float(str(rule.threshold_value).replace(",", "."))
    except ValueError:
        return base

    base["target_display"] = f"{op} {_fmt_metric_value(key, threshold)}"
    if actual is None:
        base["status"] = "SIN_DATO"
        base["actual_display"] = "Sin dato CMF"
        base["gap_display"] = "Ejecuta análisis CMF para calcular"
        return base

    actual_f = float(actual)
    base["actual_display"] = _fmt_metric_value(key, actual_f)
    passed = _compare_numeric(actual_f, op, threshold)
    base["passed"] = passed
    base["status"] = "CUMPLE" if passed else "NO_CUMPLE"

    diff = actual_f - threshold
    unit_suffix = ""
    if key in ("pe_ltm", "ev_ebitda_ltm"):
        unit_suffix = "x"
    elif key in ("fcf_yield_ltm_pct", "delta_ingresos_yoy", "delta_ebitda_yoy"):
        unit_suffix = " pp"
    elif key == "red_flags_alta":
        unit_suffix = " alertas"
    elif key == "last_price":
        unit_suffix = " CLP"

    pct_str = ""
    if abs(threshold) > 1e-6 and key not in ("fcf_yield_ltm_pct", "delta_ingresos_yoy", "delta_ebitda_yoy", "red_flags_alta"):
        pct_str = f" ({(diff / abs(threshold)) * 100.0:+.1f}%)"

    if passed:
        if op in ("<", "<="):
            base["gap_display"] = f"Cumple con margen de {abs(diff):,.1f}{unit_suffix}{pct_str}"
        elif op in (">", ">="):
            base["gap_display"] = f"Supera meta por +{abs(diff):,.1f}{unit_suffix}{pct_str}"
        else:
            base["gap_display"] = "Exacto"
    else:
        if op in ("<", "<="):
            base["gap_display"] = f"Se pasa por +{abs(diff):,.1f}{unit_suffix}{pct_str}"
        elif op in (">", ">="):
            base["gap_display"] = f"Le falta +{abs(diff):,.1f}{unit_suffix}{pct_str}"
        else:
            base["gap_display"] = f"Diferencia de {diff:+,.1f}{unit_suffix}"

    labels = {
        "pe_ltm": "P/U LTM",
        "ev_ebitda_ltm": "EV/EBITDA LTM",
        "fcf_yield_ltm_pct": "FCF Yield LTM",
        "last_price": "Precio actual",
        "red_flags_alta": "Alertas forenses ALTA",
        "delta_ingresos_yoy": "Ingresos YoY",
        "delta_ebitda_yoy": "EBITDA YoY",
    }
    lbl = labels.get(key, key)
    base["explanation"] = f"{lbl}: {base['actual_display']} vs {base['target_display']} ({base['gap_display']})."
    return base


def _evaluate_quantitative_rule(
    rule: TradingRule,
    company: Company,
    metrics: Dict[str, Any],
) -> Optional[str]:
    """Return human-readable trigger reason (with exact gap) if rule is satisfied, else None."""
    detail = evaluate_rule_detail(rule, company, metrics)
    if detail["status"] == "CUMPLE":
        return detail["explanation"]
    return None


def evaluate_company_breakdown(
    company: Company,
    position: Optional[PortfolioPosition],
    report_data: Optional[Dict[str, Any]],
    active_rules: List[TradingRule],
) -> Dict[str, Any]:
    """Return full rule-by-rule breakdown + 4-price zone status for one company."""
    metrics = _extract_company_metrics(company, position, report_data)
    price_zone = evaluate_price_zone(
        metrics.get("last_price"),
        metrics.get("limit_buy_price"),
        metrics.get("target_buy_price"),
        metrics.get("target_sell_price"),
        metrics.get("limit_sell_price"),
    )

    applicable = [r for r in active_rules if not r.company_ticker or r.company_ticker == company.ticker]
    items: List[Dict[str, Any]] = [evaluate_rule_detail(r, company, metrics) for r in applicable]

    covered_keys = {r.metric_key for r in applicable if r.rule_mode == "CUANTITATIVA"}
    auto_price_checks = [
        ("limit_buy", "Límite Final Compra (Ganga)", "COMPRA", metrics.get("limit_buy_price")),
        ("target_buy", "Precio Objetivo Compra", "COMPRA", metrics.get("target_buy_price")),
        ("target_sell", "Precio Objetivo Venta", "VENTA", metrics.get("target_sell_price")),
        ("limit_sell", "Límite Final Venta (Techo)", "VENTA", metrics.get("limit_sell_price")),
    ]
    for pkey, plabel, paction, pval in auto_price_checks:
        if pval is not None and pval > 0 and pkey not in covered_keys:
            pseudo = TradingRule(
                id=0,
                name=plabel,
                action_type=paction,
                rule_mode="CUANTITATIVA",
                metric_key=pkey,
                operator="<=" if "buy" in pkey else ">=",
                threshold_value="0",
            )
            detail = evaluate_rule_detail(pseudo, company, metrics)
            detail["is_auto_price"] = True
            items.append(detail)

    evaluable = [it for it in items if it["status"] in ("CUMPLE", "NO_CUMPLE")]
    passed_list = [it for it in evaluable if it["status"] == "CUMPLE"]
    buy_hits = [it for it in passed_list if it["action_type"] == "COMPRA"]
    sell_hits = [it for it in passed_list if it["action_type"] == "VENTA"]

    return {
        "ticker": company.ticker,
        "name": company.name,
        "last_price": company.last_price,
        "price_zone": price_zone,
        "passed_count": len(passed_list),
        "evaluable_count": len(evaluable),
        "total_count": len(items),
        "buy_hits": len(buy_hits),
        "sell_hits": len(sell_hits),
        "score_pct": round((len(passed_list) / len(evaluable)) * 100) if evaluable else None,
        "rules": items,
    }


def evaluate_rules_breakdown(db: Session, ticker: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return rule-by-rule breakdown across portfolio/watchlist companies (or a single ticker)."""
    ensure_starter_rules(db)
    active_rules = db.query(TradingRule).filter(TradingRule.is_active.is_(True)).order_by(TradingRule.id.asc()).all()
    pos_map = {p.company_ticker: p for p in db.query(PortfolioPosition).all()}

    if ticker:
        companies = db.query(Company).filter(Company.ticker == ticker).all()
    else:
        analyzed_tickers = {r[0] for r in db.query(AnalysisReport.company_ticker).distinct().all()}
        target_tickers = list(set(pos_map.keys()) | analyzed_tickers)
        companies = (
            db.query(Company)
            .filter((Company.is_watchlist.is_(True)) | (Company.ticker.in_(target_tickers)))
            .order_by(Company.ticker.asc())
            .all()
        )

    out: List[Dict[str, Any]] = []
    for comp in companies:
        latest_rep = (
            db.query(AnalysisReport)
            .filter(AnalysisReport.company_ticker == comp.ticker)
            .order_by(AnalysisReport.period.desc())
            .first()
        )
        rep_data = parse_report_json(latest_rep)
        out.append(evaluate_company_breakdown(comp, pos_map.get(comp.ticker), rep_data, active_rules))

    out.sort(key=lambda x: (-(x["buy_hits"] + x["sell_hits"]), -x["passed_count"], x["ticker"]))
    return out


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

        # Auto-alert when stock price enters any of the investor's 4 configured price bands
        covered_keys = {r.metric_key for r in quant_rules}
        price_zone = evaluate_price_zone(
            metrics.get("last_price"),
            metrics.get("limit_buy_price"),
            metrics.get("target_buy_price"),
            metrics.get("target_sell_price"),
            metrics.get("limit_sell_price"),
        )
        zone_to_key = {
            "LIMITE_COMPRA": ("limit_buy", "COMPRA", "Límite Final de Compra (Ganga)"),
            "OBJETIVO_COMPRA": ("target_buy", "COMPRA", "Precio Objetivo de Compra"),
            "LIMITE_VENTA": ("limit_sell", "VENTA", "Límite Final de Venta (Techo)"),
            "OBJETIVO_VENTA": ("target_sell", "VENTA", "Precio Objetivo de Venta"),
        }
        if price_zone["zone"] in zone_to_key:
            zkey, zact, ztitle = zone_to_key[price_zone["zone"]]
            if zkey not in covered_keys:
                db.add(
                    RuleAlert(
                        rule_id=None,
                        company_ticker=comp.ticker,
                        action_type=zact,
                        title=f"[{zact}] {comp.ticker.replace('.SN','')} — {ztitle}",
                        reason=price_zone["summary"],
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
