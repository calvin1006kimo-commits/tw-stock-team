const SESSION_LABELS = {
  close: "🔔 14:30 收盤報",
  evening: "🌙 21:00 晚報",
  midnight: "🛌 00:00 睡前報",
  morning: "☀️ 06:00 早報",
};

function getLatestAvailableSession(dateMeta) {
  if (!dateMeta) return "evening";
  if (dateMeta.has_morning) return "morning";
  if (dateMeta.has_midnight) return "midnight";
  if (dateMeta.has_evening) return "evening";
  if (dateMeta.has_close) return "close";
  return "evening";
}

function getDefaultSessionByTime(latestDateMeta) {
  // Compute current hour in Asia/Taipei (UTC+8) regardless of browser timezone
  const now = new Date();
  const twHour = (now.getUTCHours() + 8) % 24;
  const twMin = now.getUTCMinutes();
  const twMins = twHour * 60 + twMin;
  let preferred = "morning";
  if (twMins >= 21 * 60) {
    preferred = "evening";
  } else if (twMins >= 14 * 60 + 30) {
    preferred = "close";
  } else if (twMins < 6 * 60) {
    preferred = "midnight";
  } else {
    preferred = "morning";
  }

  // Fallback gracefully if the preferred session isn't generated yet for the latest date
  if (latestDateMeta) {
    const has = {
      close: Boolean(latestDateMeta.has_close),
      evening: Boolean(latestDateMeta.has_evening),
      midnight: Boolean(latestDateMeta.has_midnight),
      morning: Boolean(latestDateMeta.has_morning),
    };
    if (!has[preferred]) {
      if (preferred === "close" && has.morning) return "morning";
      if (preferred === "morning" && has.midnight) return "midnight";
      if (has.evening) return "evening";
      if (has.close) return "close";
    }
  }
  return preferred;
}

const state = {
  session: "evening",
  date: null,
  dates: [],
  stocks: [],
  rankings: [],
  rankDim: "total",
  rankTier: "all",
  overview: null,
  backtest: null,
  staticMode: false,
};

function fmtSigned(num, suffix = "%") {
  const n = Number(num || 0);
  const sign = n > 0 ? "+" : "";
  return `${sign}${n.toFixed(2)}${suffix}`;
}

function clsSign(num) {
  const n = Number(num || 0);
  if (n > 0) return "up";
  if (n < 0) return "down";
  return "";
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.add("hidden"), 3400);
}

async function _staticFallbackGet(url) {
  const u = new URL(url, window.location.href);
  const p = u.pathname;
  if (p.endsWith("/api/dates")) return (await fetch("./api/dates.json")).json();
  if (p.endsWith("/api/stocks")) return (await fetch("./api/stocks.json")).json();
  if (p.endsWith("/api/rankings")) return (await fetch("./api/rankings.json")).json();
  if (p.endsWith("/api/backtest")) return (await fetch("./api/backtest.json")).json();
  if (p.endsWith("/api/overview")) {
    const sess = u.searchParams.get("session") || "evening";
    const d = u.searchParams.get("date");
    if (d) {
      const r = await fetch(`./api/overview_${d}_${sess}.json`);
      if (r.ok) return r.json();
    }
    const r2 = await fetch(`./api/overview_latest_${sess}.json`);
    if (r2.ok) return r2.json();
    return (await fetch("./api/overview_latest_evening.json")).json();
  }
  if (p.endsWith("/api/diagnose") || p.includes("/api/stock/")) {
    let q = u.searchParams.get("q") || decodeURIComponent(p.split("/api/stock/")[1] || "");
    q = q.trim();
    const match = (state.stocks || []).find(
      (s) => s.code === q || s.name === q || s.name.includes(q)
    );
    const code = match ? match.code : q;
    const r = await fetch(`./api/stock_${encodeURIComponent(code)}.json`);
    if (r.ok) return r.json();
    return { error: `靜態雲端版目前收錄 32 檔熱門臺股，找不到「${q}」。請輸入清單內股號或股名（如 2317、鴻海、2330）。` };
  }
  return { error: "靜態模式不支援此端點" };
}

async function apiGet(url) {
  if (state.staticMode) return _staticFallbackGet(url);
  try {
    const r = await fetch(url);
    const ct = r.headers.get("content-type") || "";
    if (!r.ok || !ct.includes("application/json")) {
      state.staticMode = true;
      return _staticFallbackGet(url);
    }
    return r.json();
  } catch {
    state.staticMode = true;
    return _staticFallbackGet(url);
  }
}

async function apiPost(url, body = {}) {
  if (state.staticMode) {
    showToast("目前為 GitHub Pages 雲端靜態版，報告由 GitHub Actions 每日 21:00 / 00:00 / 06:00 自動更新！");
    return { ok: false, static: true };
  }
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return r.json();
}

function barColorForScore(score) {
  if (score <= 25) return "#38bdf8";
  if (score <= 45) return "#60a5fa";
  if (score <= 65) return "#a3e635";
  if (score <= 82) return "#f59e0b";
  return "#ef4444";
}

async function loadDates() {
  const data = await apiGet("/api/dates");
  state.dates = data.dates || [];
  const sel = document.getElementById("date-select");
  sel.innerHTML = state.dates
    .map((d) => `<option value="${d.trade_date}">${d.trade_date}</option>`)
    .join("");
  if (!state.date && state.dates.length > 0) {
    state.date = state.dates[0].trade_date;
  }
  if (state.date) sel.value = state.date;
}

async function loadOverview() {
  const q = new URLSearchParams({ session: state.session });
  if (state.date) q.set("date", state.date);
  const data = await apiGet(`/api/overview?${q.toString()}`);
  if (data.error) {
    showToast(data.error);
    return;
  }
  state.overview = data;
  renderOverview(data);
  const dtAll = data.report.day_trade_picks || [];
  const dtUnder = dtAll.filter((p) => Number(p.close) < 200);
  const dtOver = dtAll.filter((p) => Number(p.close) >= 200);
  const cUnder = document.getElementById("count-under-200");
  const cOver = document.getElementById("count-over-200");
  if (cUnder) cUnder.textContent = `${dtUnder.length} 檔`;
  if (cOver) cOver.textContent = `${dtOver.length} 檔`;
  renderPickCards("day-trade-under-200", dtUnder, "day_trade");
  renderPickCards("day-trade-over-200", dtOver, "day_trade");
  renderPickCards("swing-cards", data.report.swing_picks, "swing");
  renderNewsRadar(data.report.news_intel || {});
}

const DIM_META = {
  total: { label: "綜合評分", getScore: (p) => Number(p.total_score || 0), reasonKey: null },
  chip: { label: "籌碼面", getScore: (p) => Number((p.scores && p.scores.chip) || 0), reasonKey: "chip" },
  chart: { label: "技術線圖", getScore: (p) => Number((p.scores && p.scores.chart) || 0), reasonKey: "chart" },
  price_volume: { label: "價量動能", getScore: (p) => Number((p.scores && p.scores.price_volume) || 0), reasonKey: "price_volume" },
  news: { label: "消息題材", getScore: (p) => Number((p.scores && p.scores.news) || 0), reasonKey: "news" },
  temp: { label: "人氣溫度", getScore: (p) => Number((p.stock_thermometer && p.stock_thermometer.score) || 0), reasonKey: null },
};

