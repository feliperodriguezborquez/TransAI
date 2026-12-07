/**
 * TransAI v3.1 — Executive Financial Cockpit (Light & Dark Token Theme)
 * Modules: Mi Portafolio | Calendario | Mis Reglas | Análisis CMF | Correo y Cartolas
 */

pdfjsLib.GlobalWorkerOptions.workerSrc =
  "https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.worker.min.js";

const state = {
  activeSection: "portafolio",
  theme: localStorage.getItem("transai_theme") || "dark",
  ufValue: null,
  health: {},
  companies: [],
  portfolio: [],
  bucketFilter: "ALL",
  calendarEvents: [],
  calYear: new Date().getFullYear(),
  calMonth: new Date().getMonth(),
  calOnlyMine: false,
  calTypeFilter: "ALL", // ALL | RESULTADOS | DIVIDENDO | JUNTA | PUBLICADO
  rules: [],
  alerts: [],
  rulesBreakdown: [],
  expandedRuleCards: {},
  macroFull: null,
  macroPanelGroup: "chile",
  macroNewsGroup: "chile",
  transactions: [],
  inboxConfig: {},
  // CMF Explorer
  filterMode: "watchlist",
  searchQuery: "",
  currentTicker: null,
  currentPeriod: "auto",
  savedPeriods: [],
  candidatePeriods: [],
  currentPayload: null,
  currentEvents: [],
  activeDashTab: "resumen",
  // Slide-over PDF drawer
  pdfDrawerOpen: false,
  activeDoc: null,
  pdfInstance: null,
  pdfPageNum: 1,
  pdfScale: 1.05,
  pdfRendering: false,
  pendingPageNum: null,
  cashChart: null,
  appPassword: localStorage.getItem("transai_pw") || "",
};

// ==========================================
// THEME CONTROLLER (HYGIENIC CSS TOKENS)
// ==========================================
function applyTheme(theme) {
  state.theme = theme === "dark" ? "dark" : "light";
  if (state.theme === "dark") {
    document.documentElement.setAttribute("data-theme", "dark");
    document.getElementById("theme-icon").textContent = "☀️";
    document.getElementById("theme-label").textContent = "Claro";
  } else {
    document.documentElement.removeAttribute("data-theme");
    document.getElementById("theme-icon").textContent = "🌙";
    document.getElementById("theme-label").textContent = "Oscuro";
  }
  localStorage.setItem("transai_theme", state.theme);
  // Re-render Chart.js instances with active theme token colors if visible
  if (state.currentPayload?.analysis) {
    renderCashChart(state.currentPayload.analysis.cash_quality_audit?.historical_series || []);
  }
  if (typeof window.redrawAnalyticsCharts === "function") {
    window.redrawAnalyticsCharts();
  }
}

function getCssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

// ==========================================
// API & FORMATTING HELPERS
// ==========================================
async function apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.appPassword) headers["X-TransAI-Password"] = state.appPassword;
  const resp = await fetch(url, { ...options, headers, credentials: "same-origin" });
  if (resp.status === 401 && !url.includes("/api/auth/")) {
    showAuthGate();
    throw new Error("Sesión requerida.");
  }
  if (!resp.ok) {
    let detail = `Error HTTP ${resp.status}`;
    try {
      const j = await resp.json();
      if (j.detail) detail = j.detail;
    } catch (_) {}
    throw new Error(detail);
  }
  return resp.json();
}

function showAuthGate(passwordEnabled = false) {
  const ov = document.getElementById("auth-gate-overlay");
  if (!ov) return;
  ov.classList.remove("hidden");
  ov.classList.add("flex");
  document.getElementById("auth-pw-group").classList.toggle("hidden", !passwordEnabled);
}

function hideAuthGate() {
  const ov = document.getElementById("auth-gate-overlay");
  if (!ov) return;
  ov.classList.add("hidden");
  ov.classList.remove("flex");
}

function showToast(msg, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = `fixed bottom-5 right-5 text-sm font-semibold px-5 py-3 rounded-xl shadow-xl z-50 ${
    isError ? "pill-neg" : "btn-primary"
  }`;
  el.classList.remove("hidden");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.add("hidden"), 4500);
}

function setGlobalProgress(show, text = "") {
  document.getElementById("global-progress").classList.toggle("hidden", !show);
  if (text) document.getElementById("global-progress-text").textContent = text;
}

function esc(s) {
  if (s === null || s === undefined) return "";
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function fmtNum(val, dec = 0) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return Number(val).toLocaleString("es-CL", { minimumFractionDigits: dec, maximumFractionDigits: dec });
}

function fmtPct(val, invert = false) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return `<span class="txt-muted">—</span>`;
  const n = Number(val);
  const sign = n > 0 ? "+" : "";
  const good = invert ? n < 0 : n > 0;
  const cls = n === 0 ? "txt-muted" : good ? "txt-pos" : "txt-neg";
  return `<span class="font-num font-bold ${cls}">${sign}${n.toFixed(1)}%</span>`;
}

function docTypeLabel(dt) {
  if (dt === "EEFF") return "EE.FF.";
  if (dt === "ANALISIS_RAZONADO") return "Análisis Razonado";
  if (dt === "HECHO_ESENCIAL") return "Hecho Esencial";
  return dt || "PDF";
}

function renderCitationBadge(citation) {
  if (!citation || !citation.page_number) return "";
  const dt = citation.doc_type || "ANALISIS_RAZONADO";
  const page = Number(citation.page_number) || 1;
  const note = citation.note_or_section ? ` · ${esc(citation.note_or_section)}` : "";
  return `<button type="button" class="citation-badge" onclick="jumpToDocumentPage('${esc(dt)}', ${page})">
    📄 ${docTypeLabel(dt)}${note} · p. ${page}
  </button>`;
}

window.openModal = (id) => {
  const m = document.getElementById(id);
  m.classList.remove("hidden");
  m.classList.add("flex");
};
window.closeModal = (id) => {
  const m = document.getElementById(id);
  m.classList.add("hidden");
  m.classList.remove("flex");
};

// ==========================================
// MAIN NAVIGATION
// ==========================================
window.switchSection = function (sectionName) {
  state.activeSection = sectionName;
  document.querySelectorAll(".main-section").forEach((el) => {
    el.classList.toggle("hidden", el.id !== `sec-${sectionName}`);
  });
  document.querySelectorAll("#main-nav .nav-tab").forEach((btn) => {
    btn.classList.toggle("nav-tab-active", btn.dataset.section === sectionName);
  });

  if (sectionName === "portafolio") loadPortfolio();
  if (sectionName === "calendario") loadCalendar();
  if (sectionName === "reglas") loadRules();
  if (sectionName === "rubros" && typeof window.initRubrosSection === "function") window.initRubrosSection();
  if (sectionName === "correo") loadInboxAndTransactions();
};

window.openCompanyInCmf = async function (ticker) {
  switchSection("cmf");
  await selectCompany(ticker);
};

// ==========================================
// SECTION 1: MI PORTAFOLIO
// ==========================================
async function loadPortfolio() {
  try {
    const [port, rulesRes, calRes] = await Promise.all([
      apiFetch("/api/portfolio"),
      apiFetch("/api/rules"),
      apiFetch("/api/calendar"),
    ]);
    state.portfolio = port || [];
    state.rules = rulesRes.rules || [];
    state.alerts = rulesRes.alerts || [];
    state.calendarEvents = calRes || [];

    updateAlertsBadge();
    renderHomeAlertsBanner();
    renderPortfolioKPIs();
    renderPortfolioList();
    renderHomeUpcomingEvents();
  } catch (err) {
    showToast(`Error cargando portafolio: ${err.message}`, true);
  }
}

function updateAlertsBadge() {
  const badge = document.getElementById("nav-alerts-badge");
  badge.textContent = String(state.alerts.length);
  badge.classList.toggle("hidden", state.alerts.length === 0);
}

function renderHomeAlertsBanner() {
  const wrap = document.getElementById("home-alerts-banner");
  const list = document.getElementById("home-alerts-list");
  if (!state.alerts.length) {
    wrap.classList.add("hidden");
    return;
  }
  wrap.classList.remove("hidden");
  list.innerHTML = state.alerts
    .slice(0, 4)
    .map((a) => {
      const badgeCls = a.action_type === "COMPRA" ? "pill-pos" : a.action_type === "VENTA" ? "pill-neg" : "pill-warn";
      return `
      <div class="surface-card p-3.5 flex items-start justify-between gap-3">
        <div class="space-y-1">
          <div class="flex items-center gap-2">
            <span class="text-xs font-bold px-2 py-0.5 rounded-full ${badgeCls}">${esc(a.action_type)}</span>
            <span class="text-sm font-bold txt-primary">${esc(a.title)}</span>
          </div>
          <p class="text-xs txt-secondary">${esc(a.reason)}</p>
        </div>
        <button onclick="openCompanyInCmf('${esc(a.ticker)}')" class="shrink-0 text-xs font-bold txt-info hover:underline">Ver →</button>
      </div>`;
    })
    .join("");
}

function renderPortfolioKPIs() {
  const counts = { TENGO: 0, QUIERO_COMPRAR: 0, QUIERO_VENDER: 0, OBSERVANDO: 0 };
  let totalValue = 0;
  state.portfolio.forEach((p) => {
    if (counts[p.status] !== undefined) counts[p.status]++;
    if (p.status === "TENGO" && p.market_value) totalValue += p.market_value;
  });

  const ufStr =
    totalValue > 0 && state.ufValue
      ? ` · ${fmtNum(totalValue / state.ufValue, 1)} UF`
      : "";

  document.getElementById("portfolio-kpis").innerHTML = `
    <div class="kpi-card p-4 space-y-1.5">
      <div class="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider txt-muted">
        <span class="w-2 h-2 rounded-full" style="background:var(--pos-text)"></span>En Portafolio
      </div>
      <div class="text-2xl font-num font-bold txt-primary">${counts.TENGO} <span class="text-xs font-sans font-medium txt-muted">acciones</span></div>
      ${totalValue > 0 ? `<div class="text-xs font-num txt-secondary">$${fmtNum(totalValue)} CLP${ufStr}</div>` : `<div class="text-xs txt-muted">Agrega posiciones para valorizar</div>`}
    </div>
    <div class="kpi-card p-4 space-y-1.5">
      <div class="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider txt-muted">
        <span class="w-2 h-2 rounded-full" style="background:var(--info-text)"></span>Quiero Comprar
      </div>
      <div class="text-2xl font-num font-bold txt-primary">${counts.QUIERO_COMPRAR} <span class="text-xs font-sans font-medium txt-muted">candidatas</span></div>
      <div class="text-xs txt-muted">Seguimiento precio objetivo</div>
    </div>
    <div class="kpi-card p-4 space-y-1.5">
      <div class="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider txt-muted">
        <span class="w-2 h-2 rounded-full" style="background:var(--accent-gold)"></span>Quiero Vender
      </div>
      <div class="text-2xl font-num font-bold txt-primary">${counts.QUIERO_VENDER} <span class="text-xs font-sans font-medium txt-muted">en salida</span></div>
      <div class="text-xs txt-muted">Monitoreo punto de salida</div>
    </div>
    <div class="kpi-card p-4 space-y-1.5">
      <div class="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider txt-muted">
        <span class="w-2 h-2 rounded-full" style="background:${state.alerts.length ? "var(--neg-text)" : "var(--text-muted)"}"></span>Alertas Activas
      </div>
      <div class="text-2xl font-num font-bold ${state.alerts.length ? "txt-neg" : "txt-primary"}">${state.alerts.length} <span class="text-xs font-sans font-medium txt-muted">reglas</span></div>
      <div class="text-xs txt-muted">${state.alerts.length ? "Requieren tu revisión" : "Sin alertas pendientes"}</div>
    </div>`;
}

function statusPill(st) {
  const map = {
    TENGO: ["pill-pos", "En Portafolio"],
    QUIERO_COMPRAR: ["pill-info", "Quiero Comprar"],
    QUIERO_VENDER: ["pill-warn", "Quiero Vender"],
    OBSERVANDO: ["pill-neutral", "Observando"],
  };
  const [cls, lbl] = map[st] || ["pill-neutral", st];
  return `<span class="text-xs font-bold px-2.5 py-0.5 rounded-full ${cls}">${lbl}</span>`;
}

