"""
Zero-cost ($0/month) SMTP Email Notifier for TransAI.
Sends clean HTML forensic summaries + attaches official CMF PDFs (Análisis Razonado / Hechos Esenciales).
Works out of the box with Gmail App Passwords.
"""

from __future__ import annotations

import logging
import smtplib
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import settings
from backend.models import Company, Document

logger = logging.getLogger(__name__)

# Keep total attachments under 18 MB so Gmail never bounces the email
MAX_TOTAL_ATTACHMENT_BYTES = 18 * 1024 * 1024


def _verdict_badge_html(verdict: str) -> str:
    colors = {
        "POSITIVO": ("#059669", "#ecfdf5"),
        "ALERTA": ("#dc2626", "#fef2f2"),
        "MIXTO": ("#d97706", "#fffbeb"),
        "NEUTRO": ("#475569", "#f8fafc"),
    }
    fg, bg = colors.get(verdict, ("#475569", "#f8fafc"))
    return (
        f'<span style="display:inline-block;padding:4px 10px;border-radius:6px;'
        f'font-weight:700;font-size:13px;color:{fg};background:{bg};border:1px solid {fg};">'
        f"{verdict}</span>"
    )


def build_forensic_email_html(
    company: Company,
    period: str,
    report: Dict[str, Any],
    multiples: Dict[str, Optional[float]],
    attached_names: List[str],
    skipped_large_names: List[str],
) -> str:
    verdict = report.get("verdict", "NEUTRO")
    summary = report.get("executive_summary", "")

    strengths_li = "".join(
        f'<li style="margin-bottom:6px;">{s.get("text", "")} '
        f'<span style="color:#0284c7;font-size:12px;">({s.get("citation", {}).get("doc_type", "")} p. {s.get("citation", {}).get("page_number", "")})</span></li>'
        for s in report.get("strengths", [])
    )

    flags_li = "".join(
        f'<li style="margin-bottom:6px;"><strong>[{f.get("severity", "")}] {f.get("title", "")}:</strong> '
        f'{f.get("detail", "")} '
        f'<span style="color:#dc2626;font-size:12px;">({f.get("citation", {}).get("doc_type", "")} p. {f.get("citation", {}).get("page_number", "")})</span></li>'
        for f in report.get("red_flags", [])
    )

    metrics_rows = ""
    for m in report.get("metrics_table", []):
        qoq = f"{m['delta_qoq_pct']:+.1f}%" if m.get("delta_qoq_pct") is not None else "—"
        yoy = f"{m['delta_yoy_pct']:+.1f}%" if m.get("delta_yoy_pct") is not None else "—"
        cur = f"{m['current_quarter']:,.1f}" if m.get("current_quarter") is not None else "—"
        ltm = f"{m['ltm_value']:,.1f}" if m.get("ltm_value") is not None else "—"
        metrics_rows += f"""
        <tr>
          <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;font-weight:600;">{m.get('metric_name','')} ({m.get('unit','')})</td>
          <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;">{cur}</td>
          <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;">{qoq}</td>
          <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;">{yoy}</td>
          <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;">{ltm}</td>
          <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#334155;">{m.get('driver_explanation','')}</td>
        </tr>"""

    cq = report.get("cash_quality_audit", {})
    one_offs_li = "".join(
        f'<li style="margin-bottom:4px;"><strong>[{o.get("direction","")}]</strong> {o.get("description","")} '
        f'({o.get("amount","?")} {o.get("unit","")})</li>'
        for o in report.get("one_off_items", [])
    )

    forward_li = "".join(
        f'<li style="margin-bottom:4px;"><strong>{f.get("category","")}:</strong> {f.get("signal","")} ({f.get("horizon","")})</li>'
        for f in report.get("forward_signals", [])
    )

    pe = f"{multiples['pe_ltm']}x" if multiples.get("pe_ltm") else "N/D"
    ev = f"{multiples['ev_ebitda_ltm']}x" if multiples.get("ev_ebitda_ltm") else "N/D"
    price_str = f"${company.last_price:,.0f} CLP" if company.last_price else "N/D"

    att_note = ""
    if attached_names:
        att_note += f"<p style='font-size:12px;color:#334155;'><strong>PDFs oficiales adjuntos:</strong> {', '.join(attached_names)}</p>"
    if skipped_large_names:
        att_note += f"<p style='font-size:12px;color:#b45309;'><strong>Nota:</strong> No se adjuntaron por superar 18 MB (disponibles para descarga en la app): {', '.join(skipped_large_names)}</p>"

    return f"""
    <html>
      <body style="font-family:Arial,Helvetica,sans-serif;color:#0f172a;max-width:780px;margin:0 auto;padding:16px;background:#f8fafc;">
        <div style="background:#ffffff;border:1px solid #cbd5e1;border-radius:10px;padding:24px;">
          <div style="border-bottom:2px solid #0f172a;padding-bottom:12px;margin-bottom:16px;">
            <div style="font-size:12px;color:#64748b;text-transform:uppercase;letter-spacing:1px;">TransAI · Monitor Automático CMF Chile</div>
            <h2 style="margin:6px 0 8px 0;font-size:20px;">{company.name} ({company.ticker}) — {period}</h2>
            <div>
              {_verdict_badge_html(verdict)}
              <span style="margin-left:12px;font-size:13px;color:#334155;">
                Precio: <strong>{price_str}</strong> · P/U LTM: <strong>{pe}</strong> · EV/EBITDA LTM: <strong>{ev}</strong>
              </span>
            </div>
          </div>

          <p style="font-size:14px;line-height:1.55;background:#f1f5f9;padding:12px 14px;border-radius:8px;">
            {summary}
          </p>

          <h3 style="color:#059669;font-size:15px;margin-top:20px;">▲ Puntos Fuertes</h3>
          <ul style="font-size:13px;line-height:1.5;">{strengths_li or '<li>Sin puntos registrados.</li>'}</ul>

          <h3 style="color:#dc2626;font-size:15px;margin-top:18px;">⚠ Alertas Forenses / Posible Camuflaje</h3>
          <ul style="font-size:13px;line-height:1.5;">{flags_li or '<li>Sin alertas críticas detectadas.</li>'}</ul>

          <h3 style="color:#0f172a;font-size:15px;margin-top:20px;">Calidad de Caja ({cq.get('quality_rating','N/D')}) y Efectos No Recurrentes</h3>
          <p style="font-size:13px;line-height:1.5;color:#334155;">{cq.get('net_income_vs_fco_analysis','')}</p>
          {f'<ul style="font-size:13px;">{one_offs_li}</ul>' if one_offs_li else ''}

          <h3 style="color:#0f172a;font-size:15px;margin-top:20px;">Tabla Comparativa QoQ / YoY / LTM</h3>
          <table style="width:100%;border-collapse:collapse;font-size:12px;">
            <thead>
              <tr style="background:#f1f5f9;text-align:left;">
                <th style="padding:6px 8px;">Métrica</th>
                <th style="padding:6px 8px;text-align:right;">Trimestre</th>
                <th style="padding:6px 8px;text-align:right;">Δ QoQ</th>
                <th style="padding:6px 8px;text-align:right;">Δ YoY</th>
                <th style="padding:6px 8px;text-align:right;">LTM</th>
                <th style="padding:6px 8px;">Driver</th>
              </tr>
            </thead>
            <tbody>{metrics_rows}</tbody>
          </table>

          <h3 style="color:#0284c7;font-size:15px;margin-top:20px;">Señales Hacia Adelante (Próximos Trimestres)</h3>
          <ul style="font-size:13px;line-height:1.5;">{forward_li or '<li>Sin señales destacadas.</li>'}</ul>

          <hr style="border:none;border-top:1px solid #e2e8f0;margin:20px 0;" />
          {att_note}
          <p style="font-size:11px;color:#94a3b8;">Generado automáticamente por TransAI con Gemini 2.5 Flash sobre documentos oficiales de la CMF Chile.</p>
        </div>
      </body>
    </html>
    """


