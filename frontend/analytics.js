/**
 * TransAI Institutional Analytics Module:
 * - Gráfico de Precios + Curvas Técnicas (SMA 20/50/200, EMA 21, Bollinger, Curva Custom, RSI, MACD)
 * - Libro Nivel 1 Bolsa de Santiago (Bid / Ask / Spread / 52W / Volumen)
 * - Análisis Fundamental Completo (Valorización, Rentabilidad, Solidez)
 * - Comparador Multi-Trimestre Interactivo (5+ trimestres lado a lado + gráfico al clic)
 */

const analyticsState = {
  ticker: null,
  chartPeriod: "1y",
  customMaType: "",
  customMaPeriod: null,
  showTechnicals: false, // Clean fundamental-first view by default
  curvesEnabled: {
    sma20: false,
    sma50: true,
    sma200: true,
    ema21: false,
    bollinger: false,
    portfolio: true,
    custom: false,
  },
  oscMode: "rsi", // 'rsi' | 'macd'
  chartData: null,
  fundData: null,
  mqData: null,
  hypeData: null,
  insidersData: null,
  insidersDays: 365,
  chatMessages: {}, // ticker -> [{role, text, citations, tokens, mode}]
  chatDeepPdf: false,
  selectedMqKey: "ingresos",
  priceChartInst: null,
  oscChartInst: null,
  mqChartInst: null,
  // Rubros (Sector Joint Analysis)
  sectorsList: [],
  activeSectorKey: "retail",
  sectorWeightMode: "vol", // 'vol' | 'cap' | 'median'
  sectorData: null,
  sectorAiText: null,
  sectorChartInst: null,
};

window.resetAnalyticsForCompany = function (ticker) {
  if (analyticsState.ticker !== ticker) {
    analyticsState.ticker = ticker;
    analyticsState.chartData = null;
    analyticsState.fundData = null;
    analyticsState.mqData = null;
    analyticsState.hypeData = null;
    analyticsState.insidersData = null;
    analyticsState.selectedMqKey = "ingresos";
  }
  if (["chat", "grafico", "fundamental", "hype"].includes(state.activeDashTab)) {
    window.loadAnalyticsTab(state.activeDashTab);
  }
};

window.redrawAnalyticsCharts = function () {
  if (analyticsState.chartData && state.activeDashTab === "grafico") drawPriceAndOscCharts();
  if (analyticsState.mqData && state.activeDashTab === "fundamental") drawMultiQuarterChart();
  if (analyticsState.sectorData && state.activeSection === "rubros") drawSectorChart();
};

window.loadAnalyticsTab = async function (tab) {
  const ticker = state.currentTicker;
  if (!ticker) return;
  analyticsState.ticker = ticker;

  if (tab === "grafico") {
    const el = document.getElementById("tab-grafico");
    if (!analyticsState.chartData || !analyticsState.fundData) {
      el.innerHTML = `<div class="surface-card p-8 text-center text-sm txt-muted">Cargando historial de precios y puntas de la Bolsa de Santiago para <strong>${esc(ticker)}</strong>...</div>`;
    }
    try {
      const qs = new URLSearchParams({ period: analyticsState.chartPeriod });
      if (analyticsState.curvesEnabled.custom && analyticsState.customMaType && analyticsState.customMaPeriod) {
        qs.set("custom_ma_type", analyticsState.customMaType);
        qs.set("custom_ma_period", String(analyticsState.customMaPeriod));
      }
      const [chartRes, fundRes] = await Promise.all([
        apiFetch(`/api/companies/${encodeURIComponent(ticker)}/chart?${qs.toString()}`),
        analyticsState.fundData
          ? Promise.resolve(analyticsState.fundData)
          : apiFetch(`/api/companies/${encodeURIComponent(ticker)}/fundamentals`),
      ]);
      analyticsState.chartData = chartRes;
      analyticsState.fundData = fundRes;
      renderTabGrafico();
    } catch (err) {
      el.innerHTML = `<div class="surface-card p-6 text-sm pill-neg">Error cargando gráfico: ${esc(err.message)}</div>`;
    }
  } else if (tab === "fundamental") {
    const el = document.getElementById("tab-fundamental");
    if (!analyticsState.fundData || !analyticsState.mqData) {
      el.innerHTML = `<div class="surface-card p-8 text-center text-sm txt-muted">Cargando comparador multi-trimestre y ficha fundamental de <strong>${esc(ticker)}</strong>...</div>`;
    }
    try {
      const [fundRes, mqRes] = await Promise.all([
        analyticsState.fundData
          ? Promise.resolve(analyticsState.fundData)
          : apiFetch(`/api/companies/${encodeURIComponent(ticker)}/fundamentals`),
        analyticsState.mqData
          ? Promise.resolve(analyticsState.mqData)
          : apiFetch(`/api/companies/${encodeURIComponent(ticker)}/multi-quarter`),
      ]);
      analyticsState.fundData = fundRes;
      analyticsState.mqData = mqRes;
      renderTabFundamentalCombined();
    } catch (err) {
      el.innerHTML = `<div class="surface-card p-6 text-sm pill-neg">Error cargando datos fundamentales: ${esc(err.message)}</div>`;
    }
  } else if (tab === "hype") {
    const el = document.getElementById("tab-hype");
    if (!analyticsState.hypeData || !analyticsState.insidersData) {
      el.innerHTML = `<div class="surface-card p-8 text-center text-sm txt-muted">Consultando termómetro de prensa (DF/Emol), Hechos Esenciales e Insiders Art. 20 para <strong>${esc(ticker)}</strong>...</div>`;
    }
    try {
      const [hypeRes, insRes] = await Promise.all([
        analyticsState.hypeData
          ? Promise.resolve(analyticsState.hypeData)
          : apiFetch(`/api/companies/${encodeURIComponent(ticker)}/news-hype`),
        analyticsState.insidersData
          ? Promise.resolve(analyticsState.insidersData)
          : apiFetch(`/api/companies/${encodeURIComponent(ticker)}/insiders?days=${analyticsState.insidersDays}`),
      ]);
      analyticsState.hypeData = hypeRes;
      analyticsState.insidersData = insRes;
      renderTabHypeAndInsiders();
    } catch (err) {
      el.innerHTML = `<div class="surface-card p-6 text-sm pill-neg">Error cargando noticias e insiders: ${esc(err.message)}</div>`;
    }
  } else if (tab === "chat") {
    renderTabChat();
  }
};