function renderPriceRuler(p) {
  const levels = [
    { key: "limit_buy", label: "Lím. Compra", val: p.limit_buy_price, color: "#10b981" },
    { key: "target_buy", label: "Obj. Compra", val: p.target_buy_price, color: "#34d399" },
    { key: "target_sell", label: "Obj. Venta", val: p.target_sell_price, color: "#f59e0b" },
    { key: "limit_sell", label: "Lím. Venta", val: p.limit_sell_price, color: "#ef4444" },
  ].filter((x) => x.val !== null && x.val !== undefined && Number(x.val) > 0);

  if (!levels.length || !p.last_price) {
    return `<div class="surface-subtle px-3.5 py-2.5 flex items-center justify-between text-xs">
      <span class="txt-muted">Sin precios objetivo/límite configurados para la regla visual.</span>
      <button onclick="openPositionModal('${esc(p.ticker)}')" class="txt-gold font-bold hover:underline">+ Definir precios</button>
    </div>`;
  }

  const allVals = [...levels.map((l) => Number(l.val)), Number(p.last_price)];
  const rawMin = Math.min(...allVals);
  const rawMax = Math.max(...allVals);
  const pad = Math.max((rawMax - rawMin) * 0.12, p.last_price * 0.04, 1);
  const minV = rawMin - pad;
  const maxV = rawMax + pad;
  const posPct = (v) => Math.max(2, Math.min(98, ((Number(v) - minV) / (maxV - minV)) * 100));

  const pz = p.price_zone || {};
  const zoneCls =
    pz.zone === "LIMITE_COMPRA" || pz.zone === "OBJETIVO_COMPRA"
      ? "pill-pos"
      : pz.zone === "LIMITE_VENTA" || pz.zone === "OBJETIVO_VENTA"
      ? "pill-warn"
      : "pill-neutral";

  const todayPos = posPct(p.last_price);
  const markersHtml = levels
    .map((l) => {
      const x = posPct(l.val);
      return `<div class="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 flex flex-col items-center" style="left:${x.toFixed(1)}%" title="${l.label}: $${fmtNum(l.val)}">
        <span class="w-2.5 h-2.5 rounded-full border-2 border-[var(--bg-surface)]" style="background:${l.color}"></span>
      </div>`;
    })
    .join("");

  const legendHtml = levels
    .map((l) => {
      const diffPct = ((Number(l.val) - Number(p.last_price)) / Number(p.last_price)) * 100;
      const reached =
        (l.key.includes("buy") && p.last_price <= l.val) || (l.key.includes("sell") && p.last_price >= l.val);
      return `<div class="flex flex-col">
        <span class="text-[10px] font-bold uppercase tracking-wide" style="color:${l.color}">${l.label}</span>
        <span class="font-num font-bold txt-primary text-xs">$${fmtNum(l.val)}
          <span class="text-[10px] font-semibold ${reached ? "txt-pos" : "txt-muted"}">${reached ? "✓" : `(${diffPct >= 0 ? "+" : ""}${diffPct.toFixed(1)}%)`}</span>
        </span>
      </div>`;
    })
    .join("");

  return `
  <div class="surface-subtle p-3.5 space-y-2.5">
    <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
      <div class="flex items-center gap-2">
        <span class="font-bold px-2.5 py-0.5 rounded-full ${zoneCls}">${esc(pz.label || "Rango")}</span>
        <span class="txt-secondary text-[11px]">${esc(pz.summary || "")}</span>
      </div>
      <span class="font-num font-extrabold txt-gold text-xs">HOY: $${fmtNum(p.last_price)}</span>
    </div>

    <div class="relative h-5 flex items-center">
      <div class="w-full h-2 rounded-full overflow-hidden flex" style="background:var(--border-strong);">
        <div class="h-full" style="width:30%;background:linear-gradient(90deg, rgba(16,185,129,0.55), rgba(52,211,153,0.22));"></div>
        <div class="h-full flex-1" style="background:rgba(148,163,184,0.12);"></div>
        <div class="h-full" style="width:30%;background:linear-gradient(90deg, rgba(245,158,11,0.25), rgba(239,68,68,0.55));"></div>
      </div>
      ${markersHtml}
      <div class="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 z-10" style="left:${todayPos.toFixed(1)}%" title="Precio hoy: $${fmtNum(p.last_price)}">
        <div class="w-4 h-4 rounded-full border-2 border-white shadow-md" style="background:var(--accent-gold-bright);"></div>
      </div>
    </div>

    <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-0.5">${legendHtml}</div>
  </div>`;
}

function renderRuleBreakdownTable(bd, compact = false) {
  if (!bd || !bd.rules || !bd.rules.length) {
    return `<p class="text-xs txt-muted">Sin reglas configuradas para evaluar.</p>`;
  }
  const rows = bd.rules
    .map((r) => {
      const badge =
        r.status === "CUMPLE"
          ? `<span class="text-[10px] font-extrabold px-2 py-0.5 rounded-full pill-pos">✓ CUMPLE</span>`
          : r.status === "NO_CUMPLE"
          ? `<span class="text-[10px] font-extrabold px-2 py-0.5 rounded-full pill-neg">✗ NO</span>`
          : r.status === "TEXTO_IA"
          ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full pill-info">IA</span>`
          : `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full pill-neutral">Sin dato</span>`;
      const gapCls = r.status === "CUMPLE" ? "txt-pos font-bold" : r.status === "NO_CUMPLE" ? "txt-secondary" : "txt-muted";
      return `
      <tr>
        <td class="${compact ? "py-1.5 px-2.5" : "py-2 px-3"}">
          <span class="text-xs font-semibold txt-primary">${esc(r.name)}</span>
          <span class="ml-1.5 text-[10px] font-bold txt-muted uppercase">${esc(r.action_type)}</span>
        </td>
        <td class="${compact ? "py-1.5 px-2" : "py-2 px-3"} text-right font-num text-xs txt-primary">${esc(r.actual_display)}</td>
        <td class="${compact ? "py-1.5 px-2" : "py-2 px-3"} text-right font-num text-xs txt-muted">${esc(r.target_display)}</td>
        <td class="${compact ? "py-1.5 px-2.5" : "py-2 px-3"} text-xs ${gapCls}">${esc(r.gap_display)}</td>
        <td class="${compact ? "py-1.5 px-2" : "py-2 px-3"} text-right">${badge}</td>
      </tr>`;
    })
    .join("");

  return `
  <div class="overflow-x-auto rounded-lg border border-token">
    <table class="fin-table w-full text-left">
      <thead class="text-[10px] uppercase">
        <tr>
          <th class="py-1.5 px-2.5">Regla</th>
          <th class="py-1.5 px-2 text-right">Actual</th>
          <th class="py-1.5 px-2 text-right">Meta</th>
          <th class="py-1.5 px-2.5">Por cuánto</th>
          <th class="py-1.5 px-2 text-right">Estado</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  </div>`;
}

window.toggleCardRules = function (ticker) {
  state.expandedRuleCards[ticker] = !state.expandedRuleCards[ticker];
  renderPortfolioList();
};

function renderPortfolioList() {
  const el = document.getElementById("portfolio-cards");
  const filtered = state.portfolio.filter((p) => state.bucketFilter === "ALL" || p.status === state.bucketFilter);

  if (!filtered.length) {
    el.innerHTML = `
      <div class="surface-card p-9 text-center space-y-3">
        <div class="w-12 h-12 rounded-2xl pill-gold mx-auto flex items-center justify-center">
          <svg class="w-6 h-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 7V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v2"/></svg>
        </div>
        <h3 class="text-base font-bold txt-primary">Todavía no has clasificado acciones en este filtro</h3>
        <p class="text-sm txt-secondary max-w-md mx-auto">
          Haz clic en <strong>+ Agregar Acción</strong> para marcar las empresas que ya tienes en portafolio, sus precios objetivo/límite de compra y venta, y ver la regla visual en vivo.
        </p>
        <button onclick="openPositionModal()" class="btn-primary px-5 py-2.5 text-sm">+ Agregar mi primera acción</button>
      </div>`;
    return;
  }

  el.innerHTML = filtered
    .map((p) => {
      const verdictPill = p.latest_verdict
        ? `<span class="text-xs font-bold px-2 py-0.5 rounded-full pill-neutral">CMF: ${esc(p.latest_verdict)} (${esc(p.latest_period)})</span>`
        : "";
      const bd = p.rules_breakdown || {};
      const hasHit = (bd.buy_hits || 0) + (bd.sell_hits || 0) > 0;
      const isExpanded =
        state.expandedRuleCards[p.ticker] !== undefined ? state.expandedRuleCards[p.ticker] : hasHit;

      const rulePillCls = bd.buy_hits > 0 ? "pill-pos" : bd.sell_hits > 0 ? "pill-warn" : "pill-neutral";
      const ruleSummaryLabel =
        bd.evaluable_count > 0
          ? `⚖ ${bd.passed_count}/${bd.evaluable_count} reglas`
          : `⚖ Ver reglas`;

      return `
      <div class="surface-card p-5 space-y-3.5">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="space-y-1">
            <div class="flex flex-wrap items-center gap-2">
              <span class="text-base font-extrabold txt-primary">${esc(p.name)}</span>
              <span class="text-xs font-num font-bold txt-muted">${esc(p.ticker.replace(".SN", ""))}</span>
              ${statusPill(p.status)}
              ${verdictPill}
            </div>
            ${p.notes ? `<p class="text-sm txt-secondary italic">"${esc(p.notes)}"</p>` : ""}
          </div>

          <div class="text-right">
            <div class="text-lg font-num font-extrabold txt-primary">${p.last_price ? `$${fmtNum(p.last_price)}` : "—"} <span class="text-xs font-sans font-normal txt-muted">CLP</span></div>
            <div class="text-xs">${fmtPct(p.price_change_1d_pct)} <span class="txt-muted">hoy</span></div>
          </div>
        </div>

        <!-- 4-Price Visual Ruler -->
        ${renderPriceRuler(p)}

        <!-- Compact Position + Multiples Bar -->
        <div class="flex flex-wrap items-center justify-between gap-3 text-xs px-1">
          <div class="flex flex-wrap items-center gap-4">
            <span>
              <span class="txt-muted font-semibold">Posición:</span>
              <strong class="font-num txt-primary ml-1">${p.shares ? `${fmtNum(p.shares)} acc.` : "—"} ${p.avg_buy_price ? `@ $${fmtNum(p.avg_buy_price)}` : ""}</strong>
              ${p.pnl_pct !== null ? `<span class="ml-1">${fmtPct(p.pnl_pct)}</span>` : ""}
            </span>
            <span>
              <span class="txt-muted font-semibold">Múltiplos LTM:</span>
              <strong class="font-num txt-info ml-1">P/U ${p.pe_ltm ? `${p.pe_ltm}x` : "—"} · EV/EB ${p.ev_ebitda_ltm ? `${p.ev_ebitda_ltm}x` : "—"}</strong>
            </span>
          </div>

          <button type="button" onclick="toggleCardRules('${esc(p.ticker)}')" class="text-xs font-bold px-2.5 py-1 rounded-full ${rulePillCls} hover:brightness-110 transition">
            ${ruleSummaryLabel} ${isExpanded ? "▴" : "▾"}
          </button>
        </div>

        ${isExpanded ? `<div class="pt-1">${renderRuleBreakdownTable(bd, true)}</div>` : ""}

        <div class="flex flex-wrap items-center justify-end gap-2 pt-1 border-t border-token">
          <button onclick="openPositionModal('${esc(p.ticker)}')" class="btn-secondary px-3.5 py-1.5 text-xs">Editar Precios</button>
          <button onclick="removePosition('${esc(p.ticker)}')" class="pill-neg px-3 py-1.5 rounded-[10px] text-xs font-bold">Quitar</button>
          <button onclick="openCompanyInCmf('${esc(p.ticker)}')" class="btn-primary px-4 py-1.5 text-xs">Ver Análisis CMF →</button>
        </div>
      </div>`;
    })
    .join("");
}

async function loadFullMacroPanel() {
  try {
    state.macroFull = await apiFetch("/api/market/macro-full");
    renderHomeMacroGrid();
    renderHomeMacroNews();
  } catch (_) {
    const g = document.getElementById("home-macro-grid");
    if (g) g.innerHTML = `<div class="col-span-2 text-xs txt-muted py-2">No se pudo cargar el panel macro ahora.</div>`;
  }
}