async function loadRankings() {
  const q = state.date ? `?date=${encodeURIComponent(state.date)}` : "";
  const data = await apiGet(`/api/rankings${q}`);
  state.rankings = data.items || [];
  renderRankings();
}

function renderRankings() {
  const el = document.getElementById("rankings-cards");
  if (!el) return;
  const meta = DIM_META[state.rankDim] || DIM_META.total;
  let list = [...(state.rankings || [])];

  if (state.rankTier === "under_200") {
    list = list.filter((p) => Number(p.close) < 200);
  } else if (state.rankTier === "over_200") {
    list = list.filter((p) => Number(p.close) >= 200);
  }

  list.sort((a, b) => meta.getScore(b) - meta.getScore(a) || b.total_score - a.total_score);

  const badge = document.getElementById("rankings-count-badge");
  if (badge) badge.textContent = `${meta.label}排序・共 ${list.length} 檔`;

  if (list.length === 0) {
    el.innerHTML = `<div class="card"><p class="muted">目前篩選條件下無符合標的。</p></div>`;
    return;
  }

  el.innerHTML = list
    .map((p, idx) => {
      const rank = idx + 1;
      const focusScore = meta.getScore(p);
      const focusUnit = state.rankDim === "temp" ? "°" : " 分";
      const focusReason = meta.reasonKey && p.reasons && p.reasons[meta.reasonKey]
        ? p.reasons[meta.reasonKey]
        : p.action_note;
      return `
      <article class="pick-card" onclick="openStockModal('${p.code}')">
        <div class="pick-top">
          <div>
            <span class="rank-badge ${rank <= 3 ? "top3" : ""}">#${rank}</span>
            <span class="pick-code">${p.code} ${p.name}</span>
            <span class="pick-sector">${p.sector}</span>
            <div class="muted" style="margin-top:3px;">
              收盤 <strong class="${clsSign(p.change_pct)}">${p.close} (${fmtSigned(p.change_pct)})</strong>
              ・ 綜合 ${p.total_score} 分 ・ 個股溫度 ${p.stock_thermometer.emoji} ${p.stock_thermometer.score}°
            </div>
          </div>
          <div class="score-chip">${meta.label} ${focusScore.toFixed(1)}${focusUnit}</div>
        </div>

        <div class="focus-reason">💡 <strong>${meta.label}重點：</strong>${focusReason}</div>

        <div class="price-plan-grid">
          <div class="pp-box">
            <div class="pp-label">建議買進區間（上限 ${p.chase_limit}）</div>
            <div class="pp-val">${p.entry_low} ～ ${p.entry_high}</div>
          </div>
          <div class="pp-box">
            <div class="pp-label">目標 T1 / 停損價</div>
            <div class="pp-val"><span class="up">${p.target_1}</span> / <span class="down">${p.stop_loss}</span></div>
          </div>
        </div>

        <div class="subscores">
          <div class="subscore-item ${state.rankDim === "chip" ? "highlight" : ""}"><span>籌碼</span><strong>${p.scores.chip}</strong></div>
          <div class="subscore-item ${state.rankDim === "chart" ? "highlight" : ""}"><span>線圖</span><strong>${p.scores.chart}</strong></div>
          <div class="subscore-item ${state.rankDim === "price_volume" ? "highlight" : ""}"><span>價量</span><strong>${p.scores.price_volume}</strong></div>
          <div class="subscore-item ${state.rankDim === "news" ? "highlight" : ""}"><span>消息</span><strong>${p.scores.news}</strong></div>
        </div>

        <div style="display:flex; flex-wrap:wrap; gap:6px;">
          ${(p.chip_trend_tags || []).map((t) => `<span class="pill pill-neutral">${t}</span>`).join("")}
        </div>
      </article>`;
    })
    .join("");
}

async function loadBacktest() {
  const data = await apiGet("/api/backtest");
  state.backtest = data;
  renderBacktest(data);
}

function renderOverview(data) {
  const rep = data.report;
  const thermo = rep.thermometer;

  // Banner
  const pill = document.getElementById("session-pill");
  if (rep.session === "morning") {
    pill.textContent = "☀️ 06:00 早報";
    pill.className = "pill pill-morning";
  } else if (rep.session === "midnight") {
    pill.textContent = "🛌 00:00 睡前報";
    pill.className = "pill pill-midnight";
  } else if (rep.session === "close") {
    pill.textContent = "🔔 14:30 收盤報";
    pill.className = "pill pill-close";
  } else {
    pill.textContent = "🌙 21:00 晚報";
    pill.className = "pill pill-evening";
  }
  document.getElementById("market-summary-text").textContent = rep.market_summary;
  const modeBadge = rep.data_mode === "live" ? "🟢 LIVE 真實行情" : "🟡 離線模擬資料";
  document.getElementById("report-meta").textContent = `日期 ${rep.trade_date} ・ 產出 ${rep.generated_at} ・ ${modeBadge}`;

  // Data Validator QA Bar
  const vBar = document.getElementById("validator-bar");
  const val = rep.validation;
  if (vBar && val && val.summary) {
    vBar.classList.remove("hidden", "status-pass", "status-warn", "status-fail");
    const st = (val.status || "PASS").toLowerCase();
    vBar.classList.add(`status-${st}`);
    const vBadge = document.getElementById("validator-badge");
    vBadge.textContent = val.badge_text || "✅ 驗證通過";
    vBadge.className = `pill ${st === "pass" ? "pill-down" : st === "warn" ? "pill-morning" : "pill-up"}`;
    document.getElementById("validator-summary").textContent = val.summary;
    document.getElementById("validator-checks").innerHTML = (val.checks || [])
      .map((c) => {
        const icon = c.status === "PASS" ? "✅" : c.status === "WARN" ? "⚠️" : "❌";
        return `<div class="v-check-item"><strong>${icon} ${c.name}</strong><span class="muted">${c.detail}</span></div>`;
      })
      .join("");
  } else if (vBar) {
    vBar.classList.add("hidden");
  }

  // Thermometer Gauge
  const score = Number(thermo.score || 50);
  const deg = -90 + (score / 100) * 180;
  document.getElementById("gauge-needle").setAttribute("transform", `rotate(${deg.toFixed(1)} 130 130)`);
  document.getElementById("thermo-score").textContent = score.toFixed(1);
  document.getElementById("thermo-zone-badge").textContent = `${thermo.emoji || "🌡️"} ${thermo.zone}`;
  document.getElementById("risk-guidance-text").textContent = rep.risk_guidance || thermo.guidance;

  const deltaEl = document.getElementById("thermo-delta");
  if ((rep.session === "morning" || rep.session === "midnight") && thermo.morning_delta) {
    const d = Number(thermo.morning_delta);
    const lbl = rep.session === "midnight" ? "睡前修正" : "隔夜修正";
    deltaEl.textContent = `${d > 0 ? "+" : ""}${d.toFixed(1)}° ${lbl}`;
    deltaEl.className = `delta-badge ${d >= 0 ? "pill-up" : "pill-down"}`;
  } else {
    deltaEl.className = "delta-badge hidden";
  }

  // 5-Factor Breakdown
  const fList = document.getElementById("thermo-factors");
  fList.innerHTML = (thermo.factors || [])
    .map(
      (f) => `
      <div class="factor-row">
        <div class="factor-top">
          <span><strong>${f.name}</strong> <span class="muted">(${f.weight}%)</span></span>
          <span><strong>${Number(f.score).toFixed(1)}</strong> ・ <span class="muted">${f.detail}</span></span>
        </div>
        <div class="factor-bar-bg">
          <div class="factor-bar-fill" style="width:${f.score}%; background:${barColorForScore(f.score)}"></div>
        </div>
      </div>`
    )
    .join("");

  // Global & Night Session Card
  const g = (rep.session === "morning" || rep.session === "midnight") && rep.global_context && rep.global_context.sp500_pct !== undefined
    ? rep.global_context
    : data.global_latest || {};

  const biasEl = document.getElementById("global-bias-badge");
  const tx = Number(g.tx_night_pct || 0);
  if (tx >= 0.45) {
    biasEl.textContent = "盤前偏多";
    biasEl.className = "pill pill-up";
  } else if (tx <= -0.45) {
    biasEl.textContent = "盤前偏空";
    biasEl.className = "pill pill-down";
  } else {
    biasEl.textContent = "盤前中性";
    biasEl.className = "pill pill-neutral";
  }

  const gmItems = [
    { label: "台指期夜盤", val: fmtSigned(g.tx_night_pct), cls: clsSign(g.tx_night_pct) },
    { label: "費城半導體", val: fmtSigned(g.sox_pct), cls: clsSign(g.sox_pct) },
    { label: "台積電 ADR", val: fmtSigned(g.tsm_adr_pct), cls: clsSign(g.tsm_adr_pct) },
    { label: "S&P 500", val: fmtSigned(g.sp500_pct), cls: clsSign(g.sp500_pct) },
    { label: "Nasdaq", val: fmtSigned(g.nasdaq_pct), cls: clsSign(g.nasdaq_pct) },
    { label: "USD / TWD", val: Number(g.usdtwd || 32.15).toFixed(2), cls: "" },
  ];
  document.getElementById("global-metrics").innerHTML = gmItems
    .map(
      (m) => `
      <div class="gm-item">
        <div class="gm-label">${m.label}</div>
        <div class="gm-val ${m.cls}">${m.val}</div>
      </div>`
    )
    .join("");
  document.getElementById("global-summary").textContent = g.summary || "尚無國際盤摘要";
  document.getElementById("global-headlines").innerHTML = (g.headlines || [])
    .map((h) => `<li>${h}</li>`)
    .join("");

  // TAIEX Inline KPI
  document.getElementById("taiex-kpi").innerHTML = `
    <span class="pill ${clsSign(thermo.taiex_change_pct) === "up" ? "pill-up" : "pill-down"}">
      加權 ${Number(thermo.taiex_close || 0).toLocaleString()} (${fmtSigned(thermo.taiex_change_pct)})
    </span>`;

  // Draw 30-day trend chart
  drawTrendChart(data.thermometer_trend || []);

  // Quick Preview Lists (show top 2 under 200 + top 2 over 200 in overview)
  const dtU = (rep.day_trade_picks || []).filter((p) => Number(p.close) < 200).slice(0, 2);
  const dtO = (rep.day_trade_picks || []).filter((p) => Number(p.close) >= 200).slice(0, 2);
  renderMiniList("overview-daytrade-list", dtU.concat(dtO));
  renderMiniList("overview-swing-list", rep.swing_picks.slice(0, 4));
}