// =========================================================================
// TAB: GRÁFICO, BOLSA DE SANTIAGO Y ANÁLISIS TÉCNICO
// =========================================================================
function renderTabGrafico() {
  const el = document.getElementById("tab-grafico");
  const cd = analyticsState.chartData;
  const fd = analyticsState.fundData;
  if (!cd || !cd.dates || !cd.dates.length) {
    el.innerHTML = `<div class="surface-card p-6 text-sm txt-muted">Sin historial de precios disponible en Yahoo Finance para ${esc(state.currentTicker)}.</div>`;
    return;
  }

  const ob = fd?.order_book_level1 || {};
  const sum = cd.summary || {};
  const pos52 = ob.position_52w_pct !== null && ob.position_52w_pct !== undefined ? Math.max(0, Math.min(100, ob.position_52w_pct)) : 50;

  const trendCls =
    sum.trend === "ALCISTA" ? "pill-pos" : sum.trend === "BAJISTA" ? "pill-neg" : sum.trend === "ALCISTA MODERADA" ? "pill-info" : "pill-warn";

  const tfButtons = [
    ["1mo", "1M"], ["3mo", "3M"], ["6mo", "6M"], ["1y", "1A"], ["3y", "3A"], ["5y", "5A"],
  ]
    .map(
      ([k, lbl]) => `<button onclick="setChartPeriod('${k}')" class="px-2.5 py-1 text-xs rounded-md font-num font-bold transition ${
        analyticsState.chartPeriod === k ? "btn-primary" : "btn-secondary"
      }">${lbl}</button>`
    )
    .join("");

  const curveCheck = (key, label, color) => `
    <label class="inline-flex items-center gap-1.5 text-xs font-semibold txt-secondary cursor-pointer select-none px-2 py-1 rounded-md surface-subtle">
      <input type="checkbox" ${analyticsState.curvesEnabled[key] ? "checked" : ""} onchange="toggleChartCurve('${key}', this.checked)" class="w-3.5 h-3.5 rounded" />
      <span class="w-2.5 h-1 rounded-full" style="background:${color}"></span>
      <span>${label}</span>
    </label>`;

  el.innerHTML = `
    <!-- BOLSA DE SANTIAGO LEVEL-1 ORDER BOOK & LIQUIDITY BAR -->
    <div class="surface-card p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span class="text-[11px] font-bold uppercase tracking-widest txt-gold">Bolsa de Santiago · Puntas Nivel 1 y Liquidez</span>
          <h3 class="text-base font-bold txt-primary mt-0.5">Libro de Órdenes (Bid / Ask) y Rango de Operación</h3>
        </div>
        <a href="${esc(fd?.bolsa_url || "https://www.bolsadesantiago.com")}" target="_blank" rel="noopener" class="btn-soft px-3.5 py-1.5 text-xs">
          ↗ Ver profundidad completa en Bolsa de Santiago
        </a>
      </div>

      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        <div class="surface-subtle p-3">
          <span class="block text-[10px] font-bold uppercase txt-pos">Punta Compra (Bid)</span>
          <span class="text-base font-num font-bold txt-primary">${ob.bid ? `$${fmtNum(ob.bid)}` : "—"}</span>
          ${ob.bid_size ? `<span class="block text-[10px] font-num txt-muted">${fmtNum(ob.bid_size)} acc.</span>` : ""}
        </div>
        <div class="surface-subtle p-3">
          <span class="block text-[10px] font-bold uppercase txt-neg">Punta Venta (Ask)</span>
          <span class="text-base font-num font-bold txt-primary">${ob.ask ? `$${fmtNum(ob.ask)}` : "—"}</span>
          ${ob.ask_size ? `<span class="block text-[10px] font-num txt-muted">${fmtNum(ob.ask_size)} acc.</span>` : ""}
        </div>
        <div class="surface-subtle p-3">
          <span class="block text-[10px] font-bold uppercase txt-muted">Spread Bid/Ask</span>
          <span class="text-base font-num font-bold txt-primary">${ob.spread_pct !== null && ob.spread_pct !== undefined ? `${ob.spread_pct}%` : "—"}</span>
          <span class="block text-[10px] txt-muted">Liquidez inmediata</span>
        </div>
        <div class="surface-subtle p-3">
          <span class="block text-[10px] font-bold uppercase txt-muted">Rango del Día</span>
          <span class="text-sm font-num font-bold txt-primary">${ob.day_low ? `$${fmtNum(ob.day_low)}` : "—"} – ${ob.day_high ? `$${fmtNum(ob.day_high)}` : "—"}</span>
          <span class="block text-[10px] font-num txt-muted">Ap: ${ob.open ? `$${fmtNum(ob.open)}` : "—"}</span>
        </div>
        <div class="surface-subtle p-3">
          <span class="block text-[10px] font-bold uppercase txt-muted">Volumen Hoy</span>
          <span class="text-sm font-num font-bold txt-primary">${ob.volume ? fmtNum(ob.volume) : "—"}</span>
          <span class="block text-[10px] font-num ${ob.volume_ratio >= 1.3 ? "txt-gold" : "txt-muted"}">${ob.volume_ratio ? `${ob.volume_ratio}x vs prom.` : "—"}</span>
        </div>
        <div class="surface-subtle p-3">
          <span class="block text-[10px] font-bold uppercase txt-muted">Rango 52 Semanas</span>
          <div class="flex justify-between text-[11px] font-num font-semibold txt-primary mt-0.5">
            <span>$${fmtNum(ob.low_52w)}</span><span>$${fmtNum(ob.high_52w)}</span>
          </div>
          <div class="w-full h-1.5 rounded-full bg-[var(--border-strong)] mt-1.5 relative overflow-hidden">
            <div class="h-full rounded-full" style="width:${pos52}%; background:var(--accent-gold);"></div>
          </div>
        </div>
      </div>
    </div>

    <!-- INTERACTIVE PRICE CHART (CLEAN BY DEFAULT + OPTIONAL TECHNICAL TOGGLE) -->
    <div class="surface-card p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex flex-wrap items-center gap-3">
          <h3 class="text-base font-bold txt-primary">Gráfico de Precio y Mis Precios Objetivo</h3>
          <span class="text-xs font-num font-bold px-2.5 py-0.5 rounded-full ${sum.period_return_pct >= 0 ? "pill-pos" : "pill-neg"}">
            ${sum.period_return_pct >= 0 ? "▲ +" : "▼ "}${sum.period_return_pct ?? "0"}% (${analyticsState.chartPeriod.toUpperCase()})
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <div class="flex items-center gap-1.5">${tfButtons}</div>
          <button type="button" onclick="toggleTechnicalsPanel()" class="btn-secondary px-3 py-1 text-xs">
            ${analyticsState.showTechnicals ? "✕ Ocultar técnicos" : "⚙ Indicadores técnicos"}
          </button>
        </div>
      </div>

      ${analyticsState.showTechnicals ? `
      <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-token">
        <div class="flex flex-wrap items-center gap-1.5">
          ${curveCheck("sma20", "SMA 20", "#38bdf8")}
          ${curveCheck("sma50", "SMA 50", "#f59e0b")}
          ${curveCheck("sma200", "SMA 200", "#f43f5e")}
          ${curveCheck("ema21", "EMA 21", "#a855f7")}
          ${curveCheck("bollinger", "Bollinger (20,2σ)", "#64748b")}
          ${curveCheck("portfolio", "Mis Precios Portafolio", "#34d399")}
        </div>
        <div class="flex items-center gap-1.5 text-xs">
          <span class="txt-muted font-semibold">Curva custom:</span>
          <select id="custom-ma-type" class="input-field px-2 py-1 text-xs">
            <option value="SMA" ${analyticsState.customMaType === "SMA" ? "selected" : ""}>SMA</option>
            <option value="EMA" ${analyticsState.customMaType === "EMA" ? "selected" : ""}>EMA</option>
          </select>
          <input id="custom-ma-period" type="number" min="3" max="300" placeholder="Ej. 100" value="${analyticsState.customMaPeriod || ""}" class="input-field w-20 px-2 py-1 text-xs font-num" />
          <button onclick="applyCustomCurve()" class="btn-secondary px-2.5 py-1 text-xs font-bold">+ Aplicar</button>
        </div>
      </div>` : `
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs txt-muted">
        <span>Mostrando precio de cierre + tus líneas de precio objetivo y límite de Mi Portafolio.</span>
        ${curveCheck("portfolio", "Mostrar mis líneas de portafolio", "#34d399")}
      </div>`}

      <div class="h-80"><canvas id="stock-price-chart"></canvas></div>

      ${analyticsState.showTechnicals ? `
      <div class="pt-3 border-t border-token space-y-2">
        <div class="flex items-center justify-between">
          <div class="flex items-center gap-2">
            <button onclick="setOscMode('rsi')" class="px-2.5 py-1 text-xs rounded-md font-bold ${analyticsState.oscMode === "rsi" ? "btn-soft" : "btn-secondary"}">RSI (14)</button>
            <button onclick="setOscMode('macd')" class="px-2.5 py-1 text-xs rounded-md font-bold ${analyticsState.oscMode === "macd" ? "btn-soft" : "btn-secondary"}">MACD (12, 26, 9)</button>
          </div>
          <span class="text-xs font-num txt-muted">
            ${analyticsState.oscMode === "rsi" ? `RSI actual: ${sum.rsi_current ?? "—"} (Sobrecompra >70 · Sobreventa <30)` : esc(sum.macd_status)}
          </span>
        </div>
        <div class="h-32"><canvas id="stock-osc-chart"></canvas></div>
      </div>` : ""}
    </div>

    ${analyticsState.showTechnicals ? `
    <div class="surface-card p-5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-base font-bold txt-primary">Lectura Técnica Opcional</h3>
        <span class="text-xs font-bold px-3 py-1 rounded-full ${trendCls}">Tendencia: ${esc(sum.trend)}</span>
      </div>
      <p class="text-sm txt-secondary">${esc(sum.trend_detail)}</p>
      <div class="grid grid-cols-2 md:grid-cols-4 gap-3 pt-1 text-xs">
        <div class="surface-subtle p-3">
          <span class="block txt-muted font-semibold">RSI (14)</span>
          <strong class="font-num text-sm txt-primary">${sum.rsi_current ?? "—"}</strong>
          <span class="block text-[11px] txt-muted mt-0.5">${esc(sum.rsi_status)}</span>
        </div>
        <div class="surface-subtle p-3">
          <span class="block txt-muted font-semibold">MACD</span>
          <strong class="text-xs txt-primary">${esc(sum.macd_status)}</strong>
        </div>
        <div class="surface-subtle p-3">
          <span class="block txt-muted font-semibold">Soporte / Resist. (60d)</span>
          <strong class="font-num text-sm txt-primary">$${fmtNum(sum.support_60d)} / $${fmtNum(sum.resistance_60d)}</strong>
        </div>
        <div class="surface-subtle p-3">
          <span class="block txt-muted font-semibold">Volatilidad Anualizada</span>
          <strong class="font-num text-sm txt-primary">${sum.volatility_ann_pct ? `${sum.volatility_ann_pct}%` : "—"}</strong>
        </div>
      </div>
    </div>` : ""}
  `;

  drawPriceAndOscCharts();
}