def send_analysis_email(
    company: Company,
    period: str,
    report: Dict[str, Any],
    multiples: Dict[str, Optional[float]],
    documents: List[Document],
    recipient_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Send HTML forensic email with attached CMF PDFs via SMTP."""
    to_email = (recipient_override or settings.notify_email_to).strip()
    if not settings.smtp_user.strip() or not settings.smtp_password.strip():
        raise ValueError(
            "Correo SMTP no configurado. Agrega SMTP_USER, SMTP_PASSWORD (App Password de Gmail) y NOTIFY_EMAIL_TO en tu archivo .env."
        )
    if not to_email:
        raise ValueError("Debes indicar un correo destinatario (NOTIFY_EMAIL_TO en .env o en el formulario).")

    # Prioritize attaching ANALISIS_RAZONADO and HECHO_ESENCIAL first, then EEFF if under size cap
    priority_order = {"ANALISIS_RAZONADO": 0, "HECHO_ESENCIAL": 1, "EEFF": 2}
    sorted_docs = sorted(documents, key=lambda d: priority_order.get(d.doc_type, 9))

    attached_files: List[tuple[str, bytes]] = []
    attached_names: List[str] = []
    skipped_large: List[str] = []
    total_bytes = 0

    for doc in sorted_docs:
        p = Path(doc.local_path)
        if not p.exists():
            continue
        size = p.stat().st_size
        nice_name = f"{company.ticker.replace('.SN','')}_{period}_{doc.doc_type}.pdf"
        if total_bytes + size <= MAX_TOTAL_ATTACHMENT_BYTES:
            attached_files.append((nice_name, p.read_bytes()))
            attached_names.append(nice_name)
            total_bytes += size
        else:
            skipped_large.append(f"{nice_name} ({round(size / 1e6, 1)} MB)")

    verdict = report.get("verdict", "NEUTRO")
    subject = f"[TransAI · {verdict}] {company.ticker.replace('.SN','')} {period} — Análisis CMF + PDFs"

    msg = MIMEMultipart("mixed")
    msg["From"] = settings.smtp_user.strip()
    msg["To"] = to_email
    msg["Subject"] = subject

    html_body = build_forensic_email_html(
        company=company,
        period=period,
        report=report,
        multiples=multiples,
        attached_names=attached_names,
        skipped_large_names=skipped_large,
    )
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    for fname, raw_bytes in attached_files:
        part = MIMEApplication(raw_bytes, _subtype="pdf")
        part.add_header("Content-Disposition", "attachment", filename=fname)
        msg.attach(part)

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as server:
        server.starttls()
        server.login(settings.smtp_user.strip(), settings.smtp_password.strip())
        server.sendmail(settings.smtp_user.strip(), [e.strip() for e in to_email.split(",") if e.strip()], msg.as_string())

    logger.info("Sent TransAI email to %s for %s %s (%d attachments).", to_email, company.ticker, period, len(attached_names))
    return {
        "sent_to": to_email,
        "subject": subject,
        "attachments": attached_names,
        "skipped_large": skipped_large,
    }


def send_rule_alerts_email(
    alerts: List[Dict[str, Any]],
    breakdowns: Optional[List[Dict[str, Any]]] = None,
    recipient_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Send a clean HTML email whenever personal Buy/Sell rules or 4-price zones trigger,
    including the exact rule-by-rule gap breakdown ("si cumple o no, y por cuánto").
    """
    to_email = (recipient_override or settings.notify_email_to).strip()
    if not settings.smtp_user.strip() or not settings.smtp_password.strip():
        raise ValueError("Correo SMTP no configurado en .env.")
    if not to_email:
        raise ValueError("Debes indicar un correo destinatario (NOTIFY_EMAIL_TO).")
    if not alerts:
        return {"sent": False, "reason": "Sin alertas activas para enviar."}

    alert_rows = ""
    for a in alerts:
        act = (a.get("action_type") or "ALERTA").upper()
        fg = "#059669" if act == "COMPRA" else ("#dc2626" if act == "VENTA" else "#d97706")
        bg = "#ecfdf5" if act == "COMPRA" else ("#fef2f2" if act == "VENTA" else "#fffbeb")
        alert_rows += f"""
        <tr>
          <td style="padding:8px;border-bottom:1px solid #e2e8f0;">
            <span style="display:inline-block;padding:2px 8px;border-radius:5px;font-weight:700;font-size:11px;color:{fg};background:{bg};border:1px solid {fg};">{act}</span>
          </td>
          <td style="padding:8px;border-bottom:1px solid #e2e8f0;font-weight:700;">{a.get('title','')}</td>
          <td style="padding:8px;border-bottom:1px solid #e2e8f0;color:#334155;font-size:13px;">{a.get('reason','')}</td>
        </tr>"""

    bd_sections = ""
    if breakdowns:
        alert_tickers = {a.get("ticker") for a in alerts}
        focused = [b for b in breakdowns if b.get("ticker") in alert_tickers] or breakdowns[:6]
        for b in focused:
            r_rows = ""
            for r in b.get("rules", []):
                st = r.get("status")
                icon = "✅" if st == "CUMPLE" else ("❌" if st == "NO_CUMPLE" else "•")
                color = "#059669" if st == "CUMPLE" else ("#dc2626" if st == "NO_CUMPLE" else "#64748b")
                r_rows += f"""
                <tr>
                  <td style="padding:5px 8px;border-bottom:1px solid #f1f5f9;font-size:12px;">{icon} <strong>{r.get('name','')}</strong></td>
                  <td style="padding:5px 8px;border-bottom:1px solid #f1f5f9;font-size:12px;text-align:right;">{r.get('actual_display','—')}</td>
                  <td style="padding:5px 8px;border-bottom:1px solid #f1f5f9;font-size:12px;text-align:right;">{r.get('target_display','—')}</td>
                  <td style="padding:5px 8px;border-bottom:1px solid #f1f5f9;font-size:12px;color:{color};font-weight:600;">{r.get('gap_display','')}</td>
                </tr>"""
            pz = b.get("price_zone") or {}
            bd_sections += f"""
            <div style="margin-top:16px;border:1px solid #e2e8f0;border-radius:8px;padding:12px;background:#ffffff;">
              <div style="font-weight:700;font-size:14px;margin-bottom:4px;">
                {b.get('name','')} ({b.get('ticker','').replace('.SN','')}) — {b.get('passed_count',0)}/{b.get('evaluable_count',0)} reglas cumplidas
              </div>
              <div style="font-size:12px;color:#475569;margin-bottom:8px;">{pz.get('label','')}: {pz.get('summary','')}</div>
              <table style="width:100%;border-collapse:collapse;">
                <thead>
                  <tr style="background:#f8fafc;text-align:left;font-size:11px;color:#64748b;">
                    <th style="padding:5px 8px;">Regla</th>
                    <th style="padding:5px 8px;text-align:right;">Actual</th>
                    <th style="padding:5px 8px;text-align:right;">Meta</th>
                    <th style="padding:5px 8px;">Por cuánto</th>
                  </tr>
                </thead>
                <tbody>{r_rows}</tbody>
              </table>
            </div>"""

    html_body = f"""
    <html>
      <body style="font-family:Arial,Helvetica,sans-serif;color:#0f172a;max-width:780px;margin:0 auto;padding:16px;background:#f8fafc;">
        <div style="background:#ffffff;border:1px solid #cbd5e1;border-radius:10px;padding:24px;">
          <div style="border-bottom:2px solid #b45309;padding-bottom:10px;margin-bottom:16px;">
            <div style="font-size:12px;color:#b45309;text-transform:uppercase;letter-spacing:1px;font-weight:700;">TransAI · Alertas de Precio y Reglas Personales</div>
            <h2 style="margin:6px 0 0 0;font-size:20px;">{len(alerts)} señal(es) activa(s) en tu Portafolio</h2>
          </div>

          <table style="width:100%;border-collapse:collapse;">
            <thead>
              <tr style="background:#f1f5f9;text-align:left;font-size:12px;">
                <th style="padding:8px;">Señal</th>
                <th style="padding:8px;">Acción / Regla</th>
                <th style="padding:8px;">Detalle exacto</th>
              </tr>
            </thead>
            <tbody>{alert_rows}</tbody>
          </table>

          {f'<h3 style="margin-top:22px;font-size:15px;">Desglose regla por regla (por cuánto cumple o falta)</h3>{bd_sections}' if bd_sections else ''}

          <hr style="border:none;border-top:1px solid #e2e8f0;margin:20px 0;" />
          <p style="font-size:11px;color:#94a3b8;">Enviado automáticamente por TransAI · Bolsa de Santiago.</p>
        </div>
      </body>
    </html>
    """

    subject = f"[TransAI · {len(alerts)} Alerta(s)] Precios Objetivo y Reglas de Portafolio"
    msg = MIMEMultipart("alternative")
    msg["From"] = settings.smtp_user.strip()
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as server:
        server.starttls()
        server.login(settings.smtp_user.strip(), settings.smtp_password.strip())
        server.sendmail(settings.smtp_user.strip(), [e.strip() for e in to_email.split(",") if e.strip()], msg.as_string())

    logger.info("Sent %d rule/price alerts email to %s.", len(alerts), to_email)
    return {"sent": True, "sent_to": to_email, "alert_count": len(alerts), "subject": subject}