function renderMiniList(containerId, picks) {
  const el = document.getElementById(containerId);
  if (!picks || picks.length === 0) {
    el.innerHTML = `<p class="muted">今日無符合門檻之標的</p>`;
    return;
  }
  el.innerHTML = picks
    .map(
      (p) => `
      <div class="mini-pick" onclick="openStockModal('${p.code}')">
        <div>
          <strong>${p.code} ${p.name}</strong>
          <span class="pick-sector">${p.sector}</span>
          <div class="muted">綜合 ${p.total_score} 分 ・ 個股溫度 ${p.stock_thermometer.score}°</div>
        </div>
        <div class="mini-pick-prices">
          <div>收 <strong class="${clsSign(p.change_pct)}">${p.close} (${fmtSigned(p.change_pct)})</strong></div>
          <div class="muted">買 ${p.entry_low}–${p.entry_high} ｜ 賣 <span class="up">${p.target_1}</span></div>
        </div>
      </div>`
    )
    .join("");
}

function renderNewsRadar(ni) {
  const kpiEl = document.getElementById("news-kpi-grid");
  if (!kpiEl) return;
  if (!ni || (!ni.themes && !ni.bullish_picks)) {
    kpiEl.innerHTML = `<div class="card"><p class="muted">此日期報告尚無消息面題材雷達資料，請切換至最新日期或同步最新資料。</p></div>`;
    return;
  }

  document.getElementById("news-updated-at").textContent = `更新時間 ${ni.updated_at || "--"}`;
  const sent = Number(ni.market_news_sentiment || 50);
  kpiEl.innerHTML = [
    { label: "主動搜集新聞總數", val: `${ni.total_articles || 0} 則`, cls: "" },
    { label: "利多偏多新聞", val: `${ni.bullish_news_count || 0} 則`, cls: "up" },
    { label: "利空警戒新聞", val: `${ni.bearish_news_count || 0} 則`, cls: "down" },
    { label: "消息面綜合情緒", val: `${sent.toFixed(1)} / 100`, cls: sent >= 55 ? "up" : sent <= 45 ? "down" : "" },
  ]
    .map((k) => `<div class="kpi-card"><div class="label">${k.label}</div><div class="value ${k.cls}">${k.val}</div></div>`)
    .join("");

  // Theme cards
  document.getElementById("news-themes-grid").innerHTML = (ni.themes || [])
    .map((t) => {
      const pCls = t.outlook === "bullish" ? "pill-up" : t.outlook === "bearish" ? "pill-down" : "pill-neutral";
      const stockBtns = (t.stocks || [])
        .map(
          (s) =>
            `<button type="button" class="chip-btn" onclick="openStockModal('${s.code}')">${s.code} ${s.name} <span class="${clsSign(s.change_pct)}">${fmtSigned(s.change_pct)}</span></button>`
        )
        .join("");
      const hls = (t.top_headlines || []).slice(0, 2).map((h) => `<div class="muted">• ${h}</div>`).join("");
      return `
        <div class="theme-card ${t.outlook}">
          <div class="theme-top">
            <strong>${t.name}</strong>
            <span class="pill ${pCls}">${t.outlook_label} (${t.sentiment_score})</span>
          </div>
          <div class="muted">相關新聞：${t.news_count} 則</div>
          <div>${hls}</div>
          <div class="theme-stocks">${stockBtns}</div>
        </div>`;
    })
    .join("");

  const renderNewsPick = (p, isBull) => `
    <div class="news-pick-card" onclick="openStockModal('${p.code}')">
      <div class="pick-top" style="margin-bottom:6px;">
        <div>
          <strong>${p.code} ${p.name}</strong> <span class="pick-sector">${p.sector}</span>
          <div class="muted">收 <strong class="${clsSign(p.change_pct)}">${p.close} (${fmtSigned(p.change_pct)})</strong> ・ 消息 ${p.news_score} 分 ・ 綜合 ${p.total_score} 分</div>
        </div>
        <span class="pill ${isBull ? "pill-up" : "pill-down"}">${p.verdict}</span>
      </div>
      <div class="muted" style="margin-bottom:6px;">🗞️ ${(p.catalysts && p.catalysts[0]) || "持續追蹤題材動態"}</div>
      <div style="font-size:12.5px;">📌 ${p.action}</div>
    </div>`;

  document.getElementById("news-bullish-list").innerHTML = (ni.bullish_picks || []).map((p) => renderNewsPick(p, true)).join("");
  document.getElementById("news-bearish-list").innerHTML = (ni.bearish_alerts || []).map((p) => renderNewsPick(p, false)).join("");

  document.getElementById("news-headlines-list").innerHTML = (ni.headlines || [])
    .map((h) => {
      const pCls = h.direction === "bullish" ? "pill-up" : h.direction === "bearish" ? "pill-down" : "pill-neutral";
      const dLbl = h.direction === "bullish" ? "📈 利多" : h.direction === "bearish" ? "📉 利空" : "⚪ 中性";
      const titleHtml = h.link ? `<a href="${h.link}" target="_blank" rel="noopener">${h.title}</a>` : `<span>${h.title}</span>`;
      const tags = (h.matched_themes || []).concat(h.matched_stocks || []).slice(0, 3)
        .map((t) => `<span class="pick-sector">${t}</span>`).join("");
      return `
        <div class="headline-row">
          <div><span class="pill ${pCls}" style="margin-right:6px;">${dLbl}</span>${titleHtml} ${tags}</div>
          <span class="muted">${h.source || ""}</span>
        </div>`;
    })
    .join("");
}