window.toggleTechnicalsPanel = () => {
  analyticsState.showTechnicals = !analyticsState.showTechnicals;
  renderTabGrafico();
};

window.setChartPeriod = (p) => {
  analyticsState.chartPeriod = p;
  window.loadAnalyticsTab("grafico");
};

window.toggleChartCurve = (key, checked) => {
  analyticsState.curvesEnabled[key] = checked;
  drawPriceAndOscCharts();
};

window.applyCustomCurve = () => {
  const t = document.getElementById("custom-ma-type").value;
  const p = parseInt(document.getElementById("custom-ma-period").value, 10);
  if (!p || p < 3 || p > 300) return showToast("Ingresa un período entre 3 y 300 días.", true);
  analyticsState.customMaType = t;
  analyticsState.customMaPeriod = p;
  analyticsState.curvesEnabled.custom = true;
  window.loadAnalyticsTab("grafico");
};

window.setOscMode = (mode) => {
  analyticsState.oscMode = mode;
  renderTabGrafico();
};

function drawPriceAndOscCharts() {
  const cd = analyticsState.chartData;
  const pCanvas = document.getElementById("stock-price-chart");
  const oCanvas = document.getElementById("stock-osc-chart");
  if (!cd || !pCanvas) return;

  if (analyticsState.priceChartInst) analyticsState.priceChartInst.destroy();
  if (analyticsState.oscChartInst) analyticsState.oscChartInst.destroy();

  const textColor = getCssVar("--chart-text") || "#94a3b8";
  const gridColor = getCssVar("--chart-grid") || "rgba(255,255,255,0.06)";
  const primaryColor = getCssVar("--text-primary") || "#f1f5f9";
  const en = analyticsState.curvesEnabled;
  const c = cd.curves || {};

  const datasets = [
    {
      label: "Precio Cierre",
      data: cd.close,
      borderColor: primaryColor,
      backgroundColor: state.theme === "dark" ? "rgba(226,183,91,0.08)" : "rgba(17,34,56,0.07)",
      borderWidth: 2,
      pointRadius: 0,
      fill: true,
      tension: 0.12,
    },
  ];

  if (analyticsState.showTechnicals) {
    if (en.sma20) datasets.push({ label: "SMA 20", data: c.sma20, borderColor: "#38bdf8", borderWidth: 1.5, pointRadius: 0 });
    if (en.sma50) datasets.push({ label: "SMA 50", data: c.sma50, borderColor: "#f59e0b", borderWidth: 1.7, pointRadius: 0 });
    if (en.sma200) datasets.push({ label: "SMA 200", data: c.sma200, borderColor: "#f43f5e", borderWidth: 1.8, pointRadius: 0 });
    if (en.ema21) datasets.push({ label: "EMA 21", data: c.ema21, borderColor: "#a855f7", borderWidth: 1.5, pointRadius: 0 });
    if (en.bollinger) {
      datasets.push({ label: "Bollinger Sup.", data: c.bb_upper, borderColor: "#64748b", borderDash: [4, 4], borderWidth: 1.2, pointRadius: 0 });
      datasets.push({ label: "Bollinger Inf.", data: c.bb_lower, borderColor: "#64748b", borderDash: [4, 4], borderWidth: 1.2, pointRadius: 0 });
    }
    if (en.custom && c.custom) {
      datasets.push({ label: c.custom_label || "Curva Custom", data: c.custom, borderColor: "#2dd4bf", borderWidth: 2, pointRadius: 0 });
    }
  }

  // Portfolio 4-price horizontal reference lines!
  const pl = cd.portfolio_lines || {};
  if (en.portfolio) {
    const len = cd.dates.length;
    if (pl.limit_buy_price) {
      datasets.push({ label: `Lím. Compra / Ganga ($${fmtNum(pl.limit_buy_price)})`, data: Array(len).fill(pl.limit_buy_price), borderColor: "#10b981", borderDash: [2, 2], borderWidth: 1.8, pointRadius: 0 });
    }
    if (pl.target_buy_price) {
      datasets.push({ label: `Obj. Compra ($${fmtNum(pl.target_buy_price)})`, data: Array(len).fill(pl.target_buy_price), borderColor: "#34d399", borderDash: [5, 4], borderWidth: 1.6, pointRadius: 0 });
    }
    if (pl.avg_buy_price) {
      datasets.push({ label: `Mi Compra ($${fmtNum(pl.avg_buy_price)})`, data: Array(len).fill(pl.avg_buy_price), borderColor: "#60a5fa", borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0 });
    }
    if (pl.target_sell_price) {
      datasets.push({ label: `Obj. Venta ($${fmtNum(pl.target_sell_price)})`, data: Array(len).fill(pl.target_sell_price), borderColor: "#fbbf24", borderDash: [5, 4], borderWidth: 1.6, pointRadius: 0 });
    }
    if (pl.limit_sell_price) {
      datasets.push({ label: `Lím. Venta / Techo ($${fmtNum(pl.limit_sell_price)})`, data: Array(len).fill(pl.limit_sell_price), borderColor: "#ef4444", borderDash: [2, 2], borderWidth: 1.8, pointRadius: 0 });
    }
  }

  analyticsState.priceChartInst = new Chart(pCanvas.getContext("2d"), {
    type: "line",
    data: { labels: cd.dates, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { color: textColor, boxWidth: 14, font: { size: 11 } } } },
      scales: {
        x: { ticks: { color: textColor, maxTicksLimit: 8, font: { size: 11 } }, grid: { color: gridColor } },
        y: { position: "right", ticks: { color: textColor, font: { size: 11 } }, grid: { color: gridColor } },
      },
    },
  });

  if (!analyticsState.showTechnicals || !oCanvas) return;

  // Lower Oscillator Chart (RSI 14 or MACD)
  const osc = cd.oscillators || {};
  if (analyticsState.oscMode === "rsi") {
    const len = cd.dates.length;
    analyticsState.oscChartInst = new Chart(oCanvas.getContext("2d"), {
      type: "line",
      data: {
        labels: cd.dates,
        datasets: [
          { label: "RSI (14)", data: osc.rsi14, borderColor: "#e2b75b", borderWidth: 1.8, pointRadius: 0 },
          { label: "70", data: Array(len).fill(70), borderColor: "rgba(251,113,133,0.45)", borderDash: [4, 4], borderWidth: 1, pointRadius: 0 },
          { label: "30", data: Array(len).fill(30), borderColor: "rgba(52,211,153,0.45)", borderDash: [4, 4], borderWidth: 1, pointRadius: 0 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { display: false }, grid: { display: false } },
          y: { min: 0, max: 100, position: "right", ticks: { color: textColor, stepSize: 30, font: { size: 10 } }, grid: { color: gridColor } },
        },
      },
    });
  } else {
    analyticsState.oscChartInst = new Chart(oCanvas.getContext("2d"), {
      type: "bar",
      data: {
        labels: cd.dates,
        datasets: [
          {
            type: "bar",
            label: "Histograma",
            data: osc.macd_hist,
            backgroundColor: (osc.macd_hist || []).map((v) => (v >= 0 ? "rgba(52,211,153,0.45)" : "rgba(251,113,133,0.45)")),
          },
          { type: "line", label: "MACD", data: osc.macd, borderColor: "#60a5fa", borderWidth: 1.5, pointRadius: 0 },
          { type: "line", label: "Señal", data: osc.macd_signal, borderColor: "#f59e0b", borderWidth: 1.5, pointRadius: 0 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { display: false }, grid: { display: false } },
          y: { position: "right", ticks: { color: textColor, font: { size: 10 } }, grid: { color: gridColor } },
        },
      },
    });
  }
}

