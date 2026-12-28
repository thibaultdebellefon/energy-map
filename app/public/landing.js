/* Landing page: fills the live ticker, the three section stats, and the
   coverage strip from prices.json + news.json. Pure progressive enhancement —
   the page reads fine if the data hasn't been built yet. */
(function () {
  "use strict";
  const C = window.COMMODITIES;
  const fmt = (n) => n >= 1000 ? d3fmt(n) : n.toFixed(2);
  function d3fmt(n) { return n.toLocaleString("en-US", { maximumFractionDigits: 0 }); }
  const esc = (s) => (s || "").replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const safeImg = (u) => (typeof u === "string" && /^https?:\/\/[^\s"'()<>\\]+$/.test(u)) ? u : null;
  const safeUrl = (u) => {
    try { const x = new URL(u, location.href);
      return (x.protocol === "http:" || x.protocol === "https:") ? x.href : "#"; }
    catch (e) { return "#"; }
  };

  // ---- coverage strip (static, always renders) ----
  const cov = document.getElementById("coverage");
  if (cov) {
    cov.innerHTML = C.ORDER.map((k) =>
      `<span class="cov"><span class="dot" style="background:${C.color(k)}"></span>${C.label(k)}</span>`
    ).join("");
  }

  // ---- prices → ticker + trading stat (live from Supabase) ----
  SB.get("trading_series?select=commodity,points").then((rows) => {
    const series = {};
    rows.forEach((r) => { series[r.commodity] = r.points || []; });
    const priced = C.ORDER.filter((k) => (series[k] || []).length);

    const st = document.getElementById("stat-trading");
    if (st) st.innerHTML = `<b>${priced.length}</b> price series live <span class="go">→</span>`;

    const items = priced.map((k) => {
      const s = series[k];
      const last = s[s.length - 1][1];
      const prev = s[Math.max(0, s.length - 13)][1];
      const chg = prev ? (100 * (last - prev) / prev) : 0;
      return { k, last, chg };
    });
    const track = document.getElementById("ticker");
    if (track && items.length) {
      // Duplicate the row so the marquee can loop seamlessly (-50% keyframe).
      const one = items.map((it) => {
        const dir = it.chg >= 0 ? "up" : "down";
        const arw = it.chg >= 0 ? "▲" : "▼"; // ▲ ▼
        const sign = it.chg >= 0 ? "+" : "";
        return `<span class="tk"><span class="dot" style="background:${C.color(it.k)}"></span>` +
          `<span class="sym">${C.label(it.k).toUpperCase()}</span>` +
          `<span class="px">${fmt(it.last)}</span>` +
          `<span class="chg ${dir}">${arw} ${sign}${it.chg.toFixed(1)}%</span></span>`;
      }).join("");
      track.innerHTML = one + one;
    } else if (track) {
      track.innerHTML = `<span class="tk"><span class="px">Run app/build_news_trading.py to load prices</span></span>`;
    }
  }).catch(() => {});

  // ---- news → headline count (live from Supabase) ----
  SB.get("news?select=id").then((rows) => {
    const n = rows.length;
    const el = document.getElementById("stat-news");
    if (el) el.innerHTML = `<b>${n}</b> headline${n === 1 ? "" : "s"} indexed <span class="go">→</span>`;
  }).catch(() => {});

  // ---- latest headlines strip (photos → energy / trade ambiance) ----
  SB.get("news?select=title,url,source,commodities_tags,image" +
    "&order=published_date.desc&limit=60").then((rows) => {
    const box = document.getElementById("latest-news");
    if (!box) return;
    const seen = new Set();
    const withImg = rows.filter((r) => safeImg(r.image) &&
      !seen.has(r.title) && seen.add(r.title));   // prefer real photos, dedupe
    const pick = (withImg.length >= 4 ? withImg : withImg.concat(rows)).slice(0, 4);
    box.innerHTML = pick.map((r) => {
      const tag = (r.commodities_tags || [])[0] || "crude";
      const c = C.color(tag);
      const img = safeImg(r.image);
      const grad = `linear-gradient(135deg, color-mix(in srgb, ${c} 52%, #fff), ` +
        `color-mix(in srgb, ${c} 18%, #fff))`;
      const style = img ? `background:${grad};background-image:url('${esc(img)}')` : `background:${grad}`;
      return `<a class="lnews" href="${esc(safeUrl(r.url))}" target="_blank" rel="noopener">` +
        `<div class="lnews-img" style="${style}"></div>` +
        `<div class="lnews-b"><div class="lnews-tag" style="color:${c}">${esc(C.label(tag))}</div>` +
        `<div class="lnews-t">${esc(r.title)}</div>` +
        `<div class="lnews-s">${esc(r.source || "")}</div></div></a>`;
    }).join("");
  }).catch(() => {});
})();