function renderHomeMacroGrid() {
  const el = document.getElementById("home-macro-grid");
  if (!el || !state.macroFull) return;
  const grp = state.macroPanelGroup;
  const items =
    grp === "chile"
      ? state.macroFull.chile || []
      : grp === "world"
      ? state.macroFull.world_and_spain || []
      : state.macroFull.commodities || [];

  if (!items.length) {
    el.innerHTML = `<div class="col-span-2 text-xs txt-muted py-2">Sin datos disponibles.</div>`;
    return;
  }

  el.innerHTML = items
    .map((it) => {
      const valStr =
        it.unit === "CLP"
          ? `$${fmtNum(it.value, it.decimals)}`
          : it.unit === "%"
          ? `${fmtNum(it.value, it.decimals)}%`
          : it.unit.startsWith("US")
          ? `US$${fmtNum(it.value, it.decimals)}`
          : fmtNum(it.value, it.decimals);
      const chg =
        it.change_pct !== null && it.change_pct !== undefined
          ? `<span class="text-[11px] font-num font-bold ${it.change_pct >= 0 ? "txt-pos" : "txt-neg"}">${it.change_pct >= 0 ? "▲" : "▼"}${Math.abs(it.change_pct).toFixed(2)}%</span>`
          : `<span class="text-[10px] txt-muted">${esc(it.date || "BCCh")}</span>`;
      return `
      <div class="surface-subtle p-2.5 space-y-0.5" title="${esc(it.note || "")}">
        <div class="flex items-center justify-between gap-1">
          <span class="text-[10px] font-bold uppercase txt-muted truncate">${esc(it.label)}</span>
          ${chg}
        </div>
        <div class="font-num font-extrabold text-sm txt-primary">${valStr} <span class="text-[10px] font-sans font-normal txt-muted">${it.unit !== "CLP" && it.unit !== "%" && !it.unit.startsWith("US") ? esc(it.unit) : ""}</span></div>
      </div>`;
    })
    .join("");
}

function renderHomeMacroNews() {
  const el = document.getElementById("home-macro-news");
  if (!el || !state.macroFull?.news) return;
  const list =
    state.macroNewsGroup === "chile"
      ? state.macroFull.news.chile || []
      : state.macroFull.news.spain_and_world || [];

  if (!list.length) {
    el.innerHTML = `<div class="text-xs txt-muted py-2">Sin titulares cargados en este momento.</div>`;
    return;
  }

  el.innerHTML = list
    .slice(0, 6)
    .map(
      (n) => `
      <a href="${esc(n.link)}" target="_blank" rel="noopener" class="block surface-subtle p-2.5 hover:brightness-105 transition space-y-1">
        <div class="flex items-center justify-between gap-2 text-[10px]">
          <span class="font-bold txt-gold uppercase truncate">${esc(n.source || "Prensa")}</span>
          <span class="font-num txt-muted shrink-0">${esc(n.published_at || "")}</span>
        </div>
        <div class="text-xs font-semibold txt-primary leading-snug line-clamp-2">${esc(n.title)}</div>
      </a>`
    )
    .join("");
}

function renderHomeUpcomingEvents() {
  const el = document.getElementById("home-upcoming-events");
  const today = new Date().toISOString().slice(0, 10);
  const upcoming = state.calendarEvents.filter((e) => e.event_date >= today).slice(0, 6);

  if (!upcoming.length) {
    el.innerHTML = `<p class="text-xs txt-muted py-3">Sin fechas próximas cargadas. Haz clic en <strong>Actualizar fechas</strong> abajo.</p>`;
    return;
  }

  el.innerHTML = upcoming
    .map((e) => {
      const vis = calEventVisual(e);
      return `
      <div class="surface-subtle p-3 flex items-center justify-between gap-2 cursor-pointer hover:brightness-95 transition" onclick="openCompanyInCmf('${esc(e.ticker)}')">
        <div class="min-w-0">
          <div class="text-xs font-bold txt-primary">${esc(e.ticker.replace(".SN", ""))} <span class="font-normal txt-muted">${esc(e.period || "")}</span></div>
          <div class="text-[11px] txt-muted truncate">${esc(e.company_name)}</div>
        </div>
        <div class="text-right shrink-0">
          <div class="text-xs font-num font-bold txt-primary">${esc(e.event_date)}</div>
          <span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full ${vis.pillCls}">${vis.icon} ${esc(vis.label)}</span>
        </div>
      </div>`;
    })
    .join("");
}

window.openPositionModal = function (ticker = null) {
  const existing = ticker ? state.portfolio.find((p) => p.ticker === ticker) : null;
  document.getElementById("pos-ticker").value = ticker || state.companies[0]?.ticker || "";
  document.getElementById("pos-status").value = existing?.status || "TENGO";
  document.getElementById("pos-shares").value = existing?.shares ?? "";
  document.getElementById("pos-avg").value = existing?.avg_buy_price ?? "";
  document.getElementById("pos-lbuy").value = existing?.limit_buy_price ?? "";
  document.getElementById("pos-tbuy").value = existing?.target_buy_price ?? "";
  document.getElementById("pos-tsell").value = existing?.target_sell_price ?? "";
  document.getElementById("pos-lsell").value = existing?.limit_sell_price ?? "";
  document.getElementById("pos-notes").value = existing?.notes || "";
  openModal("position-modal");
};

window.removePosition = async function (ticker) {
  if (!confirm(`¿Quitar ${ticker.replace(".SN", "")} de Mi Portafolio?`)) return;
  await apiFetch(`/api/portfolio/position/${encodeURIComponent(ticker)}`, { method: "DELETE" });
  showToast("Acción quitada de Mi Portafolio.");
  loadPortfolio();
};

// ==========================================
// SECTION 2: CALENDARIO
// ==========================================
async function loadCalendar() {
  try {
    state.calendarEvents = await apiFetch(`/api/calendar?only_mine=${state.calOnlyMine}`);
    const today = new Date().toISOString().slice(0, 10);
    const hasInCurrentMonth = state.calendarEvents.some((e) => {
      const [y, m] = e.event_date.split("-").map(Number);
      return y === state.calYear && m - 1 === state.calMonth;
    });
    if (!hasInCurrentMonth && !window._calUserNavigated) {
      const nextEv = state.calendarEvents.find((e) => e.event_date >= today) || state.calendarEvents[0];
      if (nextEv) {
        const [y, m] = nextEv.event_date.split("-").map(Number);
        state.calYear = y;
        state.calMonth = m - 1;
      }
    }
    renderCalendarGrid();
    renderCalendarAgenda();
  } catch (err) {
    showToast(`Error cargando calendario: ${err.message}`, true);
  }
}

window.syncCalendarFromUI = async function () {
  setGlobalProgress(true, "Consultando fechas de entrega de resultados y dividendos del IPSA...");
  try {
    const res = await apiFetch("/api/calendar/sync", { method: "POST" });
    showToast(`Calendario actualizado: ${res.new_events_added} fechas nuevas encontradas.`);
    window._calUserNavigated = false;
    await loadCalendar();
    if (state.activeSection === "portafolio") await loadPortfolio();
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setGlobalProgress(false);
  }
};

function calEventVisual(e) {
  if (e.event_type === "DIVIDENDO") {
    return {
      chipCls: "cal-chip-dividendo",
      pillCls: "pill-warn",
      shortTag: "Div",
      label: "Dividendo",
      icon: `<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3"><circle cx="12" cy="12" r="9"/><path d="M14.5 9.5c0-1.1-1.1-2-2.5-2s-2.5.9-2.5 2 1.1 2 2.5 2 2.5.9 2.5 2-1.1 2-2.5 2-2.5-.9-2.5-2M12 6v1.5M12 16.5V18"/></svg>`,
    };
  }
  if (e.event_type === "JUNTA") {
    return {
      chipCls: "cal-chip-junta",
      pillCls: "pill-purple",
      shortTag: "Junta",
      label: "Junta Acc.",
      icon: `<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3"><path d="M3 21h18M5 21V7l7-4 7 4v14M9 21v-6h6v6"/></svg>`,
    };
  }
  if (e.status === "PUBLICADO") {
    return {
      chipCls: "cal-chip-publicado",
      pillCls: "pill-pos",
      shortTag: e.period ? e.period.slice(-2) : "CMF",
      label: "Publicado CMF",
      icon: `<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="M20 6 9 17l-5-5"/></svg>`,
    };
  }
  return {
    chipCls: "cal-chip-resultados",
    pillCls: "pill-info",
    shortTag: e.period ? e.period.slice(-2) : "Res",
    label: "Resultados",
    icon: `<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3"><path d="M3 3v18h18"/><path d="M7 16v-4M12 16V8M17 16v-6"/></svg>`,
  };
}

function getFilteredCalendarEvents() {
  return state.calendarEvents.filter((e) => {
    if (state.calTypeFilter === "ALL") return true;
    if (state.calTypeFilter === "PUBLICADO") return e.status === "PUBLICADO";
    return e.event_type === state.calTypeFilter;
  });
}

function updateCalendarTypeCounts() {
  const evs = state.calendarEvents;
  const setTxt = (id, n) => { const el = document.getElementById(id); if (el) el.textContent = `(${n})`; };
  setTxt("cal-cnt-all", evs.length);
  setTxt("cal-cnt-res", evs.filter((e) => e.event_type === "RESULTADOS").length);
  setTxt("cal-cnt-div", evs.filter((e) => e.event_type === "DIVIDENDO").length);
  setTxt("cal-cnt-jun", evs.filter((e) => e.event_type === "JUNTA").length);
  setTxt("cal-cnt-pub", evs.filter((e) => e.status === "PUBLICADO").length);
}

function renderCalendarGrid() {
  updateCalendarTypeCounts();
  const monthNames = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
  ];
  document.getElementById("cal-month-title").textContent = `${monthNames[state.calMonth]} ${state.calYear}`;

  const firstDay = new Date(state.calYear, state.calMonth, 1);
  const startDow = (firstDay.getDay() + 6) % 7;
  const daysInMonth = new Date(state.calYear, state.calMonth + 1, 0).getDate();
  const todayStr = new Date().toISOString().slice(0, 10);

  const visibleEvents = getFilteredCalendarEvents();
  const byDate = {};
  visibleEvents.forEach((ev) => (byDate[ev.event_date] = byDate[ev.event_date] || []).push(ev));

  let cellsHtml = "";
  const totalCells = Math.ceil((startDow + daysInMonth) / 7) * 7;

  for (let i = 0; i < totalCells; i++) {
    const dayNum = i - startDow + 1;
    if (dayNum < 1 || dayNum > daysInMonth) {
      cellsHtml += `<div class="cal-day-cell cal-day-other"></div>`;
      continue;
    }
    const mm = String(state.calMonth + 1).padStart(2, "0");
    const dd = String(dayNum).padStart(2, "0");
    const dateKey = `${state.calYear}-${mm}-${dd}`;
    const isToday = dateKey === todayStr;
    const evs = byDate[dateKey] || [];

    const pills = evs
      .map((e) => {
        const vis = calEventVisual(e);
        const star = e.is_mine ? "★" : "";
        return `<button onclick="openCompanyInCmf('${esc(e.ticker)}')" class="cal-chip ${vis.chipCls}" title="${esc(vis.label)} · ${esc(e.company_name)} (${esc(e.notes || '')})">
          ${vis.icon}
          <span class="truncate flex-1">${star}${esc(e.ticker.replace(".SN", ""))}</span>
          <span class="opacity-80 text-[10px] font-num shrink-0">${esc(vis.shortTag)}</span>
        </button>`;
      })
      .join("");

    cellsHtml += `
      <div class="cal-day-cell ${isToday ? "cal-day-today" : ""}">
        <div class="flex items-center justify-between mb-1.5">
          <span class="text-xs font-num ${isToday ? "cal-today-num" : "font-semibold txt-muted"}">${dayNum}</span>
          ${evs.length > 0 ? `<span class="text-[10px] font-num txt-muted">${evs.length}</span>` : ""}
        </div>
        <div class="space-y-1">${pills}</div>
      </div>`;
  }
  document.getElementById("cal-grid").innerHTML = cellsHtml;
}