// =========================================================================
// TAB: ANÁLISIS FUNDAMENTAL COMPLETO
// =========================================================================
function buildFundamentalHtml() {
  const fd = analyticsState.fundData;
  if (!fd || !fd.fundamentals) {
    return `<div class="surface-card p-6 text-sm txt-muted">Sin datos fundamentales disponibles.</div>`;
  }
  const v = fd.fundamentals.valuation || {};
  const p = fd.fundamentals.profitability || {};
  const s = fd.fundamentals.strength_and_growth || {};

  const fmtBig = (num) => {
    if (num === null || num === undefined) return "—";
    if (Math.abs(num) >= 1e12) return `$${(num / 1e12).toFixed(2)} B`;
    if (Math.abs(num) >= 1e9) return `$${(num / 1e9).toFixed(1)} MM`;
    if (Math.abs(num) >= 1e6) return `$${(num / 1e6).toFixed(1)} M`;
    return fmtNum(num);
  };

  const metricRow = (label, valStr, hint = "") => `
    <div class="py-2.5 flex items-center justify-between gap-2">
      <div>
        <span class="text-sm font-medium txt-secondary">${label}</span>
        ${hint ? `<span class="block text-[11px] txt-muted">${hint}</span>` : ""}
      </div>
      <span class="font-num font-bold text-sm txt-primary">${valStr}</span>
    </div>`;

  return `
    <div class="grid grid-cols-1 lg:grid-cols-3 gap-5">
      <div class="surface-card p-5 space-y-3">
        <div class="pb-2 border-b border-token">
          <span class="text-[11px] font-bold uppercase tracking-wider txt-gold">Múltiplos</span>
          <h3 class="text-base font-bold txt-primary">Valorización y Dividendos</h3>
        </div>
        <div class="hairline-divider">
          ${metricRow("Capitalización Bursátil", fmtBig(v.market_cap))}
          ${metricRow("Valor Empresa (EV)", fmtBig(v.enterprise_value))}
          ${metricRow("P/U Trailing (12M)", v.trailing_pe ? `${v.trailing_pe}x` : "—", "Precio / Utilidad por acción")}
          ${metricRow("P/U Forward (Est.)", v.forward_pe ? `${v.forward_pe}x` : "—")}
          ${metricRow("EV / EBITDA", v.ev_to_ebitda ? `${v.ev_to_ebitda}x` : "—")}
          ${metricRow("Precio / Valor Libro (P/BV)", v.price_to_book ? `${v.price_to_book}x` : "—", "< 1.0x transa bajo valor contable")}
          ${metricRow("EV / Ventas", v.ev_to_revenue ? `${v.ev_to_revenue}x` : "—")}
          ${metricRow("Dividend Yield", v.dividend_yield_pct !== null && v.dividend_yield_pct !== undefined ? `${v.dividend_yield_pct}%` : "—")}
        </div>
      </div>

      <div class="surface-card p-5 space-y-3">
        <div class="pb-2 border-b border-token">
          <span class="text-[11px] font-bold uppercase tracking-wider txt-pos">Eficiencia</span>
          <h3 class="text-base font-bold txt-primary">Rentabilidad y Márgenes</h3>
        </div>
        <div class="hairline-divider">
          ${metricRow("ROE (Retorno s/ Patrimonio)", p.roe_pct !== null && p.roe_pct !== undefined ? `${p.roe_pct}%` : "—")}
          ${metricRow("ROA (Retorno s/ Activos)", p.roa_pct !== null && p.roa_pct !== undefined ? `${p.roa_pct}%` : "—")}
          ${metricRow("Margen Bruto", p.gross_margin_pct !== null && p.gross_margin_pct !== undefined ? `${p.gross_margin_pct}%` : "—")}
          ${metricRow("Margen Operacional (EBIT)", p.operating_margin_pct !== null && p.operating_margin_pct !== undefined ? `${p.operating_margin_pct}%` : "—")}
          ${metricRow("Margen EBITDA", p.ebitda_margin_pct !== null && p.ebitda_margin_pct !== undefined ? `${p.ebitda_margin_pct}%` : "—")}
          ${metricRow("Margen Neto", p.profit_margin_pct !== null && p.profit_margin_pct !== undefined ? `${p.profit_margin_pct}%` : "—")}
        </div>
      </div>

      <div class="surface-card p-5 space-y-3">
        <div class="pb-2 border-b border-token">
          <span class="text-[11px] font-bold uppercase tracking-wider txt-info">Balance</span>
          <h3 class="text-base font-bold txt-primary">Solidez y Crecimiento</h3>
        </div>
        <div class="hairline-divider">
          ${metricRow("Crecimiento Ingresos (YoY)", s.revenue_growth_yoy_pct !== null && s.revenue_growth_yoy_pct !== undefined ? fmtPct(s.revenue_growth_yoy_pct) : "—")}
          ${metricRow("Crecimiento Utilidades (YoY)", s.earnings_growth_yoy_pct !== null && s.earnings_growth_yoy_pct !== undefined ? fmtPct(s.earnings_growth_yoy_pct) : "—")}
          ${metricRow("Deuda / Patrimonio", s.debt_to_equity !== null && s.debt_to_equity !== undefined ? `${s.debt_to_equity}%` : "—")}
          ${metricRow("Razón Corriente (Liquidez)", s.current_ratio ? `${s.current_ratio}x` : "—", "> 1.0x cubre pasivos corto plazo")}
          ${metricRow("Caja Total", fmtBig(s.total_cash))}
          ${metricRow("Deuda Total", fmtBig(s.total_debt))}
          ${metricRow("Beta (Riesgo vs Mercado)", s.beta ?? "—")}
        </div>
      </div>
    </div>
  `;
}

function buildMultiQuarterHtml() {
  const mq = analyticsState.mqData;
  if (!mq || !mq.rows || !mq.rows.length) {
    return `<div class="surface-card p-6 text-sm txt-muted">No se encontraron estados trimestrales históricos para esta empresa.</div>`;
  }

  if (!mq.rows.find((r) => r.key === analyticsState.selectedMqKey)) {
    analyticsState.selectedMqKey = mq.rows[0].key;
  }

  const qs = mq.quarters || [];
  const auditedSet = new Set(mq.cmf_audited_quarters || []);

  const headerCols = qs
    .map(
      (q) => `<th class="py-3 px-3 text-right font-num">
        ${esc(q)}
        ${auditedSet.has(q) ? `<span class="block text-[9px] font-sans txt-pos">✓ CMF IA</span>` : ""}
      </th>`
    )
    .join("");

  const bodyRows = mq.rows
    .map((r) => {
      const isSelected = r.key === analyticsState.selectedMqKey;
      const isDebt = r.key.includes("deuda") || r.key.includes("gastos");
      const valCells = qs
        .map((q) => `<td class="py-2.5 px-3 text-right font-num ${isSelected ? "font-bold txt-gold" : "txt-primary"}">${fmtNum(r.values[q], 1)}</td>`)
        .join("");

      return `
      <tr onclick="selectMqRow('${esc(r.key)}')" class="cursor-pointer ${isSelected ? "bg-[var(--brand-soft-bg)]" : ""}">
        <td class="py-2.5 px-4">
          <span class="text-sm font-semibold ${isSelected ? "txt-gold" : "txt-primary"}">${esc(r.label)}</span>
          <span class="block text-[10px] txt-muted uppercase">${esc(r.category)}</span>
        </td>
        ${valCells}
        <td class="py-2.5 px-3 text-right">${fmtPct(r.qoq_pct, isDebt)}</td>
        <td class="py-2.5 px-3 text-right">${fmtPct(r.yoy_pct, isDebt)}</td>
      </tr>`;
    })
    .join("");

  const selRow = mq.rows.find((r) => r.key === analyticsState.selectedMqKey) || mq.rows[0];

  return `
    <div class="surface-card p-5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <span class="text-[11px] font-bold uppercase tracking-wider txt-gold">Evolución Trimestral · Haz clic en cualquier fila abajo</span>
          <h3 class="text-base font-bold txt-primary">${esc(selRow.label)} <span class="text-xs font-num txt-muted">(${esc(mq.unit)})</span></h3>
        </div>
        <div class="flex items-center gap-3 text-xs">
          <span>Δ QoQ: ${fmtPct(selRow.qoq_pct)}</span>
          <span>Δ YoY: ${fmtPct(selRow.yoy_pct)}</span>
        </div>
      </div>
      <div class="h-56"><canvas id="mq-evolution-chart"></canvas></div>
    </div>

    <div class="surface-card overflow-hidden">
      <div class="px-5 py-3.5 border-b border-token flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-base font-bold txt-primary">Comparador Multi-Trimestre de Estado de Resultados y Flujos</h3>
          <p class="text-xs txt-muted">Cifras en <strong>${esc(mq.unit)}</strong>. Haz clic en cualquier ítem para graficar su evolución histórica.</p>
        </div>
        <a href="/api/companies/${encodeURIComponent(state.currentTicker)}/export-excel" class="btn-soft px-3 py-1.5 text-xs">
          ⬇ Exportar a Excel (.xlsx)
        </a>
      </div>
      <div class="overflow-x-auto">
        <table class="fin-table w-full text-sm text-left">
          <thead class="text-xs uppercase">
            <tr>
              <th class="py-3 px-4">Ítem Financiero</th>
              ${headerCols}
              <th class="py-3 px-3 text-right">Δ QoQ</th>
              <th class="py-3 px-3 text-right">Δ YoY</th>
            </tr>
          </thead>
          <tbody>${bodyRows}</tbody>
        </table>
      </div>
    </div>
  `;
}

