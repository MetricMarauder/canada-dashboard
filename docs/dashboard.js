import {pulse, spark} from "./pulse.js";

"use strict";
const CANADA = "Canada";
const ALL_INDUSTRIES = "Total employed, all industries";
const INDUSTRY_TOTALS = [ALL_INDUSTRIES, "Goods-producing sector", "Services-producing sector",
                         "Wholesale and retail trade"];
const DARK24 = ["#2E91E5", "#E15F99", "#1CA71C", "#FB0D0D", "#DA16FF", "#222A2A", "#B68100", "#750D86",
                "#EB663B", "#511CFB", "#00A08B", "#FB00D1", "#FC0080"];
const GEO_ORDER = ["Newfoundland and Labrador", "Prince Edward Island", "Nova Scotia", "New Brunswick",
                   "Quebec", "Ontario", "Manitoba", "Saskatchewan", "Alberta", "British Columbia",
                   "Yukon", "Northwest Territories", "Nunavut"];
const GEO_COLOURS = Object.fromEntries(GEO_ORDER.map((g, i) => [g, DARK24[i]]));
GEO_COLOURS[CANADA] = "#888888";
const GEO_POSITIONS = {
  "Newfoundland and Labrador": [48.8, -56.0], "Prince Edward Island": [46.4, -63.2],
  "Nova Scotia": [44.9, -63.3], "New Brunswick": [46.6, -66.4], "Quebec": [51.5, -72.5],
  "Ontario": [49.5, -85.5], "Manitoba": [54.5, -97.5], "Saskatchewan": [54.0, -105.9],
  "Alberta": [54.5, -114.5], "British Columbia": [54.0, -124.5], "Yukon": [63.5, -135.5],
  "Northwest Territories": [64.5, -119.0], "Nunavut": [66.5, -96.0],
};
const SCALES = {
  Reds: ["rgb(255,245,240)", "rgb(254,224,210)", "rgb(252,187,161)", "rgb(252,146,114)", "rgb(251,106,74)", "rgb(239,59,44)", "rgb(203,24,29)", "rgb(165,15,21)", "rgb(103,0,13)"],
  Oranges: ["rgb(255,245,235)", "rgb(254,230,206)", "rgb(253,208,162)", "rgb(253,174,107)", "rgb(253,141,60)", "rgb(241,105,19)", "rgb(217,72,1)", "rgb(166,54,3)", "rgb(127,39,4)"],
  Greens: ["rgb(247,252,245)", "rgb(229,245,224)", "rgb(199,233,192)", "rgb(161,217,155)", "rgb(116,196,118)", "rgb(65,171,93)", "rgb(35,139,69)", "rgb(0,109,44)", "rgb(0,68,27)"],
  Blues: ["rgb(247,251,255)", "rgb(222,235,247)", "rgb(198,219,239)", "rgb(158,202,225)", "rgb(107,174,214)", "rgb(66,146,198)", "rgb(33,113,181)", "rgb(8,81,156)", "rgb(8,48,107)"],
  RdYlGn: ["rgb(165,0,38)", "rgb(215,48,39)", "rgb(244,109,67)", "rgb(253,174,97)", "rgb(254,224,139)", "rgb(255,255,191)", "rgb(217,239,139)", "rgb(166,217,106)", "rgb(102,189,99)", "rgb(26,152,80)", "rgb(0,104,55)"],
};
const PLOT_CONFIG = { responsive: true, displaylogo: false, modeBarButtonsToRemove: ["select2d", "lasso2d"] };
const STEP = { M: 1, Q: 3, A: 12 };
const RUNNING_AVERAGE_YEARS = 5;
let DATA, REGIONS;
const state = { focus: CANADA, compare: ["Ontario", "Quebec", "British Columbia", "Alberta"],
                from: 2001, to: 2026, real: false, tab: "Map", mapChoice: "Unemployment rate",
                industry: ALL_INDUSTRIES, dataKpis: null, jobLevel: "broad",
                jobOccupation: "Total, all occupations" };