function renderPickCards(containerId, picks, listType) {
  const el = document.getElementById(containerId);
  if (!picks || picks.length === 0) {
    el.innerHTML = `<div class="card"><p class="muted">依目前市場溫度計與風控門檻，今日暫無建議標的。</p></div>`;
    return;
  }
  el.innerHTML = picks
    .map((p) => {
      const lightCls =
        p.morning_light === "red"
          ? "light-red"
          : p.morning_light === "yellow"
          ? "light-yellow"
          : "light-green";
      return `
      <article class="pick-card" onclick="openStockModal('${p.code}')">
        <div class="pick-top">
          <div>
            <span class="pick-code">${p.code} ${p.name}</span>
            <span class="pick-sector">${p.sector}</span>
            ${p.is_attention ? `<span class="pill pill-morning" style="margin-left:4px;">注意股</span>` : ""}
            <div class="muted">
              收盤 <strong class="${clsSign(p.change_pct)}">${p.close} (${fmtSigned(p.change_pct)})</strong>
              ・ 量 ${Number(p.volume_lots).toLocaleString()} 張 ・ 個股溫度 ${p.stock_thermometer.emoji} ${p.stock_thermometer.score}°
            </div>
          </div>
          <div class="score-chip">${p.total_score} 分</div>
        </div>

        <div class="price-plan-grid">
          <div class="pp-box">
            <div class="pp-label">建議買進區間（追高上限 ${p.chase_limit}）</div>
            <div class="pp-val">${p.entry_low} ～ ${p.entry_high}</div>
          </div>
          <div class="pp-box">
            <div class="pp-label">建議賣出目標 T1 / T2</div>
            <div class="pp-val up">${p.target_1} / ${p.target_2}</div>
          </div>
          <div class="pp-box">
            <div class="pp-label">建議停損價（風險報酬比）</div>
            <div class="pp-val down">${p.stop_loss} <span class="muted">(R:R ${p.risk_reward})</span></div>
          </div>
          <div class="pp-box">
            <div class="pp-label">近 5 日法人 / 融資變化（當沖 ${(p.daytrade_ratio * 100).toFixed(1)}%）</div>
            <div class="pp-val">
              <span class="${clsSign(p.inst_5d_lots)}">${Number(p.inst_5d_lots || 0) >= 0 ? "+" : ""}${Number(p.inst_5d_lots || 0).toLocaleString()} 張</span>
              <span class="muted"> / 資 ${Number(p.margin_5d_lots || 0) >= 0 ? "+" : ""}${Number(p.margin_5d_lots || 0).toLocaleString()}</span>
            </div>
          </div>
        </div>

        <div style="display:flex; flex-wrap:wrap; gap:6px;">
          ${(p.chip_trend_tags || []).map((t) => `<span class="pill pill-neutral">${t}</span>`).join("")}
        </div>

        <div class="subscores">
          <div class="subscore-item"><span>籌碼</span><strong>${p.scores.chip}</strong></div>
          <div class="subscore-item"><span>線圖</span><strong>${p.scores.chart}</strong></div>
          <div class="subscore-item"><span>價量</span><strong>${p.scores.price_volume}</strong></div>
          <div class="subscore-item"><span>消息</span><strong>${p.scores.news}</strong></div>
        </div>

        <div class="light-banner ${lightCls}">${p.morning_note}</div>
        <div class="muted">📌 ${p.action_note}</div>
      </article>`;
    })
    .join("");
}