function renderTabFundamentalCombined() {
  const el = document.getElementById("tab-fundamental");
  el.innerHTML = buildMultiQuarterHtml() + buildFundamentalHtml();
  drawMultiQuarterChart();
}

window.selectMqRow = (key) => {
  analyticsState.selectedMqKey = key;
  renderTabFundamentalCombined();
};

function drawMultiQuarterChart() {
  const mq = analyticsState.mqData;
  const canvas = document.getElementById("mq-evolution-chart");
  if (!mq || !canvas) return;
  if (analyticsState.mqChartInst) analyticsState.mqChartInst.destroy();

  const row = mq.rows.find((r) => r.key === analyticsState.selectedMqKey) || mq.rows[0];
  const qs = mq.quarters || [];
  const vals = qs.map((q) => row.values[q]);
  const textColor = getCssVar("--chart-text") || "#94a3b8";
  const gridColor = getCssVar("--chart-grid") || "rgba(255,255,255,0.06)";
  const accent = getCssVar("--accent-gold") || "#e2b75b";

  analyticsState.mqChartInst = new Chart(canvas.getContext("2d"), {
    type: "bar",
    data: {
      labels: qs,
      datasets: [
        {
          label: `${row.label} (${mq.unit})`,
          data: vals,
          backgroundColor: vals.map((v, i) => (i === vals.length - 1 ? accent : "rgba(96, 165, 250, 0.55)")),
          borderRadius: 6,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: textColor, font: { size: 12, weight: "600" } }, grid: { color: gridColor } },
        y: { position: "right", ticks: { color: textColor, font: { size: 11 } }, grid: { color: gridColor } },
      },
    },
  });
}


// =========================================================================
// TAB: NOTICIAS, TERMÓMETRO OBJETIVO DE HYPE, HECHOS ESENCIALES E INSIDERS
// =========================================================================
function buildHypeHtml() {
  const h = analyticsState.hypeData;
  if (!h) return `<div class="surface-card p-6 text-sm txt-muted">Sin datos de noticias cargados.</div>`;
  const o = h.objective_metrics || {};
  const score = Math.max(0, Math.min(100, Number(o.hype_score_0_100 ?? 50)));

  const scoreCls =
    score >= 70 ? "pill-warn" : score <= 30 ? "pill-info" : "pill-neutral";

  const srcPills = (o.top_sources || [])
    .map((s) => `<span class="text-[11px] font-semibold px-2.5 py-0.5 rounded-full surface-subtle txt-secondary">${esc(s.source)} (${s.count})</span>`)
    .join("");

  const articlesHtml = (h.articles || [])
    .slice(0, 12)
    .map((a) => {
      const tone = a.tone || "NEUTRO";
      const sCls = tone === "POSITIVO" ? "pill-pos" : tone === "NEGATIVO" ? "pill-neg" : "pill-neutral";
      return `
      <a href="${esc(a.link)}" target="_blank" rel="noopener" class="py-2.5 px-3 flex flex-wrap items-center justify-between gap-2 hover:bg-[var(--brand-soft-bg)] transition">
        <div class="min-w-0 flex-1 space-y-0.5">
          <div class="text-sm font-semibold txt-primary leading-snug">${esc(a.title)}</div>
          <div class="text-[11px] txt-muted">
            <strong class="txt-gold">${esc(a.source)}</strong> · ${esc(a.published_at || "")}
          </div>
        </div>
        <span class="text-[10px] font-bold px-2 py-0.5 rounded-full shrink-0 ${sCls}">${esc(tone)}</span>
      </a>`;
    })
    .join("");

  return `
    <div class="surface-card p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span class="text-[11px] font-bold uppercase tracking-widest txt-gold">Termómetro Objetivo de Prensa (DF · Emol · Pulso · Medios)</span>
          <h3 class="text-base font-bold txt-primary mt-0.5">Nivel de Hype y Cobertura Mediática</h3>
        </div>
        <span class="text-xs font-extrabold px-3 py-1 rounded-full ${scoreCls}">
          Hype ${score}/100 · ${esc(o.objective_state || "NEUTRO")}
        </span>
      </div>

      <!-- Objective Hype Gauge Bar -->
      <div class="space-y-1.5">
        <div class="relative h-3 rounded-full overflow-hidden" style="background:linear-gradient(90deg, #3b82f6 0%, #94a3b8 50%, #f59e0b 78%, #ef4444 100%);">
          <div class="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-4 h-4 rounded-full bg-white border-2 border-slate-900 shadow" style="left:${score}%"></div>
        </div>
        <div class="flex justify-between text-[10px] font-bold uppercase txt-muted">
          <span>0 · Pesimismo / Silencio</span>
          <span>50 · Normal</span>
          <span>100 · Euforia / Sobreexposición</span>
        </div>
      </div>

      <!-- Objective Raw Numbers (NOT black-box!) -->
      <div class="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <div class="surface-subtle p-3.5">
          <span class="block txt-muted font-semibold">Titulares últimos 7 días</span>
          <strong class="text-lg font-num txt-primary">${o.articles_last_7d ?? 0}</strong>
          <span class="block text-[11px] txt-muted">vs prom. semanal ${o.weekly_avg_30d ?? 0} (30d)</span>
        </div>
        <div class="surface-subtle p-3.5">
          <span class="block txt-muted font-semibold">Aceleración de Prensa</span>
          <strong class="text-lg font-num ${(o.coverage_spike_x || 0) >= 1.5 ? "txt-warn" : "txt-primary"}">${o.coverage_spike_x ?? 1}x</strong>
          <span class="block text-[11px] txt-muted">Total 30 días: ${o.articles_last_30d ?? 0} notas</span>
        </div>
        <div class="surface-subtle p-3.5 col-span-2 space-y-1.5">
          <div class="flex justify-between font-semibold">
            <span class="txt-muted">Distribución Objetiva de Tono en Titulares</span>
            <span class="font-num txt-primary">
              <span class="txt-pos">+${o.positive_pct ?? 0}%</span> ·
              <span class="txt-muted">${o.neutral_pct ?? 0}%</span> ·
              <span class="txt-neg">-${o.negative_pct ?? 0}%</span>
            </span>
          </div>
          <div class="w-full h-2.5 rounded-full overflow-hidden flex bg-[var(--border-strong)]">
            <div style="width:${o.positive_pct ?? 0}%;background:#10b981;"></div>
            <div style="width:${o.neutral_pct ?? 0}%;background:#64748b;"></div>
            <div style="width:${o.negative_pct ?? 0}%;background:#ef4444;"></div>
          </div>
          <div class="text-[11px] txt-muted">
            ${o.positive_count ?? 0} positivos · ${o.neutral_count ?? 0} neutros · ${o.negative_count ?? 0} negativos
          </div>
        </div>
      </div>

      ${srcPills ? `<div class="flex flex-wrap items-center gap-1.5 text-xs"><span class="txt-muted font-semibold mr-1">Fuentes:</span>${srcPills}</div>` : ""}

      <!-- Clearly Separated Contrarian Reading -->
      <div class="pill-warn rounded-xl p-3.5 text-xs leading-relaxed">
        <strong class="uppercase tracking-wide block mb-0.5">Lectura Contrarian (referencia sobre los datos objetivos de arriba):</strong>
        <span>${esc(h.contrarian_note || "")}</span>
      </div>

      <!-- Clickable Headlines -->
      <div class="border border-token rounded-xl overflow-hidden">
        <div class="px-3.5 py-2 surface-subtle border-b border-token text-xs font-bold txt-secondary">
          Titulares Recientes (clic para abrir la noticia original)
        </div>
        <div class="hairline-divider max-h-80 overflow-y-auto">
          ${articlesHtml || '<div class="p-4 text-xs txt-muted text-center">Sin titulares recientes encontrados para esta empresa.</div>'}
        </div>
      </div>
    </div>`;
}

