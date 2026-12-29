/* Crude Oil Command Center — a live 360° desk for ONE market: crude oil.
 *
 * Data (all from Supabase, read live):
 *   news          crude-tagged headlines, worldwide, English + translated
 *   crude_metrics latest price / fundamentals / positioning indicators
 *
 * The backend casts a wide net; the ranking brain lives HERE so it can be tuned
 * without a re-ingest. For each story we compute credibility (source tier),
 * recency, importance (market-moving keywords) and corroboration (how many
 * independent outlets carry the same event), then cluster near-duplicates and
 * surface only the cluster leaders — the signal, not the 3000-headline noise.
 *
 * All external strings are escaped. Nothing here is investment advice.
 */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => (s || "").replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const CRUDE = "#E08A1E";
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));

  // ---- relative time (precise, from published_at) -------------------------
  function rel(a) {
    const iso = (a && a.at) || (a && a.date ? a.date + "T00:00:00Z" : null);
    if (!iso) return "";
    let s = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
    if (!isFinite(s)) return "";
    if (s < 0) s = 0;
    if (s < 90) return "just now";
    const m = Math.floor(s / 60); if (m < 60) return m + "m ago";
    const h = Math.floor(m / 60); if (h < 24) return h + "h ago";
    const d = Math.floor(h / 24); if (d === 1) return "yesterday";
    if (d < 7) return d + "d ago";
    return Math.floor(d / 7) + "w ago";
  }
  function hoursOld(a) {
    const iso = (a && a.at) || (a && a.date ? a.date + "T00:00:00Z" : null);
    if (!iso) return 999;
    return Math.max(0, (Date.now() - new Date(iso).getTime()) / 3600000);
  }

  const safeImg = (u) => (typeof u === "string" &&
    /^https?:\/\/[^\s"'()<>\\]+$/.test(u)) ? u : null;
  // Only ever emit http/https hrefs — blocks javascript:/data: from feed data.
  const safeUrl = (u) => {
    try { const x = new URL(u, location.href);
      return (x.protocol === "http:" || x.protocol === "https:") ? x.href : "#"; }
    catch (e) { return "#"; }
  };
  const fmt = (n, d) => (n == null || !isFinite(n)) ? "–"
    : Number(n).toLocaleString("en-US", { maximumFractionDigits: d == null ? 2 : d,
      minimumFractionDigits: d == null ? 0 : 0 });
  const signed = (n, d) => (n == null || !isFinite(n)) ? "" :
    (n >= 0 ? "+" : "") + fmt(n, d);

  // ====================================================================== //
  //  Ranking brain                                                         //
  // ====================================================================== //
  const STOP = new Set(("the a an of to in on for and or as at by from with is are " +
    "be was were will would could may might has have had after before over under " +
    "amid into out up down new says say said report reports it its that this these " +
    "those than then but not no vs via amp s").split(" "));

  function tokens(s) {
    return (s || "").toLowerCase().replace(/[^a-z0-9%$ ]+/g, " ").split(/\s+/)
      .filter((w) => w.length > 2 && !STOP.has(w));
  }
  function jaccard(a, b) {
    if (!a.size || !b.size) return 0;
    let inter = 0;
    a.forEach((t) => { if (b.has(t)) inter++; });
    return inter / (a.size + b.size - inter);
  }

  // Market-moving importance. [regex, weight] — max match wins, small multi-boost.
  const IMPORTANT = [
    [/\bopec\+?\b|quota|output cut|production cut|voluntary cut/i, 1.0],
    [/sanction|embargo|price cap|export ban|import ban|nationali[sz]|expropriat/i, 1.0],
    [/strait of hormuz|hormuz|red sea|houthi|bab-?el-?mandeb|suez|blockad|chokepoint/i, 1.0],
    [/\bwar\b|attack|strike|drone|missile|seiz(e|ed|ure)|military|escalat|ceasefire/i, 0.95],
    [/outage|force majeure|shut(down| in)|disrupt|halt|explosion|fire at|refinery fire/i, 0.9],
    [/\b(russia|russian|iran|iranian|venezuela|libya|nigeria|iraq|saudi)\b/i, 0.7],
    [/inventor(y|ies)|stockpile|\bspr\b|strategic petroleum|draw|build\b/i, 0.7],
    [/\bglut\b|oversupply|surplus|deficit|shortage|spare capacity/i, 0.65],
    [/forecast|revis(e|ed|ion)|demand (growth|outlook)|iea|eia|opec report/i, 0.5],
    [/rally|slump|surg(e|ed)|plunge|jump|tumble|spike|soar|crash/i, 0.5],
    [/\bprice|\$\/?bbl|per barrel|futures|brent|wti|benchmark/i, 0.4],
  ];
  function importance(txt) {
    let max = 0.15, hits = 0;
    IMPORTANT.forEach(([re, w]) => { if (re.test(txt)) { max = Math.max(max, w); hits++; } });
    return clamp(max + Math.min(hits - 1, 3) * 0.04, 0, 1);
  }

  const RISK_RE = /sanction|embargo|hormuz|red sea|houthi|\bwar\b|attack|strike|drone|missile|seiz|blockad|outage|force majeure|price cap|nationali[sz]|explosion|pipeline (blast|attack)|tanker/i;

  function scoreOne(a) {
    const txt = (a.title_en || a.title || "") + " " + (a.title || "");
    const cred = clamp(a.source_tier != null ? a.source_tier : 0.33, 0, 1);
    const rec = Math.exp(-hoursOld(a) / 36);          // half-life ~25h
    const imp = importance(txt);
    a._cred = cred; a._rec = rec; a._imp = imp; a._risk = RISK_RE.test(txt);
    a._toks = new Set(tokens(a.title_en || a.title));
    return { cred, rec, imp };
  }

  // Greedy clustering of near-duplicate stories (same event, many outlets).
  function cluster(arts) {
    const clusters = [];
    arts.forEach((a) => {
      let best = null, bestSim = 0;
      for (const c of clusters) {
        if (Math.abs(hoursOld(a) - hoursOld(c.rep)) > 96) continue;
        const sim = jaccard(a._toks, c.rep._toks);
        if (sim > bestSim) { bestSim = sim; best = c; }
      }
      if (best && bestSim >= 0.42) {
        best.items.push(a);
        best.domains.add((a.source || "") + "|" + (a.region || ""));
        // keep the most credible, then freshest, as representative
        if (a._cred > best.rep._cred ||
            (a._cred === best.rep._cred && hoursOld(a) < hoursOld(best.rep))) best.rep = a;
      } else {
        clusters.push({ rep: a, items: [a], domains: new Set([(a.source || "") + "|" + (a.region || "")]) });
      }
    });
    clusters.forEach((c) => {
      const corr = c.domains.size;                    // independent outlets
      const corrN = clamp((corr - 1) / 4, 0, 1);
      const r = c.rep;
      c.corr = corr;
      c.score = 0.33 * r._cred + 0.25 * r._rec + 0.24 * r._imp + 0.18 * corrN;
      // a lone unknown-source rumour stays low; corroboration lifts it
      if (corr === 1 && r._cred < 0.4) c.score *= 0.8;
    });
    clusters.sort((a, b) => b.score - a.score);
    return clusters;
  }

  // ====================================================================== //
  //  State + load                                                          //
  // ====================================================================== //
  let articles = [], metrics = {}, clusters = [], lastSync = null, knownUrls = new Set();
  let sortBy = "relevance", regionFilter = "all", pollTimer = null, tickTimer = null;
  const POLL_MS = 60000;

  const CRUDE_CS = "&commodities_tags=cs." + encodeURIComponent('["crude"]');
  const NEWS_Q = "news?select=title,title_en,url,source,published_date,published_at," +
    "image,rubric,lang,region,source_tier" + CRUDE_CS +
    "&order=published_at.desc.nullslast&limit=500";
  // Fallback for the brief window after a deploy but before CI has added the
  // enrichment columns — keeps the desk showing base crude headlines.
  const NEWS_Q_FALLBACK = "news?select=title,url,source,published_date,image,rubric" +
    CRUDE_CS + "&order=published_date.desc&limit=500";

  const fetchNews = () => SB.get(NEWS_Q).catch(() => SB.get(NEWS_Q_FALLBACK));
  const fetchMetrics = () => SB.get("crude_metrics?select=*").catch(() => []);

  function buildArticles(rows) {
    // de-dupe exact urls; keep richest row
    const seen = new Map();
    (rows || []).forEach((r) => {
      if (!r.url || seen.has(r.url)) return;
      seen.set(r.url, {
        title: r.title, title_en: r.title_en, url: r.url, source: r.source,
        date: r.published_date, at: r.published_at, image: r.image,
        rubric: r.rubric || "general", lang: r.lang || "en",
        region: r.region || "global", source_tier: r.source_tier,
      });
    });
    return [...seen.values()];
  }

  function recompute() {
    articles.forEach(scoreOne);
    clusters = cluster(articles);
  }

  // ====================================================================== //
  //  Sparkline                                                             //
  // ====================================================================== //
  function spark(series, color) {
    const v = (series || []).map((d) => d[1]).filter((x) => x != null);
    if (v.length < 2) return "";
    const w = 120, h = 34, pad = 3;
    const mn = Math.min(...v), mx = Math.max(...v), rng = (mx - mn) || 1;
    const step = w / (v.length - 1);
    const d = v.map((y, i) =>
      `${i ? "L" : "M"}${(i * step).toFixed(1)},${(pad + (h - 2 * pad) * (1 - (y - mn) / rng)).toFixed(1)}`
    ).join("");
    return `<svg class="cc-spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">` +
      `<path d="${d}" fill="none" stroke="${color || "#0A0A0A"}" stroke-width="1.5" ` +
      `stroke-linejoin="round" stroke-linecap="round"/></svg>`;
  }

  // ====================================================================== //
  //  Render: status + ribbon + panels                                      //
  // ====================================================================== //
  function renderStatus() {
    const el = $("status"); if (!el) return;
    const t = lastSync ? lastSync.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
    el.innerHTML = `<span class="cc-live"><span class="d"></span>Live</span>` +
      `<span class="cc-sync">${articles.length} sources tracked${t ? " · updated " + t : ""}</span>`;
  }

  function changeHTML(m, d) {
    if (m.change_pct == null && m.change_abs == null) return "";
    const base = m.change_pct != null ? m.change_pct : m.change_abs;
    const cls = base > 0 ? "up" : base < 0 ? "down" : "flat";
    const arr = base > 0 ? "▲" : base < 0 ? "▼" : "■";
    const txt = m.change_pct != null ? signed(m.change_pct, 1) + "%" : signed(m.change_abs, d);
    return `<span class="cc-chg ${cls}">${arr} ${txt}</span>`;
  }

  function ribbonTile(key, fallbackLabel) {
    const m = metrics[key];
    if (!m) return `<div class="rb-tile rb-empty"><span class="rb-l">${esc(fallbackLabel)}</span>` +
      `<span class="rb-v">–</span></div>`;
    const series = (m.meta && m.meta.series) || null;
    return `<div class="rb-tile">` +
      `<span class="rb-l">${esc(m.label || fallbackLabel)}</span>` +
      `<span class="rb-v">${fmt(m.value, 2)}<span class="rb-u">${esc(m.unit || "")}</span></span>` +
      changeHTML(m, 2) +
      (series ? spark(series, key === "ovx" ? "#CE3A3A" : CRUDE) : "") +
      `</div>`;
  }

  // ====================================================================== //
  //  Catalyst calendar — recurring data releases that move the barrel      //
  // ====================================================================== //
  // Build a real instant from an America/New_York wall-clock time (DST-safe).
  function etInstant(y, mo, d, hh, mm) {
    const guess = new Date(Date.UTC(y, mo, d, hh, mm));
    const asET = new Date(guess.toLocaleString("en-US", { timeZone: "America/New_York" }));
    const asUTC = new Date(guess.toLocaleString("en-US", { timeZone: "UTC" }));
    return new Date(guess.getTime() + (asUTC.getTime() - asET.getTime()));
  }
  const _DOW = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };
  function nextET(targetDow, hh, mm) {
    const now = Date.now();
    for (let i = 0; i < 14; i++) {
      const probe = new Date(now + i * 86400000);
      const parts = new Intl.DateTimeFormat("en-US", {
        timeZone: "America/New_York", year: "numeric", month: "2-digit",
        day: "2-digit", weekday: "short",
      }).formatToParts(probe);
      const g = (t) => parts.find((p) => p.type === t).value;
      if (_DOW[g("weekday")] !== targetDow) continue;
      const inst = etInstant(+g("year"), +g("month") - 1, +g("day"), hh, mm);
      if (inst.getTime() > now) return inst;
    }
    return null;
  }
  // dow, HH, MM (ET), short label, what it tells the desk
  const CATALYSTS = [
    [2, 16, 30, "API inventories", "API"],
    [3, 10, 30, "EIA petroleum status", "EIA"],
    [5, 13, 0, "Baker Hughes rig count", "Rigs"],
    [5, 15, 30, "CFTC positioning (CoT)", "CFTC"],
  ];
  function untilTxt(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    const h = Math.floor(s / 3600), d = Math.floor(h / 24);
    if (s < 3600) return "in " + Math.max(1, Math.floor(s / 60)) + "m";
    if (h < 24) return "in " + h + "h";
    if (d === 1) return "tomorrow";
    return "in " + d + "d";
  }
  function renderCatalysts() {
    const el = $("catalysts"); if (!el) return;
    const now = Date.now();
    const items = CATALYSTS.map(([dow, hh, mm, name, tag]) => {
      const t = nextET(dow, hh, mm);
      return t ? { name, tag, t, ms: t.getTime() - now } : null;
    }).filter(Boolean).sort((a, b) => a.ms - b.ms);
    if (!items.length) { el.hidden = true; return; }
    const when = (t) => t.toLocaleString("en-US", {
      timeZone: "America/New_York", weekday: "short", hour: "numeric", minute: "2-digit",
    }) + " ET";
    const cells = items.map((it, i) =>
      `<div class="cat-item${i === 0 ? " next" : ""}">` +
      `<span class="cat-tag">${esc(it.tag)}</span>` +
      `<span class="cat-name">${esc(it.name)}</span>` +
      `<span class="cat-when">${esc(when(it.t))}</span>` +
      `<span class="cat-cd">${esc(untilTxt(it.ms))}</span></div>`).join("");
    el.innerHTML = `<div class="cat-lead">Next catalysts</div><div class="cat-row">${cells}</div>` +
      `<div class="cat-month">Monthly reports: OPEC MOMR &amp; IEA OMR ~mid-month · EIA STEO ~2nd week</div>`;
    el.hidden = false;
  }

  function renderRibbon() {
    const el = $("ribbon"); if (!el) return;
    el.innerHTML =
      ribbonTile("wti", "WTI crude") +
      ribbonTile("brent", "Brent crude") +
      ribbonTile("brent_wti_spread", "Brent–WTI") +
      ribbonTile("ovx", "Crude vol (OVX)") +
      ribbonTile("dxy", "US Dollar (DXY)");
  }

  // stat row with week-on-week delta (factual; no up/down value judgement)
  function statRow(key, opts) {
    const m = metrics[key];
    const o = opts || {};
    if (!m) return `<div class="cc-stat"><span class="cs-l">${esc(o.label || key)}</span>` +
      `<span class="cs-v">–</span></div>`;
    let tag = "";
    if (o.stock && m.change_abs != null) {
      tag = m.change_abs < 0 ? `<span class="cs-tag draw">draw</span>`
        : m.change_abs > 0 ? `<span class="cs-tag build">build</span>` : "";
    }
    const dec = o.dec == null ? 0 : o.dec;
    const delta = (m.change_abs != null)
      ? `<span class="cs-d">${signed(m.change_abs, dec)} wk</span>` : "";
    // 5-yr seasonal deviation: below normal = tight (green), above = loose (red)
    let season = "";
    const sd = m.meta && m.meta.vs5yr;
    if (o.stock && sd && sd.dev_pct != null) {
      const scls = sd.dev_pct < -0.3 ? "up" : sd.dev_pct > 0.3 ? "down" : "flat";
      season = `<span class="cs-season ${scls}" title="vs 5-year seasonal average">` +
        `5y ${signed(sd.dev_pct, 1)}%</span>`;
    }
    return `<div class="cc-stat"><span class="cs-l">${esc(m.label || o.label)}${tag}</span>` +
      `<span class="cs-v">${fmt(m.value, dec)}<span class="cs-u">${esc(m.unit || "")}</span>${delta}${season}</span></div>`;
  }

  function panelFundamentals() {
    if (!["us_crude_stocks", "spr", "us_production", "cushing"].some((k) => metrics[k]))
      return "";
    return `<section class="cc-card"><div class="cc-ch"><h3>US fundamentals</h3>` +
      `<span class="cc-src">EIA · weekly</span></div>` +
      statRow("us_crude_stocks", { stock: true, dec: 0 }) +
      statRow("cushing", { stock: true, dec: 0 }) +
      statRow("gasoline_stocks", { stock: true, dec: 0 }) +
      statRow("distillate_stocks", { stock: true, dec: 0 }) +
      statRow("us_production", { dec: 0 }) +
      statRow("refinery_util", { dec: 1 }) +
      statRow("us_crude_imports", { dec: 0 }) +
      statRow("us_crude_exports", { dec: 0 }) +
      statRow("spr", { stock: true, dec: 0 }) +
      `</section>`;
  }

  function panelBalance() {
    const s = metrics.world_supply, d = metrics.world_demand, b = metrics.balance;
    if (!s && !d && !b) return "";
    let bar = "";
    if (s && d) {
      const lo = Math.min(s.value, d.value) - 2, hi = Math.max(s.value, d.value) + 2;
      const rng = (hi - lo) || 1;
      const sx = ((s.value - lo) / rng) * 100, dx = ((d.value - lo) / rng) * 100;
      bar = `<div class="cc-bal"><div class="cb-track">` +
        `<span class="cb-dot sup" style="left:${sx}%" title="Supply"></span>` +
        `<span class="cb-dot dem" style="left:${dx}%" title="Demand"></span></div>` +
        `<div class="cb-leg"><span class="sup">● Supply ${fmt(s.value, 1)}</span>` +
        `<span class="dem">● Demand ${fmt(d.value, 1)}</span></div></div>`;
    }
    const bv = b ? b.value : (s && d ? +(s.value - d.value).toFixed(2) : null);
    const bcls = bv == null ? "flat" : bv > 0.2 ? "down" : bv < -0.2 ? "up" : "flat";
    const btxt = bv == null ? "–" : (bv > 0 ? "surplus " : bv < 0 ? "deficit " : "balanced ") +
      fmt(Math.abs(bv), 2) + " Mbbl/d";
    return `<section class="cc-card"><div class="cc-ch"><h3>Supply / demand</h3>` +
      `<span class="cc-src">EIA STEO${b && b.period ? " · " + esc(b.period) : ""}</span></div>` +
      bar + `<div class="cc-balv ${bcls}">${esc(btxt)}</div></section>`;
  }

  // Forward curve as a small sloped line with front/back price endpoints.
  function curveSvg(curve) {
    const v = (curve || []).map((d) => d[1]).filter((x) => x != null);
    if (v.length < 3) return "";
    const w = 220, h = 54, pad = 6;
    const mn = Math.min(...v), mx = Math.max(...v), rng = (mx - mn) || 1;
    const step = (w - 2 * pad) / (v.length - 1);
    const xy = v.map((y, i) => [pad + i * step,
      pad + (h - 2 * pad) * (1 - (y - mn) / rng)]);
    const d = xy.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("");
    const dots = `<circle cx="${xy[0][0].toFixed(1)}" cy="${xy[0][1].toFixed(1)}" r="2.6" fill="${CRUDE}"/>` +
      `<circle cx="${xy[xy.length - 1][0].toFixed(1)}" cy="${xy[xy.length - 1][1].toFixed(1)}" r="2.6" fill="#8A8A8A"/>`;
    return `<svg class="cc-curve" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">` +
      `<path d="${d}" fill="none" stroke="${CRUDE}" stroke-width="1.8" stroke-linejoin="round"/>` +
      dots + `</svg>`;
  }

  function panelStructure() {
    const ts = metrics.term_structure, cr = metrics.crack_321;
    if (!ts && !cr) return "";
    let body = "";
    if (ts && ts.meta && ts.meta.curve) {
      const shape = ts.meta.shape || (ts.value > 0 ? "Backwardation" : "Contango");
      const back = ts.value > 0.02, cont = ts.value < -0.02;
      const cls = back ? "up" : cont ? "down" : "flat";
      const read = back ? "Prompt bid over deferred — tight physical market"
        : cont ? "Deferred over prompt — ample supply, storage favoured"
          : "Flat curve — balanced prompt market";
      const curve = ts.meta.curve;
      const first = curve[0], last = curve[curve.length - 1];
      body += `<div class="cc-curvewrap">` +
        `<div class="cc-curvetop"><span class="cv-shape ${cls}">${esc(shape)}</span>` +
        `<span class="cv-sp">M1−M2 ${signed(ts.value, 2)} · M1−M12 ${signed(ts.meta.m1_m12, 2)}</span></div>` +
        curveSvg(curve) +
        `<div class="cc-curvex"><span>${esc(first[0])} · ${fmt(first[1], 2)}</span>` +
        `<span>${esc(last[0])} · ${fmt(last[1], 2)}</span></div>` +
        `<div class="cc-curveread ${cls}">${esc(read)}</div></div>`;
    }
    if (cr) {
      const good = cr.value >= 25, weak = cr.value < 12;
      const cls = good ? "up" : weak ? "down" : "flat";
      body += `<div class="cc-stat cc-crack"><span class="cs-l">3-2-1 crack spread` +
        `<span class="cs-sub">refining margin</span></span>` +
        `<span class="cs-v ${cls}">${fmt(cr.value, 1)}<span class="cs-u">$/bbl</span></span></div>`;
    }
    return `<section class="cc-card"><div class="cc-ch"><h3>Market structure</h3>` +
      `<span class="cc-src">NYMEX · live</span></div>${body}</section>`;
  }

  function panelPositioning() {
    const m = metrics.cot_mm_net;
    if (!m) return "";
    const net = m.value;
    const lean = net > 0 ? "net long" : net < 0 ? "net short" : "flat";
    const cls = net > 0 ? "up" : net < 0 ? "down" : "flat";
    return `<section class="cc-card"><div class="cc-ch"><h3>Positioning</h3>` +
      `<span class="cc-src">CFTC CoT${m.period ? " · " + esc(m.period) : ""}</span></div>` +
      `<div class="cc-pos"><span class="cp-net ${cls}">${fmt(net, 0)}</span>` +
      `<span class="cp-lab">managed-money ${lean} (WTI)</span></div>` +
      (m.change_abs != null ? `<div class="cp-chg">${signed(m.change_abs, 0)} contracts wk/wk</div>` : "") +
      `</section>`;
  }

  // Non-advisory market bias from the hard indicators.
  function panelSignals() {
    const f = [];
    let score = 0, n = 0;
    const add = (cond, w, label) => { if (cond != null) { score += cond * w; n++; f.push([cond, label]); } };
    if (metrics.wti && metrics.wti.change_pct != null)
      add(clamp(metrics.wti.change_pct / 3, -1, 1), 1, "Front-month momentum");
    if (metrics.cot_mm_net)
      add(clamp(metrics.cot_mm_net.value / 120000, -1, 1), 1, "Managed-money positioning");
    if (metrics.us_crude_stocks && metrics.us_crude_stocks.change_abs != null)
      add(clamp(-metrics.us_crude_stocks.change_abs / 6000, -1, 1), 1, "US inventory draw/build");
    if (metrics.ovx && metrics.ovx.value != null)
      add(clamp((30 - metrics.ovx.value) / 20, -1, 1), 0.5, "Volatility (OVX)");
    if (metrics.balance && metrics.balance.value != null)
      add(clamp(-metrics.balance.value / 2, -1, 1), 0.8, "Supply/demand balance");
    if (metrics.term_structure && metrics.term_structure.value != null)
      add(clamp(metrics.term_structure.value / 1.2, -1, 1), 0.9, "Forward curve (backwardation)");
    if (metrics.crack_321 && metrics.crack_321.value != null)
      add(clamp((metrics.crack_321.value - 18) / 14, -1, 1), 0.6, "Refining margin (crack)");
    if (metrics.dxy && metrics.dxy.change_pct != null)
      add(clamp(-metrics.dxy.change_pct / 0.8, -1, 1), 0.4, "US dollar (inverse)");
    if (!n) return "";
    const bias = score / n;
    const label = bias > 0.18 ? "Bullish lean" : bias < -0.18 ? "Bearish lean" : "Neutral";
    const cls = bias > 0.18 ? "up" : bias < -0.18 ? "down" : "flat";
    const pos = Math.round((bias + 1) / 2 * 100);
    const rows = f.sort((a, b) => Math.abs(b[0]) - Math.abs(a[0])).slice(0, 4).map(([v, l]) =>
      `<div class="sg-row"><span>${esc(l)}</span>` +
      `<span class="sg-mini ${v > 0.08 ? "up" : v < -0.08 ? "down" : "flat"}">` +
      `${v > 0.08 ? "bullish" : v < -0.08 ? "bearish" : "neutral"}</span></div>`).join("");
    return `<section class="cc-card cc-signals"><div class="cc-ch"><h3>Market signals</h3>` +
      `<span class="cc-src">computed · not advice</span></div>` +
      `<div class="sg-gauge"><div class="sg-track"><span class="sg-mark ${cls}" style="left:${pos}%"></span></div>` +
      `<div class="sg-ends"><span>Bearish</span><span class="sg-val ${cls}">${label}</span><span>Bullish</span></div></div>` +
      rows + `</section>`;
  }

  function panelRisk() {
    const risk = clusters.filter((c) => c.rep._risk).slice(0, 5);
    if (!risk.length) return "";
    const items = risk.map((c) => {
      const a = c.rep;
      return `<a class="rk-item" href="${esc(safeUrl(a.url))}" target="_blank" rel="noopener">` +
        `<span class="rk-reg">${esc(regionLabel(a.region))}</span>` +
        `<span class="rk-t">${esc(a.title_en || a.title)}</span>` +
        `<span class="rk-m">${esc(a.source || "")}${c.corr > 1 ? " · +" + (c.corr - 1) : ""} · ${rel(a)}</span></a>`;
    }).join("");
    return `<section class="cc-card cc-risk"><div class="cc-ch"><h3>Geopolitical risk</h3>` +
      `<span class="cc-src">live · cross-checked</span></div>${items}</section>`;
  }

  // Chokepoint watch — the maritime arteries a crude desk watches for flow risk.
  const CHOKES = [
    ["Hormuz", /hormuz/i],
    ["Red Sea / Mandeb", /red sea|bab-?el-?mandeb|\bmandeb\b|houthi/i],
    ["Suez Canal", /suez/i],
    ["Turkish Straits", /bos+p(h)?orus|turkish strait|dardanelles|istanbul strait/i],
    ["Malacca", /malacca/i],
    ["Panama Canal", /panama canal/i],
  ];
  function panelChokepoints() {
    const now = Date.now();
    const recent = articles.filter((a) => a.at && now - new Date(a.at).getTime() < 96 * 3600e3);
    const rows = CHOKES.map(([name, re]) => {
      const hits = recent.filter((a) => re.test((a.title_en || a.title || "") + " " + (a.title || "")));
      hits.sort((x, y) => (y._cred + y._rec + y._imp) - (x._cred + x._rec + x._imp));
      const n = hits.length;
      const hot = n >= 3 || hits.some((h) => h._risk);
      const st = n === 0 ? "quiet" : hot ? "hot" : "watch";
      const top = hits[0];
      const inner = `<span class="ck-dot ${st}"></span><span class="ck-n">${esc(name)}</span>` +
        `<span class="ck-c ${st}">${n === 0 ? "quiet" : (n + (hot ? " ⚑" : ""))}</span>`;
      return top
        ? `<a class="ck-row" href="${esc(safeUrl(top.url))}" target="_blank" rel="noopener" title="${esc(top.title_en || top.title)}">${inner}</a>`
        : `<div class="ck-row">${inner}</div>`;
    }).join("");
    return `<section class="cc-card cc-choke"><div class="cc-ch"><h3>Chokepoint watch</h3>` +
      `<span class="cc-src">flow risk · 96h</span></div>${rows}</section>`;
  }

  function renderPanels() {
    const el = $("panels"); if (!el) return;
    el.innerHTML = panelSignals() + panelStructure() + panelFundamentals() +
      panelBalance() + panelPositioning() + panelChokepoints() + panelRisk();
  }

  // ====================================================================== //
  //  Breaking strip                                                        //
  // ====================================================================== //
  function breakingItems() {
    const withTs = articles.filter((a) => a.at);
    const now = Date.now();
    let pick = withTs.filter((a) => now - new Date(a.at).getTime() < 36 * 3600e3);
    pick.sort((a, b) => (b._imp + b._cred + b._rec) - (a._imp + a._cred + a._rec));
    if (pick.length < 6) pick = (withTs.length ? withTs : articles).slice(0, 12);
    return pick.slice(0, 12);
  }
  function bkItem(a) {
    return `<a class="bk-item" href="${esc(safeUrl(a.url))}" target="_blank" rel="noopener">` +
      `<span class="bk-when">${rel(a)}</span>` +
      `<span class="bk-t">${esc(a.title_en || a.title)}</span>` +
      `<span class="bk-src">${esc(a.source || "")}</span></a>`;
  }
  function renderBreaking() {
    const el = $("breaking"); if (!el) return;
    const items = breakingItems();
    if (!items.length) { el.hidden = true; return; }
    const sep = '<span class="bk-sep">•</span>';
    const row = items.map(bkItem).join(sep);
    const dur = Math.max(26, items.length * 6);
    el.innerHTML = `<div class="bk-live"><span class="d"></span>Breaking</div>` +
      `<div class="bk-rail"><div class="bk-track" style="animation-duration:${dur}s">` +
      row + sep + row + sep + `</div></div>`;
    el.hidden = false;
  }

  // ====================================================================== //
  //  News desk (ranked, cross-checked)                                     //
  // ====================================================================== //
  const REGIONS = {
    global: "Global", us: "US", russia: "Russia", middle_east: "Middle East",
    opec: "OPEC", china: "China", europe: "Europe", latam: "Lat. Am.",
    africa: "Africa", asia: "Asia",
  };
  const regionLabel = (r) => REGIONS[r] || "Global";
  const tierClass = (t) => (t >= 0.85 ? "t1" : t >= 0.55 ? "t2" : "t3");
  const tierLabel = (t) => (t >= 0.85 ? "Wire/agency" : t >= 0.55 ? "Trade press" : "Unverified");

  function card(c) {
    const a = c.rep;
    const img = safeImg(a.image);
    const translated = a.lang && a.lang !== "en" && a.title_en;
    const title = esc(a.title_en || a.title);
    const corr = c.corr > 1
      ? `<span class="nc-corr" title="${c.corr} independent outlets">✓ ${c.corr} sources</span>` : "";
    const tcl = tierClass(a._cred);
    return `<a class="nc ${img ? "" : "nc-txt"} ${a._risk ? "nc-risk" : ""}" href="${esc(safeUrl(a.url))}" target="_blank" rel="noopener">` +
      (img ? `<div class="nc-img" style="background-image:url('${esc(img)}')"></div>` : "") +
      `<div class="nc-b"><div class="nc-top">` +
      `<span class="nc-dot ${tcl}" title="${esc(tierLabel(a._cred))}"></span>` +
      `<span class="nc-reg">${esc(regionLabel(a.region))}</span>${corr}` +
      (a._risk ? `<span class="nc-flag">⚑ risk</span>` : "") + `</div>` +
      `<div class="nc-t">${title}</div>` +
      `<div class="nc-m"><span>${esc(a.source || "")}</span><span>·</span><span>${rel(a)}</span>` +
      (translated ? `<span class="nc-tr" title="${esc(a.title)}">translated · ${esc(a.lang)}</span>` : "") +
      `</div></div></a>`;
  }

  function renderControls() {
    const el = $("controls"); if (!el) return;
    const regions = ["all"].concat(Object.keys(REGIONS).filter((r) =>
      articles.some((a) => a.region === r)));
    const sortBtns = [["relevance", "Top signal"], ["latest", "Latest"]].map(([k, l]) =>
      `<button class="cc-tab ${sortBy === k ? "on" : ""}" data-sort="${k}">${l}</button>`).join("");
    const regBtns = regions.map((r) =>
      `<button class="cc-chip ${regionFilter === r ? "on" : ""}" data-reg="${r}">` +
      `${r === "all" ? "All regions" : esc(regionLabel(r))}</button>`).join("");
    el.innerHTML = `<div class="cc-tabs">${sortBtns}</div><div class="cc-chips">${regBtns}</div>`;
    el.querySelectorAll("[data-sort]").forEach((b) =>
      b.onclick = () => { sortBy = b.dataset.sort; renderFeed(); renderControls(); });
    el.querySelectorAll("[data-reg]").forEach((b) =>
      b.onclick = () => { regionFilter = b.dataset.reg; renderFeed(); renderControls(); });
  }

  function renderFeed() {
    const el = $("feed"); if (!el) return;
    let list = clusters.slice();
    if (regionFilter !== "all") list = list.filter((c) => c.rep.region === regionFilter);
    if (sortBy === "latest") list = list.slice().sort((a, b) => hoursOld(a.rep) - hoursOld(b.rep));
    list = list.slice(0, 48);
    if (!list.length) { el.innerHTML = '<div class="cc-empty">No crude stories yet — the desk is syncing.</div>'; return; }
    el.innerHTML = list.map(card).join("");
  }

  // ====================================================================== //
  //  Orchestration + live polling                                          //
  // ====================================================================== //
  function renderAll() {
    renderStatus(); renderRibbon(); renderCatalysts(); renderBreaking(); renderPanels();
    renderControls(); renderFeed();
  }

  function showToast(n) {
    const t = $("newtoast"); if (!t) return;
    t.innerHTML = `<span class="d"></span>${n} new stor${n === 1 ? "y" : "ies"} · tap to refresh`;
    t.hidden = false;
    t.onclick = () => { t.hidden = true; renderAll(); window.scrollTo({ top: 0, behavior: "smooth" }); };
  }

  function applyMetrics(rows) {
    metrics = {};
    (rows || []).forEach((r) => { metrics[r.metric] = r; });
  }

  function poll() {
    Promise.all([fetchNews(), fetchMetrics()]).then(([rows, mrows]) => {
      const next = buildArticles(rows);
      const fresh = next.filter((a) => !knownUrls.has(a.url));
      articles = next; applyMetrics(mrows); recompute(); lastSync = new Date();
      renderStatus(); renderRibbon(); renderBreaking(); renderPanels();
      if (fresh.length) showToast(fresh.length);
      knownUrls = new Set(next.map((a) => a.url));
    }).catch(() => {});
  }

  function startTimers() {
    clearInterval(pollTimer); clearInterval(tickTimer);
    pollTimer = setInterval(() => { if (!document.hidden) poll(); }, POLL_MS);
    tickTimer = setInterval(() => { renderBreaking(); renderStatus(); renderCatalysts(); }, 60000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
  }

  Promise.all([fetchNews(), fetchMetrics()]).then(([rows, mrows]) => {
    articles = buildArticles(rows); applyMetrics(mrows); recompute();
    knownUrls = new Set(articles.map((a) => a.url)); lastSync = new Date();
    renderAll(); startTimers();
  }).catch((e) => {
    $("feed").innerHTML = '<div class="cc-empty">Could not load the crude desk from Supabase.</div>';
  });
})();