function renderBacktest(data) {
  const run = data.latest_run;
  const kpiGrid = document.getElementById("bt-kpi-grid");
  if (!run) {
    kpiGrid.innerHTML = `<div class="card">尚無回測紀錄，請點擊右上角「跑回歸測試」。</div>`;
    return;
  }
  const m = run.metrics;
  document.getElementById("bt-cost-note").textContent = `基準資金 = 100｜${m.cost_model}（更新：${run.run_at}）`;

  const kpis = [
    { label: "隔日沖勝率", val: `${m.win_rate_pct}%`, cls: m.win_rate_pct >= 50 ? "up" : "down" },
    { label: "累計淨報酬", val: fmtSigned(m.total_return_pct), cls: clsSign(m.total_return_pct) },
    { label: "盈虧比 (Profit Factor)", val: m.profit_factor, cls: m.profit_factor >= 1.2 ? "up" : "" },
    { label: "單筆期望值", val: fmtSigned(m.expectancy_pct), cls: clsSign(m.expectancy_pct) },
    { label: "最大回撤 (MDD)", val: `-${m.max_drawdown_pct}%`, cls: "down" },
    { label: "回測模擬筆數", val: `${m.total_trades} 筆`, cls: "" },
  ];
  kpiGrid.innerHTML = kpis
    .map(
      (k) => `
      <div class="kpi-card">
        <div class="label">${k.label}</div>
        <div class="value ${k.cls}">${k.val}</div>
      </div>`
    )
    .join("");

  drawEquityChart(run.equity_curve || []);

  // Temperature Band Win Rates
  document.getElementById("temp-band-bars").innerHTML = (run.temp_band_stats || [])
    .map(
      (b) => `
      <div class="band-row">
        <div class="band-top">
          <strong>${b.band}</strong>
          <span>勝率 <strong>${b.win_rate_pct}%</strong> ・ 平均 <span class="${clsSign(b.avg_return_pct)}">${fmtSigned(b.avg_return_pct)}</span>（${b.trades} 筆）</span>
        </div>
        <div class="factor-bar-bg">
          <div class="factor-bar-fill" style="width:${Math.min(100, b.win_rate_pct)}%; background:${b.win_rate_pct >= 50 ? "#ef4444" : "#38bdf8"}"></div>
        </div>
      </div>`
    )
    .join("");

  // Proposals + current active config banner
  const pEl = document.getElementById("proposals-list");
  const ac = data.active_config || {};
  const aw = ac.analyst_weights || {};
  const sp = ac.strategy_params || {};
  const cfgBanner = ac.strategy_params
    ? `<div class="risk-guidance-box" style="margin-top:0;margin-bottom:10px;">
         <strong>⚙️ 目前生效策略參數：</strong>
         籌碼 ${Math.round((aw.chip || 0.3)*100)}% / 線圖 ${Math.round((aw.chart || 0.25)*100)}% / 價量 ${Math.round((aw.price_volume || 0.25)*100)}% / 消息 ${Math.round((aw.news || 0.2)*100)}%
         ｜ 隔日沖門檻 <strong>${sp.day_trade_min_score} 分</strong>
         ｜ 追高上限 <strong>+${((sp.chase_limit_pct || 0.025)*100).toFixed(1)}%</strong>
         ｜ 停損 <strong>-${((sp.stop_loss_pct || 0.02)*100).toFixed(1)}%</strong>
       </div>`
    : "";
  const propHtml = (data.proposals || []).length
    ? (data.proposals || [])
        .map(
          (p) => `
          <div class="proposal-item">
            <div>
              <strong>${p.title}</strong>
              <p class="muted" style="margin:4px 0;">${p.rationale}</p>
              <span class="pill pill-neutral">預期效益：${p.expected_impact}</span>
            </div>
            <button class="apply-btn ${p.status === "APPLIED" ? "applied" : ""}"
              ${p.status === "APPLIED" ? "disabled" : ""}
              onclick="applyProposal(${p.id})">
              ${p.status === "APPLIED" ? "✓ 已套用" : "核准並套用（CIO）"}
            </button>
          </div>`
        )
        .join("")
    : `<p class="muted">✅ 目前所有階段性優化提案皆已套用完畢。</p>`;
  pEl.innerHTML = cfgBanner + propHtml;

  // Forward Audit Table
  const outcomeLabel = {
    HIT_T1: `<span class="pill pill-up">🎯 觸及 T1 停利</span>`,
    STOP_LOSS: `<span class="pill pill-down">🛑 觸及停損</span>`,
    CLOSE_PROFIT: `<span class="pill pill-up">尾盤收紅獲利</span>`,
    CLOSE_LOSS: `<span class="pill pill-down">尾盤收黑小虧</span>`,
    SKIPPED_GAP: `<span class="pill pill-neutral">跳空過高棄追</span>`,
  };
  document.getElementById("audit-tbody").innerHTML = (data.forward_audit || [])
    .map(
      (a) => `
      <tr onclick="openStockModal('${a.code}')" style="cursor:pointer;">
        <td>${a.signal_date}</td>
        <td>${a.eval_date}</td>
        <td><strong>${a.code} ${a.name}</strong></td>
        <td>${a.entry_low} ～ ${a.entry_high}</td>
        <td><span class="up">${a.target_1}</span> / <span class="down">${a.stop_loss}</span></td>
        <td>${a.actual_open} / ${a.actual_high} / ${a.actual_low} / ${a.actual_close}</td>
        <td>${outcomeLabel[a.outcome] || a.outcome}</td>
        <td class="${clsSign(a.net_return_pct)}"><strong>${fmtSigned(a.net_return_pct)}</strong></td>
      </tr>`
    )
    .join("");
}