function buildHechosHtml() {
  const evs = state.currentEvents || [];
  if (!evs.length) {
    return `<div class="surface-card p-5 text-sm txt-muted">
      <strong class="txt-primary block mb-1">Hechos Esenciales CMF</strong>
      No hay Hechos Esenciales descargados todavía. Usa <strong>⚡ Traer de la CMF</strong> arriba para descargarlos.
    </div>`;
  }
  const items = evs
    .map(
      (ev) => `<div class="surface-subtle p-4 space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-num font-extrabold txt-info">${esc(ev.event_date)}</span>
          <div class="flex items-center gap-2">
            ${ev.download_url ? `<a href="${esc(ev.download_url)}" class="btn-soft px-2.5 py-1 text-xs">⬇ PDF Oficial</a>` : ""}
            <span class="text-xs font-bold px-2.5 py-0.5 rounded-full pill-neutral">${esc(ev.sentiment)}</span>
          </div>
        </div>
        <h4 class="text-sm font-bold txt-primary">${esc(ev.title)}</h4>
        <p class="text-xs txt-secondary">${esc(ev.summary)}</p>
        ${ev.potential_price_impact ? `<p class="text-xs pill-warn rounded-lg p-2"><strong>Impacto estimado:</strong> ${esc(ev.potential_price_impact)}</p>` : ""}
      </div>`
    )
    .join("");
  return `<div class="surface-card p-5 space-y-3">
    <div>
      <span class="text-[11px] font-bold uppercase tracking-widest txt-gold">CMF Chile</span>
      <h3 class="text-base font-bold txt-primary">Hechos Esenciales Oficiales (${evs.length})</h3>
    </div>
    <div class="space-y-2.5">${items}</div>
  </div>`;
}

function buildInsidersHtml() {
  const data = analyticsState.insidersData;
  if (!data) return "";
  const s = data.summary || {};
  const sigCls =
    s.signal === "COMPRADORES NETOS"
      ? "pill-pos"
      : s.signal === "VENDEDORES NETOS"
      ? "pill-neg"
      : "pill-neutral";

  const fmtClp = (v) => (v !== null && v !== undefined ? `$${fmtNum(v)}` : "—");

  const rows = (data.transactions || [])
    .map(
      (t) => `
      <tr>
        <td class="py-2.5 px-3 font-num text-xs font-semibold txt-primary">${esc(t.date)}</td>
        <td class="py-2.5 px-3">
          <div class="text-sm font-semibold txt-primary">${esc(t.person)}</div>
          <div class="text-[11px] txt-muted">${esc(t.relation)}</div>
        </td>
        <td class="py-2.5 px-3">
          <span class="text-xs font-bold px-2.5 py-0.5 rounded-full ${t.tx_type === "COMPRA" ? "pill-pos" : t.tx_type === "VENTA" ? "pill-neg" : "pill-neutral"}">${esc(t.tx_type)}</span>
        </td>
        <td class="py-2.5 px-3 text-right font-num text-xs txt-primary">${fmtNum(t.shares)}</td>
        <td class="py-2.5 px-3 text-right font-num text-xs txt-secondary">${t.unit_price ? `$${fmtNum(t.unit_price, 1)}` : "—"}</td>
        <td class="py-2.5 px-3 text-right font-num text-xs font-bold ${t.tx_type === "COMPRA" ? "txt-pos" : t.tx_type === "VENTA" ? "txt-neg" : "txt-primary"}">${fmtClp(t.amount)}</td>
        <td class="py-2.5 px-3 text-xs txt-muted">${esc(t.notes || "—")}</td>
      </tr>`
    )
    .join("");

  return `
    <div class="surface-card p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span class="text-[11px] font-bold uppercase tracking-widest txt-gold">CMF Chile · Art. 20 Ley 18.045</span>
          <h3 class="text-base font-bold txt-primary mt-0.5">Radar de Insiders (Directores, Ejecutivos y Controladores)</h3>
        </div>
        <div class="flex items-center gap-2">
          <select onchange="changeInsidersDays(this.value)" class="input-field px-2.5 py-1.5 text-xs font-semibold">
            <option value="90" ${analyticsState.insidersDays == 90 ? "selected" : ""}>Últimos 90 días</option>
            <option value="180" ${analyticsState.insidersDays == 180 ? "selected" : ""}>Últimos 6 meses</option>
            <option value="365" ${analyticsState.insidersDays == 365 ? "selected" : ""}>Últimos 12 meses</option>
          </select>
          <span class="text-xs font-bold px-3 py-1.5 rounded-full ${sigCls}">${esc(s.signal)}</span>
        </div>
      </div>

      <div class="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <div class="surface-subtle p-3.5">
          <span class="block txt-muted font-semibold">Compras Insiders</span>
          <strong class="text-base font-num txt-pos">${fmtClp(s.total_buy_clp)}</strong>
          <span class="block text-[11px] txt-muted">${s.buy_count} operaciones</span>
        </div>
        <div class="surface-subtle p-3.5">
          <span class="block txt-muted font-semibold">Ventas Insiders</span>
          <strong class="text-base font-num txt-neg">${fmtClp(s.total_sell_clp)}</strong>
          <span class="block text-[11px] txt-muted">${s.sell_count} operaciones</span>
        </div>
        <div class="surface-subtle p-3.5">
          <span class="block txt-muted font-semibold">Flujo Neto Insiders</span>
          <strong class="text-base font-num ${s.net_flow_clp >= 0 ? "txt-pos" : "txt-neg"}">${s.net_flow_clp >= 0 ? "+" : ""}${fmtClp(s.net_flow_clp)}</strong>
          <span class="block text-[11px] txt-muted">Compras − Ventas</span>
        </div>
        <div class="surface-subtle p-3.5">
          <span class="block txt-muted font-semibold">Total Movimientos</span>
          <strong class="text-base font-num txt-primary">${s.total_transactions}</strong>
          <span class="block text-[11px] txt-muted">Reportados a la CMF</span>
        </div>
      </div>

      <div class="overflow-x-auto border border-token rounded-xl">
        <table class="fin-table w-full text-sm text-left">
          <thead class="text-xs uppercase">
            <tr>
              <th class="py-3 px-3">Fecha</th>
              <th class="py-3 px-3">Persona / Cargo</th>
              <th class="py-3 px-3">Tipo</th>
              <th class="py-3 px-3 text-right">Acciones</th>
              <th class="py-3 px-3 text-right">Precio Unit.</th>
              <th class="py-3 px-3 text-right">Monto (CLP)</th>
              <th class="py-3 px-3">Observación</th>
            </tr>
          </thead>
          <tbody>
            ${rows || '<tr><td colspan="7" class="p-6 text-center text-sm txt-muted">No se registraron transacciones Art. 20 en este período en la CMF.</td></tr>'}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderTabHypeAndInsiders() {
  const el = document.getElementById("tab-hype");
  el.innerHTML = buildHypeHtml() + buildHechosHtml() + buildInsidersHtml();
}

window.changeInsidersDays = (d) => {
  analyticsState.insidersDays = Number(d);
  analyticsState.insidersData = null;
  window.loadAnalyticsTab("hype");
};

// =========================================================================
// TAB: CHATBOT "PREGÚNTALE AL BALANCE" (AHORRO DE TOKENS + CITAS CLICABLES)
// =========================================================================
function renderTabChat() {
  const el = document.getElementById("tab-chat");
  const ticker = state.currentTicker;
  const msgs = analyticsState.chatMessages[ticker] || [];

  const quickPrompts = [
    "¿Cuánto de la deuda vence en los próximos 12 meses y en qué moneda (UF/USD)?",
    "¿Hay señales de maquillaje contable o efectos no recurrentes este trimestre?",
    "¿Qué explica la variación de márgenes y del flujo de caja libre?",
    "¿Qué política de dividendos y CapEx proyecta la gerencia?",
  ];

  const msgsHtml = msgs.length
    ? msgs
        .map((m) => {
          if (m.role === "user") {
            return `<div class="flex justify-end"><div class="max-w-xl rounded-2xl px-4 py-3 text-sm font-medium pill-gold">${esc(m.text)}</div></div>`;
          }
          const cits = (m.citations || []).map((c) => renderCitationBadge(c)).join(" ");
          const tokBadge = m.tokens?.total
            ? `<span class="text-[10px] font-num txt-muted">${fmtNum(m.tokens.total)} tokens (${m.mode === "PROFUNDO_PDF_COMPLETO" ? "PDF Completo" : "Modo Ahorro"})</span>`
            : "";
          return `
          <div class="flex justify-start">
            <div class="max-w-3xl surface-subtle rounded-2xl px-4 py-3.5 space-y-2.5">
              <div class="text-sm txt-primary whitespace-pre-line leading-relaxed">${esc(m.text)}</div>
              <div class="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-token">
                <div class="flex flex-wrap gap-1.5">${cits || '<span class="text-[11px] txt-muted">Basado en reporte y estados trimestrales</span>'}</div>
                ${tokBadge}
              </div>
            </div>
          </div>`;
        })
        .join("")
    : `<div class="text-center py-8 space-y-3">
        <div class="text-sm font-semibold txt-primary">Haz cualquier pregunta sobre los balances, notas o resultados de ${esc(ticker.replace(".SN", ""))}</div>
        <p class="text-xs txt-muted max-w-lg mx-auto">
          <strong>Modo Ahorro Inteligente activo:</strong> busca localmente las páginas relevantes del PDF antes de consultar a Gemini (~2K–4K tokens por pregunta, ahorra ~90% de cuota gratuita).
        </p>
        <div class="flex flex-wrap justify-center gap-2 pt-2">
          ${quickPrompts.map((q) => `<button onclick="sendChatQuestion('${esc(q)}')" class="btn-secondary px-3 py-1.5 text-xs text-left">${esc(q)}</button>`).join("")}
        </div>
      </div>`;

  el.innerHTML = `
    <div class="surface-card flex flex-col overflow-hidden" style="min-height: 460px;">
      <div class="px-5 py-3.5 border-b border-token flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 class="text-base font-bold txt-primary">Pregúntale al Balance · ${esc(ticker.replace(".SN", ""))}</h3>
          <p class="text-xs txt-muted">Respuestas con citas clicables que abren la página exacta del PDF CMF.</p>
        </div>
        <label class="inline-flex items-center gap-2 text-xs font-semibold txt-secondary cursor-pointer surface-subtle px-3 py-1.5">
          <input type="checkbox" ${analyticsState.chatDeepPdf ? "checked" : ""} onchange="analyticsState.chatDeepPdf = this.checked" class="w-3.5 h-3.5 rounded" />
          <span>Modo Profundo (PDF completo · usa más tokens)</span>
        </label>
      </div>

      <div id="chat-messages-box" class="flex-1 p-5 space-y-4 overflow-y-auto max-h-[460px]">
        ${msgsHtml}
      </div>

      <form onsubmit="handleChatSubmit(event)" class="p-4 border-t border-token flex items-center gap-2.5 surface-subtle rounded-none border-x-0 border-b-0">
        <input id="chat-input" type="text" required placeholder="Ej. ¿Cómo evolucionaron las cuentas por cobrar o los covenants de deuda?"
          class="input-field flex-1 px-4 py-2.5 text-sm" />
        <button id="btn-chat-send" type="submit" class="btn-primary px-5 py-2.5 text-sm">Preguntar</button>
      </form>
    </div>
  `;
  const box = document.getElementById("chat-messages-box");
  if (box) box.scrollTop = box.scrollHeight;
}

window.handleChatSubmit = (e) => {
  e.preventDefault();
  const inp = document.getElementById("chat-input");
  const q = inp.value.trim();
  if (!q) return;
  inp.value = "";
  sendChatQuestion(q);
};

window.sendChatQuestion = async function (question) {
  const ticker = state.currentTicker;
  if (!ticker) return;
  analyticsState.chatMessages[ticker] = analyticsState.chatMessages[ticker] || [];
  const history = analyticsState.chatMessages[ticker].map((m) => ({ role: m.role, text: m.text }));
  analyticsState.chatMessages[ticker].push({ role: "user", text: question });
  renderTabChat();

  const btn = document.getElementById("btn-chat-send");
  if (btn) { btn.disabled = true; btn.textContent = "Pensando..."; }

  try {
    const res = await apiFetch(`/api/companies/${encodeURIComponent(ticker)}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question,
        period: state.currentPeriod,
        history,
        deep_full_pdf: analyticsState.chatDeepPdf,
      }),
    });
    analyticsState.chatMessages[ticker].push({
      role: "assistant",
      text: res.answer,
      citations: res.citations || [],
      tokens: res.tokens,
      mode: res.mode_used,
    });
  } catch (err) {
    analyticsState.chatMessages[ticker].push({
      role: "assistant",
      text: `Error consultando a Gemini: ${err.message}`,
      citations: [],
    });
  } finally {
    renderTabChat();
  }
};