// ── Number and date formatting ──────────────────────────────────────────────
const num = (v, d = 0) => v.toLocaleString("en-CA", { minimumFractionDigits: d, maximumFractionDigits: d });
/** "+1.2" / "−1.2"; a change that rounds to zero is just "0.0", with no sign. */
const signed = (v, d = 1) => Math.abs(v) < 0.5 / 10 ** d ? num(0, d) : (v >= 0 ? "+" : "−") + num(Math.abs(v), d);
/** Good/bad colouring for a change, ignoring changes that round to zero. */
const direction = (v, d = 1) => Math.abs(v) < 0.5 / 10 ** d ? null : v > 0;
function money(v, d = 2) {
  for (const [size, suffix] of [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]])
    if (Math.abs(v) >= size) return `$${num(v / size, d)}${suffix}`;
  return `$${num(v)}`;
}
function moneyShort(v) {
  for (const [size, suffix] of [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"], [1, ""]])
    if (Math.abs(v) >= size) {
      const s = v / size, d = Math.abs(s) >= 100 ? 0 : Math.abs(s) >= 10 ? 1 : 2;
      return `$${num(s, d)}${suffix}`;
    }
  return `$${num(v)}`;
}
function people(v) {
  if (Math.abs(v) >= 1e6) return `${num(v / 1e6, 2)}M`;
  if (Math.abs(v) >= 1e3) return `${num(v / 1e3, 1)}K`;
  return num(v);
}
const monthYear = d => d.toLocaleString("en-CA", { month: "long", year: "numeric", timeZone: "UTC" });
const shortMonthYear = d => d.toLocaleString("en-CA", { month: "short", year: "numeric", timeZone: "UTC" });
const year = d => String(d.getUTCFullYear());
const iso = d => d.toISOString().slice(0, 10);
const yearsBefore = (d, n) => new Date(Date.UTC(d.getUTCFullYear() - n, d.getUTCMonth(), 1));
const escapeHtml = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// ── Data access ─────────────────────────────────────────────────────────────
const cache = new Map();
/** Points {d, v, prev, chg, pct, freq} for one KPI/region/category; prev is a year earlier. */
function points(kpi, geo, category = "") {
  const key = `${kpi}|${category}|${geo}`;
  if (cache.has(key)) return cache.get(key);
  const rec = DATA.series[key];
  let out = [];
  if (rec) {
    const [y, m] = rec.s.split("-").map(Number), step = STEP[rec.f], lag = 12 / step;
    out = rec.v.map((v, i) => {
      const months = m - 1 + i * step;
      const prev = i >= lag ? rec.v[i - lag] : null;
      const ok = v != null && prev != null;
      return { d: new Date(Date.UTC(y + Math.floor(months / 12), months % 12, 1)), v, prev,
               chg: ok ? v - prev : null, pct: ok && prev !== 0 ? (v / prev - 1) * 100 : null, freq: rec.f };
    }).filter(p => p.v != null);
  }
  cache.set(key, out);
  return out;
}
/**
 * Average of each month and the ones before it, for one region's monthly points.
 * Only where all the months exist, so the line starts once there's a full window.
 */
function runningAverage(pts, months = RUNNING_AVERAGE_YEARS * 12) {
  return pts.flatMap((p, i) => {
    const first = pts[i - months + 1];
    if (!first || +first.d !== Date.UTC(p.d.getUTCFullYear(), p.d.getUTCMonth() - months + 1, 1)) return [];
    return [{ d: p.d, v: pts.slice(i - months + 1, i + 1).reduce((sum, q) => sum + q.v, 0) / months }];
  });
}
const last = pts => pts.length ? pts[pts.length - 1] : null;
const inYears = pts => pts.filter(p => p.d.getUTCFullYear() >= state.from && p.d.getUTCFullYear() <= state.to);
/** Latest point of one KPI for every region that has it: {region: point}. */
function latestBy(kpi, category = "") {
  const out = {};
  for (const r of REGIONS) { const p = last(points(kpi, r, category)); if (p) out[r] = p; }
  return out;
}
const maxDate = byRegion => new Date(Math.max(...Object.values(byRegion).map(p => +p.d)));
const without = (obj, key) => Object.fromEntries(Object.entries(obj).filter(([k]) => k !== key));
const gdpKpi = () => state.real ? "gdp_real" : "gdp_nominal";
const perCapitaKpi = () => state.real ? "gdp_per_capita_real" : "gdp_per_capita";
const dollarsNote = () => state.real ? "chained 2017 $" : "current $";

// ── Charts ──────────────────────────────────────────────────────────────────
const THEMES = {
  light: { bg: "#ffffff", text: "#1f2328", muted: "#656d76", grid: "#eceff3", zero: "#d0d7de",
           land: "#f4f4f4", ocean: "#eef4fa", lake: "#e6f0fa", country: "#666666", border: "#555555",
           outline: "#000000", hoverBg: "#ffffff" },
  dark:  { bg: "#0d1117", text: "#e6edf3", muted: "#8b949e", grid: "#21262d", zero: "#30363d",
           land: "#262c36", ocean: "#0b1622", lake: "#0f1f30", country: "#8b949e", border: "#6e7681",
           outline: "#e6edf3", hoverBg: "#161b22" },
};
const theme = () => THEMES[document.documentElement.dataset.theme === "dark" ? "dark" : "light"];
const baseLayout = (title, extra = {}) => {
  const t = theme();
  return {
    title: { text: title, font: { size: 16, color: t.text }, x: 0.01, xanchor: "left" },
    font: { family: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif", size: 12, color: t.text },
    paper_bgcolor: t.bg, plot_bgcolor: t.bg,
    hoverlabel: { bgcolor: t.hoverBg, bordercolor: t.zero, font: { color: t.text } },
    modebar: { bgcolor: "rgba(0,0,0,0)", color: t.muted, activecolor: t.text }, ...extra,
  };
};
const gridAxis = extra => ({ gridcolor: theme().grid, zerolinecolor: theme().zero, automargin: true, ...extra });

/** Line per region; `reference` (Canada) is drawn dashed grey. `pick` picks the y value. */
function lineChart(el, regions, kpi, title, yTitle, { category = "", yFormat, reference, pick = p => p.v,
                                                     hline } = {}) {
  const trace = (geo, dash) => {
    const pts = inYears(points(kpi, geo, category)).filter(p => pick(p) != null);
    return { x: pts.map(p => iso(p.d)), y: pts.map(pick), name: geo, mode: "lines", type: "scatter",
             line: { color: dash ? "#888" : GEO_COLOURS[geo], dash: dash ? "dash" : "solid", width: 2 } };
  };
  const traces = regions.map(g => trace(g, false));
  if (reference) traces.push(trace(CANADA, true));
  const shapes = [], annotations = [];
  if (hline) {
    shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: hline.y, y1: hline.y,
                  line: { color: hline.color, dash: hline.dash || "solid", width: 1 } });
    if (hline.text) annotations.push({ xref: "paper", x: 0, y: hline.y, text: hline.text, showarrow: false,
                                       xanchor: "left", yanchor: "bottom", font: { color: hline.color } });
  }
  Plotly.react(el, traces, baseLayout(title, {
    hovermode: "x unified", legend: { orientation: "h", y: -0.15 }, margin: { t: 50, b: 10, l: 10, r: 10 },
    xaxis: gridAxis({}), yaxis: gridAxis({ title: { text: yTitle }, tickformat: yFormat }),
    shapes, annotations, height: 420,
  }), PLOT_CONFIG);
}

/** Horizontal bars sorted by value; `canada` adds a dashed reference line. */
function rankedBar(el, items, title, xTitle, fmt, { canada, highlight, rowHeight = 32 } = {}) {
  items = items.filter(i => i.value != null).sort((a, b) => a.value - b.value);
  const labels = items.map(i => i.label);
  const layout = baseLayout(title, {
    showlegend: false, margin: { t: 50, b: 10, l: 10, r: 60 }, height: Math.max(300, rowHeight * items.length + 80),
    xaxis: gridAxis({ title: { text: xTitle } }), yaxis: gridAxis({ categoryorder: "array", categoryarray: labels }),
    shapes: [], annotations: [],
  });
  if (canada != null) {
    layout.shapes.push({ type: "line", yref: "paper", y0: 0, y1: 1, x0: canada, x1: canada,
                         line: { color: "#888", dash: "dash", width: 1 } });
    layout.annotations.push({ yref: "paper", y: 1, x: canada, text: "Canada", showarrow: false, yanchor: "bottom" });
  }
  Plotly.react(el, [{
    type: "bar", orientation: "h", x: items.map(i => i.value), y: labels,
    marker: { color: labels.map(l => l === highlight ? "#d62728" : "#1f77b4") },
    // With negative bars, "auto" puts long bars' labels inside so they don't run into the region names.
    text: items.map(i => fmt(i.value)), textposition: items.some(i => i.value < 0) ? "auto" : "outside",
    cliponaxis: false, insidetextanchor: "middle",
    hovertemplate: "%{y}: %{text}<extra></extra>",
  }], layout, PLOT_CONFIG);
}

/**
 * Province and territory borders. Plotly's own world map (the same file it already downloads)
 * holds each province's outline; draw only the lines two provinces share, so the coast and
 * the US border aren't drawn twice.
 */
const CANADA_SUBUNITS = new Set(["AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"]);
let provinceBorders = null, provinceBordersLoading = false;

function loadProvinceBorders(onReady) {
  if (provinceBordersLoading) return;
  provinceBordersLoading = true;
  fetch("https://cdn.plot.ly/un/world_50m.json").then(r => r.json()).then(topo => {
    const [sx, sy] = topo.transform.scale, [tx, ty] = topo.transform.translate;
    const arcs = topo.arcs.map(arc => {
      let x = 0, y = 0;
      return arc.map(([dx, dy]) => [(x += dx) * sx + tx, (y += dy) * sy + ty]);
    });
    const arcIds = geometry => (geometry.type === "Polygon" ? [geometry.arcs] : geometry.arcs)
      .flat(2).map(a => (a < 0 ? ~a : a));
    const uses = new Map();
    for (const g of topo.objects.subunits.geometries) {
      if (!CANADA_SUBUNITS.has(g.id)) continue;
      const ids = arcIds(g);
      const [lon, lat] = arcs[ids[0]][0];
      if (lat < 41 || lon > -50) continue;  // same two-letter code in Australia or Brazil
      for (const i of new Set(ids)) uses.set(i, (uses.get(i) || 0) + 1);
    }
    const lat = [], lon = [];
    for (const [i, n] of uses) {
      if (n < 2) continue;
      for (const [x, y] of arcs[i]) { lon.push(x); lat.push(y); }
      lon.push(null); lat.push(null);
    }
    provinceBorders = { lat, lon };
    onReady();
  }).catch(() => {});  // the map still works without the borders
}

/** Bubble map: one bubble per region, coloured by value, sized by population. Click = new headline region. */
function provinceMap(el, values, title, scale, fmt) {
  const pop = latestBy("population");
  const geos = Object.keys(values).filter(g => GEO_POSITIONS[g]);
  let sizes = geos.map(g => Math.sqrt(Math.max(pop[g] ? pop[g].v : 0, 0)));
  const biggest = Math.max(...sizes);
  sizes = sizes.map(s => Math.max(s, biggest * 0.25));
  const colours = SCALES[scale];
  if (!provinceBorders) loadProvinceBorders(() => { if (state.tab === "Map") render(); });
  const borders = provinceBorders
    ? [{ type: "scattergeo", mode: "lines", lat: provinceBorders.lat, lon: provinceBorders.lon,
         line: { color: theme().border, width: 1.2 }, hoverinfo: "skip", showlegend: false }]
    : [];
  Plotly.react(el, [
    { type: "choropleth", locations: ["CAN"], z: [1], showscale: false, hoverinfo: "skip",
      colorscale: [[0, theme().land], [1, theme().land]],
      marker: { line: { color: theme().country, width: 1 } } },
    ...borders,
    { type: "scattergeo", lat: geos.map(g => GEO_POSITIONS[g][0]), lon: geos.map(g => GEO_POSITIONS[g][1]),
      mode: "markers+text", text: geos.map(g => fmt(values[g])), customdata: geos, textposition: "middle center",
      textfont: { color: "black", size: 11 }, hovertemplate: "<b>%{customdata}</b><br>%{text}<extra></extra>",
      marker: { size: sizes, sizemode: "area", sizeref: 2 * biggest / 55 ** 2, color: geos.map(g => values[g]),
                colorscale: colours.map((c, i) => [i / (colours.length - 1), c]), showscale: true,
                colorbar: { title: { text: "" }, thickness: 14 },
                line: { color: theme().outline, width: geos.map(g => g === state.focus ? 3 : 0.5) } } },
  ], baseLayout(title, {
    height: 560, margin: { t: 50, b: 0, l: 0, r: 0 }, showlegend: false,
    geo: { resolution: 50, bgcolor: theme().bg, showframe: false,
           showland: false, showcoastlines: false, showcountries: false,
           projection: { type: "conic conformal", rotation: { lon: -96 }, parallels: [49, 77] },
           lataxis: { range: [41, 85] }, lonaxis: { range: [-143, -50] } },
  }), PLOT_CONFIG);
  if (!el.dataset.bound) {
    el.dataset.bound = "1";
    el.on("plotly_click", e => {
      const p = e.points.find(p => p.customdata);
      if (p && p.customdata !== state.focus) setFocus(p.customdata);
    });
  }
}

/** Each industry's share of all jobs and job growth for one region's latest month, or null. */
function industrySnapshot(geo) {
  const total = last(points("employment", geo, ALL_INDUSTRIES));
  if (!total) return null;
  const rows = [];
  for (const cat of DATA.industries) {
    if (INDUSTRY_TOTALS.includes(cat)) continue;
    const p = points("employment", geo, cat).find(p => +p.d === +total.d);
    if (p) rows.push({ industry: cat, ...p, share: p.v / total.v * 100 });
  }
  return { rows, month: total.d, total: total.v };
}

/** Two panels sharing one list of industries: share of jobs (left), job growth (right). */
function shareGrowthChart(el, snap, title, region, canada) {
  const data = [...snap.rows].sort((a, b) => a.share - b.share);
  const order = data.map(r => r.industry);
  const traces = [];
  if (canada) {
    const byName = Object.fromEntries(canada.rows.map(r => [r.industry, r]));
    const c = order.map(n => byName[n] || {});
    const grey = { color: "#9e9e9e" };
    traces.push({ type: "bar", orientation: "h", y: order, x: c.map(r => r.share), marker: grey, width: 0.25,
                  name: "Canada", legendgroup: "canada", xaxis: "x", yaxis: "y",
                  hovertemplate: "%{y}<br>Canada: %{x:.1f}% of jobs<extra></extra>" });
    traces.push({ type: "bar", orientation: "h", y: order, x: c.map(r => r.pct), marker: grey, width: 0.25,
                  name: "Canada", legendgroup: "canada", showlegend: false, xaxis: "x2", yaxis: "y",
                  hovertemplate: "%{y}<br>Canada: %{x:+.1f}%<extra></extra>" });
  }
  traces.push({ type: "bar", orientation: "h", y: order, x: data.map(r => r.share), marker: { color: "#5b6abf" },
                width: 0.45, name: region, showlegend: !!canada, xaxis: "x", yaxis: "y",
                text: data.map(r => `${num(r.share, 1)}%`), textposition: "outside", cliponaxis: false,
                customdata: data.map(r => `${people(r.v)} jobs (was ${people(r.prev)})`),
                hovertemplate: "%{y}<br>%{x:.1f}% of jobs<br>%{customdata}<extra></extra>" });
  traces.push({ type: "bar", orientation: "h", y: order, x: data.map(r => r.pct), width: 0.45, showlegend: false,
                marker: { color: data.map(r => r.pct >= 0 ? "#2ca02c" : "#d62728") }, xaxis: "x2", yaxis: "y",
                name: region, text: data.map(r => `${signed(r.pct)}%`), textposition: "outside", cliponaxis: false,
                customdata: data.map(r => `${r.chg >= 0 ? "+" : "−"}${num(Math.abs(r.chg))} jobs`),
                hovertemplate: "%{y}<br>%{x:+.1f}% (%{customdata})<extra></extra>" });

  let span = Math.max(...data.map(r => Math.abs(r.pct)));
  let topShare = Math.max(...data.map(r => r.share));
  if (canada) {
    span = Math.max(span, ...canada.rows.map(r => Math.abs(r.pct)));
    topShare = Math.max(topShare, ...canada.rows.map(r => r.share));
  }
  const panelTitle = (text, x) => ({ text: `<b>${text}</b>`, xref: "paper", yref: "paper", x, y: 1, xanchor: "center",
                                     yanchor: "bottom", showarrow: false, font: { size: 13 } });
  Plotly.react(el, traces, baseLayout(title, {
    barmode: "group", bargap: 0.2, height: Math.max(420, (canada ? 38 : 30) * order.length + 150),
    margin: { t: 80, b: 10, l: 10, r: 30 }, legend: { orientation: "h", y: -0.06, x: 0.5, xanchor: "center" },
    xaxis: gridAxis({ domain: [0, 0.485], range: [0, topShare * 1.25], ticksuffix: "%" }),
    xaxis2: gridAxis({ domain: [0.515, 1], range: [-span * 1.35, span * 1.35], ticksuffix: "%", zeroline: false }),
    yaxis: gridAxis({ categoryorder: "array", categoryarray: order }),
    annotations: [panelTitle("Share of all jobs", 0.2425), panelTitle("Job growth, past 12 months", 0.7575)],
    shapes: [{ type: "line", xref: "x2", yref: "paper", x0: 0, x1: 0, y0: 0, y1: 1, line: { color: "#999", width: 1 } }],
  }), PLOT_CONFIG);
}

// ── Page sections ───────────────────────────────────────────────────────────
function headlinePeriod(point) {
  if (point.freq === "A") return year(point.d);
  return shortMonthYear(point.d);
}

function headlineRange(kpi, geo, category = "") {
  const selected = inYears(points(kpi, geo, category));
  const end = last(selected);
  if (!end) return null;
  const start = selected.length > 1 ? selected[0] : null;
  return {
    ...end, start,
    chg: start ? end.v - start.v : null,
    pct: start && start.v !== 0 ? (end.v / start.v - 1) * 100 : null,
    selected,
  };
}

function renderCards() {
  const cards = [];
  const headline = (kpi, label, fmt, { kind = "pct", inverse = false } = {}) => {
    const p = headlineRange(kpi, state.focus);
    if (!p) return cards.push({ label, value: "n/a", title: "No observations in the selected years" });
    const period = headlinePeriod(p);
    const change = kind === "pts" ? p.chg : p.pct;
    const unit = kind === "pts" ? " pp" : "%";
    const delta = change == null ? null : `${signed(change)}${unit} since ${headlinePeriod(p.start)}`;
    const up = direction(change);
    cards.push({ chart: spark(p.selected), label: `${label} · ${period}`, value: fmt(p.v), delta,
                 good: up == null ? null : up !== inverse,
                 title: DATA.kpis[kpi].label });
  };
  headline(gdpKpi(), "GDP", moneyShort);
  const growth = headlineRange("gdp_real", state.focus);
  if (growth?.pct != null) {
    cards.push({ label: "Real GDP growth", value: `${signed(growth.pct)}%`,
                 delta: `${headlinePeriod(growth.start)}–${headlinePeriod(growth)}`,
                 title: "Cumulative inflation-adjusted GDP growth across the selected years" });
  } else cards.push({ label: "Real GDP growth", value: "n/a" });
  headline(perCapitaKpi(), "Per capita", moneyShort);
  headline("population", "Population", people);
  headline("unemployment_rate", "Jobless", v => `${num(v, 1)}%`, { kind: "pts", inverse: true });
  headline("inflation_rate", "Inflation", v => `${num(v, 1)}%`, { kind: "pts", inverse: true });

  document.getElementById("glance-title").textContent = `Economic Pulse · ${state.focus}`;
  document.getElementById("pulse").textContent = pulse(growth, [
    ["Unemployment", headlineRange("unemployment_rate", state.focus)],
    ["Inflation", headlineRange("inflation_rate", state.focus)]
  ], monthYear, num);
  document.getElementById("cards").innerHTML = cards.map(c => `
    <div class="card" title="${escapeHtml(c.title || "")}">
      <div class="label">${escapeHtml(c.label)}</div>
      <div class="value">${escapeHtml(c.value)}</div>
      ${c.delta ? `<div class="delta ${c.good == null ? "flat" : c.good ? "good" : "bad"}">${
        c.delta.startsWith("−") ? "↓ " : c.delta.startsWith("+") ? "↑ " : ""}${escapeHtml(c.delta)}</div>` : ""}
      ${c.chart || ""}
    </div>`).join("");

  const monthly = headlineRange("gdp_real_monthly", CANADA);
  document.getElementById("monthly-gdp").textContent = state.focus === CANADA && monthly
    ? `Monthly real GDP (${monthYear(monthly.d)}): ${money(monthly.v)} annualized` +
      (monthly.pct == null ? "." : `, ${signed(monthly.pct)}% since ${monthYear(monthly.start.d)}.`) : "";
}

const MAP_CHOICES = () => ["Unemployment rate", "Inflation rate", `GDP per capita (${dollarsNote()})`,
                           "Real GDP growth", "Population growth"];

function realGrowthAt(date) {
  const out = {};
  for (const r of REGIONS) {
    const p = points("gdp_real", r).find(p => +p.d === +date);
    if (p && p.pct != null) out[r] = p.pct;
  }
  return out;
}
const values = byRegion => Object.fromEntries(Object.entries(byRegion).map(([g, p]) => [g, p.v]));

// Year-over-year changes. Monthly indicators use the same calendar month in each benchmark year.
function indicators(region) {
  const inflation = new Map(points("inflation_rate", region).map(p => [+p.d, p.v]));
  const changes = k => points(k, region).map(p => ({d:p.d, v:p.pct}));
  const pay = points("hourly_wage", region).map(p => {
    const cpi = inflation.get(+p.d);
    return {d:p.d, v:p.pct == null || cpi == null ? null : 100 * (p.pct - cpi) / (100 + cpi)};
  });
  const shelter = new Map(points("shelter_cpi",region).map(p => [+p.d,p.pct]));
  const housing = points("hourly_wage",region).map(p => {
    const cost = shelter.get(+p.d);
    return {d:p.d, v:p.pct == null || cost == null ? null : 100 * (p.pct-cost)/(100+cost)};
  });
  return [changes("gdp_real"), changes("gdp_per_capita_real"), pay, points("unemployment_rate",region),
          
          points("employment",region,ALL_INDUSTRIES).map(p => ({d:p.d,v:p.pct})), housing];
}
const measures = ["Real GDP growth", "Real GDP growth per person", "Real hourly wage growth",
                  "Unemployment rate", "Employment growth", "Wage growth adjusted for shelter costs"];
const percent = x => Number.isFinite(x) ? num(x, 2) + "%" : "—";
function benchmark(series, n) {
  const end = last(series);
  if (!end) return null;
  const byDate = new Map(series.map(p => [+p.d,p.v]));
  const sample = Array.from({length:n}, (_,i) => byDate.get(+yearsBefore(end.d,i+1)));
  return sample.every(Number.isFinite) ? sample.reduce((a,b) => a+b,0)/n : null;
}

function scorecard() {
  const rows = indicators(state.focus);
  const table = rows.map((series,i) => {
    const p = last(series), prior = benchmark(series,1);
    const delta = Number.isFinite(p?.v) && prior != null ? (p.v-prior)*(i===3?-1:1) : null;
    const status = delta == null ? "Unavailable" : Math.abs(delta)<0.1-1e-9 ? "Stable" :
      delta>0 ? "Improving" : "Deteriorating";
    return `<tr><th scope="row">${measures[i]}</th><td>${p ? i<2 ? year(p.d) : shortMonthYear(p.d) : "—"}</td>
      <td>${percent(p?.v)}</td><td>${percent(prior)}</td><td>${percent(benchmark(series,5))}</td>
      <td>${percent(benchmark(series,10))}</td><td>${status}</td></tr>`;
  }).join("");
  const total = last(rows[0]), person = last(rows[1]);
  const gap = total && person && +total.d===+person.d && Number.isFinite(total.v) && Number.isFinite(person.v)
    ? `In ${year(total.d)}, real GDP growth was ${percent(total.v)} overall and ${percent(person.v)} per person.` : "";
  document.getElementById("score").innerHTML = `<h3>Economic scorecard · ${escapeHtml(state.focus)}</h3>
    <p>${gap}</p><div class="table-wrap"><table><thead><tr><th>Indicator</th><th>Period</th><th>Latest</th>
    <th>Year ago</th><th>5-year mean</th><th>10-year mean</th><th>Direction</th></tr></thead><tbody>${table}</tbody></table></div>
    <p class="caption">Growth rates compare with a year earlier. Direction compares each rate with its level a year earlier.
    Higher growth or lower unemployment is improving. Changes under 0.10 percentage points are stable.
    Means use the preceding years, matching the calendar month for monthly data. A dash means insufficient data.
    Real pay uses average hourly wages for employees aged 15+, all industries, unadjusted, divided by the all-items CPI index relative to a year earlier. The shelter measure uses shelter CPI instead. A positive value means wages outpaced shelter prices. It measures changes in affordability, not absolute housing costs.</p>`;
}
function rankings() {
  const i = Number(document.getElementById("rank-by").value || 0);
  const entries = REGIONS.filter(r => r !== CANADA && !["Yukon","Northwest Territories","Nunavut"].includes(r))
    .map(r => ({r,p:last(indicators(r)[i])})).filter(x => Number.isFinite(x.p?.v));
  const date = Math.max(...entries.map(x => +x.p.d));
  const sorted = entries.filter(x => +x.p.d===date).sort((a,b) => (a.p.v-b.p.v)*(i===3?1:-1));
  const period = i<2 ? year(new Date(date)) : monthYear(new Date(date));
  document.getElementById("ranks").innerHTML = sorted.length ? `<table><caption>${measures[i]} · ${period}</caption>
    <thead><tr><th>Rank</th><th>Province</th><th>Rate</th></tr></thead><tbody>${sorted.map(({r,p}) =>
      `<tr class="${r===state.focus?"focus":""}"><td>${1+sorted.findIndex(x => percent(x.p.v)===percent(p.v))}</td>
      <td>${escapeHtml(r)}</td><td>${percent(p.v)}</td></tr>`).join("")}</tbody></table>` : "No comparable observations.";
}

function renderMap() {
  scorecard();
  const select = document.getElementById("map-choice");
  const choices = MAP_CHOICES();
  if (!choices.includes(state.mapChoice)) state.mapChoice = choices.find(c => c.startsWith(state.mapChoice.slice(0, 6))) || choices[0];
  select.innerHTML = choices.map(c => `<option${c === state.mapChoice ? " selected" : ""}>${escapeHtml(c)}</option>`).join("");
  let vals, title, scale, fmt;
  const choice = state.mapChoice;
  if (choice === "Unemployment rate") {
    const u = latestBy("unemployment_rate");
    vals = values(u); title = `Unemployment rate, ${monthYear(maxDate(u))}`; scale = "Reds"; fmt = v => `${num(v, 1)}%`;
  } else if (choice === "Inflation rate") {
    const i = latestBy("inflation_rate");
    vals = values(i); title = `Inflation (CPI, 12-month change), ${monthYear(maxDate(i))}`; scale = "Oranges";
    fmt = v => `${num(v, 1)}%`;
  } else if (choice.startsWith("GDP per capita")) {
    const pc = latestBy(perCapitaKpi());
    vals = values(pc); title = `GDP per person, ${year(maxDate(pc))} (${dollarsNote()})`; scale = "Greens";
    fmt = v => `$${num(v / 1e3)}K`;
  } else if (choice === "Real GDP growth") {
    const gdpYear = maxDate(latestBy(gdpKpi()));
    vals = realGrowthAt(gdpYear); title = `Real GDP growth, ${year(gdpYear)}`; scale = "RdYlGn"; fmt = v => `${signed(v)}%`;
  } else {
    const p = latestBy("population");
    vals = Object.fromEntries(Object.entries(p).filter(([, x]) => x.pct != null).map(([g, x]) => [g, x.pct]));
    title = `Population growth, year to ${monthYear(maxDate(p))}`; scale = "Blues"; fmt = v => `${signed(v)}%`;
  }
  vals = without(vals, CANADA);
  provinceMap(document.getElementById("map"), vals, title, scale, fmt);
  const missing = Object.keys(GEO_POSITIONS).filter(g => !(g in vals));
  document.getElementById("map-caption").textContent = "Click a bubble to make it the headline region. " +
    "Bubble size shows population." + (missing.length ? ` Not published for: ${missing.join(", ")}.` : "");
}

function renderOverview() {
  rankings();
  const gdp = latestBy(gdpKpi()), gdpYear = maxDate(gdp), growth = realGrowthAt(gdpYear);
  const pc = latestBy(perCapitaKpi()), pop = latestBy("population");
  const un = latestBy("unemployment_rate"), inf = latestBy("inflation_rate");
  const canadaGdp = gdp[CANADA] ? gdp[CANADA].v : null;
  const cell = (v, f) => v == null ? "—" : f(v);
  const rows = REGIONS.map(r => {
    const share = gdp[r] && canadaGdp ? gdp[r].v / canadaGdp * 100 : null;
    return `<tr class="${r === state.focus ? "focus" : ""}"><td>${escapeHtml(r)}</td>
      <td>${cell(gdp[r] && gdp[r].v, v => num(v / 1e9, 1))}</td>
      <td>${cell(share, v => `<span class="bar"><span style="width:${Math.max(v, 0.5) * 0.9}px"></span>${num(v, 1)}%</span>`)}</td>
      <td>${cell(growth[r], v => `${signed(v)}%`)}</td>
      <td>${cell(pc[r] && pc[r].v, v => num(v))}</td>
      <td>${cell(pop[r] && pop[r].v, v => num(v / 1e6, 2))}</td>
      <td>${cell(pop[r] && pop[r].pct, v => `${signed(v, 2)}%`)}</td>
      <td>${cell(un[r] && un[r].v, v => `${num(v, 1)}%`)}</td>
      <td>${cell(inf[r] && inf[r].v, v => `${num(v, 1)}%`)}</td></tr>`;
  }).join("");
  document.getElementById("overview").innerHTML = `<table><thead><tr><th>Region</th>
    <th title="${dollarsNote()}">GDP ${year(gdpYear)} ($B)</th><th title="Share of Canada's GDP">Share of GDP</th>
    <th title="Real GDP, vs previous year">Real growth ${year(gdpYear)}</th>
    <th title="${dollarsNote()}">GDP per capita ($)</th><th>Population (M)</th><th>Pop. growth (1 yr)</th>
    <th>Unemployment</th><th title="CPI, 12-month change">Inflation</th></tr></thead><tbody>${rows}</tbody></table>`;
  document.getElementById("overview-caption").textContent = `Latest available period for each measure. ` +
    `Unemployment and inflation are ${monthYear(maxDate(un))}; population is ${monthYear(maxDate(pop))}. ` +
    "The Labour Force Survey and the provincial CPI don't cover the territories.";
}

function renderGdp() {
  lineChart(document.getElementById("gdp-monthly"), [CANADA], "gdp_real_monthly", "Canada's real GDP, monthly",
            "Chained 2017 $ (annualized)");
  const gdp = without(latestBy(gdpKpi()), CANADA);
  rankedBar(document.getElementById("gdp-ranked"), Object.entries(gdp).map(([g, p]) => ({ label: g, value: p.v })),
            `GDP by province/territory, ${year(maxDate(gdp))} (${dollarsNote()})`, "GDP", v => money(v),
            { highlight: state.focus });
  const hasCompare = state.compare.length > 0;
  document.getElementById("gdp-compare").hidden = !hasCompare;
  document.getElementById("gdp-empty").hidden = hasCompare;
  if (hasCompare) {
    lineChart(document.getElementById("gdp-trend"), state.compare, gdpKpi(), `GDP over time (${dollarsNote()})`, "GDP");
    lineChart(document.getElementById("gdp-growth"), state.compare, "gdp_real", "Real GDP growth, year over year",
              "% change", { pick: p => p.pct, reference: true, hline: { y: 0, color: theme().zero } });
  }
}

function renderPerCapita() {
  const pc = latestBy(perCapitaKpi());
  rankedBar(document.getElementById("pc-ranked"),
            Object.entries(without(pc, CANADA)).map(([g, p]) => ({ label: g, value: p.v })),
            `GDP per person, ${year(maxDate(pc))} (${dollarsNote()})`, "Dollars per person", v => `$${num(v / 1e3)}K`,
            { canada: pc[CANADA] && pc[CANADA].v, highlight: state.focus });
  lineChart(document.getElementById("pc-trend"), state.compare, perCapitaKpi(),
            `GDP per person over time (${dollarsNote()})`, "Dollars per person", { yFormat: "$,.0f", reference: true });
}

function renderRateTab(kpi, rankedId, trendId, rankedTitle, xTitle, trendTitle, yTitle, hline) {
  const latest = latestBy(kpi);
  rankedBar(document.getElementById(rankedId),
            Object.entries(without(latest, CANADA)).map(([g, p]) => ({ label: g, value: p.v })),
            `${rankedTitle}, ${monthYear(maxDate(latest))}`, xTitle, v => `${num(v, 1)}%`,
            { canada: latest[CANADA] && latest[CANADA].v, highlight: state.focus });
  lineChart(document.getElementById(trendId), state.compare, kpi, trendTitle, yTitle, { reference: true, hline });
}

function renderInflation() {
  const target = { y: 2, color: "#2ca02c", dash: "dot", text: "Bank of Canada 2% target" };
  renderRateTab("inflation_rate", "inf-ranked", "inf-trend", "Inflation", "% change in prices over 12 months",
                "Inflation rate, monthly", "% change vs a year earlier", target);

  // The headline region's monthly rate with its running average (Canada for a territory).
  const region = points("inflation_rate", state.focus).length ? state.focus : CANADA;
  const monthly = points("inflation_rate", region);
  const trace = (pts, name, line) => ({ type: "scatter", mode: "lines", name, line,
    x: pts.map(p => iso(p.d)), y: pts.map(p => p.v), hovertemplate: "%{y:.1f}%" });
  Plotly.react(document.getElementById("inf-average"), [
    trace(inYears(monthly), "Monthly rate", { color: "#999", width: 1.5 }),
    // Average the full history first, so the first year shown has its earlier months too.
    trace(inYears(runningAverage(monthly)), `${RUNNING_AVERAGE_YEARS}-year running average`,
          { color: "#d62728", width: 3 }),
  ], baseLayout(`Inflation trend, ${region}`, {
    hovermode: "x unified", legend: { orientation: "h", y: -0.15 }, margin: { t: 50, b: 10, l: 10, r: 10 },
    xaxis: gridAxis({}), yaxis: gridAxis({ title: { text: "% change vs a year earlier" } }), height: 420,
    shapes: [{ type: "line", xref: "paper", x0: 0, x1: 1, y0: target.y, y1: target.y,
               line: { color: target.color, dash: target.dash, width: 1 } }],
    annotations: [{ xref: "paper", x: 0, y: target.y, text: target.text, showarrow: false,
                    xanchor: "left", yanchor: "bottom", font: { color: target.color } }],
  }), PLOT_CONFIG);
}

function renderIndustry() {
  const select = document.getElementById("industry");
  const industries = [...DATA.industries].sort((a, b) =>
    (a !== ALL_INDUSTRIES) - (b !== ALL_INDUSTRIES) || INDUSTRY_TOTALS.includes(a) - INDUSTRY_TOTALS.includes(b)
    || a.localeCompare(b));
  select.innerHTML = industries.map(i => `<option${i === state.industry ? " selected" : ""}>${escapeHtml(i)}</option>`).join("");
  const snap = industrySnapshot(state.focus);
  document.getElementById("ind-body").hidden = !snap;
  const empty = document.getElementById("ind-empty");
  empty.hidden = !!snap;
  if (!snap) {
    empty.textContent = `The Labour Force Survey doesn't publish employment by industry for ${state.focus}. ` +
                        "Pick Canada or a province as the headline region.";
    return;
  }
  rankedBar(document.getElementById("ind-ranked"), snap.rows.map(r => ({ label: r.industry, value: r.v })),
            `Jobs by industry in ${state.focus}, ${monthYear(snap.month)}`, "People employed", people,
            { highlight: state.industry });
  lineChart(document.getElementById("ind-trend"), state.compare, "employment", `${state.industry}: people employed`,
            "People", { category: state.industry, yFormat: ",.0f" });
  document.getElementById("ind-changes-title").innerHTML = `<b>Biggest changes over the past year in ` +
    `${escapeHtml(state.focus)}</b> (${monthYear(yearsBefore(snap.month, 1))} to ${monthYear(snap.month)})`;
  const rows = [...snap.rows].sort((a, b) => b.chg - a.chg).map(r => `<tr><td>${escapeHtml(r.industry)}</td>
    <td>${num(r.v)}</td><td>${num(r.prev)}</td><td>${r.chg >= 0 ? "+" : "−"}${num(Math.abs(r.chg))}</td>
    <td>${signed(r.pct)}%</td></tr>`).join("");
  document.getElementById("ind-changes").innerHTML = `<table><thead><tr><th>Industry</th><th>Jobs now</th>
    <th>A year ago</th><th>Change</th><th>% change</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function renderShareGrowth() {
  const snap = industrySnapshot(state.focus);
  const empty = document.getElementById("sg-empty"), chart = document.getElementById("sg-chart");
  empty.hidden = !!snap; chart.hidden = !snap;
  if (!snap) {
    empty.textContent = `The Labour Force Survey doesn't publish employment by industry for ${state.focus}. ` +
                        "Pick Canada or a province as the headline region.";
    document.getElementById("sg-caption").textContent = "";
    return;
  }
  const canada = state.focus === CANADA ? null : industrySnapshot(CANADA);
  shareGrowthChart(chart, snap, `Jobs by industry in ${state.focus}: how big, and how fast they're growing ` +
                   `(${monthYear(snap.month)})`, state.focus, canada);
  const growing = [...snap.rows].sort((a, b) => b.pct - a.pct);
  const top = growing[0], bottom = growing[growing.length - 1];
  const jobs = snap.rows.reduce((s, r) => s + r.v, 0);
  document.getElementById("sg-caption").textContent =
    `Left: each industry's share of the ${people(jobs)} jobs in ${state.focus}. Right: change in jobs from ` +
    `${monthYear(yearsBefore(snap.month, 1))} to ${monthYear(snap.month)}. Fastest growing: ${top.industry} ` +
    `(${signed(top.pct)}%); weakest: ${bottom.industry} (${signed(bottom.pct)}%).` +
    (canada ? " Thin grey bars show Canada for comparison." : "") +
    " Labour Force Survey, seasonally adjusted; hover a bar for job counts.";
}