function renderCalendarAgenda() {
  const el = document.getElementById("cal-agenda-list");
  const visibleEvents = getFilteredCalendarEvents();
  if (!visibleEvents.length) {
    el.innerHTML = `<p class="text-sm txt-muted py-4 text-center">No hay eventos para este filtro. Cambia a <strong>Todos</strong> o presiona <strong>↻ Actualizar Fechas</strong>.</p>`;
    return;
  }

  const shortMonths = ["ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"];
  el.innerHTML = visibleEvents
    .map((e) => {
      const vis = calEventVisual(e);
      const parts = (e.event_date || "2026-01-01").split("-");
      const mLbl = shortMonths[(parseInt(parts[1], 10) || 1) - 1] || "MES";
      const dLbl = parts[2] || "01";
      const yLbl = parts[0] || "";

      return `
      <div class="py-3.5 flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-3.5">
          <!-- Visual desk-calendar date tile -->
          <div class="w-14 rounded-xl surface-subtle text-center py-1.5 shrink-0">
            <div class="text-[10px] font-extrabold tracking-wider txt-gold">${mLbl}</div>
            <div class="text-lg font-num font-extrabold txt-primary leading-tight">${dLbl}</div>
            <div class="text-[9px] font-num txt-muted">${yLbl}</div>
          </div>
          <div>
            <div class="flex flex-wrap items-center gap-2">
              <span class="inline-flex items-center gap-1.5 text-xs font-bold px-2.5 py-0.5 rounded-full ${vis.pillCls}">
                ${vis.icon} ${esc(vis.label)}${e.period ? ` · ${esc(e.period)}` : ""}
              </span>
              <span class="text-sm font-bold txt-primary">
                ${e.is_mine ? "★ " : ""}${esc(e.company_name)}
              </span>
              <span class="text-xs font-num txt-muted">(${esc(e.ticker.replace(".SN", ""))})</span>
            </div>
            <div class="text-xs txt-muted mt-1">${esc(e.notes || e.event_type)}</div>
          </div>
        </div>
        <div class="flex items-center gap-2">
          <button onclick="openCompanyInCmf('${esc(e.ticker)}')" class="btn-secondary px-3 py-1.5 text-xs">Ver CMF →</button>
          ${e.source === "MANUAL" ? `<button onclick="deleteCalEvent(${e.id})" class="text-xs txt-neg font-bold px-2">Eliminar</button>` : ""}
        </div>
      </div>`;
    })
    .join("");
}

window.openCalEventModal = function () {
  document.getElementById("ce-date").value = new Date().toISOString().slice(0, 10);
  openModal("cal-modal");
};

window.deleteCalEvent = async function (id) {
  await apiFetch(`/api/calendar/event/${id}`, { method: "DELETE" });
  showToast("Fecha eliminada.");
  loadCalendar();
};

// ==========================================
// SECTION 3: MIS REGLAS
// ==========================================
async function loadRules() {
  try {
    const [res, bdRes] = await Promise.all([apiFetch("/api/rules"), apiFetch("/api/rules/breakdown")]);
    state.rules = res.rules || [];
    state.alerts = res.alerts || [];
    state.rulesBreakdown = bdRes || [];
    updateAlertsBadge();
    renderRulesAlerts();
    renderRulesBreakdownMatrix();
    renderRulesList();
  } catch (err) {
    showToast(`Error cargando reglas: ${err.message}`, true);
  }
}