// =========================================================================
// SECTION: ANÁLISIS CONJUNTO POR RUBRO (PONDERADO POR VOLUMEN Y CAP.)
// =========================================================================
window.initRubrosSection = async function () {
  if (!analyticsState.sectorsList.length) {
    try {
      analyticsState.sectorsList = await apiFetch("/api/sectors");
    } catch (err) {
      showToast(`Error cargando rubros: ${err.message}`, true);
      return;
    }
  }
  renderSectorPills();
  if (!analyticsState.sectorData) {
    await selectSector(analyticsState.activeSectorKey);
  } else {
    renderSectorView();
  }
};

function renderSectorPills() {
  const wrap = document.getElementById("sector-pills");
  if (!wrap) return;
  wrap.innerHTML = analyticsState.sectorsList
    .map(
      (s) => `<button onclick="selectSector('${esc(s.key)}')" class="bucket-pill ${
        s.key === analyticsState.activeSectorKey ? "bucket-pill-active" : ""
      }">${esc(s.label)} <span class="opacity-70 font-num text-xs">(${s.count})</span></button>`
    )
    .join("");
}

window.selectSector = async function (sectorKey) {
  analyticsState.activeSectorKey = sectorKey;
  analyticsState.sectorAiText = null;
  renderSectorPills();
  const el = document.getElementById("sector-content");
  el.innerHTML = `<div class="surface-card p-10 text-center text-sm txt-muted">Calculando promedios ponderados por volumen y capitalización del rubro... (10–15 seg primera vez)</div>`;
  try {
    analyticsState.sectorData = await apiFetch(`/api/sectors/${encodeURIComponent(sectorKey)}`);
    renderSectorView();
  } catch (err) {
    el.innerHTML = `<div class="surface-card p-6 text-sm pill-neg">Error analizando rubro: ${esc(err.message)}</div>`;
  }
};

window.setSectorWeightMode = (m) => {
  analyticsState.sectorWeightMode = m;
  renderSectorView();
};

window.runSectorAiBriefing = async function () {
  if (!analyticsState.activeSectorKey) return;
  setGlobalProgress(true, "Generando tesis estratégica del rubro con IA...");
  try {
    const res = await apiFetch(`/api/sectors/${encodeURIComponent(analyticsState.activeSectorKey)}/ai-briefing`, {
      method: "POST",
    });
    analyticsState.sectorAiText = res.briefing;
    renderSectorView();
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setGlobalProgress(false);
  }
};