function renderPopulation() {
  const pop = latestBy("population");
  rankedBar(document.getElementById("pop-ranked"),
            Object.entries(without(pop, CANADA)).map(([g, p]) => ({ label: g, value: p.pct })),
            `Population growth, year to ${monthYear(maxDate(pop))}`, "% change", v => `${signed(v, 2)}%`,
            { canada: pop[CANADA] && pop[CANADA].pct, highlight: state.focus });
  lineChart(document.getElementById("pop-trend"), state.compare, "population", "Population", "People",
            { yFormat: ",.0f" });
}

// ── Trade ───────────────────────────────────────────────────────────────────
const PARTNERS = ["United States", "European Union", "China", "United Kingdom", "Mexico", "Japan",
                  "South Korea", "India"];

/** Sum of the latest 12 monthly values of one series (null unless all 12 are there). */
function last12(kpi, geo, category) {
  const pts = points(kpi, geo, category).slice(-12);
  return pts.length === 12 ? { v: pts.reduce((s, p) => s + p.v, 0), d: pts[11].d } : null;
}

/** Exports and imports over time for one region, with the balance as bars. */
function tradeFlowsChart(el, geo, kpis, title) {
  const series = kpis.map(([kpi, name, colour]) => {
    const pts = inYears(points(kpi, geo));
    return { x: pts.map(p => iso(p.d)), y: pts.map(p => p.v / 1e9), name, type: "scatter", mode: "lines",
             line: { color: colour, width: 2 }, hovertemplate: "%{y:$,.1f}B" };
  });
  Plotly.react(el, series, baseLayout(title, {
    hovermode: "x unified", legend: { orientation: "h", y: -0.15 }, margin: { t: 50, b: 10, l: 10, r: 10 },
    xaxis: gridAxis({}), yaxis: gridAxis({ title: { text: "Billions of dollars" }, tickprefix: "$", ticksuffix: "B",
                                          tickformat: ",~r" }),
    height: 420,
  }), PLOT_CONFIG);
}