window.sendRuleAlertsEmailFromUI = async function () {
  setGlobalProgress(true, "Evaluando precios y enviando alertas por correo...");
  try {
    const res = await apiFetch("/api/rules/send-alerts-email", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    if (res.sent) {
      showToast(`Correo enviado a ${res.sent_to} con ${res.alert_count} alerta(s) y su desglose.`);
    } else {
      showToast(res.message || "Sin alertas activas para enviar hoy.");
    }
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setGlobalProgress(false);
  }
};

function renderRulesBreakdownMatrix() {
  const el = document.getElementById("rules-breakdown-container");
  if (!el) return;
  if (!state.rulesBreakdown.length) {
    el.innerHTML = `<p class="text-sm txt-muted">Agrega acciones a tu Portafolio o márcalas con ★ para ver el desglose regla por regla.</p>`;
    return;
  }
  el.innerHTML = state.rulesBreakdown
    .map((b) => {
      const pz = b.price_zone || {};
      const badgeCls = b.buy_hits > 0 ? "pill-pos" : b.sell_hits > 0 ? "pill-warn" : "pill-neutral";
      return `
      <div class="surface-subtle p-4 space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-2">
            <span class="text-sm font-extrabold txt-primary">${esc(b.name)}</span>
            <span class="text-xs font-num txt-muted">(${esc(b.ticker.replace(".SN", ""))})</span>
            ${b.last_price ? `<span class="text-xs font-num font-bold txt-gold">$${fmtNum(b.last_price)}</span>` : ""}
            <span class="text-[11px] font-bold px-2.5 py-0.5 rounded-full ${badgeCls}">${b.passed_count}/${b.evaluable_count} cumplidas</span>
            ${pz.label && pz.zone !== "SIN_PRECIOS" ? `<span class="text-[11px] txt-secondary">${esc(pz.label)}</span>` : ""}
          </div>
          <button onclick="openCompanyInCmf('${esc(b.ticker)}')" class="text-xs font-bold txt-info hover:underline">Ver Análisis →</button>
        </div>
        ${renderRuleBreakdownTable(b, false)}
      </div>`;
    })
    .join("");
}

window.runRulesEval = async function () {
  setGlobalProgress(true, "Evaluando todas tus empresas contra tus reglas numéricas y pautas personales...");
  try {
    const res = await apiFetch("/api/rules/evaluate", { method: "POST" });
    showToast(`Evaluación lista: ${res.evaluated_companies} empresas revisadas, ${res.alerts_created} alertas activas.`);
    await loadRules();
    if (state.activeSection === "portafolio") await loadPortfolio();
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setGlobalProgress(false);
  }
};

function renderRulesAlerts() {
  const el = document.getElementById("rules-alerts-container");
  if (!state.alerts.length) {
    el.innerHTML = `<p class="text-sm txt-muted">No hay alertas activas en este momento. Haz clic en <strong>⚡ Evaluar todas mis empresas ahora</strong> para revisar tus reglas.</p>`;
    return;
  }
  el.innerHTML = state.alerts
    .map((a) => {
      const style = a.action_type === "COMPRA" ? "pill-pos" : a.action_type === "VENTA" ? "pill-neg" : "pill-warn";
      return `
      <div class="p-4 rounded-xl flex flex-wrap items-center justify-between gap-3 ${style}">
        <div class="space-y-1">
          <div class="text-sm font-extrabold">${esc(a.title)}</div>
          <p class="text-sm opacity-90">${esc(a.reason)}</p>
        </div>
        <div class="flex items-center gap-2">
          <button onclick="openCompanyInCmf('${esc(a.ticker)}')" class="btn-secondary px-3.5 py-1.5 text-xs">Ver Análisis CMF</button>
          <button onclick="dismissAlert(${a.id})" class="btn-secondary px-3 py-1.5 text-xs opacity-80">Descartar</button>
        </div>
      </div>`;
    })
    .join("");
}

function renderRulesList() {
  const el = document.getElementById("rules-list-container");
  if (!state.rules.length) {
    el.innerHTML = `<p class="text-sm txt-muted py-3">Aún no tienes reglas creadas.</p>`;
    return;
  }
  el.innerHTML = state.rules
    .map((r) => {
      const actCls = r.action_type === "COMPRA" ? "pill-pos" : r.action_type === "VENTA" ? "pill-neg" : "pill-warn";
      const summary =
        r.rule_mode === "CUANTITATIVA"
          ? `Regla numérica: ${esc(r.metric_key)} ${esc(r.operator)} ${esc(r.threshold_value)}`
          : `Pauta en texto (IA): "${esc((r.rule_text || "").slice(0, 180))}${(r.rule_text || "").length > 180 ? "..." : ""}"`;

      return `
      <div class="py-3.5 flex flex-wrap items-center justify-between gap-3 ${r.is_active ? "" : "opacity-50"}">
        <div class="space-y-1 max-w-2xl">
          <div class="flex flex-wrap items-center gap-2">
            <span class="text-xs font-bold px-2.5 py-0.5 rounded-full ${actCls}">${esc(r.action_type)}</span>
            <span class="text-sm font-bold txt-primary">${esc(r.name)}</span>
            <span class="text-xs txt-muted">(${r.company_ticker ? esc(r.company_ticker.replace(".SN", "")) : "Todas mis empresas"})</span>
          </div>
          <p class="text-xs txt-secondary">${summary}</p>
        </div>
        <div class="flex items-center gap-2">
          <button onclick="toggleRule(${r.id})" class="btn-secondary px-3 py-1.5 text-xs">${r.is_active ? "Pausar" : "Activar"}</button>
          <button onclick="deleteRule(${r.id})" class="pill-neg px-3 py-1.5 rounded-[10px] text-xs font-bold">Eliminar</button>
        </div>
      </div>`;
    })
    .join("");
}

window.toggleRule = async (id) => { await apiFetch(`/api/rules/${id}/toggle`, { method: "POST" }); loadRules(); };
window.deleteRule = async (id) => { await apiFetch(`/api/rules/${id}`, { method: "DELETE" }); showToast("Regla eliminada."); loadRules(); };
window.dismissAlert = async (id) => { await apiFetch(`/api/alerts/${id}/dismiss`, { method: "POST" }); loadRules(); };

// ==========================================
// SECTION 4: ANÁLISIS CMF
// ==========================================
function renderCompanySidebar() {
  const container = document.getElementById("company-list");
  const q = state.searchQuery.trim().toLowerCase();
  const filtered = state.companies.filter((c) => {
    if (state.filterMode === "watchlist" && !c.is_watchlist) return false;
    if (state.filterMode === "IPSA" && c.index_group !== "IPSA") return false;
    // "IGPA" includes all IPSA + IGPA Chilean stocks (IGPA is the broad Santiago index)
    if (q && !`${c.ticker} ${c.name} ${c.sector}`.toLowerCase().includes(q)) return false;
    return true;
  });

  // Update live counts on filter buttons
  const watchCount = state.companies.filter((c) => c.is_watchlist).length;
  const ipsaCount = state.companies.filter((c) => c.index_group === "IPSA").length;
  const igpaCount = state.companies.length;
  const elW = document.getElementById("flt-watchlist");
  const elI = document.getElementById("flt-ipsa");
  const elG = document.getElementById("flt-igpa");
  if (elW) elW.textContent = `★ (${watchCount})`;
  if (elI) elI.textContent = `IPSA (${ipsaCount})`;
  if (elG) elG.textContent = `IGPA (${igpaCount})`;

  if (!filtered.length) {
    container.innerHTML = `<div class="p-4 text-sm txt-muted text-center">Sin coincidencias. Cambia a "IGPA (${igpaCount})".</div>`;
    return;
  }

  container.innerHTML = filtered
    .map((c) => {
      const active = c.ticker === state.currentTicker ? "company-row-active" : "";
      const starCls = c.is_watchlist ? "txt-gold" : "txt-muted opacity-40 hover:opacity-100";
      const vBadge = c.latest_verdict
        ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full ${
            c.latest_verdict === "POSITIVO" ? "pill-pos" : c.latest_verdict === "ALERTA" ? "pill-neg" : "pill-warn"
          }">${esc(c.latest_verdict)}</span>`
        : "";
      return `
      <div class="company-row px-4 py-3 flex items-center justify-between gap-2 cursor-pointer ${active}" onclick="selectCompany('${esc(c.ticker)}')">
        <div class="min-w-0 flex-1">
          <div class="flex items-center gap-1.5">
            <span class="text-sm font-num font-extrabold txt-primary">${esc(c.ticker.replace(".SN", ""))}</span>
            <span class="text-[10px] font-bold px-1.5 py-0.5 rounded pill-neutral">${esc(c.index_group)}</span>
            ${vBadge}
          </div>
          <div class="text-xs txt-secondary truncate">${esc(c.name)}</div>
          <div class="text-[11px] txt-muted">${c.latest_period ? `Último: ${esc(c.latest_period)}` : esc(c.sector)}</div>
        </div>
        <button type="button" onclick="event.stopPropagation(); toggleWatchlist('${esc(c.ticker)}')" class="text-xl px-1 ${starCls}" title="Seguir empresa">
          ${c.is_watchlist ? "★" : "☆"}
        </button>
      </div>`;
    })
    .join("");
}

window.toggleWatchlist = async function (ticker) {
  const res = await apiFetch(`/api/companies/${encodeURIComponent(ticker)}/watchlist`, { method: "POST" });
  const comp = state.companies.find((c) => c.ticker === ticker);
  if (comp) comp.is_watchlist = res.is_watchlist;
  renderCompanySidebar();
  showToast(res.is_watchlist ? "Agregada a tus seguidas (★)." : "Quitada de tus seguidas.");
};

window.selectCompany = async function (ticker, preferredPeriod = null) {
  state.currentTicker = ticker;
  document.getElementById("up-ticker").value = ticker;
  const xlBtn = document.getElementById("btn-export-excel");
  if (xlBtn) xlBtn.href = `/api/companies/${encodeURIComponent(ticker)}/export-excel`;
  if (typeof window.resetAnalyticsForCompany === "function") window.resetAnalyticsForCompany(ticker);
  renderCompanySidebar();

  const comp = state.companies.find((c) => c.ticker === ticker);
  if (comp) {
    document.getElementById("hdr-name").textContent = comp.name;
    document.getElementById("hdr-ticker").textContent = comp.ticker;
    document.getElementById("hdr-index").textContent = comp.index_group;
    document.getElementById("hdr-meta").textContent = `RUT ${comp.rut} · ${comp.sector} · Reporta en ${comp.currency}`;
    document.getElementById("empty-bank-note").classList.toggle("hidden", comp.cmf_entity_type !== "BANCO");
    renderMarketStrip(comp, null);
  }

  const [periodsRes, eventsRes] = await Promise.all([
    apiFetch(`/api/companies/${encodeURIComponent(ticker)}/periods`),
    apiFetch(`/api/companies/${encodeURIComponent(ticker)}/events`),
  ]);

  state.savedPeriods = periodsRes.periods || [];
  state.candidatePeriods = periodsRes.candidate_periods || state.candidatePeriods;
  state.currentEvents = eventsRes || [];

  const pSelect = document.getElementById("period-select");
  const allPeriods = Array.from(new Set([...state.savedPeriods, ...state.candidatePeriods])).sort().reverse();
  pSelect.innerHTML =
    `<option value="auto">Último publicado en CMF (Auto)</option>` +
    allPeriods.map((p) => `<option value="${esc(p)}">${esc(p)}${state.savedPeriods.includes(p) ? " ✓ descargado" : ""}</option>`).join("");

  if (preferredPeriod && allPeriods.includes(preferredPeriod)) {
    pSelect.value = preferredPeriod;
    await loadAnalysis(ticker, preferredPeriod);
  } else if (state.savedPeriods.length > 0) {
    pSelect.value = state.savedPeriods[0];
    await loadAnalysis(ticker, state.savedPeriods[0]);
  } else {
    pSelect.value = "auto";
    state.currentPeriod = "auto";
    state.currentPayload = null;
    renderCmfEmpty(comp, false);
    switchDashTab(state.activeDashTab);
  }
};

async function loadAnalysis(ticker, period) {
  if (!period || period === "auto") return;
  state.currentPeriod = period;
  const payload = await apiFetch(`/api/companies/${encodeURIComponent(ticker)}/analysis/${encodeURIComponent(period)}`);
  state.currentPayload = payload;
  renderMarketStrip(payload.company, payload.multiples_ltm);
  renderDownloadBar(payload.documents || []);

  const hasDocs = (payload.documents || []).length > 0;
  document.getElementById("btn-rerun-ai").classList.toggle("hidden", !hasDocs);
  document.getElementById("btn-toggle-pdf").classList.toggle("hidden", !hasDocs);
  document.getElementById("btn-send-email").classList.toggle("hidden", !payload.analysis);

  const xlBtn = document.getElementById("btn-export-excel");
  if (xlBtn) {
    xlBtn.href = `/api/companies/${encodeURIComponent(ticker)}/export-excel?period=${encodeURIComponent(period)}`;
  }

  const expLink = document.getElementById("btn-export-html");
  if (payload.analysis) {
    expLink.href = `/api/companies/${encodeURIComponent(ticker)}/export-html/${encodeURIComponent(period)}`;
    expLink.classList.remove("hidden");
  } else {
    expLink.classList.add("hidden");
  }

  if (!payload.analysis) {
    renderCmfEmpty(payload.company, hasDocs);
    switchDashTab(state.activeDashTab);
    return;
  }

  document.getElementById("dash-empty").classList.add("hidden");
  renderTabResumen(payload.analysis);
  switchDashTab(state.activeDashTab);
}

function renderCmfEmpty(comp, hasDocs) {
  document.getElementById("empty-title").textContent = hasDocs
    ? `PDFs descargados para ${comp?.name || ""}`
    : `Consultar resultados de ${comp?.name || ""} en la CMF`;
  document.getElementById("empty-desc").innerHTML = hasDocs
    ? "Ya descargamos los PDFs oficiales arriba. Haz clic en <strong>↻ Re-analizar con IA</strong> para generar el informe."
    : "Haz clic abajo para descargar directo desde <strong>cmfchile.cl</strong> los Estados Financieros, el Análisis Razonado y los Hechos Esenciales recientes, y generar el resumen forense automático.";
  document.getElementById("dash-empty").classList.remove("hidden");
  document.getElementById("tab-resumen")?.classList.add("hidden");
  if (!hasDocs) {
    document.getElementById("pdf-downloads-bar").classList.add("hidden");
    document.getElementById("btn-send-email").classList.add("hidden");
    document.getElementById("btn-export-html").classList.add("hidden");
    document.getElementById("btn-toggle-pdf").classList.add("hidden");
    document.getElementById("btn-rerun-ai").classList.add("hidden");
  }
}

function renderDownloadBar(docs) {
  const bar = document.getElementById("pdf-downloads-bar");
  const links = document.getElementById("pdf-download-links");
  if (!docs.length) {
    bar.classList.add("hidden");
    bar.classList.remove("flex");
    return;
  }
  links.innerHTML = docs
    .map(
      (d) => `<a href="${esc(d.download_url)}" class="btn-soft inline-flex items-center gap-1.5 px-3 py-1.5 text-xs">
        ⬇ ${docTypeLabel(d.doc_type)}${d.page_count ? ` (${d.page_count} pág.)` : ""}
      </a>`
    )
    .join("");
  bar.classList.remove("hidden");
  bar.classList.add("flex");
}

function renderMarketStrip(company, multiples) {
  document.getElementById("m-price").textContent = company?.last_price ? `$${fmtNum(company.last_price)}` : "--";
  document.getElementById("m-change").innerHTML =
    company?.price_change_1d_pct !== null && company?.price_change_1d_pct !== undefined ? fmtPct(company.price_change_1d_pct) : "";
  document.getElementById("m-pe").textContent = multiples?.pe_ltm ? `${multiples.pe_ltm}x` : "--";
  document.getElementById("m-evebitda").textContent = multiples?.ev_ebitda_ltm ? `${multiples.ev_ebitda_ltm}x` : "--";
  document.getElementById("m-fcf").textContent =
    multiples?.fcf_yield_ltm_pct !== null && multiples?.fcf_yield_ltm_pct !== undefined ? `${multiples.fcf_yield_ltm_pct}%` : "--";
}

window.runCmfFetch = async function (runAi = true) {
  if (!state.currentTicker) return;
  const period = document.getElementById("period-select").value || "auto";
  setGlobalProgress(
    true,
    runAi
      ? "Descargando PDFs oficiales desde cmfchile.cl y ejecutando análisis forense con IA (20–50 seg)..."
      : "Descargando PDFs oficiales desde cmfchile.cl..."
  );
  try {
    const res = await apiFetch(`/api/companies/${encodeURIComponent(state.currentTicker)}/fetch-and-analyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ period, run_ai: runAi, send_email: false }),
    });
    if (res.analysis_status === "error") {
      showToast(`PDFs descargados, pero IA reportó error: ${res.analysis_error}`, true);
    } else {
      showToast(`Listo (${res.resolved_period || period}): PDFs oficiales actualizados${res.verdict ? ` · Veredicto: ${res.verdict}` : ""}.`);
    }
    await loadCompaniesOnly();
    if (res.resolved_period) await selectCompany(state.currentTicker, res.resolved_period);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setGlobalProgress(false);
  }
};

function renderCashChart(series) {
  const canvas = document.getElementById("cash-quality-chart");
  if (!canvas) return;
  if (state.cashChart) state.cashChart.destroy();
  const isDark = state.theme === "dark";
  const textColor = getCssVar("--chart-text") || (isDark ? "#b6c3d6" : "#475569");
  const gridColor = getCssVar("--chart-grid") || "rgba(148,163,184,0.2)";

  state.cashChart = new Chart(canvas.getContext("2d"), {
    type: "bar",
    data: {
      labels: series.map((s) => s.period),
      datasets: [
        { label: "Utilidad Neta", data: series.map((s) => s.net_income), backgroundColor: isDark ? "#60a5fa" : "#14304d", borderRadius: 6 },
        { label: "Flujo Operacional (FCO)", data: series.map((s) => s.operating_cash_flow), backgroundColor: isDark ? "#34d399" : "#116b41", borderRadius: 6 },
        { label: "Flujo de Caja Libre (FCF)", data: series.map((s) => s.free_cash_flow), backgroundColor: isDark ? "#e2b85e" : "#c89226", borderRadius: 6 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: textColor, font: { size: 13, weight: "600" } } } },
      scales: {
        x: { ticks: { color: textColor }, grid: { color: gridColor } },
        y: { ticks: { color: textColor }, grid: { color: gridColor } },
      },
    },
  });
}

window.saveQuarterNote = async function () {
  if (!state.currentTicker || !state.currentPeriod || state.currentPeriod === "auto") return;
  const showed = document.getElementById("note-showed")?.value || "";
  const hid = document.getElementById("note-hid")?.value || "";
  try {
    const res = await apiFetch(
      `/api/companies/${encodeURIComponent(state.currentTicker)}/notes/${encodeURIComponent(state.currentPeriod)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ what_they_showed: showed, what_they_hid: hid }),
      }
    );
    if (state.currentPayload) state.currentPayload.quarter_note = res;
    const st = document.getElementById("note-saved-badge");
    if (st) st.textContent = "✓ Guardado";
    showToast("Notas del trimestre guardadas.");
  } catch (err) {
    showToast(err.message, true);
  }
};

window.draftQuarterNoteAi = async function () {
  if (!state.currentTicker || !state.currentPeriod || state.currentPeriod === "auto") return;
  const elS = document.getElementById("note-showed");
  const elH = document.getElementById("note-hid");
  if ((elS?.value.trim() || elH?.value.trim()) && !confirm("Ya tienes texto escrito. ¿Quieres agregar las sugerencias de la IA debajo de tus notas?")) {
    return;
  }
  const btn = document.getElementById("btn-note-ai-draft");
  if (btn) { btn.disabled = true; btn.textContent = "Generando sugerencias..."; }
  try {
    const res = await apiFetch(
      `/api/companies/${encodeURIComponent(state.currentTicker)}/notes/${encodeURIComponent(state.currentPeriod)}/ai-draft`,
      { method: "POST" }
    );
    if (elS) elS.value = elS.value.trim() ? `${elS.value.trim()}\n\n[Sugerencia IA]\n${res.what_they_showed}` : res.what_they_showed;
    if (elH) elH.value = elH.value.trim() ? `${elH.value.trim()}\n\n[Sugerencia IA]\n${res.what_they_hid}` : res.what_they_hid;
    showToast("Borrador sugerido cargado. Edítalo a tu gusto y presiona Guardar.");
  } catch (err) {
    showToast(err.message, true);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "✦ Sugerir borrador IA"; }
  }
};