function drawTrendChart(rows) {
  const canvas = document.getElementById("trend-canvas");
  if (!canvas || rows.length < 2) return;
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 800;
  const h = 220;
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);

  const pad = { l: 42, r: 58, t: 18, b: 28 };
  const cw = w - pad.l - pad.r;
  const ch = h - pad.t - pad.b;

  // Grid lines for 0..100 thermometer
  ctx.strokeStyle = "#1e293b";
  ctx.fillStyle = "#64748b";
  ctx.font = "11px sans-serif";
  [20, 40, 60, 80].forEach((lvl) => {
    const y = pad.t + ch * (1 - lvl / 100);
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(w - pad.r, y);
    ctx.stroke();
    ctx.fillText(`${lvl}°`, 8, y + 4);
  });

  const idxVals = rows.map((r) => r.taiex_close);
  const minIdx = Math.min(...idxVals) * 0.995;
  const maxIdx = Math.max(...idxVals) * 1.005;

  // TAIEX dashed line
  ctx.save();
  ctx.strokeStyle = "#38bdf8";
  ctx.lineWidth = 1.6;
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  rows.forEach((r, i) => {
    const x = pad.l + (i / (rows.length - 1)) * cw;
    const y = pad.t + ch * (1 - (r.taiex_close - minIdx) / Math.max(maxIdx - minIdx, 1));
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.restore();

  // Thermometer area + line
  ctx.beginPath();
  rows.forEach((r, i) => {
    const x = pad.l + (i / (rows.length - 1)) * cw;
    const y = pad.t + ch * (1 - r.thermometer_score / 100);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = "#f97316";
  ctx.lineWidth = 2.5;
  ctx.stroke();

  // Date labels
  ctx.fillStyle = "#94a3b8";
  [0, Math.floor(rows.length / 2), rows.length - 1].forEach((idx) => {
    const x = pad.l + (idx / (rows.length - 1)) * cw;
    ctx.fillText(rows[idx].trade_date.slice(5), Math.max(pad.l, x - 18), h - 8);
  });
  ctx.fillStyle = "#38bdf8";
  ctx.fillText(Math.round(maxIdx).toLocaleString(), w - pad.r + 6, pad.t + 10);
  ctx.fillText(Math.round(minIdx).toLocaleString(), w - pad.r + 6, h - pad.b);
}

function drawEquityChart(curve) {
  const canvas = document.getElementById("equity-canvas");
  if (!canvas || curve.length < 2) return;
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 560;
  const h = 230;
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);

  const pad = { l: 46, r: 16, t: 18, b: 28 };
  const cw = w - pad.l - pad.r;
  const ch = h - pad.t - pad.b;

  const vals = curve.map((c) => c.equity);
  const lo = Math.min(98, ...vals) * 0.995;
  const hi = Math.max(102, ...vals) * 1.005;

  // Baseline 100
  const y100 = pad.t + ch * (1 - (100 - lo) / Math.max(hi - lo, 0.1));
  ctx.strokeStyle = "#334155";
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(pad.l, y100);
  ctx.lineTo(w - pad.r, y100);
  ctx.stroke();
  ctx.setLineDash([]);

  ctx.beginPath();
  curve.forEach((pt, i) => {
    const x = pad.l + (i / (curve.length - 1)) * cw;
    const y = pad.t + ch * (1 - (pt.equity - lo) / Math.max(hi - lo, 0.1));
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  const lastEq = vals[vals.length - 1];
  ctx.strokeStyle = lastEq >= 100 ? "#ef4444" : "#22c55e";
  ctx.lineWidth = 2.4;
  ctx.stroke();

  ctx.fillStyle = "#94a3b8";
  ctx.font = "11px sans-serif";
  ctx.fillText(hi.toFixed(1), 6, pad.t + 10);
  if (Math.abs(y100 - (pad.t + 10)) > 14 && Math.abs(y100 - (h - pad.b)) > 14) {
    ctx.fillText("100.0", 6, y100 + 4);
  }
  ctx.fillText(lo.toFixed(1), 6, h - pad.b);
  ctx.fillText(curve[0].date.slice(5), pad.l, h - 8);
  ctx.fillText(curve[curve.length - 1].date.slice(5), w - pad.r - 36, h - 8);
}

function renderAdviceHtml(advice) {
  if (!advice) return "";
  return `
    <h3>🎯 總策略師診斷結論：${advice.headline}</h3>
    <ul>${(advice.bullets || []).map((b) => `<li>${b}</li>`).join("")}</ul>
  `;
}

async function runDiagnoseInTab(query) {
  const qText = (query || "").trim();
  if (!qText) {
    showToast("請輸入臺股代號或股名（例如 2317 或 鴻海）");
    return;
  }
  switchTab("diagnose");
  document.getElementById("diagnose-input").value = qText;
  showToast(`正在為你診斷 ${qText}...`);

  const params = new URLSearchParams({ q: qText });
  if (state.date) params.set("date", state.date);
  const data = await apiGet(`/api/diagnose?${params.toString()}`);
  if (data.error) {
    showToast(data.error);
    return;
  }

  document.getElementById("diagnose-result").classList.remove("hidden");
  const ev = data.evaluation;
  const plan = data.day_trade_plan;
  const advice = data.advice;

  document.getElementById("diag-title").textContent = `${ev.code} ${ev.name}（${ev.sector}）`;
  document.getElementById("diag-subtitle").innerHTML =
    `收盤 <strong class="${clsSign(ev.change_pct)}">${ev.close}（${fmtSigned(ev.change_pct)}）</strong>｜ 綜合評分 <strong>${ev.total_score}</strong> 分 ｜ 個股人氣溫度 ${ev.stock_thermometer.emoji} ${ev.stock_thermometer.score}°`;

  const badgeEl = document.getElementById("diag-rating-badge");
  badgeEl.textContent = advice ? advice.rating : "--";
  badgeEl.className = `pill ${advice && advice.badge === "up" ? "pill-up" : advice && advice.badge === "down" ? "pill-down" : "pill-neutral"}`;

  document.getElementById("diag-advice-box").innerHTML = renderAdviceHtml(advice);
  document.getElementById("diag-price-strip").innerHTML = `
    <div class="pp-box"><div class="pp-label">隔日沖建議買進</div><div class="pp-val">${plan.entry_low} ～ ${plan.entry_high}</div></div>
    <div class="pp-box"><div class="pp-label">追高上限（棄追）</div><div class="pp-val warn">${plan.chase_limit}</div></div>
    <div class="pp-box"><div class="pp-label">目標賣出 T1 / T2</div><div class="pp-val up">${plan.target_1} / ${plan.target_2}</div></div>
    <div class="pp-box"><div class="pp-label">建議停損價</div><div class="pp-val down">${plan.stop_loss}</div></div>
    <div class="pp-box"><div class="pp-label">波段目標 / 停損</div><div class="pp-val"><span class="up">${data.swing_plan.target_1}</span> / <span class="down">${data.swing_plan.stop_loss}</span></div></div>
  `;

  const a = ev.analysts;
  document.getElementById("diag-chip-summary").textContent =
    `近5日外資 ${a.chip.foreign_5d_lots >= 0 ? "+" : ""}${Number(a.chip.foreign_5d_lots).toLocaleString()} 張 ・ 投信 ${a.chip.trust_5d_lots >= 0 ? "+" : ""}${Number(a.chip.trust_5d_lots).toLocaleString()} 張 ・ 融資 ${a.chip.margin_5d_lots >= 0 ? "+" : ""}${Number(a.chip.margin_5d_lots).toLocaleString()} 張`;

  const cards = [
    { name: "🏦 籌碼分析師", score: a.chip.score, text: a.chip.summary },
    { name: "📐 線圖技術分析師", score: a.chart.score, text: a.chart.summary },
    { name: "📊 價量分析師", score: a.price_volume.score, text: a.price_volume.summary },
    { name: "📰 消息題材分析師", score: a.news.score, text: a.news.summary },
  ];
  document.getElementById("diag-analysts").innerHTML = cards
    .map(
      (c) => `
      <div class="analyst-card">
        <h4><span>${c.name}</span><span class="pill pill-neutral">${c.score} 分</span></h4>
        <p>${c.text}</p>
      </div>`
    )
    .join("");

  requestAnimationFrame(() => {
    drawKlineChart(data.bars, plan, "diag-kline-canvas");
    drawChipChart(data.bars, "diag-chip-canvas");
  });
}

async function openStockModal(code) {
  const modal = document.getElementById("stock-modal");
  modal.classList.remove("hidden");
  document.getElementById("modal-title").textContent = `載入 ${code} 深度報告中...`;

  const q = state.date ? `?date=${encodeURIComponent(state.date)}` : "";
  const data = await apiGet(`/api/stock/${code}${q}`);
  if (data.error) {
    showToast(data.error);
    return;
  }

  const ev = data.evaluation;
  const plan = data.day_trade_plan;
  document.getElementById("modal-title").textContent = `${ev.code} ${ev.name}（${ev.sector}）`;
  document.getElementById("modal-subtitle").innerHTML =
    `收盤 <strong class="${clsSign(ev.change_pct)}">${ev.close}（${fmtSigned(ev.change_pct)}）</strong>｜ 綜合評分 <strong>${ev.total_score}</strong> 分 ｜ 個股人氣溫度 ${ev.stock_thermometer.emoji} ${ev.stock_thermometer.score}°`;
  document.getElementById("modal-advice-box").innerHTML = renderAdviceHtml(data.advice);

  document.getElementById("modal-price-strip").innerHTML = `
    <div class="pp-box"><div class="pp-label">隔日沖建議買進</div><div class="pp-val">${plan.entry_low} ～ ${plan.entry_high}</div></div>
    <div class="pp-box"><div class="pp-label">追高上限（棄追）</div><div class="pp-val warn">${plan.chase_limit}</div></div>
    <div class="pp-box"><div class="pp-label">目標賣出 T1 / T2</div><div class="pp-val up">${plan.target_1} / ${plan.target_2}</div></div>
    <div class="pp-box"><div class="pp-label">建議停損價</div><div class="pp-val down">${plan.stop_loss}</div></div>
    <div class="pp-box"><div class="pp-label">波段目標 / 停損</div><div class="pp-val"><span class="up">${data.swing_plan.target_1}</span> / <span class="down">${data.swing_plan.stop_loss}</span></div></div>
  `;

  const a = ev.analysts;
  const cards = [
    { name: "🏦 籌碼分析師", score: a.chip.score, text: a.chip.summary },
    { name: "📐 線圖技術分析師", score: a.chart.score, text: a.chart.summary },
    { name: "📊 價量分析師", score: a.price_volume.score, text: a.price_volume.summary },
    { name: "📰 消息題材分析師", score: a.news.score, text: a.news.summary },
  ];
  document.getElementById("modal-analysts").innerHTML = cards
    .map(
      (c) => `
      <div class="analyst-card">
        <h4><span>${c.name}</span><span class="pill pill-neutral">${c.score} 分</span></h4>
        <p>${c.text}</p>
      </div>`
    )
    .join("");

  const chipSum = document.getElementById("modal-chip-summary");
  if (chipSum) {
    chipSum.textContent = `近5日外資 ${a.chip.foreign_5d_lots >= 0 ? "+" : ""}${Number(a.chip.foreign_5d_lots).toLocaleString()} 張 ・ 投信 ${a.chip.trust_5d_lots >= 0 ? "+" : ""}${Number(a.chip.trust_5d_lots).toLocaleString()} 張 ・ 融資 ${a.chip.margin_5d_lots >= 0 ? "+" : ""}${Number(a.chip.margin_5d_lots).toLocaleString()} 張`;
  }

  requestAnimationFrame(() => {
    drawKlineChart(data.bars, plan);
    drawChipChart(data.bars);
  });
}

function drawChipChart(bars, canvasId = "chip-canvas") {
  const canvas = document.getElementById(canvasId);
  if (!canvas || !bars || bars.length === 0) return;
  const slice = bars.slice(-10);
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 860;
  const h = 125;
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);

  const nets = slice.map((b) => (b.foreign_net_lots || 0) + (b.trust_net_lots || 0) + (b.dealer_net_lots || 0));
  const maxAbs = Math.max(...nets.map((v) => Math.abs(v)), 10);
  const pad = { l: 16, r: 16, t: 16, b: 22 };
  const cw = w - pad.l - pad.r;
  const midY = pad.t + (h - pad.t - pad.b) / 2;
  const halfH = (h - pad.t - pad.b) / 2 - 4;
  const step = cw / slice.length;
  const bw = Math.max(12, step * 0.52);

  // Zero axis
  ctx.strokeStyle = "#334155";
  ctx.beginPath();
  ctx.moveTo(pad.l, midY);
  ctx.lineTo(w - pad.r, midY);
  ctx.stroke();

  slice.forEach((b, i) => {
    const v = nets[i];
    const cx = pad.l + i * step + step / 2;
    ctx.font = "10.5px sans-serif";
    ctx.textAlign = "center";
    if (b.chip_pending) {
      ctx.fillStyle = "#64748b";
      ctx.fillText("待公布", cx, midY - 4);
      ctx.fillStyle = "#94a3b8";
      ctx.fillText(b.date.slice(5), cx, h - 5);
      return;
    }
    const bh = (Math.abs(v) / maxAbs) * halfH;
    ctx.fillStyle = v >= 0 ? "#ef4444" : "#22c55e";
    if (v >= 0) {
      ctx.fillRect(cx - bw / 2, midY - bh, bw, Math.max(2, bh));
    } else {
      ctx.fillRect(cx - bw / 2, midY, bw, Math.max(2, bh));
    }
    ctx.fillStyle = "#94a3b8";
    ctx.fillText(b.date.slice(5), cx, h - 5);
    const lbl = v >= 0 ? `+${Math.round(v)}` : `${Math.round(v)}`;
    ctx.fillStyle = v >= 0 ? "#fca5a5" : "#86efac";
    ctx.fillText(lbl, cx, v >= 0 ? midY - bh - 4 : midY + bh + 11);
  });
  ctx.textAlign = "left";
}

function drawKlineChart(bars, plan, canvasId = "kline-canvas") {
  const canvas = document.getElementById(canvasId);
  if (!canvas || !bars || bars.length === 0) return;
  const slice = bars.slice(-40);
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 860;
  const h = 280;
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);

  const pad = { l: 12, r: 58, t: 16, b: 24 };
  const cw = w - pad.l - pad.r;
  const priceH = 185;
  const volTop = pad.t + priceH + 10;
  const volH = h - volTop - pad.b;

  const highs = slice.map((b) => b.high).concat([plan.target_1]);
  const lows = slice.map((b) => b.low).concat([plan.stop_loss]);
  const maxP = Math.max(...highs) * 1.015;
  const minP = Math.min(...lows) * 0.985;
  const maxV = Math.max(...slice.map((b) => b.volume_lots), 1);

  const py = (p) => pad.t + priceH * (1 - (p - minP) / Math.max(maxP - minP, 0.01));
  const step = cw / slice.length;
  const bodyW = Math.max(4, step * 0.6);

  // Horizontal price guide lines
  const drawHLine = (price, color, label) => {
    const y = py(price);
    ctx.save();
    ctx.strokeStyle = color;
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(w - pad.r, y);
    ctx.stroke();
    ctx.fillStyle = color;
    ctx.font = "11px sans-serif";
    ctx.fillText(`${label} ${price}`, w - pad.r + 4, y + 4);
    ctx.restore();
  };
  drawHLine(plan.target_1, "#ef4444", "T1");
  drawHLine(plan.stop_loss, "#22c55e", "損");

  // Candles & Volume (Taiwan: red up, green down)
  slice.forEach((b, i) => {
    const cx = pad.l + i * step + step / 2;
    const isUp = b.close >= b.open;
    const color = isUp ? "#ef4444" : "#22c55e";
    ctx.strokeStyle = color;
    ctx.fillStyle = color;

    // Wick
    ctx.beginPath();
    ctx.moveTo(cx, py(b.high));
    ctx.lineTo(cx, py(b.low));
    ctx.stroke();

    // Body
    const yOpen = py(b.open);
    const yClose = py(b.close);
    const top = Math.min(yOpen, yClose);
    const bh = Math.max(1.5, Math.abs(yClose - yOpen));
    ctx.fillRect(cx - bodyW / 2, top, bodyW, bh);

    // Volume bar
    const vh = (b.volume_lots / maxV) * volH;
    ctx.globalAlpha = 0.45;
    ctx.fillRect(cx - bodyW / 2, volTop + volH - vh, bodyW, vh);
    ctx.globalAlpha = 1.0;
  });

  // Moving Averages
  const drawMA = (key, color) => {
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    let started = false;
    slice.forEach((b, i) => {
      if (b[key] == null) return;
      const cx = pad.l + i * step + step / 2;
      const y = py(b[key]);
      if (!started) {
        ctx.moveTo(cx, y);
        started = true;
      } else {
        ctx.lineTo(cx, y);
      }
    });
    ctx.stroke();
  };
  drawMA("ma5", "#facc15");
  drawMA("ma10", "#38bdf8");
  drawMA("ma20", "#c084fc");

  // Date axis
  ctx.fillStyle = "#94a3b8";
  ctx.font = "11px sans-serif";
  [0, Math.floor(slice.length / 2), slice.length - 1].forEach((i) => {
    const cx = pad.l + i * step;
    ctx.fillText(slice[i].date.slice(5), Math.min(w - pad.r - 32, cx), h - 6);
  });
}

async function applyProposal(id) {
  showToast("正在套用策略參數並重新執行回歸測試...");
  const res = await apiPost(`/api/proposals/${id}/apply`);
  if (res.error) {
    showToast(res.error);
    return;
  }
  showToast(`已核准套用提案 #${id}，最新回測勝率 ${res.new_metrics.win_rate_pct}%`);
  await loadBacktest();
}

function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });
  if (tabName === "backtest") {
    loadBacktest();
  } else if (tabName === "rankings") {
    if (!state.rankings || state.rankings.length === 0) loadRankings();
    else renderRankings();
  } else if (tabName === "overview" && state.overview) {
    requestAnimationFrame(() => drawTrendChart(state.overview.thermometer_trend || []));
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  // Tab clicks
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.querySelectorAll("[data-jump]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.jump));
  });

  // Session switch with check for ungenerated session
  const setActiveSession = (s) => {
    state.session = s;
    document.querySelectorAll(".session-btn").forEach((b) => b.classList.toggle("active", b.dataset.session === s));
  };

  document.querySelectorAll(".session-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const targetSess = btn.dataset.session;
      const dateMeta = (state.dates || []).find((d) => d.trade_date === state.date);
      const hasKey = `has_${targetSess}`;
      if (dateMeta && !dateMeta[hasKey]) {
        const fallbackSess = getLatestAvailableSession(dateMeta);
        showToast(`⏳ ${state.date} 的「${SESSION_LABELS[targetSess] || targetSess}」尚未產出，已自動切回最新報告（${SESSION_LABELS[fallbackSess] || fallbackSess}）！`);
        setActiveSession(fallbackSess);
        await loadOverview();
        return;
      }
      setActiveSession(targetSess);
      await loadOverview();
    });
  });

  // Date selector
  document.getElementById("date-select").addEventListener("change", async (e) => {
    state.date = e.target.value;
    const dateMeta = (state.dates || []).find((d) => d.trade_date === state.date);
    if (dateMeta && !dateMeta[`has_${state.session}`]) {
      const fallbackSess = getLatestAvailableSession(dateMeta);
      showToast(`⏳ ${state.date} 尚無「${SESSION_LABELS[state.session]}」，已自動切回「${SESSION_LABELS[fallbackSess]}」`);
      setActiveSession(fallbackSess);
    }
    await loadOverview();
  });

  // Action buttons