function renderSectorView() {
  const el = document.getElementById("sector-content");
  const d = analyticsState.sectorData;
  if (!d) return;

  const wm = analyticsState.sectorWeightMode;
  const agg = wm === "vol" ? d.vol_weighted : wm === "cap" ? d.cap_weighted : d.medians;
  const modeLabel =
    wm === "vol"
      ? "Ponderado por Volumen Transado (Flujo Real)"
      : wm === "cap"
      ? "Ponderado por Capitalización Bursátil"
      : "Mediana del Rubro";

  const fmtMM = (v) => {
    if (!v) return "—";
    if (v >= 1e12) return `$${(v / 1e12).toFixed(2)} B`;
    if (v >= 1e9) return `$${(v / 1e9).toFixed(1)} MM`;
    return `$${(v / 1e6).toFixed(0)} M`;
  };

  const rowsHtml = (d.companies || [])
    .map((c) => {
      const disc = c.pe_vs_sector_pct;
      const discBadge =
        disc === null || disc === undefined
          ? `<span class="txt-muted">—</span>`
          : disc <= -10
          ? `<span class="text-xs font-num font-bold px-2 py-0.5 rounded-full pill-pos">${disc}% (Barata)</span>`
          : disc >= 15
          ? `<span class="text-xs font-num font-bold px-2 py-0.5 rounded-full pill-neg">+${disc}% (Prima)</span>`
          : `<span class="text-xs font-num txt-secondary">${disc > 0 ? "+" : ""}${disc}%</span>`;

      return `
      <tr class="cursor-pointer" onclick="openCompanyInCmf('${esc(c.ticker)}')">
        <td class="py-3 px-4">
          <div class="font-num font-bold text-sm txt-primary">${esc(c.nemo)} <span class="text-[10px] font-sans px-1.5 py-0.5 rounded pill-neutral">${esc(c.index_group)}</span></div>
          <div class="text-xs txt-muted truncate max-w-[210px]">${esc(c.name)}</div>
        </td>
        <td class="py-3 px-3 text-right font-num font-bold txt-primary">${c.price ? `$${fmtNum(c.price)}` : "—"}<div class="text-[11px]">${fmtPct(c.change_1d_pct)}</div></td>
        <td class="py-3 px-3 text-right font-num text-xs txt-gold font-bold">${c.weight_vol_pct}%<div class="text-[10px] txt-muted">${fmtMM(c.avg_daily_vol_clp)}/d</div></td>
        <td class="py-3 px-3 text-right font-num text-xs txt-secondary">${c.weight_mcap_pct}%</td>
        <td class="py-3 px-3 text-right font-num font-bold txt-primary">${c.pe ? `${c.pe}x` : "—"}</td>
        <td class="py-3 px-3 text-right">${discBadge}</td>
        <td class="py-3 px-3 text-right font-num txt-secondary">${c.ev_ebitda ? `${c.ev_ebitda}x` : "—"}</td>
        <td class="py-3 px-3 text-right font-num txt-secondary">${c.pbv ? `${c.pbv}x` : "—"}</td>
        <td class="py-3 px-3 text-right font-num ${c.roe_pct >= 12 ? "txt-pos font-bold" : "txt-primary"}">${c.roe_pct !== null && c.roe_pct !== undefined ? `${c.roe_pct}%` : "—"}</td>
        <td class="py-3 px-3 text-right font-num txt-gold">${c.div_yield_pct !== null && c.div_yield_pct !== undefined ? `${c.div_yield_pct}%` : "—"}</td>
      </tr>`;
    })
    .join("");

  el.innerHTML = `
    <!-- Weighting Switcher & Aggregate KPIs -->
    <div class="surface-card p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span class="text-[11px] font-bold uppercase tracking-wider txt-gold">${esc(d.sector_label)} · ${d.company_count} emisores</span>
          <h2 class="text-lg font-bold txt-primary">${modeLabel}</h2>
        </div>
        <div class="flex items-center gap-1.5 text-xs">
          <button onclick="setSectorWeightMode('vol')" class="px-3 py-1.5 rounded-lg font-semibold ${wm === "vol" ? "btn-primary" : "btn-secondary"}">Ponderado Volumen</button>
          <button onclick="setSectorWeightMode('cap')" class="px-3 py-1.5 rounded-lg font-semibold ${wm === "cap" ? "btn-primary" : "btn-secondary"}">Ponderado Cap.</button>
          <button onclick="setSectorWeightMode('median')" class="px-3 py-1.5 rounded-lg font-semibold ${wm === "median" ? "btn-primary" : "btn-secondary"}">Mediana</button>
        </div>
      </div>

      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
        <div class="surface-subtle p-3.5"><span class="block txt-muted font-semibold">P/U Rubro</span><strong class="text-lg font-num txt-primary">${agg.pe ? `${agg.pe}x` : "—"}</strong></div>
        <div class="surface-subtle p-3.5"><span class="block txt-muted font-semibold">EV / EBITDA</span><strong class="text-lg font-num txt-primary">${agg.ev_ebitda ? `${agg.ev_ebitda}x` : "—"}</strong></div>
        <div class="surface-subtle p-3.5"><span class="block txt-muted font-semibold">P / Valor Libro</span><strong class="text-lg font-num txt-primary">${agg.pbv ? `${agg.pbv}x` : "—"}</strong></div>
        <div class="surface-subtle p-3.5"><span class="block txt-muted font-semibold">ROE Rubro</span><strong class="text-lg font-num txt-pos">${agg.roe_pct !== null && agg.roe_pct !== undefined ? `${agg.roe_pct}%` : "—"}</strong></div>
        <div class="surface-subtle p-3.5"><span class="block txt-muted font-semibold">Div. Yield</span><strong class="text-lg font-num txt-gold">${agg.div_yield_pct !== null && agg.div_yield_pct !== undefined ? `${agg.div_yield_pct}%` : "—"}</strong></div>
        <div class="surface-subtle p-3.5"><span class="block txt-muted font-semibold">Volumen Diario</span><strong class="text-base font-num txt-primary">${fmtMM(d.total_daily_vol_clp)}</strong></div>
      </div>
    </div>

    ${
      analyticsState.sectorAiText
        ? `<div class="surface-card p-5 pill-gold space-y-2">
             <div class="text-xs font-extrabold uppercase tracking-wider">✦ Tesis IA del Rubro — ${esc(d.sector_label)}</div>
             <div class="text-sm txt-primary whitespace-pre-line leading-relaxed">${esc(analyticsState.sectorAiText)}</div>
           </div>`
        : ""
    }

    <!-- Sector Valuation Comparison Chart -->
    <div class="surface-card p-5 space-y-2">
      <h3 class="text-sm font-bold txt-primary">Comparativa P/U del Rubro vs. Promedio Ponderado (${agg.pe ? `${agg.pe}x` : "N/D"})</h3>
      <div class="h-56"><canvas id="sector-pe-chart"></canvas></div>
    </div>

    <!-- Full Sector Weighted Table -->
    <div class="surface-card overflow-hidden">
      <div class="overflow-x-auto">
        <table class="fin-table w-full text-sm text-left">
          <thead class="text-xs uppercase">
            <tr>
              <th class="py-3 px-4">Empresa</th>
              <th class="py-3 px-3 text-right">Precio / Hoy</th>
              <th class="py-3 px-3 text-right">Peso Vol.</th>
              <th class="py-3 px-3 text-right">Peso Cap.</th>
              <th class="py-3 px-3 text-right">P/U</th>
              <th class="py-3 px-3 text-right">vs. Rubro</th>
              <th class="py-3 px-3 text-right">EV/EBITDA</th>
              <th class="py-3 px-3 text-right">P/BV</th>
              <th class="py-3 px-3 text-right">ROE</th>
              <th class="py-3 px-3 text-right">Div. Yield</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </div>
  `;

  drawSectorChart();
}

function drawSectorChart() {
  const d = analyticsState.sectorData;
  const canvas = document.getElementById("sector-pe-chart");
  if (!d || !canvas) return;
  if (analyticsState.sectorChartInst) analyticsState.sectorChartInst.destroy();

  const wm = analyticsState.sectorWeightMode;
  const refPe = (wm === "vol" ? d.vol_weighted.pe : wm === "cap" ? d.cap_weighted.pe : d.medians.pe) || null;
  const valid = (d.companies || []).filter((c) => c.pe !== null);
  const textColor = getCssVar("--chart-text") || "#b8aea0";
  const gridColor = getCssVar("--chart-grid") || "rgba(246,242,234,0.065)";
  const accent = getCssVar("--accent-gold") || "#e09d4a";

  const datasets = [
    {
      type: "bar",
      label: "P/U (veces)",
      data: valid.map((c) => c.pe),
      backgroundColor: valid.map((c) => (refPe && c.pe < refPe ? "rgba(74, 222, 128, 0.72)" : "rgba(224, 157, 74, 0.72)")),
      borderRadius: 6,
    },
  ];
  if (refPe) {
    datasets.push({
      type: "line",
      label: `Promedio Rubro (${refPe}x)`,
      data: valid.map(() => refPe),
      borderColor: accent,
      borderDash: [5, 4],
      borderWidth: 2,
      pointRadius: 0,
    });
  }

  analyticsState.sectorChartInst = new Chart(canvas.getContext("2d"), {
    type: "bar",
    data: { labels: valid.map((c) => c.nemo), datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: textColor, font: { size: 12 } } } },
      scales: {
        x: { ticks: { color: textColor, font: { size: 11, weight: "600" } }, grid: { display: false } },
        y: { position: "right", ticks: { color: textColor }, grid: { color: gridColor } },
      },
    },
  });
}