/** Two bars per row (e.g. exports and imports), sorted by the first. */
function pairedBar(el, rows, names, colours, title, xTitle, fmt) {
  rows = rows.filter(r => r.a != null).sort((x, y) => x.a - y.a);
  const labels = rows.map(r => r.label);
  Plotly.react(el, ["a", "b"].map((k, i) => ({
    type: "bar", orientation: "h", name: names[i], x: rows.map(r => r[k]), y: labels,
    marker: { color: colours[i] }, text: rows.map(r => r[k] == null ? "" : fmt(r[k])),
    textposition: "outside", cliponaxis: false, hovertemplate: `${names[i]}: %{text}<extra>%{y}</extra>`,
  })), baseLayout(title, {
    barmode: "group", legend: { orientation: "h", y: -0.12 }, margin: { t: 50, b: 10, l: 10, r: 70 },
    height: Math.max(320, 44 * rows.length + 110), xaxis: gridAxis({ title: { text: xTitle } }),
    yaxis: gridAxis({ categoryorder: "array", categoryarray: labels }),
  }), PLOT_CONFIG);
}

function renderTrade() {
  const geo = state.focus;
  const ex = last(points("exports_12m", geo)), im = last(points("imports_12m", geo));
  const bal = last(points("trade_balance_12m", geo)), us = last(points("exports_us_share", geo));
  const signedMoney = v => (v < 0 ? "−" : "+") + moneyShort(Math.abs(v));
  // kind: "pct" = % change, "money" = dollar change, "pts" = percentage-point change
  const card = (label, p, fmt, kind, goodWhenUp) => {
    if (!p) return `<div class="card"><div class="label">${label}</div><div class="value">n/a</div></div>`;
    let delta = "", cls = "flat";
    if (p.prev != null) {
      const change = kind === "pct" ? p.pct : p.chg;
      delta = kind === "pct" ? `${signed(change)}% y/y` : kind === "pts" ? `${signed(change)} pts y/y`
        : `${signedMoney(change)} y/y`;
      const up = direction(change, kind === "money" ? -9 : 1);
      if (up != null) cls = goodWhenUp == null ? "flat" : up === goodWhenUp ? "good" : "bad";
      delta = (delta.startsWith("−") ? "↓ " : delta.startsWith("+") ? "↑ " : "") + delta;
    }
    return `<div class="card" title="12 months to ${monthYear(p.d)}; change is versus the 12 months a year earlier.">
      <div class="label">${label} · 12 mo to ${shortMonthYear(p.d)}</div>
      <div class="value">${fmt(p.v)}</div><div class="delta ${cls}">${escapeHtml(delta)}</div></div>`;
  };
  document.getElementById("trade-cards").innerHTML =
    card("Exports", ex, moneyShort, "pct", true) + card("Imports", im, moneyShort, "pct", null) +
    card("Trade balance", bal, v => (v < 0 ? "−" : "") + moneyShort(Math.abs(v)), "money", true) +
    card("Sent to the US", us, v => `${num(v, 1)}%`, "pts", null);

  tradeFlowsChart(document.getElementById("trade-flows"), geo,
    [["exports_12m", "Exports", "#1f77b4"], ["imports_12m", "Imports", "#ff7f0e"],
     ["trade_balance_12m", "Balance", "#2ca02c"]], `${geo}: goods trade with other countries, 12-month totals`);

  const balance = without(latestBy("trade_balance_12m"), CANADA);
  rankedBar(document.getElementById("trade-balance"),
            Object.entries(balance).map(([g, p]) => ({ label: g, value: p.v })),
            `Trade balance by province, 12 months to ${shortMonthYear(maxDate(balance))}`,
            "Exports minus imports", v => (v < 0 ? "−" : "") + moneyShort(Math.abs(v)), { highlight: geo });

  const exp = without(latestBy("exports_12m"), CANADA), imp = latestBy("imports_12m");
  pairedBar(document.getElementById("trade-exports"),
            Object.entries(exp).map(([g, p]) => ({ label: g, a: p.v, b: imp[g] ? imp[g].v : null })),
            ["Exports", "Imports"], ["#1f77b4", "#ff7f0e"],
            `Exports and imports by province, 12 months to ${shortMonthYear(maxDate(exp))}`, "Dollars", moneyShort);

  const share = latestBy("exports_us_share");
  rankedBar(document.getElementById("trade-us"),
            Object.entries(without(share, CANADA)).map(([g, p]) => ({ label: g, value: p.v })),
            `Share of exports going to the United States, 12 months to ${shortMonthYear(maxDate(share))}`,
            "% of exports", v => `${num(v, 0)}%`, { canada: share[CANADA] && share[CANADA].v, highlight: geo });

  const partners = PARTNERS.map(name => ({ label: name, a: (last12("partner_exports", CANADA, name) || {}).v,
                                           b: (last12("partner_imports", CANADA, name) || {}).v }));
  const partnerEnd = last12("partner_exports", CANADA, "All countries");
  pairedBar(document.getElementById("trade-partners"), partners, ["Exports", "Imports"], ["#1f77b4", "#ff7f0e"],
            `Canada's biggest trading partners, 12 months to ${partnerEnd ? shortMonthYear(partnerEnd.d) : ""}`,
            "Dollars", moneyShort);

  document.getElementById("trade-caption").textContent =
    "Goods only, customs basis, from StatCan table 12-10-0175. Monthly provincial figures aren't seasonally " +
    "adjusted, so these are totals over the latest 12 months. Exports include re-exports. Imports are " +
    "credited to the province where the importer is recorded, which isn't always where the goods end up, " +
    "so provincial imports are less exact than exports. Trading partners: Canada as a whole, balance of " +
    "payments basis, seasonally adjusted (table 12-10-0011).";

  // Between provinces
  const ipx = latestBy("interprovincial_exports"), ipYear = maxDate(ipx);
  const intx = latestBy("international_exports"), ipm = latestBy("interprovincial_imports");
  pairedBar(document.getElementById("ip-destinations"),
            Object.entries(ipx).map(([g, p]) => ({ label: g, a: p.v, b: intx[g] ? intx[g].v : null })),
            ["To other provinces", "To other countries"], ["#9467bd", "#1f77b4"],
            `Where each province's sales go, ${year(ipYear)}`, "Dollars", moneyShort);
  rankedBar(document.getElementById("ip-balance"),
            Object.entries(ipx).filter(([g]) => ipm[g]).map(([g, p]) => ({ label: g, value: p.v - ipm[g].v })),
            `Trade balance with the rest of Canada, ${year(ipYear)}`, "Sales to minus purchases from other provinces",
            v => (v < 0 ? "−" : "") + moneyShort(Math.abs(v)), { highlight: geo });
  const ipGeo = geo === CANADA ? "Ontario" : geo;
  tradeFlowsChart(document.getElementById("ip-trend"), ipGeo,
    [["interprovincial_exports", "Sales to other provinces", "#9467bd"],
     ["interprovincial_imports", "Purchases from other provinces", "#8c564b"],
     ["international_exports", "Exports to other countries", "#1f77b4"],
     ["international_imports", "Imports from other countries", "#ff7f0e"]],
    `${ipGeo}: trade with the rest of Canada and the world, yearly`);
  document.getElementById("ip-caption").textContent =
    `Goods and services, current dollars, from StatCan table 36-10-0697 (latest year ${year(ipYear)}; ` +
    "published about a year later). Sales to other provinces cancel out for Canada as a whole, so there's no " +
    "Canada line." + (geo === CANADA ? " The trend chart shows Ontario; pick a province as the headline region to see it." : "");
}