async function triggerLiveSync(force = false) {
  if (state.staticMode) {
    if (force) showToast("目前為 GitHub Pages 靜態版，請於本機版使用即時同步或等排程自動更新。");
    return;
  }
  const btn = document.getElementById("btn-sync-live");
  if (btn && force) btn.disabled = true;
  const startRes = await apiPost("/api/sync-live", { force });
  if (!startRes || (!startRes.started && !startRes.running)) {
    if (btn && force) btn.disabled = false;
    return;
  }
  showToast("🔄 背景正在同步最新證交所行情與三大法人籌碼...");
  const initialVer = (await apiGet("/api/sync-status")).version || 0;

  const poll = setInterval(async () => {
    try {
      const st = await apiGet("/api/sync-status");
      if (!st.running) {
        clearInterval(poll);
        if (btn) btn.disabled = false;
        if (st.version > initialVer || force) {
          state.date = null;
          await loadDates();
          await loadOverview();
          if (state.rankings && state.rankings.length > 0) await loadRankings();
          showToast(`✅ 資料已自動更新完成（${st.last_sync_at || "剛剛"}）！`);
        }
      }
    } catch {
      clearInterval(poll);
      if (btn) btn.disabled = false;
    }
  }, 2500);
}

  document.getElementById("btn-sync-live").addEventListener("click", () => triggerLiveSync(true));

  document.getElementById("btn-run-close").addEventListener("click", async (e) => {
    e.target.disabled = true;
    showToast("正在產出 14:00 收盤報...");
    await apiPost("/api/run/close", { date: state.date, mode: "demo" });
    setActiveSession("close");
    await loadDates();
    await loadOverview();
    showToast("14:00 收盤報已更新！");
    e.target.disabled = false;
  });

  document.getElementById("btn-run-evening").addEventListener("click", async (e) => {
    e.target.disabled = true;
    showToast("正在執行 20:00 晚報分析管線...");
    await apiPost("/api/run/evening", { date: state.date, mode: "demo" });
    setActiveSession("evening");
    await loadDates();
    await loadOverview();
    showToast("20:00 晚報已更新！");
    e.target.disabled = false;
  });

  document.getElementById("btn-run-midnight").addEventListener("click", async (e) => {
    e.target.disabled = true;
    showToast("正在產出 00:00 睡前報（美股開盤中段快訊）...");
    await apiPost("/api/run/midnight", { date: state.date, mode: "demo" });
    setActiveSession("midnight");
    await loadDates();
    await loadOverview();
    showToast("00:00 睡前報已更新！");
    e.target.disabled = false;
  });

  document.getElementById("btn-run-morning").addEventListener("click", async (e) => {
    e.target.disabled = true;
    showToast("正在結合國際盤與夜盤執行 06:00 早報校準...");
    await apiPost("/api/run/morning", { date: state.date, mode: "demo" });
    setActiveSession("morning");
    await loadDates();
    await loadOverview();
    showToast("06:00 早報校準完成！");
    e.target.disabled = false;
  });

  document.getElementById("btn-run-backtest").addEventListener("click", async (e) => {
    e.target.disabled = true;
    showToast("回歸測試員正在執行歷史回測...");
    await apiPost("/api/run/backtest", { days: 70 });
    switchTab("backtest");
    showToast("回歸測試完成！");
    e.target.disabled = false;
  });

  // Quick search & Diagnose form
  document.getElementById("quick-search-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const val = document.getElementById("quick-search-input").value.trim();
    if (val) await runDiagnoseInTab(val.split(" ")[0]);
  });

  document.getElementById("diagnose-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const val = document.getElementById("diagnose-input").value.trim();
    if (val) await runDiagnoseInTab(val.split(" ")[0]);
  });

  // Load stock autocomplete & quick-pick chips
  const stockListData = await apiGet("/api/stocks");
  const allStocks = stockListData.stocks || [];
  state.stocks = allStocks;
  document.getElementById("stock-datalist").innerHTML = allStocks
    .map((s) => `<option value="${s.code}">${s.code} ${s.name} (${s.sector})</option><option value="${s.name}">${s.code} ${s.name}</option>`)
    .join("");
  const featured = ["2317", "2330", "2454", "2382", "2603", "2618", "1519", "2303", "2881", "3231"];
  document.getElementById("quick-stock-chips").innerHTML = allStocks
    .filter((s) => featured.includes(s.code))
    .map((s) => `<button type="button" class="chip-btn" onclick="runDiagnoseInTab('${s.code}')">${s.code} ${s.name}</button>`)
    .join("");

  // Dimension & Tier ranking filter buttons
  document.querySelectorAll(".dim-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.rankDim = btn.dataset.dim;
      document.querySelectorAll(".dim-btn").forEach((b) => b.classList.toggle("active", b === btn));
      renderRankings();
    });
  });
  document.querySelectorAll(".tier-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.rankTier = btn.dataset.tier;
      document.querySelectorAll(".tier-btn").forEach((b) => b.classList.toggle("active", b === btn));
      renderRankings();
    });
  });

  // Validator bar toggle
  const vToggle = document.getElementById("validator-toggle");
  if (vToggle) {
    vToggle.addEventListener("click", () => {
      const box = document.getElementById("validator-checks");
      const btn = document.getElementById("validator-expand-btn");
      const isHidden = box.classList.toggle("hidden");
      if (btn) btn.textContent = isHidden ? "展開 8 項稽核明細 ▾" : "收合稽核明細 ▴";
    });
  }

  // Modal close
  const closeModal = () => document.getElementById("stock-modal").classList.add("hidden");
  document.getElementById("modal-close-btn").addEventListener("click", closeModal);
  document.getElementById("modal-close-bg").addEventListener("click", closeModal);

  await loadDates();
  // Auto-select session based on current Taiwan time (06:00-14:29 morning, 14:30-20:59 close, 21:00-23:59 evening, 00:00-05:59 midnight)
  const autoSess = getDefaultSessionByTime(state.dates[0]);
  setActiveSession(autoSess);
  await loadOverview();
  await loadBacktest();
  // Automatically check & sync fresh live data in background when opening the webpage
  triggerLiveSync(false);
});