function renderCompanyDriversBlock(drivers) {
  if (!drivers || !drivers.length) return "";
  const cards = drivers
    .map((d) => {
      const valStr =
        d.unit === "CLP"
          ? `$${fmtNum(d.value, d.decimals)}`
          : d.unit === "%"
          ? `${fmtNum(d.value, d.decimals)}%`
          : d.unit.startsWith("US")
          ? `US$${fmtNum(d.value, d.decimals)}`
          : fmtNum(d.value, d.decimals);
      const chg =
        d.change_pct !== null && d.change_pct !== undefined
          ? `<span class="text-xs font-num font-bold ${d.change_pct >= 0 ? "txt-pos" : "txt-neg"}">${d.change_pct >= 0 ? "▲" : "▼"}${Math.abs(d.change_pct).toFixed(2)}%</span>`
          : "";
      return `
      <div class="surface-subtle p-3 space-y-1">
        <div class="flex items-center justify-between gap-1">
          <span class="text-[11px] font-bold uppercase txt-gold">${esc(d.label)}</span>
          ${chg}
        </div>
        <div class="text-sm font-num font-extrabold txt-primary">${valStr}</div>
        <p class="text-[11px] txt-muted leading-snug">${esc(d.why || d.note || "")}</p>
      </div>`;
    })
    .join("");
  return `
  <div class="surface-card p-5 space-y-3">
    <div>
      <span class="text-[10px] font-bold uppercase tracking-widest txt-gold">Variables que mueven esta empresa</span>
      <h3 class="text-base font-bold txt-primary">Drivers Macro y Commodities del Rubro</h3>
    </div>
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">${cards}</div>
  </div>`;
}

function renderTabResumen(report) {
  const el = document.getElementById("tab-resumen");
  const vCls =
    report.verdict === "POSITIVO" ? "pill-pos" : report.verdict === "ALERTA" ? "pill-neg" : report.verdict === "MIXTO" ? "pill-warn" : "pill-neutral";

  const driversHtml = renderCompanyDriversBlock(state.currentPayload?.macro_drivers || []);
  const note = state.currentPayload?.quarter_note || { what_they_showed: "", what_they_hid: "" };

  const strengths = (report.strengths || [])
    .map(
      (s) => `<li class="p-4 rounded-xl pill-pos space-y-2">
        <p class="text-sm txt-primary">${esc(s.text)}</p>
        <div>${renderCitationBadge(s.citation)}</div>
      </li>`
    )
    .join("");

  const flags = (report.red_flags || [])
    .map(
      (f) => `<li class="p-4 rounded-xl pill-neg space-y-2">
        <div class="flex items-center justify-between gap-2">
          <span class="text-sm font-bold txt-neg">${esc(f.title)}</span>
          <span class="text-xs font-bold px-2 py-0.5 rounded-full pill-neg">${esc(f.severity)}</span>
        </div>
        <p class="text-sm txt-primary">${esc(f.detail)}</p>
        <div>${renderCitationBadge(f.citation)}</div>
      </li>`
    )
    .join("");

  const rows = (report.metrics_table || [])
    .map((m) => {
      const isDebt = m.metric_name.toLowerCase().includes("deuda");
      return `
      <tr>
        <td class="py-3 px-4 font-bold txt-primary">${esc(m.metric_name)} <span class="block text-xs font-normal txt-muted">${esc(m.unit)}</span></td>
        <td class="py-3 px-4 text-right font-num font-semibold txt-primary">${fmtNum(m.current_quarter, 1)}</td>
        <td class="py-3 px-4 text-right">${fmtPct(m.delta_qoq_pct, isDebt)}</td>
        <td class="py-3 px-4 text-right">${fmtPct(m.delta_yoy_pct, isDebt)}</td>
        <td class="py-3 px-4 text-right font-num font-bold txt-info">${fmtNum(m.ltm_value, 1)}</td>
        <td class="py-3 px-4 text-sm txt-secondary min-w-[240px]">
          <div class="mb-1.5">${esc(m.driver_explanation)}</div>
          ${renderCitationBadge(m.citation)}
        </td>
      </tr>`;
    })
    .join("");

  const cq = report.cash_quality_audit || {};
  const oneOffs = (report.one_off_items || [])
    .map(
      (o) => `<div class="surface-subtle p-3.5 space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-sm font-bold txt-primary">${esc(o.description)}</span>
          <span class="text-xs font-bold px-2.5 py-0.5 rounded-full pill-warn">${esc(o.direction.replace(/_/g, " "))}</span>
        </div>
        <div class="flex items-center justify-between">
          <span class="text-sm font-num font-bold txt-info">${o.amount !== null ? `${fmtNum(o.amount, 1)} ${esc(o.unit)}` : "No desglosado"}</span>
          ${renderCitationBadge(o.citation)}
        </div>
      </div>`
    )
    .join("");

  const narrative = (report.narrative_consistency || [])
    .map(
      (n) => `<div class="surface-subtle p-3.5 space-y-2.5">
        <div class="flex items-center justify-between">
          <span class="text-xs font-bold px-2.5 py-1 rounded-full pill-info">${esc(n.status.replace(/_/g, " "))}</span>
          ${renderCitationBadge(n.citation)}
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3 text-sm">
          <div class="surface-card p-3"><strong class="block text-xs txt-muted uppercase mb-1">Qué dice la gerencia</strong><span class="txt-primary">${esc(n.management_claim)}</span></div>
          <div class="surface-card p-3"><strong class="block text-xs txt-info uppercase mb-1">Qué muestran las Notas / Flujos</strong><span class="txt-primary">${esc(n.accounting_reality)}</span></div>
        </div>
      </div>`
    )
    .join("");

  const forward = (report.forward_signals || [])
    .map(
      (f) => `<div class="surface-subtle p-3.5 space-y-1.5">
        <div class="flex items-center justify-between">
          <span class="text-xs font-extrabold uppercase txt-gold">${esc(f.category.replace(/_/g, " "))}</span>
          <span class="text-xs font-bold txt-muted">${esc(f.horizon)} · ${esc(f.impact)}</span>
        </div>
        <p class="text-sm txt-primary">${esc(f.signal)}</p>
        <div>${renderCitationBadge(f.citation)}</div>
      </div>`
    )
    .join("");

  el.innerHTML = `
    ${driversHtml}

    <div class="rounded-2xl p-5 ${vCls} space-y-2">
      <div class="flex items-center justify-between">
        <span class="text-sm font-extrabold uppercase tracking-wide">Veredicto Ejecutivo: ${esc(report.verdict)}</span>
        <span class="text-xs font-semibold opacity-80">Moneda: ${esc(report.reporting_currency)}</span>
      </div>
      <p class="text-[15px] leading-relaxed txt-primary">${esc(report.executive_summary)}</p>
    </div>

    <!-- PERSONAL READING NOTEBOOK: QUÉ QUISIERON MOSTRAR VS QUÉ ESCONDIERON -->
    <div class="surface-card p-5 space-y-3.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <span class="text-[10px] font-bold uppercase tracking-widest txt-gold">Cuaderno Personal · ${esc(state.currentPeriod)}</span>
          <h3 class="text-base font-bold txt-primary">Mi Lectura del Balance: ¿Qué quisieron mostrar vs. Qué escondieron?</h3>
        </div>
        <div class="flex items-center gap-2">
          <span id="note-saved-badge" class="text-xs font-bold txt-pos">${note.updated_at ? "✓ Guardado" : ""}</span>
          <button id="btn-note-ai-draft" type="button" onclick="draftQuarterNoteAi()" class="btn-secondary px-3 py-1.5 text-xs">✦ Sugerir borrador IA</button>
          <button type="button" onclick="saveQuarterNote()" class="btn-primary px-4 py-1.5 text-xs">💾 Guardar mis notas</button>
        </div>
      </div>
      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <label class="block text-xs font-bold uppercase txt-pos mb-1.5">Qué quisieron mostrar (titular / discurso)</label>
          <textarea id="note-showed" rows="4" placeholder="Anota qué cifras o logros quiso destacar la gerencia este trimestre..." class="input-field w-full p-3 text-sm">${esc(note.what_they_showed || "")}</textarea>
        </div>
        <div>
          <label class="block text-xs font-bold uppercase txt-neg mb-1.5">Qué intentaron esconder / letra chica</label>
          <textarea id="note-hid" rows="4" placeholder="Anota qué quedó escondido en notas, caja, deuda o efectos no recurrentes..." class="input-field w-full p-3 text-sm">${esc(note.what_they_hid || "")}</textarea>
        </div>
      </div>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <div class="surface-card p-5 space-y-3">
        <h3 class="text-sm font-extrabold uppercase txt-pos">▲ Puntos Fuertes</h3>
        <ul class="space-y-2.5">${strengths || '<li class="text-sm txt-muted">Sin datos.</li>'}</ul>
      </div>
      <div class="surface-card p-5 space-y-3">
        <h3 class="text-sm font-extrabold uppercase txt-neg">⚠ Alertas Forenses</h3>
        <ul class="space-y-2.5">${flags || '<li class="text-sm txt-muted">Sin alertas críticas.</li>'}</ul>
      </div>
    </div>

    <!-- Comparativa QoQ / YoY / LTM -->
    <div class="surface-card overflow-hidden">
      <div class="px-5 py-4 border-b border-token surface-subtle rounded-none border-x-0 border-t-0">
        <h3 class="text-base font-bold txt-primary">Tabla Comparativa Trimestral (QoQ), Anual (YoY) y 12 Meses (LTM)</h3>
      </div>
      <div class="overflow-x-auto">
        <table class="fin-table w-full text-sm text-left">
          <thead class="text-xs uppercase">
            <tr>
              <th class="py-3 px-4">Métrica</th>
              <th class="py-3 px-4 text-right">Trimestre</th>
              <th class="py-3 px-4 text-right">Δ QoQ</th>
              <th class="py-3 px-4 text-right">Δ YoY</th>
              <th class="py-3 px-4 text-right">LTM (12M)</th>
              <th class="py-3 px-4">Qué explica la variación</th>
            </tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>

    <!-- Cash Quality Chart + Forensic Audit -->
    <div class="surface-card p-5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-base font-bold txt-primary">Utilidad Contable vs. Caja Real (FCO y FCF)</h3>
          <p class="text-xs txt-muted">Calidad de caja: <strong>${esc(cq.quality_rating || "N/A")}</strong> · Unidad: ${esc(cq.unit || report.reporting_currency)}</p>
        </div>
        ${renderCitationBadge(cq.citation)}
      </div>
      ${cq.net_income_vs_fco_analysis ? `<p class="text-sm txt-secondary leading-relaxed">${esc(cq.net_income_vs_fco_analysis)}</p>` : ""}
      <div class="h-64"><canvas id="cash-quality-chart"></canvas></div>
    </div>

    <details class="surface-card p-5 space-y-4">
      <summary class="cursor-pointer text-sm font-extrabold txt-gold select-none">
        🔍 Ver Auditoría Forense Completa (No Recurrentes, Discurso vs. Realidad y Señales Futuras)
      </summary>
      <div class="space-y-4 pt-3">
        <div class="space-y-2.5"><h4 class="text-sm font-bold txt-primary">Efectos No Recurrentes Aislados (One-Offs)</h4>${oneOffs || '<p class="text-sm txt-muted">Sin efectos no recurrentes relevantes.</p>'}</div>
        <div class="space-y-2.5"><h4 class="text-sm font-bold txt-primary">Consistencia Narrativa (Discurso vs. Realidad)</h4>${narrative || '<p class="text-sm txt-muted">Sin discrepancias relevantes.</p>'}</div>
        <div class="space-y-2.5"><h4 class="text-sm font-bold txt-primary">Qué Mirar Hacia Adelante (Deuda &lt;12m, CapEx, Covenants)</h4>${forward || '<p class="text-sm txt-muted">Sin señales extraídas.</p>'}</div>
      </div>
    </details>`;

  renderCashChart(report.cash_quality_audit?.historical_series || []);
}

function switchDashTab(tab) {
  const validTabs = ["resumen", "fundamental", "hype", "grafico", "chat"];
  if (!validTabs.includes(tab)) tab = "resumen";
  state.activeDashTab = tab;
  document.querySelectorAll("#dash-tabs .sub-tab").forEach((b) => b.classList.toggle("sub-tab-active", b.dataset.tab === tab));
  const hasAnalysis = Boolean(state.currentPayload?.analysis);
  const alwaysAvailable = ["fundamental", "hype", "grafico", "chat"];

  validTabs.forEach((t) => {
    const pane = document.getElementById(`tab-${t}`);
    if (!pane) return;
    if (alwaysAvailable.includes(t)) {
      pane.classList.toggle("hidden", tab !== t);
    } else {
      pane.classList.toggle("hidden", !hasAnalysis || tab !== t);
    }
  });
  document.getElementById("dash-empty").classList.toggle("hidden", hasAnalysis || alwaysAvailable.includes(tab));

  if (["fundamental", "hype", "grafico", "chat"].includes(tab) && typeof window.loadAnalyticsTab === "function") {
    window.loadAnalyticsTab(tab);
  }
}