/** Rows for the Data tab: chosen KPIs, headline + compared regions, chosen years. */
function dataRows() {
  const rows = [];
  for (const kpi of state.dataKpis) {
    const categories = [...new Set(Object.keys(DATA.series)
      .filter(key => key.startsWith(kpi + "|")).map(key => key.split("|")[1]))];
    for (const geo of [state.focus, ...state.compare.filter(g => g !== state.focus)])
      for (const cat of categories)
        for (const p of inYears(points(kpi, geo, cat)))
          rows.push([kpi, DATA.kpis[kpi].label, cat, geo, iso(p.d), { M: "monthly", Q: "quarterly", A: "annual" }[p.freq],
                     p.v, DATA.kpis[kpi].unit]);
  }
  return rows;
}
const DATA_HEADER = ["kpi", "kpi_label", "category", "geo", "ref_date", "frequency", "value", "unit"];

function renderData() {
  const kpis = Object.keys(DATA.kpis).sort();
  if (!state.dataKpis) state.dataKpis = kpis.filter(k => k !== "employment");
  document.getElementById("data-kpis").innerHTML = kpis.map(k => `<label title="${escapeHtml(DATA.kpis[k].label)}">
    <input type="checkbox" value="${k}"${state.dataKpis.includes(k) ? " checked" : ""}> ${k}</label>`).join("");
  const rows = dataRows(), shown = rows.slice(0, 300);
  document.getElementById("data-caption").textContent = `${num(rows.length)} rows for ${state.focus}` +
    (state.compare.length ? ` and ${state.compare.length} compared regions` : "") + `, ${state.from}–${state.to}.` +
    (rows.length > shown.length ? ` Showing the first ${shown.length}; the download has them all.` : "") +
    " Employment has a row per industry, so it's off by default.";
  document.getElementById("data-table").innerHTML = `<table><thead><tr>${DATA_HEADER.map(h => `<th>${h}</th>`).join("")}
    </tr></thead><tbody>${shown.map(r => `<tr>${r.map(c => `<td>${escapeHtml(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

function downloadCsv() {
  const quote = v => /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v);
  const csv = [DATA_HEADER, ...dataRows()].map(r => r.map(quote).join(",")).join("\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  link.download = "canada_kpis.csv";
  link.click();
  URL.revokeObjectURL(link.href);
}

// ── Job market (Ontario, Job Vacancy and Wage Survey) ──────────────────────
const quarterLabel = d => `Q${Math.floor(d.getUTCMonth() / 3) + 1} ${d.getUTCFullYear()}`;
/** Dates for a list of quarterly values starting at "YYYY-MM". */
function quarterDates(start, n) {
  const [y, m] = start.split("-").map(Number);
  return Array.from({ length: n }, (_, i) => new Date(Date.UTC(y, m - 1 + 3 * i, 1)));
}
const pctText = v => v == null ? "n/a" : `${signed(v)}%`;

function renderJobs() {
  const jobs = DATA.jobs;
  document.getElementById("job-body").hidden = !jobs;
  document.getElementById("job-empty").hidden = !!jobs;
  if (!jobs) return;
  const byName = Object.fromEntries(jobs.occupations.map(o => [o.name, o]));
  const total = jobs.occupations.find(o => o.level === "total");
  const totalOutlook = jobs.outlook.find(o => o.level === "total");

  // Cards: latest quarter and the year-ahead forecast for all occupations.
  const dates = quarterDates(total.s, total.vac.length);
  const i = total.vac.length - 1, ago = i - 4;
  const change = (now, then) => now != null && then != null ? (now / then - 1) * 100 : null;
  const cards = [
    { label: `Job vacancies · ${quarterLabel(dates[i])}`, value: people(total.vac[i]),
      delta: change(total.vac[i], total.vac[ago]), suffix: "% y/y",
      title: "Jobs employers were actively trying to fill, average over the quarter." },
    { label: `Offered wage · ${quarterLabel(dates[i])}`, value: `$${num(total.wage[i], 2)}/h`,
      delta: change(total.wage[i], total.wage[ago]), suffix: "% y/y",
      title: "Average hourly wage offered for vacant positions." },
    { label: "Vacancies, past 4 quarters", value: people(totalOutlook.vacancies_past_year),
      delta: totalOutlook.change_past_year_pct, suffix: "% vs year before" },
    { label: "Forecast, next 4 quarters", value: people(totalOutlook.vacancies_next_year),
      delta: totalOutlook.growth_next_year_pct, suffix: "% vs past 4 quarters",
      title: `Model: ${jobs.accuracy.champion_label}.` },
  ];
  document.getElementById("job-cards").innerHTML = cards.map(c => {
    const up = c.delta == null ? null : direction(c.delta);
    const text = c.delta == null ? "" : `${signed(c.delta)}${c.suffix}`;
    return `<div class="card" title="${escapeHtml(c.title || "")}">
      <div class="label">${escapeHtml(c.label)}</div><div class="value">${escapeHtml(c.value)}</div>
      ${text ? `<div class="delta ${up == null ? "flat" : up ? "good" : "bad"}">${
        text.startsWith("−") ? "↓ " : text.startsWith("+") ? "↑ " : ""}${escapeHtml(text)}</div>` : ""}</div>`;
  }).join("");

  // Which fields are growing: forecast change in openings, next 4 quarters vs the past 4.
  document.getElementById("job-level").value = state.jobLevel;
  const groups = jobs.outlook.filter(o => o.level === state.jobLevel && o.growth_next_year_pct != null)
    .sort((a, b) => a.growth_next_year_pct - b.growth_next_year_pct);
  const labels = groups.map(g => g.occupation);
  Plotly.react(document.getElementById("job-growth"), [{
    type: "bar", orientation: "h", x: groups.map(g => g.growth_next_year_pct), y: labels,
    marker: { color: groups.map(g => g.growth_next_year_pct > 0 ? "#2ca02c" : "#d62728") },
    text: groups.map(g => pctText(g.growth_next_year_pct)), textposition: "auto", cliponaxis: false,
    customdata: groups.map(g => [pctText(g.change_past_year_pct), num(g.vacancies_past_year)]),
    hovertemplate: "%{y}<br>Forecast, next 4 quarters: %{text}<br>Past 4 quarters vs the 4 before: " +
                   "%{customdata[0]}<br>Vacancies, past 4 quarters: %{customdata[1]}<extra></extra>",
  }], baseLayout("Which fields are growing? Forecast change in job openings, next 4 quarters vs the past 4", {
    showlegend: false, margin: { t: 50, b: 10, l: 10, r: 40 }, height: Math.max(320, 30 * groups.length + 90),
    xaxis: gridAxis({ title: { text: "% change in vacancies" } }),
    yaxis: gridAxis({ categoryorder: "array", categoryarray: labels }),
  }), PLOT_CONFIG);

  const money2 = v => v == null ? "n/a" : `$${num(v, 2)}`;
  const rows = [...groups].reverse().map(g => `<tr><td>${escapeHtml(g.occupation)}</td>
    <td>${num(g.vacancies_past_year)}</td><td>${pctText(g.change_past_year_pct)}</td>
    <td>${pctText(g.growth_next_year_pct)}</td><td>${money2(g.wage_latest)}</td>
    <td>${pctText(g.wage_change_pct)}</td></tr>`).join("");
  document.getElementById("job-table").innerHTML = `<table><thead><tr><th>Occupation</th>
    <th>Vacancies, past 4 quarters</th><th>Change vs year before</th><th>Forecast change, next 4 quarters</th>
    <th>Offered wage ($/h)</th><th>Wage change, 1 year</th></tr></thead><tbody>${rows}</tbody></table>`;

  // Trend and forecast for one occupation.
  const names = [total.name, ...jobs.outlook.filter(o => o.level === state.jobLevel)
    .sort((a, b) => b.vacancies_past_year - a.vacancies_past_year).map(o => o.occupation)];
  if (!names.includes(state.jobOccupation)) state.jobOccupation = total.name;
  document.getElementById("job-occupation").innerHTML = names.map(n =>
    `<option${n === state.jobOccupation ? " selected" : ""}>${escapeHtml(n)}</option>`).join("");
  const occ = byName[state.jobOccupation];
  const when = quarterDates(occ.s, occ.vac.length).map(iso);
  const traces = [];
  if (occ.fc.s) {
    const ahead = quarterDates(occ.fc.s, occ.fc.v.length).map(iso);
    traces.push({ x: [...ahead, ...[...ahead].reverse()], y: [...occ.fc.hi, ...[...occ.fc.lo].reverse()],
                  type: "scatter", fill: "toself", fillcolor: "rgba(31,119,180,0.18)", line: { width: 0 },
                  name: "80% range", hoverinfo: "skip" });
    let lastI = occ.vac.length - 1;
    while (lastI > 0 && occ.vac[lastI] == null) lastI--;
    traces.push({ x: [when[lastI], ...ahead], y: [occ.vac[lastI], ...occ.fc.v], type: "scatter",
                  mode: "lines+markers", name: "Forecast", line: { color: "#1f77b4", dash: "dash" },
                  hovertemplate: "%{y:,.0f}" });
  }
  traces.unshift({ x: when, y: occ.vac, type: "scatter", mode: "lines+markers", name: "Vacancies",
                   line: { color: "#1f77b4" }, hovertemplate: "%{y:,.0f}" });
  const lineLayout = (title, yTitle, yFormat) => baseLayout(title, {
    hovermode: "x unified", legend: { orientation: "h", y: -0.15 }, margin: { t: 50, b: 10, l: 10, r: 10 },
    xaxis: gridAxis({}), yaxis: gridAxis({ title: { text: yTitle }, tickformat: yFormat, rangemode: "tozero" }),
    height: 420 });
  Plotly.react(document.getElementById("job-trend"), traces,
               lineLayout(`Job vacancies: ${occ.name}`, "Vacancies", ",.0f"), PLOT_CONFIG);
  Plotly.react(document.getElementById("job-wage"), [{
    x: when, y: occ.wage, type: "scatter", mode: "lines+markers", name: "Offered wage",
    line: { color: "#1f77b4" }, hovertemplate: "$%{y:.2f}" }],
    lineLayout(`Average offered hourly wage: ${occ.name}`, "$ per hour", ".2f"), PLOT_CONFIG);

  // How the forecast works and how accurate it is.
  const acc = jobs.accuracy, periods = Object.entries(acc.periods);
  document.getElementById("job-method-text").innerHTML = `The forecast uses <b>${escapeHtml(
    acc.champion_label.toLowerCase())}</b>. Each model was tested on quarters it hadn't seen: from each test ` +
    "quarter it forecast the next 1 to 4 quarters, and those forecasts were compared with what StatCan later " +
    "published. A model is used instead of the baseline (the same quarter last year) only if it beats it in all " +
    "three test periods. The error is the WAPE: the forecasts' total miss as a % of actual vacancies, over the " +
    "10 broad categories (lower is better).";
  const models = Object.keys(acc.models).sort((a, b) => acc.mean_wape_broad[a] - acc.mean_wape_broad[b]);
  document.getElementById("job-accuracy").innerHTML = `<table><thead><tr><th>Model</th>${periods.map(([, p]) =>
    `<th>${escapeHtml(p.label)} (${p.origins[0].slice(0, 4)}–${p.origins[1].slice(0, 4)})</th>`).join("")}
    <th>Average</th></tr></thead><tbody>${models.map(m => `<tr${m === acc.champion ? ' class="focus"' : ""}>
    <td>${escapeHtml(acc.models[m])}</td>${periods.map(([p]) => `<td>${num(acc.scores_broad[p][m].wape, 1)}%</td>`).join("")}
    <td>${num(acc.mean_wape_broad[m], 1)}%</td></tr>`).join("")}</tbody></table>`;
  document.getElementById("job-caption").textContent = "Statistics Canada, Job Vacancy and Wage Survey, table " +
    "14-10-0444-01, quarterly, not seasonally adjusted, occupations by NOC 2021. The survey skipped the second " +
    "and third quarters of 2020. Small groups can have quarters StatCan doesn't publish. Released " +
    `${jobs.source.release_time.replace("T", " ")}.`;
}

const RENDER_TAB = {
  "Outlook": () => {},
  "Map": renderMap, "Provinces compared": renderOverview, "GDP": renderGdp, "GDP per capita": renderPerCapita,
  "Unemployment": () => renderRateTab("unemployment_rate", "un-ranked", "un-trend", "Unemployment rate", "%",
                                      "Unemployment rate, monthly", "% of labour force"),
  "Inflation": renderInflation,
  "Employment by industry": renderIndustry, "Industry share & growth": renderShareGrowth,
  "Job market": renderJobs, "Trade": renderTrade,
  "Population": renderPopulation, "Data": renderData,
};

const groups = {
  Overview: ["Map", "Outlook"],
  Economy: ["GDP", "GDP per capita", "Trade"],
  "Labour Market": ["Unemployment", "Employment by industry", "Industry share & growth", "Job market"],
  "Cost of Living": ["Inflation"],
  "Regional Explorer": ["Provinces compared", "Population"],
  "Data Centre": ["Data"]
};
const tabs = Object.values(groups).flat();
function navigate() {
  const active = Object.keys(groups).find(k => groups[k].includes(state.tab));
  const draw = (id, labels, selected, target) => {
    const node = document.getElementById(id);
    const previous = node.contains(document.activeElement) && document.activeElement.textContent;
    node.replaceChildren(...labels.map(label => {
      const button = document.createElement("button");
      button.textContent = label;
      button.setAttribute("aria-pressed", label === selected);
      button.onclick = () => { state.tab = target(label); render(); };
      return button;
    }));
    if (previous) [...node.children].find(b => b.textContent === previous)?.focus();
  };
  draw("tabs", Object.keys(groups), active, k => groups[k][0]);
  draw("views", groups[active].length > 1 ? groups[active] : [], state.tab, k => k);
}

async function readData(file) {
  const response = await fetch(file);
  if (!response.ok) throw new Error("HTTP " + response.status);
  return response.json();
}

let full, pending;
async function render() {
  renderCards();
  navigate();
  const panels = document.querySelectorAll(".panel");
  const status = document.getElementById("status");
  if (!full && !["Map", "Provinces compared", "Outlook"].includes(state.tab)) {
    panels.forEach(panel => panel.hidden = true);
    status.textContent = "Loading details…";
    if (pending) return;
    pending = true;
    try {
      const details = await readData("data.json");
      if (details.built !== DATA.built) throw new Error("Snapshot changed");
      DATA = details;
      cache.clear();
      full = true;
    } catch {
      if (status.textContent) {
        status.innerHTML = 'Details unavailable. Refresh the page if the data changed. <button>Retry</button>';
        status.querySelector("button").onclick = render;
      }
      return;
    } finally { pending = false; }
    return render();
  }
  status.textContent = "";
  for (const panel of panels) panel.hidden = panel.dataset.tab !== state.tab;
  RENDER_TAB[state.tab]();
}

function setFocus(region) {
  state.focus = region;
  document.getElementById("focus").value = region;
  render();
}

// ── Controls ────────────────────────────────────────────────────────────────
function setupControls() {
  const rankBy = document.getElementById("rank-by");
  measures.forEach((name,i) => rankBy.add(new Option(name,i)));
  rankBy.addEventListener("change", rankings);
  const focus = document.getElementById("focus");
  focus.innerHTML = REGIONS.map(r => `<option>${escapeHtml(r)}</option>`).join("");
  focus.value = state.focus;
  focus.addEventListener("change", () => setFocus(focus.value));

  const compare = document.getElementById("compare");
  const summary = document.getElementById("compare-summary");
  const search = document.getElementById("compare-search");
  const clear = document.getElementById("compare-clear");
  const updateSummary = () => {
    summary.textContent = state.compare.length ? `${state.compare.length} selected` : "Select regions";
    clear.disabled = !state.compare.length;
  };
  compare.innerHTML = REGIONS.filter(r => r !== CANADA).map(r => `<label><input type="checkbox" value="${escapeHtml(r)}"
    ${state.compare.includes(r) ? "checked" : ""}><span class="swatch" style="background:${GEO_COLOURS[r]}"></span>
    ${escapeHtml(r)}</label>`).join("");
  const updateComparison = () => {
    state.compare = [...compare.querySelectorAll("input:checked")].map(input => input.value);
    updateSummary();
    render();
  };
  compare.addEventListener("change", updateComparison);
  clear.addEventListener("click", () => {
    compare.querySelectorAll("input:checked").forEach(input => { input.checked = false; });
    updateComparison();
    search.focus();
  });
  search.addEventListener("input", () => {
    const term = search.value.trim().toLowerCase();
    let matches = 0;
    for (const label of compare.querySelectorAll("label")) {
      const match = label.textContent.toLowerCase().includes(term);
      label.style.display = match ? "" : "none";
      matches += Number(match);
    }
    document.getElementById("compare-empty").hidden = matches > 0;
  });
  updateSummary();
  document.addEventListener("click", e => {          // close the compare list when clicking elsewhere
    const box = document.querySelector("details.compare");
    if (box.open && !box.contains(e.target)) box.open = false;
  });

  const lastYear = Math.max(...Object.values(DATA.series).map(s => {
    const [y, m] = s.s.split("-").map(Number); return y + Math.floor((m - 1 + (s.v.length - 1) * STEP[s.f]) / 12);
  }));
  state.to = lastYear; state.from = lastYear - 25;
  const yearOptions = sel => { for (let y = 1976; y <= lastYear; y++) sel.add(new Option(y, y)); };
  const from = document.getElementById("year-from"), to = document.getElementById("year-to");
  yearOptions(from); yearOptions(to);
  from.value = state.from; to.value = state.to;
  const onYears = () => {
    state.from = Math.min(+from.value, +to.value); state.to = Math.max(+from.value, +to.value);
    from.value = state.from; to.value = state.to; render();
  };
  from.addEventListener("change", onYears); to.addEventListener("change", onYears);

  const real = document.getElementById("real");
  real.checked = state.real;
  real.addEventListener("change", () => { state.real = real.checked; render(); });

  document.getElementById("map-choice").addEventListener("change", e => { state.mapChoice = e.target.value; renderMap(); });
  document.getElementById("industry").addEventListener("change", e => { state.industry = e.target.value; renderIndustry(); });
  document.getElementById("job-level").addEventListener("change", e => { state.jobLevel = e.target.value; renderJobs(); });
  document.getElementById("job-occupation").addEventListener("change", e => { state.jobOccupation = e.target.value; renderJobs(); });
  document.getElementById("data-kpis").addEventListener("change", e => {
    state.dataKpis = [...document.querySelectorAll("#data-kpis input:checked")].map(i => i.value); renderData();
  });
  document.getElementById("download").addEventListener("click", downloadCsv);
}

// ── Light / dark mode ───────────────────────────────────────────────────────
function setupTheme() {
  const button = document.getElementById("theme");
  const label = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    button.textContent = dark ? "☀️ Light mode" : "🌙 Dark mode";
  };
  const apply = dark => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    label();
    if (REGIONS) render();   // redraw the open tab's charts in the new colours
  };
  button.addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    try { localStorage.setItem("theme", dark ? "dark" : "light"); } catch (e) {}
    apply(dark);
  });
  // Follow the device's setting until someone picks a mode with the button.
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", e => {
    let saved = null;
    try { saved = localStorage.getItem("theme"); } catch (err) {}
    if (!saved) apply(e.matches);
  });
  label();
}

async function main() {
  setupTheme();
  try {
    DATA = await readData("overview.json").catch(() => readData("data.json"));
  } catch (error) {
    document.getElementById("loading").textContent = `Couldn't load the data (${error}).`;
    return;
  }
  REGIONS = DATA.regions.map(r => r.name);
  const built = new Date(DATA.built);
  document.getElementById("built").textContent = "Data snapshot prepared " +
    built.toLocaleDateString("en-CA", { year: "numeric", month: "long", day: "numeric" }) + ". Figures show their reporting periods. See Statistics Canada release dates below.";
  document.getElementById("sources").innerHTML = `<table><thead><tr><th>Table</th><th>Title</th><th>Released</th>
    </tr></thead><tbody>${Object.entries(DATA.sources).map(([pid, s]) => `<tr><td>${escapeHtml(pid.replace(/^(..)(..)(....)$/, "$1-$2-$3-01"))}</td>
    <td>${escapeHtml(s.title)}</td><td>${escapeHtml(s.release_time.replace("T", " "))}</td></tr>`).join("")}
    </tbody></table>`;
  setupControls();
  document.getElementById("loading").hidden = true;
  document.getElementById("app").hidden = false;
  render();
}
main();