// ==========================================
// PDF DRAWER
// ==========================================
window.openPdfDrawer = function (skipAutoLoad = false) {
  state.pdfDrawerOpen = true;
  document.getElementById("pdf-drawer").classList.remove("hidden");
  if (!skipAutoLoad && !state.activeDoc && state.currentPayload?.documents?.length) {
    const docs = state.currentPayload.documents;
    loadPdfDocument(docs.find((d) => d.doc_type === "ANALISIS_RAZONADO") || docs[0], 1);
  }
};
window.closePdfDrawer = function () {
  state.pdfDrawerOpen = false;
  document.getElementById("pdf-drawer").classList.add("hidden");
};

async function loadPdfDocument(docObj, targetPage = 1) {
  if (!docObj) return;
  state.activeDoc = docObj;
  document.getElementById("pdf-drawer-download").href = docObj.download_url;
  try {
    const pdfUrl = state.appPassword ? `${docObj.pdf_url}?pw=${encodeURIComponent(state.appPassword)}` : docObj.pdf_url;
    state.pdfInstance = await pdfjsLib.getDocument(pdfUrl).promise;
    document.getElementById("pdf-page-count").textContent = String(state.pdfInstance.numPages);
    await renderPdfPage(Math.max(1, Math.min(targetPage, state.pdfInstance.numPages)));
  } catch (err) {
    showToast(`Error abriendo PDF: ${err.message}`, true);
  }
}

async function renderPdfPage(num) {
  if (!state.pdfInstance) return;
  if (state.pdfRendering) { state.pendingPageNum = num; return; }
  state.pdfRendering = true;
  try {
    const page = await state.pdfInstance.getPage(num);
    const viewport = page.getViewport({ scale: state.pdfScale });
    const canvas = document.getElementById("pdf-canvas");
    canvas.height = viewport.height;
    canvas.width = viewport.width;
    await page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
    state.pdfPageNum = num;
    document.getElementById("pdf-page-input").value = String(num);
    document.getElementById("pdf-zoom-label").textContent = `${Math.round(state.pdfScale * 100)}%`;
  } finally {
    state.pdfRendering = false;
    if (state.pendingPageNum !== null) {
      const n = state.pendingPageNum;
      state.pendingPageNum = null;
      renderPdfPage(n);
    }
  }
}

window.jumpToDocumentPage = async function (docType, pageNumber) {
  const docs = state.currentPayload?.documents || [];
  const targetDoc = docs.find((d) => d.doc_type === docType) || docs[0];
  if (!targetDoc) return;
  openPdfDrawer(true);
  const pageInt = Math.max(1, parseInt(pageNumber, 10) || 1);
  if (!state.activeDoc || state.activeDoc.id !== targetDoc.id) {
    await loadPdfDocument(targetDoc, pageInt);
  } else if (state.pdfInstance) {
    await renderPdfPage(Math.min(pageInt, state.pdfInstance.numPages));
  }
  const bar = document.getElementById("pdf-jump-bar");
  bar.textContent = `→ Saltó a ${docTypeLabel(targetDoc.doc_type)} · Página ${pageInt}`;
  bar.classList.remove("hidden");
  const canvas = document.getElementById("pdf-canvas");
  canvas.classList.remove("pdf-flash");
  void canvas.offsetWidth;
  canvas.classList.add("pdf-flash");
};

// ==========================================
// SECTION 5: CORREO & CARTOLAS
// ==========================================
async function loadInboxAndTransactions() {
  try {
    const [cfg, txs] = await Promise.all([apiFetch("/api/inbox/config"), apiFetch("/api/transactions")]);
    state.inboxConfig = cfg;
    state.transactions = txs || [];

    const badge = document.getElementById("imap-status-badge");
    if (cfg.imap_configured) {
      badge.className = "text-xs font-bold px-2.5 py-1 rounded-full pill-pos";
      badge.textContent = `✓ Conectado (${cfg.imap_user})`;
      document.getElementById("imap-setup-guide").classList.add("hidden");
    } else {
      badge.className = "text-xs font-bold px-2.5 py-1 rounded-full pill-warn";
      badge.textContent = "Pendiente configurar .env";
      document.getElementById("imap-setup-guide").classList.remove("hidden");
    }
    document.getElementById("imap-domains").value = (cfg.trusted_broker_domains || []).join(", ");
    renderTransactionsTable();
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderTransactionsTable() {
  const el = document.getElementById("transactions-table-wrap");
  if (!state.transactions.length) {
    el.innerHTML = `<p class="text-sm txt-muted py-4 text-center">No hay movimientos registrados todavía. Puedes pegar un comprobante arriba o escanear tu correo de corredoras.</p>`;
    return;
  }
  const rows = state.transactions
    .map(
      (t) => `<tr>
        <td class="py-2.5 px-3 font-num font-semibold txt-primary">${esc(t.tx_date)}</td>
        <td class="py-2.5 px-3 font-num font-bold txt-primary">${esc((t.ticker || "").replace(".SN", ""))}</td>
        <td class="py-2.5 px-3"><span class="text-xs font-bold px-2 py-0.5 rounded-full ${t.tx_type === "COMPRA" ? "pill-pos" : t.tx_type === "VENTA" ? "pill-warn" : "pill-info"}">${esc(t.tx_type)}</span></td>
        <td class="py-2.5 px-3 text-right font-num txt-primary">${fmtNum(t.shares)}</td>
        <td class="py-2.5 px-3 text-right font-num txt-primary">${t.price_per_share ? `$${fmtNum(t.price_per_share)}` : "—"}</td>
        <td class="py-2.5 px-3 text-right font-num font-bold txt-primary">${t.total_amount ? `$${fmtNum(t.total_amount)}` : "—"}</td>
        <td class="py-2.5 px-3 text-xs txt-muted">${esc(t.broker_name || t.source)}</td>
      </tr>`
    )
    .join("");
  el.innerHTML = `
    <table class="fin-table w-full text-sm text-left">
      <thead class="text-xs uppercase">
        <tr><th class="py-2.5 px-3">Fecha</th><th class="py-2.5 px-3">Acción</th><th class="py-2.5 px-3">Tipo</th><th class="py-2.5 px-3 text-right">Cantidad</th><th class="py-2.5 px-3 text-right">Precio</th><th class="py-2.5 px-3 text-right">Total</th><th class="py-2.5 px-3">Corredora / Origen</th></tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>`;
}

// ==========================================
// BOOTSTRAP & EVENT WIRING
// ==========================================
async function loadCompaniesOnly() {
  state.companies = await apiFetch("/api/companies");
  const opts = state.companies.map((c) => `<option value="${esc(c.ticker)}">${esc(c.ticker.replace(".SN", ""))} — ${esc(c.name)}</option>`).join("");
  ["pos-ticker", "ce-ticker", "up-ticker"].forEach((id) => (document.getElementById(id).innerHTML = opts));
  document.getElementById("qr-ticker").innerHTML = `<option value="">Todas mis empresas seguidas</option>` + opts;
  renderCompanySidebar();
}

async function loadMacroTape() {
  const wrap = document.getElementById("macro-tape-items");
  if (!wrap) return;
  try {
    const res = await apiFetch("/api/market/macro");
    if (res.uf_value) {
      state.ufValue = res.uf_value;
      if (state.activeSection === "portafolio") renderPortfolioKPIs();
    }
    const items = res.items || [];
    if (!items.length) {
      wrap.innerHTML = `<span class="tape-label text-[11px]">Bolsa de Santiago · IPSA · IGPA</span>`;
      return;
    }
    wrap.innerHTML = items
      .map((it) => {
        const valFormatted =
          it.unit === "CLP"
            ? `$${fmtNum(it.value, it.decimals)}`
            : it.unit === "USD" || it.unit === "US$/lb"
            ? `US$${fmtNum(it.value, it.decimals)}`
            : fmtNum(it.value, it.decimals);
        let chgHtml = "";
        if (it.change_pct !== null && it.change_pct !== undefined) {
          const up = it.change_pct >= 0;
          chgHtml = `<span class="ml-1.5 font-num font-bold ${up ? "tape-pos" : "tape-neg"}">${up ? "▲" : "▼"}${Math.abs(it.change_pct).toFixed(2)}%</span>`;
        }
        return `<div class="tape-item px-3.5 flex items-center gap-1.5">
          <span class="tape-label font-bold text-[10px] tracking-wider uppercase">${esc(it.label)}</span>
          <span class="font-num font-bold text-xs">${valFormatted}</span>
          ${chgHtml}
        </div>`;
      })
      .join("");
  } catch (_) {
    wrap.innerHTML = `<span class="tape-label text-[11px]">Bolsa de Santiago · IPSA · IGPA · CMF</span>`;
  }
}

async function initApp() {
  applyTheme(state.theme);

  // 1. Check private cloud access gate first
  try {
    const auth = await apiFetch("/api/auth/me");
    if (auth.auth_enabled && !auth.authenticated) {
      showAuthGate(auth.password_enabled);
      return;
    }
    hideAuthGate();
    if (auth.email) {
      const pill = document.getElementById("user-session-pill");
      document.getElementById("user-email-label").textContent = auth.email;
      pill.classList.remove("hidden");
      pill.classList.add("inline-flex");
    }
  } catch (_) {}

  loadMacroTape(); // Non-blocking live market ribbon
  loadFullMacroPanel(); // Non-blocking full Macro + DF/Emol/El País/NYT panel
  try {
    state.health = await apiFetch("/api/health");
    state.candidatePeriods = state.health.candidate_periods || [];
    const pill = document.getElementById("health-pill");
    pill.innerHTML = state.health.gemini_configured
      ? `<span class="w-2 h-2 rounded-full bg-emerald-500"></span> IA lista (${esc(state.health.model)})`
      : `<span class="w-2 h-2 rounded-full bg-amber-500"></span> Falta API Key en .env`;
    if (state.health.notify_email_to) document.getElementById("email-to-input").value = state.health.notify_email_to;
  } catch (_) {}

  await loadCompaniesOnly();
  await loadPortfolio();

  const defaultComp = state.companies.find((c) => c.latest_period)?.ticker || state.companies[0]?.ticker;
  if (defaultComp) await selectCompany(defaultComp);
}

function setupEventListeners() {
  // Auth login & logout
  document.getElementById("auth-login-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = document.getElementById("auth-email-input").value.trim();
    const password = document.getElementById("auth-pw-input").value.trim();
    const errEl = document.getElementById("auth-error-msg");
    const btn = document.getElementById("btn-auth-submit");
    errEl.classList.add("hidden");
    btn.disabled = true;
    btn.textContent = "Verificando...";
    try {
      await apiFetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password: password || null }),
      });
      hideAuthGate();
      await initApp();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "Ingresar a TransAI";
    }
  });

  document.getElementById("btn-logout")?.addEventListener("click", async () => {
    await apiFetch("/api/auth/logout", { method: "POST" });
    location.reload();
  });

  // Theme toggle
  document.getElementById("btn-theme-toggle").addEventListener("click", () => {
    applyTheme(state.theme === "dark" ? "light" : "dark");
  });

  // Main nav
  document.querySelectorAll("#main-nav .nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchSection(btn.dataset.section));
  });

  // Home Macro & News mini-tabs
  document.querySelectorAll("#macro-panel-tabs button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.macroPanelGroup = btn.dataset.mgrp;
      document.querySelectorAll("#macro-panel-tabs button").forEach((b) => b.classList.remove("bucket-pill-active"));
      btn.classList.add("bucket-pill-active");
      renderHomeMacroGrid();
    });
  });
  document.querySelectorAll("#macro-news-tabs button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.macroNewsGroup = btn.dataset.ngrp;
      document.querySelectorAll("#macro-news-tabs button").forEach((b) => b.classList.remove("bucket-pill-active"));
      btn.classList.add("bucket-pill-active");
      renderHomeMacroNews();
    });
  });

  // Portfolio buckets
  document.querySelectorAll("#bucket-filters .bucket-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.bucketFilter = btn.dataset.bucket;
      document.querySelectorAll("#bucket-filters .bucket-pill").forEach((b) => b.classList.remove("bucket-pill-active"));
      btn.classList.add("bucket-pill-active");
      renderPortfolioList();
    });
  });

  document.getElementById("btn-refresh-portfolio").addEventListener("click", async () => {
    setGlobalProgress(true, "Actualizando precios desde la Bolsa de Santiago...");
    try {
      await apiFetch("/api/portfolio/refresh-prices", { method: "POST" });
      await loadPortfolio();
      showToast("Precios actualizados.");
    } finally {
      setGlobalProgress(false);
    }
  });

  document.getElementById("position-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const numOrNull = (id) => {
      const v = document.getElementById(id).value.trim();
      return v === "" ? null : Number(v);
    };
    try {
      await apiFetch("/api/portfolio/position", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          company_ticker: document.getElementById("pos-ticker").value,
          status: document.getElementById("pos-status").value,
          shares: numOrNull("pos-shares"),
          avg_buy_price: numOrNull("pos-avg"),
          limit_buy_price: numOrNull("pos-lbuy"),
          target_buy_price: numOrNull("pos-tbuy"),
          target_sell_price: numOrNull("pos-tsell"),
          limit_sell_price: numOrNull("pos-lsell"),
          notes: document.getElementById("pos-notes").value.trim() || null,
        }),
      });
      closeModal("position-modal");
      showToast("Guardado en Mi Portafolio.");
      await loadCompaniesOnly();
      await loadPortfolio();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Calendar controls
  document.getElementById("cal-prev-month").addEventListener("click", () => {
    window._calUserNavigated = true;
    state.calMonth--;
    if (state.calMonth < 0) { state.calMonth = 11; state.calYear--; }
    renderCalendarGrid();
  });
  document.getElementById("cal-next-month").addEventListener("click", () => {
    window._calUserNavigated = true;
    state.calMonth++;
    if (state.calMonth > 11) { state.calMonth = 0; state.calYear++; }
    renderCalendarGrid();
  });
  document.getElementById("cal-only-mine").addEventListener("change", (e) => {
    state.calOnlyMine = e.target.checked;
    loadCalendar();
  });
  document.querySelectorAll("#cal-type-filters button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.calTypeFilter = btn.dataset.caltype;
      document.querySelectorAll("#cal-type-filters button").forEach((b) => b.classList.remove("bucket-pill-active"));
      btn.classList.add("bucket-pill-active");
      renderCalendarGrid();
      renderCalendarAgenda();
    });
  });
  document.getElementById("cal-event-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await apiFetch("/api/calendar/event", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        company_ticker: document.getElementById("ce-ticker").value,
        event_type: document.getElementById("ce-type").value,
        event_date: document.getElementById("ce-date").value,
        notes: document.getElementById("ce-notes").value.trim() || null,
      }),
    });
    closeModal("cal-modal");
    showToast("Fecha agregada al calendario.");
    loadCalendar();
  });

  // Rules forms
  document.getElementById("quant-rule-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await apiFetch("/api/rules", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: document.getElementById("qr-name").value,
        action_type: document.getElementById("qr-action").value,
        rule_mode: "CUANTITATIVA",
        company_ticker: document.getElementById("qr-ticker").value || null,
        metric_key: document.getElementById("qr-metric").value,
        operator: document.getElementById("qr-op").value,
        threshold_value: document.getElementById("qr-val").value,
      }),
    });
    e.target.reset();
    showToast("Regla numérica guardada.");
    loadRules();
  });

  document.getElementById("tr-file").addEventListener("change", (e) => {
    const f = e.target.files[0];
    const lbl = document.getElementById("tr-file-name");
    if (f) { lbl.textContent = `Archivo seleccionado: ${f.name}`; lbl.classList.remove("hidden"); }
  });

  document.getElementById("text-rule-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = document.getElementById("tr-file").files[0];
    const name = document.getElementById("tr-name").value.trim();
    const action = document.getElementById("tr-action").value;
    const text = document.getElementById("tr-text").value.trim();
    if (file) {
      const fd = new FormData();
      fd.append("name", name);
      fd.append("action_type", action);
      fd.append("file", file);
      await apiFetch("/api/rules/upload", { method: "POST", body: fd });
    } else if (text) {
      await apiFetch("/api/rules", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, action_type: action, rule_mode: "TEXTO_IA", rule_text: text }),
      });
    } else {
      showToast("Escribe tu regla o sube un archivo .txt/.pdf.", true);
      return;
    }
    e.target.reset();
    document.getElementById("tr-file-name").classList.add("hidden");
    showToast("Pauta personal guardada.");
    loadRules();
  });

  // CMF Explorer listeners
  document.getElementById("company-search").addEventListener("input", (e) => { state.searchQuery = e.target.value; renderCompanySidebar(); });
  document.querySelectorAll(".filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.filterMode = btn.dataset.filter;
      document.querySelectorAll(".filter-pill").forEach((b) => b.classList.remove("filter-pill-active"));
      btn.classList.add("filter-pill-active");
      renderCompanySidebar();
    });
  });
  document.getElementById("period-select").addEventListener("change", (e) => {
    const val = e.target.value;
    if (val === "auto") return;
    if (state.savedPeriods.includes(val)) loadAnalysis(state.currentTicker, val);
    else { state.currentPeriod = val; renderCmfEmpty(state.companies.find((c) => c.ticker === state.currentTicker), false); }
  });
  document.getElementById("btn-fetch-cmf").addEventListener("click", () => runCmfFetch(true));
  document.getElementById("btn-fetch-pdfs-only").addEventListener("click", () => runCmfFetch(false));
  document.getElementById("btn-toggle-pdf").addEventListener("click", () => (state.pdfDrawerOpen ? closePdfDrawer() : openPdfDrawer()));
  document.getElementById("btn-send-email").addEventListener("click", () => {
    document.getElementById("email-config-warning").classList.toggle("hidden", Boolean(state.health.email_configured));
    document.getElementById("email-status").classList.add("hidden");
    openModal("email-modal");
  });
  document.getElementById("btn-rerun-ai").addEventListener("click", async () => {
    setGlobalProgress(true, "Re-analizando PDFs descargados con IA...");
    try {
      await apiFetch(`/api/companies/${encodeURIComponent(state.currentTicker)}/analyze/${encodeURIComponent(state.currentPeriod)}`, { method: "POST" });
      await loadAnalysis(state.currentTicker, state.currentPeriod);
      showToast("Análisis actualizado.");
    } catch (err) {
      showToast(err.message, true);
    } finally {
      setGlobalProgress(false);
    }
  });
  document.querySelectorAll("#dash-tabs .sub-tab").forEach((b) => b.addEventListener("click", () => switchDashTab(b.dataset.tab)));

  // PDF drawer controls
  document.querySelectorAll("#pdf-doc-tabs .doc-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const doc = (state.currentPayload?.documents || []).find((d) => d.doc_type === btn.dataset.doctype);
      if (doc) loadPdfDocument(doc, 1);
      else showToast(`No hay ${docTypeLabel(btn.dataset.doctype)} descargado.`, true);
    });
  });
  document.getElementById("pdf-prev").addEventListener("click", () => { if (state.pdfInstance && state.pdfPageNum > 1) renderPdfPage(state.pdfPageNum - 1); });
  document.getElementById("pdf-next").addEventListener("click", () => { if (state.pdfInstance && state.pdfPageNum < state.pdfInstance.numPages) renderPdfPage(state.pdfPageNum + 1); });
  document.getElementById("pdf-page-input").addEventListener("change", (e) => { if (state.pdfInstance) renderPdfPage(Math.max(1, Math.min(parseInt(e.target.value, 10) || 1, state.pdfInstance.numPages))); });
  document.getElementById("pdf-zoom-in").addEventListener("click", () => { state.pdfScale = Math.min(2.2, state.pdfScale + 0.15); if (state.pdfInstance) renderPdfPage(state.pdfPageNum); });
  document.getElementById("pdf-zoom-out").addEventListener("click", () => { state.pdfScale = Math.max(0.6, state.pdfScale - 0.15); if (state.pdfInstance) renderPdfPage(state.pdfPageNum); });

  // Email & Inbox forms
  document.getElementById("email-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = document.getElementById("email-status");
    st.className = "text-xs rounded-xl p-3 pill-info";
    st.textContent = "Enviando correo con resumen y PDFs adjuntos...";
    st.classList.remove("hidden");
    try {
      const res = await apiFetch(`/api/companies/${encodeURIComponent(state.currentTicker)}/send-email/${encodeURIComponent(state.currentPeriod)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ recipient_email: document.getElementById("email-to-input").value.trim() }),
      });
      closeModal("email-modal");
      showToast(`Correo enviado a ${res.sent_to} (${res.attachments.length} PDFs adjuntos).`);
    } catch (err) {
      st.className = "text-xs rounded-xl p-3 pill-neg";
      st.textContent = err.message;
    }
  });

  document.getElementById("btn-scan-inbox").addEventListener("click", async () => {
    const domains = document.getElementById("imap-domains").value.split(",").map((s) => s.trim()).filter(Boolean);
    const days = Number(document.getElementById("imap-days").value);
    setGlobalProgress(true, "Escaneando en modo SOLO LECTURA los correos de corredoras autorizadas...");
    try {
      const res = await apiFetch("/api/inbox/scan-receipts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ days_back: days, trusted_domains: domains, update_portfolio: true }),
      });
      showToast(`Escaneo listo: ${res.matched_broker_emails} comprobantes encontrados, ${res.imported_count} movimientos importados.`);
      loadInboxAndTransactions();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      setGlobalProgress(false);
    }
  });

  document.getElementById("btn-parse-receipt-text").addEventListener("click", async () => {
    const txt = document.getElementById("manual-receipt-text").value.trim();
    if (!txt) return showToast("Pega primero el texto del comprobante.", true);
    setGlobalProgress(true, "Extrayendo movimiento bursátil del comprobante...");
    try {
      const res = await apiFetch("/api/inbox/parse-text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ receipt_text: txt, update_portfolio: true }),
      });
      document.getElementById("manual-receipt-text").value = "";
      showToast(res.imported_count ? `Listo: ${res.imported_count} movimiento(s) agregado(s) a tu portafolio.` : "No se detectó una operación de acciones en ese texto.");
      loadInboxAndTransactions();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      setGlobalProgress(false);
    }
  });

  document.getElementById("manual-receipt-pdf").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    setGlobalProgress(true, "Leyendo comprobante PDF de corredora...");
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("update_portfolio", "true");
      const res = await apiFetch("/api/inbox/parse-pdf", { method: "POST", body: fd });
      showToast(res.imported_count ? `Importado(s) ${res.imported_count} movimiento(s) desde el PDF.` : "No se detectaron operaciones en el PDF.");
      loadInboxAndTransactions();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      setGlobalProgress(false);
      e.target.value = "";
    }
  });

  // Manual CMF PDF upload
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("up-file");
  dropzone.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => { if (fileInput.files[0]) document.getElementById("dropzone-text").textContent = `Archivo: ${fileInput.files[0].name}`; });
  document.getElementById("upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = fileInput.files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("ticker", document.getElementById("up-ticker").value);
    fd.append("period", document.getElementById("up-period").value.trim());
    fd.append("doc_type", document.getElementById("up-doctype").value);
    const title = document.getElementById("up-title").value.trim();
    if (title) fd.append("title", title);
    fd.append("run_ai", String(document.getElementById("up-run-ai").checked));
    fd.append("file", file);
    setGlobalProgress(true, "Subiendo y analizando PDF...");
    try {
      await apiFetch("/api/upload-and-analyze", { method: "POST", body: fd });
      closeModal("upload-modal");
      showToast("PDF procesado correctamente.");
      await loadCompaniesOnly();
      await selectCompany(document.getElementById("up-ticker").value, document.getElementById("up-period").value.trim());
    } catch (err) {
      showToast(err.message, true);
    } finally {
      setGlobalProgress(false);
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  setupEventListeners();
  initApp();
});
