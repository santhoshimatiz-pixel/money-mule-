/* Statement Intelligence – dashboard (plain JS + Chart.js). All text from statements is inserted with textContent. */
(() => {
  "use strict";
  const $ = (s) => document.querySelector(s);
  // colours come from the CSS variables of the current theme (dark / light)
  function readColors() {
    const css = getComputedStyle(document.documentElement);
    const v = (n) => css.getPropertyValue(n).trim();
    return {
      credit: v("--credit"), debit: v("--debit"), balance: v("--balance"), ink: v("--ink"), ink2: v("--ink-2"),
      hair: v("--hair"), axis: v("--axis"), tipBg: v("--tip-bg"), low: v("--low"),
      sev: { critical: v("--critical"), serious: v("--serious"), warning: v("--warning"), info: v("--info") },
    };
  }
  let C = readColors();

  // ---------- formatting ----------
  const nf2 = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const nf0 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
  const money = (v) => (v == null ? "–" : "₹" + nf2.format(v));
  const money0 = (v) => (v == null ? "–" : "₹" + nf0.format(v));
  const short = (v) => {
    if (v == null) return "–";
    const a = Math.abs(v), s = v < 0 ? "-" : "";
    if (a >= 1e7) return s + "₹" + (a / 1e7).toFixed(2) + " Cr";
    if (a >= 1e5) return s + "₹" + (a / 1e5).toFixed(2) + " L";
    if (a >= 1e3) return s + "₹" + (a / 1e3).toFixed(1) + " K";
    return s + "₹" + a.toFixed(0);
  };
  const pct = (v, d = 1) => (v == null ? "–" : (v * 100).toFixed(d) + "%");
  const int = (v) => (v == null ? "–" : nf0.format(v));
  const dmy = (s) => (s ? String(s).slice(0, 10).split("-").reverse().join("-") : "–");
  const F = { money, money0, short, pct, int, date: dmy, text: (v) => (v == null ? "" : String(v)),
    num2: (v) => (v == null ? "–" : Number(v).toFixed(2)), num4: (v) => (v == null ? "–" : Number(v).toFixed(4)),
    yesno: (v) => (v ? "Yes" : "") };
  const NUMERIC = new Set(["money", "money0", "short", "pct", "int", "num2", "num4"]);

  // ---------- tiny DOM helper ----------
  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    if (attrs) for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k === "style") e.setAttribute("style", v);
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v);
    }
    for (const k of kids.flat()) if (k != null && k !== false) e.append(k instanceof Node ? k : document.createTextNode(String(k)));
    return e;
  }
  const card = (title, hint, ...kids) => h("div", { class: "card" }, title ? h("h3", { text: title }) : null,
    hint ? h("p", { class: "hint", text: hint }) : null, ...kids);
  // go = { hint, act }: makes the tile clickable (mouse, Enter or Space)
  const tile = (lab, val, sub, key, go) => {
    const t = h("div", { class: "tile" + (go ? " click" : "") },
      h("div", { class: "lab" }, key ? h("span", { class: "key k-" + key }) : null, lab, go ? h("span", { class: "go", text: "›" }) : null),
      h("div", { class: "val", text: val, style: String(val).length > 13 ? "font-size:16px" : null }),
      sub ? h("div", { class: "sub", text: sub }) : null);
    if (go) {
      t.tabIndex = 0;
      t.setAttribute("role", "button");
      t.title = go.hint;
      t.addEventListener("click", go.act);
      t.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go.act(); } });
    }
    return t;
  };
  // tile targets: a filtered transaction list, or a card on some tab
  const toTx = (f, hint) => ({ hint: hint || "Show these transactions", act: () => openTxns(f) });
  const toCard = (tab, title, hint) => ({ hint: hint || "Open the details", act: () => jump(tab, title) });
  const kv = (pairs) => h("div", { class: "kv" }, ...pairs.filter((p) => p[1] != null && p[1] !== "")
    .flatMap(([k, v]) => [h("div", { class: "k", text: k }), v instanceof Node ? h("div", { class: "v" }, v) : h("div", { class: "v", text: v })]));
  const legend = (items) => h("div", { class: "legend" }, ...items.map(([lab, key]) => h("span", null, h("span", { class: "key k-" + key }), lab)));

  // ---------- table ----------
  function table(cols, rows, opts = {}) {
    const limit = opts.limit ?? 50;
    let data = rows.slice(), sortK = null, asc = false, showAll = false;
    const wrap = h("div", { class: "tbl-wrap" + (opts.free ? " free" : "") });
    const foot = h("div", { class: "more" });
    function render() {
      wrap.textContent = "";
      const t = h("table");
      const tr = h("tr");
      cols.forEach((c) => tr.append(h("th", { class: NUMERIC.has(c.f) ? "num" : "", title: c.title || "",
        onclick: () => { if (sortK === c.k) asc = !asc; else { sortK = c.k; asc = !NUMERIC.has(c.f); } sortRows(); render(); } },
        c.label + (sortK === c.k ? (asc ? " ▲" : " ▼") : ""))));
      t.append(h("thead", null, tr));
      const tb = h("tbody");
      const view = showAll ? data : data.slice(0, limit);
      view.forEach((r) => {
        const row = h("tr", opts.onRow ? { style: "cursor:pointer", onclick: () => opts.onRow(r) } : null);
        cols.forEach((c) => {
          const v = r[c.k];
          let cell;
          if (c.render) cell = c.render(v, r);
          else cell = (typeof c.f === "function" ? c.f : F[c.f || "text"])(v, r);
          const td = h("td", { class: (NUMERIC.has(c.f) ? "num " : "") + (c.f === "date" || c.k === "month" ? "nw " : "") + (c.cls || "") });
          if (cell instanceof Node) td.append(cell); else td.textContent = cell;
          row.append(td);
        });
        tb.append(row);
      });
      if (!view.length) tb.append(h("tr", null, h("td", { colspan: cols.length, class: "muted", text: opts.empty || "Nothing found." })));
      t.append(tb);
      wrap.append(t);
      foot.textContent = "";
      if (data.length > limit) foot.append(`${showAll ? data.length : Math.min(limit, data.length)} of ${data.length} rows `,
        h("button", { onclick: () => { showAll = !showAll; render(); }, text: showAll ? "Show fewer" : "Show all" }));
    }
    function sortRows() {
      data.sort((a, b) => {
        const x = a[sortK], y = b[sortK];
        if (x == null) return 1; if (y == null) return -1;
        return (x > y ? 1 : x < y ? -1 : 0) * (asc ? 1 : -1);
      });
    }
    render();
    return h("div", null, wrap, foot);
  }

  // ---------- charts ----------
  Chart.defaults.color = C.ink2;
  Chart.defaults.borderColor = C.hair;
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 11.5;
  const charts = [];
  function chart(type, labels, datasets, o = {}) {
    const box = h("div", { class: "chartbox " + (o.size || "") });
    const cv = h("canvas", { role: "img", "aria-label": o.aria || "chart" });
    box.append(cv);
    const horizontal = o.horizontal;
    const valFmt = o.fmt || short;
    const cfg = {
      type, data: { labels, datasets: datasets.map((d) => ({
        label: d.label, data: d.data, backgroundColor: d.color, borderColor: d.color,
        borderWidth: (type === "line" || d.type === "line") ? 2 : 0, pointRadius: (type === "line" || d.type === "line") ? (d.points ?? 0) : undefined,
        pointHoverRadius: 4, tension: 0, borderDash: d.dash, type: d.type, order: d.order ?? 1,
        borderRadius: type === "bar" ? { topLeft: 4, topRight: 4, bottomLeft: horizontal ? 4 : 0, bottomRight: horizontal ? 4 : 0 } : undefined,
        borderSkipped: type === "bar" ? (horizontal ? "start" : "bottom") : undefined,
        maxBarThickness: 26, categoryPercentage: 0.8, barPercentage: 0.9, stepped: d.stepped, fill: false,
      })) },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false, indexAxis: horizontal ? "y" : "x",
        interaction: { mode: "index", intersect: false, axis: horizontal ? "y" : "x" },
        plugins: {
          legend: { display: false },
          tooltip: { backgroundColor: C.tipBg, borderColor: C.hair, borderWidth: 1, titleColor: C.ink, bodyColor: C.ink,
            padding: 8, boxWidth: 10, boxHeight: 2, usePointStyle: false,
            callbacks: { label: (ctx) => ` ${o.tipFmt ? o.tipFmt(ctx.parsed[horizontal ? "x" : "y"]) : money(ctx.parsed[horizontal ? "x" : "y"])}  ${ctx.dataset.label || ""}` } },
        },
        scales: {
          x: { grid: { display: !!horizontal, color: C.hair }, border: { color: C.axis },
            ticks: { maxRotation: 0, autoSkip: true, autoSkipPadding: 14 } },
          y: { grid: { display: !horizontal, color: C.hair }, border: { display: false }, beginAtZero: o.zero ?? true,
            ticks: { callback: horizontal ? function (v) { const l = this.getLabelForValue(v); return l.length > 26 ? l.slice(0, 25) + "…" : l; } : (v) => valFmt(v) } },
        },
      },
    };
    if (horizontal) cfg.options.scales.x.ticks.callback = (v) => valFmt(v);
    if (valFmt === int) cfg.options.scales[horizontal ? "x" : "y"].ticks.precision = 0;   // counts: whole-number ticks only
    // skip if the chart was replaced before it was drawn (e.g. quick filter changes)
    requestAnimationFrame(() => { if (cv.isConnected) charts.push(new Chart(cv, cfg)); });
    return box;
  }

  // ---------- dark / light theme ----------
  function setChartDefaults() {
    Chart.defaults.color = C.ink2;
    Chart.defaults.borderColor = C.hair;
  }
  function recolorCharts(old) {
    const map = { [old.credit]: C.credit, [old.debit]: C.debit, [old.balance]: C.balance };
    charts.forEach((ch) => {
      ch.data.datasets.forEach((d) => {
        if (map[d.backgroundColor]) d.backgroundColor = map[d.backgroundColor];
        if (map[d.borderColor]) d.borderColor = map[d.borderColor];
      });
      const sc = ch.options.scales;
      ["x", "y"].forEach((a) => {
        if (!sc[a]) return;
        sc[a].grid.color = C.hair; sc[a].border.color = C.axis; sc[a].ticks.color = C.ink2;
      });
      Object.assign(ch.options.plugins.tooltip, { backgroundColor: C.tipBg, borderColor: C.hair, titleColor: C.ink, bodyColor: C.ink });
      ch.update("none");
    });
  }
  function applyTheme(t, save) {
    const old = C;
    document.documentElement.setAttribute("data-theme", t);
    if (save) { try { localStorage.setItem("si-theme", t); } catch (e) { /* storage blocked: still switch */ } }
    C = readColors();
    setChartDefaults();
    recolorCharts(old);
    if (REP) renderAccount(REP);
    const btn = $("#themeBtn");
    if (btn) {
      btn.querySelector(".ico").textContent = t === "light" ? "☾" : "☀";
      btn.querySelector(".lbl").textContent = t === "light" ? "Dark mode" : "Light mode";
    }
  }
  function initTheme() {
    const cur = document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
    applyTheme(cur, false);
    const btn = $("#themeBtn");
    if (btn) btn.addEventListener("click", () =>
      applyTheme(document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light", true));
  }

  // ---------- state ----------
  let REP = null;
  const TAB_FOR_MODULE = { integrity: "profile", activity: "activity", pass_through: "flow", sync: "flow", time: "activity",
    risk_keywords: "narration", narration: "narration", concentration: "parties", relationships: "parties",
    structuring: "anomalies", benford: "anomalies", financial: "financial" };

  const TABS = [
    ["overview", "Overview", renderOverview],
    ["profile", "Profile & integrity", renderProfile],
    ["activity", "Activity & channels", renderActivity],
    ["flow", "Fund flow & pass-through", renderFlow],
    ["anomalies", "Benford & structuring", renderAnomalies],
    ["narration", "Narration & business", renderNarration],
    ["parties", "Counterparties", renderParties],
    ["financial", "Financial profile", renderFinancial],
    ["txns", "Transactions", renderTxns],
  ];

  function showTab(id) {
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.id === id));
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("on", p.id === "p-" + id));
    if (document.body.classList.contains("report")) document.getElementById("p-" + id).scrollIntoView({ behavior: "smooth" });
    else window.scrollTo({ top: 0 });
  }

  function jump(tab, title) {
    showTab(tab);
    if (!title) return;
    requestAnimationFrame(() => {
      const hd = [...document.querySelectorAll(`#p-${tab} .card h3`)].find((x) => x.textContent.startsWith(title));
      if (!hd) return;
      const c = hd.closest(".card");
      c.scrollIntoView({ behavior: "smooth", block: "start" });
      c.classList.remove("flash"); void c.offsetWidth; c.classList.add("flash");
    });
  }

  function render(rep) {
    REP = rep;
    charts.splice(0).forEach((c) => c.destroy());
    $("#empty").hidden = true;
    $("#dash").hidden = false;
    renderAccount(rep);
    const tabs = $("#tabs"), panels = $("#panels");
    tabs.textContent = ""; panels.textContent = "";
    TABS.forEach(([id, label, fn], i) => {
      tabs.append(h("button", { "data-id": id, class: i === 0 ? "on" : "", onclick: () => showTab(id), text: label }));
      const p = h("section", { class: "panel" + (i === 0 ? " on" : ""), id: "p-" + id }, h("h2", { class: "ptitle", text: label }));
      panels.append(p);
      try { fn(rep, p); } catch (e) { console.error(e); p.append(card("Could not draw this section", String(e))); }
    });
    if (rep.id && !window.__REPORT__) {
      $("#exports").hidden = false;
      $("#xlsxBtn").href = `/api/export/${rep.id}.xlsx`;
      $("#htmlBtn").href = `/api/report/${rep.id}.html`;
    }
  }

  function renderAccount(rep) {
    const m = rep.meta, k = rep.kpis, r = rep.risk;
    const col = r.level === "HIGH" ? C.sev.critical : r.level === "MEDIUM" ? C.sev.warning : C.low;
    const box = $("#accountCard");
    box.textContent = "";
    const facts = [["A/c", m.account_number], ["Bank", m.bank], ["IFSC", m.ifsc], ["Branch", m.branch],
      ["Type", m.account_type], ["Status", m.account_status], ["Customer ID", m.customer_id],
      ["Period", `${dmy(m.period_from || k.first_date)} → ${dmy(m.period_to || k.last_date)}`]].filter((f) => f[1]);
    box.append(
      h("div", null, h("div", { class: "name", text: m.account_holder || "Account holder not found in header" }),
        h("div", { class: "facts" }, ...facts.map(([a, b]) => h("span", null, a + " ", h("b", { text: b })))),
        h("div", { class: "small", style: "margin-top:6px" }, `${rep.file_name || ""} · ${rep.integrity.source.type || ""}` +
          `${rep.integrity.source.pages ? " · " + rep.integrity.source.pages + " pages" : ""} · ${int(k.transactions)} transactions` +
          `${rep.elapsed_s ? " · analysed in " + rep.elapsed_s + " s" : ""}`)),
      h("div", { class: "score", style: `border-color:${col}` },
        h("div", { class: "small", text: "Risk score" }), h("div", { class: "num", style: `color:${col}`, text: r.score }),
        h("div", { class: "lvl", style: `color:${col}`, text: r.level }),
        h("div", { class: "counts", text: `${r.counts.critical} critical · ${r.counts.serious} serious · ${r.counts.warning} warning` })));
  }

  function flagList(flags) {
    if (!flags.length) return h("p", { class: "muted", text: "No red flags raised by the rules." });
    const icon = { critical: "!!", serious: "!", warning: "▲", info: "i" };
    return h("div", { class: "flags" }, ...flags.map((f) => h("div", { class: "flag " + f.severity, style: "cursor:pointer",
      title: "Open the related section", onclick: () => showTab(TAB_FOR_MODULE[f.module] || "overview") },
      h("div", { class: "ic", text: icon[f.severity] }),
      h("div", null, h("div", { class: "t", text: f.title }), h("div", { class: "d", text: f.detail })),
      h("div", { class: "sev", text: f.severity }))));
  }

  // ============ 1. Overview ============
  function renderOverview(rep, p) {
    const k = rep.kpis, pt = rep.pass_through;
    p.append(h("div", { class: "tiles" },
      tile("Total credits", short(k.total_credit), `${int(k.credits)} txns · ${pct(k.credit_share)}`, "credit", toTx({ dir: "CR" }, "Show all credits")),
      tile("Total debits", short(k.total_debit), `${int(k.debits)} txns · ${pct(k.debit_share)}`, "debit", toTx({ dir: "DR" }, "Show all debits")),
      tile("Net flow", short(k.net_flow), `retention ${pct(k.retention_ratio)}`, null, toCard("activity", "Monthly summary", "Credits and debits month by month")),
      tile("Avg daily balance", short(k.avg_daily_balance), `min ${short(k.min_balance)} · max ${short(k.max_balance)}`, "balance", toCard("overview", "Balance trend", "Show the daily balance chart")),
      tile("Opening → closing", `${short(k.opening_balance)} → ${short(k.closing_balance)}`, null, null, toCard("profile", "Statement integrity", "Open the balance reconciliation checks")),
      tile("Active days", `${int(k.active_days)} / ${int(k.days_in_period)}`, `${k.txns_per_active_day.toFixed(1)} txns per active day`, null, toCard("flow", "7 · Daily fund consolidation", "Show every active day")),
      tile("Counterparties", int(k.unique_counterparties), `${int(rep.counterparties.concentration.credit.parties)} payers · ${int(rep.counterparties.concentration.debit.parties)} payees`, null, toCard("parties", "11 · All counterparties", "Show all counterparties")),
      tile("Money out within 1 day", pct(pt.exit_within_1d_share, 0), `${int(pt.rapid_count)} rapid in-out events`, null, toCard("flow", "8 · How long", "Show how long credited money stays")),
      tile("Turnover ÷ avg balance", k.turnover_to_balance ? k.turnover_to_balance.toFixed(1) + "×" : "–", "how often balance turns over", null, toCard("financial", "", "Open the financial profile"))));
    const bs = rep.balance_series;
    p.append(h("div", { class: "grid g2" },
      card("Red flags", "Rule-based and explained. Click a flag to open its section.", flagList(rep.flags)),
      card("Balance trend (end of day)", "Daily closing balance; days without transactions carry the last balance.",
        chart("line", bs.dates.map(dmy), [{ label: "Balance", data: bs.balance, color: C.balance, stepped: true }], { zero: false, size: "tall" }))));
    p.append(periodCharts(rep));
  }

  // ---------- reusable period filter (single day / date range / month / quick ranges) ----------
  // onChange(rows, a, b, lo, hi): a/b = chosen bounds ("" = open), lo/hi = effective first/last date
  function periodFilter(T, onChange) {
    const first = T.length ? T.reduce((x, t) => (t.date < x ? t.date : x), T[0].date) : "";
    const last = T.length ? T.reduce((x, t) => (t.date > x ? t.date : x), T[0].date) : "";
    const months = [...new Set(T.map((t) => t.date.slice(0, 7)))].sort();
    const iso = (x) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
    const shift = (d, n) => { const x = new Date(d + "T00:00:00"); x.setDate(x.getDate() + n); return iso(x); };
    const dIn = (title) => h("input", { type: "date", min: first, max: last, title });
    const fromI = dIn("From date"), toI = dIn("To date"), dayI = dIn("Date");
    const monS = h("select", { title: "Month" }, h("option", { value: "", text: "Any month" }),
      ...months.map((m) => h("option", { value: m, text: new Date(m + "-01T00:00:00").toLocaleDateString("en-IN", { month: "short", year: "numeric" }) })));
    let mode = "range";
    const rangeBox = h("span", { class: "dates" }, fromI, h("span", { class: "small", text: "to" }), toI);
    const dayBox = h("span", { class: "dates", hidden: true }, dayI);
    function setMode(m) {
      mode = m; modeBtns.forEach((b, i) => b.classList.toggle("on", i === (m === "range" ? 0 : 1)));
      rangeBox.hidden = m !== "range"; dayBox.hidden = m !== "day";
    }
    const modeBtns = [["range", "Date range"], ["day", "Single day"]].map(([m, l]) => h("button", { text: l, class: m === mode ? "on" : "",
      onclick: () => { setMode(m); if (m === "day" && !dayI.value) dayI.value = fromI.value || last; monS.value = ""; draw(); } }));
    const QUICK = [["All", () => ["", ""]], ["Last 7 days", () => [shift(last, -6), last]], ["Last 30 days", () => [shift(last, -29), last]]];
    const quick = QUICK.map(([l, f]) => h("button", { text: l, onclick: () => { const [a, b] = f(); setMode("range"); fromI.value = a; toI.value = b; monS.value = ""; draw(); } }));
    const info = h("span", { class: "small" });
    const showBtn = h("button", { text: "Show these transactions", onclick: () => { const [a, b] = range(); openTxns({ from: a, to: b }); } });
    function range() {
      if (mode === "day") return [dayI.value || "", dayI.value || ""];
      let a = fromI.value || "", b = toI.value || "";
      if (a && b && a > b) [a, b] = [b, a];
      return [a, b];
    }
    function draw() {
      const [a, b] = range();
      const rows = T.filter((t) => (!a || t.date >= a) && (!b || t.date <= b));
      const lo = a || first, hi = b || last;
      const cr = rows.reduce((x, t) => x + (t.credit || 0), 0), dr = rows.reduce((x, t) => x + (t.debit || 0), 0);
      info.textContent = `${a || b ? `${dmy(lo)} → ${dmy(hi)} · ` : "Whole statement · "}${int(rows.length)} txns · credits ${short(cr)} · debits ${short(dr)}`;
      showBtn.disabled = !rows.length;
      quick.forEach((q, i) => { const [qa, qb] = QUICK[i][1](); q.classList.toggle("on", mode === "range" && !monS.value && a === qa && b === qb); });
      onChange(rows, a, b, lo, hi);
    }
    monS.addEventListener("change", () => {
      const m = monS.value;
      setMode("range");
      if (!m) { fromI.value = ""; toI.value = ""; }
      else {
        const end = iso(new Date(+m.slice(0, 4), +m.slice(5, 7), 0));
        fromI.value = m + "-01" < first ? first : m + "-01"; toI.value = end > last ? last : end;
      }
      draw();
    });
    [fromI, toI, dayI].forEach((e) => e.addEventListener("change", () => { monS.value = ""; draw(); }));
    const el = h("div", { class: "card periodbar" },
      h("div", { class: "filters" }, h("div", { class: "seg" }, ...modeBtns), rangeBox, dayBox, monS, h("div", { class: "seg" }, ...quick), showBtn), info);
    return { el, draw, first, last, months, shift };
  }
  function swapChart(box, el) {   // replace a chart, destroying the old Chart.js instance
    const old = box.querySelector("canvas"), oc = old && Chart.getChart(old);
    if (oc) { oc.destroy(); const i = charts.indexOf(oc); if (i >= 0) charts.splice(i, 1); }
    box.textContent = ""; box.append(el);
  }
  const daysBetween = (lo, hi) => Math.round((new Date(hi + "T00:00:00") - new Date(lo + "T00:00:00")) / 864e5) + 1;
  const lg2 = () => legend([["Credits", "credit"], ["Debits", "debit"]]);
  const noData = () => h("p", { class: "hint", text: "No transactions in this period." });

  // Overview: Monthly credits vs debits + Channel mix, filtered by period
  function periodCharts(rep) {
    const monTitle = h("h3", { text: "Monthly credits vs debits" });
    const monBox = h("div"), chBox = h("div");
    const pf = periodFilter(rep.transactions, (rows, a, b, lo, hi) => {
      const days = daysBetween(lo, hi), daily = (a || b) && days <= 62;
      // daily bars for short periods (every calendar day), otherwise monthly
      const keys = [];
      if (daily) for (let d = lo; d <= hi; d = pf.shift(d, 1)) keys.push(d);
      else for (const m of pf.months) if ((!a || m >= a.slice(0, 7)) && (!b || m <= b.slice(0, 7))) keys.push(m);
      const agg = new Map(keys.map((k) => [k, { cr: 0, dr: 0 }]));
      for (const t of rows) { const g = agg.get(daily ? t.date : t.date.slice(0, 7)); if (g) { g.cr += t.credit || 0; g.dr += t.debit || 0; } }
      monTitle.textContent = daily ? (days === 1 ? `Credits vs debits on ${dmy(lo)}` : "Daily credits vs debits") : "Monthly credits vs debits";
      swapChart(monBox, chart("bar", keys.map((k) => (daily ? dmy(k).slice(0, 5) : k)), [{ label: "Credits", data: keys.map((k) => agg.get(k).cr), color: C.credit },
        { label: "Debits", data: keys.map((k) => agg.get(k).dr), color: C.debit }]));
      // channel order as in the full statement; channels with nothing in the period dropped
      const ch = new Map(rep.channels.map((c) => [c.channel, { cr: 0, dr: 0 }]));
      for (const t of rows) { const g = ch.get(t.channel) || ch.set(t.channel, { cr: 0, dr: 0 }).get(t.channel); g.cr += t.credit || 0; g.dr += t.debit || 0; }
      const cl = [...ch].filter(([, g]) => g.cr || g.dr);
      swapChart(chBox, cl.length ? chart("bar", cl.map(([k]) => k), [{ label: "Credits", data: cl.map(([, g]) => g.cr), color: C.credit },
        { label: "Debits", data: cl.map(([, g]) => g.dr), color: C.debit }], { horizontal: true }) : noData());
    });
    const wrap = h("div", { class: "periodwrap" }, pf.el, h("div", { class: "grid g2" },
      h("div", { class: "card" }, monTitle, h("p", { class: "hint", text: "Filter the period above: a single day, a date range or a month. Periods up to 2 months show daily bars." }), lg2(), monBox),
      card("Channel mix by value", "Debits and credits per payment channel in the selected period.", lg2(), chBox)));
    pf.draw();
    return wrap;
  }

  // Activity: day-wise value / count, monthly summary, weekday or hour pattern, peak days — filtered by period
  function activityCharts(rep) {
    const NON_PARTY = new Set(["CASH", "ATM", "CHARGES", "INTEREST", "TAX", "UNKNOWN"]);
    const bs = rep.balance_series, dailyAll = new Map(rep.daily.map((d) => [String(d.date).slice(0, 10), d]));
    const valBox = h("div"), cntBox = h("div"), monBox = h("div"), timeBox = h("div"), peakBox = h("div");
    const timeTitle = h("h3"), timeHint = h("p", { class: "hint" });
    const monCols = [{ k: "month", label: "Month" }, { k: "cr_count", label: "CR #", f: "int" }, { k: "cr_sum", label: "Credits", f: "money0" },
      { k: "dr_count", label: "DR #", f: "int" }, { k: "dr_sum", label: "Debits", f: "money0" }, { k: "net", label: "Net", f: "money0" },
      { k: "avg_balance", label: "Avg bal", f: "money0" }, { k: "min_balance", label: "Min bal", f: "money0" },
      { k: "payers", label: "Payers", f: "int" }, { k: "payees", label: "Payees", f: "int" }];
    const peakCols = [{ k: "date", label: "Date", f: "date" }, { k: "cr_count", label: "CR #", f: "int" }, { k: "cr_sum", label: "Credits", f: "money" },
      { k: "dr_count", label: "DR #", f: "int" }, { k: "dr_sum", label: "Debits", f: "money" }, { k: "eod_balance", label: "EOD balance", f: "money" },
      { k: "burst", label: "Burst", f: "yesno" }];
    const wdNames = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
    const wdOf = (d) => (new Date(d + "T00:00:00").getDay() + 6) % 7;

    const pf = periodFilter(rep.transactions, (rows, a, b, lo, hi) => {
      // day-wise (active days, as in the full view)
      const byDay = new Map();
      for (const t of rows) {
        const g = byDay.get(t.date) || byDay.set(t.date, { date: t.date, cr_count: 0, cr_sum: 0, dr_count: 0, dr_sum: 0 }).get(t.date);
        if (t.credit) { g.cr_count++; g.cr_sum += t.credit; } if (t.debit) { g.dr_count++; g.dr_sum += t.debit; }
      }
      const d = [...byDay.values()].sort((x, y) => (x.date < y.date ? -1 : 1));
      swapChart(valBox, d.length ? chart("bar", d.map((x) => dmy(x.date)), [{ label: "Credits", data: d.map((x) => x.cr_sum), color: C.credit },
        { label: "Debits", data: d.map((x) => x.dr_sum), color: C.debit }]) : noData());
      swapChart(cntBox, d.length ? chart("bar", d.map((x) => dmy(x.date)), [{ label: "Credits", data: d.map((x) => x.cr_count), color: C.credit },
        { label: "Debits", data: d.map((x) => x.dr_count), color: C.debit }], { fmt: int, tipFmt: int }) : noData());
      // monthly summary (balances from the calendar-day balance series inside the period)
      const byMon = new Map();
      for (const t of rows) {
        const m = t.date.slice(0, 7);
        const g = byMon.get(m) || byMon.set(m, { month: m, cr_count: 0, cr_sum: 0, dr_count: 0, dr_sum: 0, py: new Set(), pe: new Set() }).get(m);
        const party = t.cp_key && !NON_PARTY.has(t.cp_key);
        if (t.direction === "CR") { g.cr_count++; g.cr_sum += t.credit || 0; if (party) g.py.add(t.cp_key); }
        else { g.dr_count++; g.dr_sum += t.debit || 0; if (party) g.pe.add(t.cp_key); }
      }
      const mon = [...byMon.values()].sort((x, y) => (x.month < y.month ? -1 : 1)).map((g) => {
        const bals = bs.dates.map((dt, i) => [dt, bs.balance[i]]).filter(([dt, v]) => dt.startsWith(g.month) && dt >= lo && dt <= hi && v != null).map(([, v]) => v);
        return { month: g.month, cr_count: g.cr_count, cr_sum: g.cr_sum, dr_count: g.dr_count, dr_sum: g.dr_sum, net: g.cr_sum - g.dr_sum,
          avg_balance: bals.length ? bals.reduce((x, y) => x + y, 0) / bals.length : null, min_balance: bals.length ? Math.min(...bals) : null,
          payers: g.py.size, payees: g.pe.size };
      });
      monBox.textContent = ""; monBox.append(table(monCols, mon, { free: true, empty: "No transactions in this period." }));
      // weekday pattern, or hour × weekday when the statement has times
      if (rep.hour_heatmap) {
        const m = Array.from({ length: 7 }, () => Array(24).fill(0)); let withHour = 0, night = 0;
        for (const t of rows) if (t.hour != null) { m[wdOf(t.date)][Math.floor(t.hour)]++; withHour++; if (t.hour < 5 || t.hour >= 23) night++; }
        timeTitle.textContent = "Hour of day × weekday";
        timeHint.textContent = `Transactions by hour (statement has times). Night share (23:00–05:00): ${withHour ? pct(night / withHour) : "–"}.`;
        timeBox.textContent = ""; timeBox.append(withHour ? hourGrid(m) : noData());
      } else {
        const cnt = Array(7).fill(0);
        for (const t of rows) cnt[wdOf(t.date)]++;
        timeTitle.textContent = "Weekday pattern";
        timeHint.textContent = "The statement has no transaction times, so hour-of-day is not available.";
        swapChart(timeBox, rows.length ? chart("bar", wdNames, [{ label: "Transactions", data: cnt, color: C.credit }], { fmt: int, tipFmt: int, size: "short" }) : noData());
      }
      // peak days inside the period ('burst' is measured against the whole statement)
      const peaks = d.map((x) => ({ ...x, eod_balance: dailyAll.get(x.date)?.eod_balance, burst: dailyAll.get(x.date)?.burst, total: x.cr_sum + x.dr_sum }))
        .sort((x, y) => y.total - x.total).slice(0, 10);
      peakBox.textContent = ""; peakBox.append(table(peakCols, peaks, { free: true, empty: "No transactions in this period." }));
    });
    const wrap = h("div", { class: "periodwrap" }, pf.el,
      h("div", { class: "grid g2" },
        card("4 · Day-wise debit and credit value", "Each bar = total of the day.", lg2(), valBox),
        card("Day-wise transaction count", null, lg2(), cntBox)),
      h("div", { class: "grid g2" }, card("Monthly summary", "Months inside the selected period; balances use only the days in the period.", monBox),
        h("div", { class: "card" }, timeTitle, timeHint, timeBox)),
      card("7 · Peak days", "Top 10 days by total value in the selected period; ‘burst’ = more than 3 standard deviations above the daily mean of the whole statement.", peakBox));
    pf.draw();
    return wrap;
  }

  // ============ 2. Profile & integrity ============
  function renderProfile(rep, p) {
    const m = rep.meta, I = rep.integrity;
    const prof = kv([["Account holder", m.account_holder], ["Account number", m.account_number], ["Bank", m.bank],
      ["IFSC", m.ifsc], ["MICR", m.micr], ["Branch", m.branch], ["Account type", m.account_type], ["Status", m.account_status],
      ["Customer ID / CIF", m.customer_id], ["Opened on", m.open_date], ["Currency", m.currency], ["Joint holder", m.joint_holder],
      ["Nominee", m.nominee], ["Mobile", m.mobile], ["Email", m.email], ["PAN", m.pan], ["OD / CC limit", m.od_limit],
      ["Address", m.address], ["Statement period", m.period_from ? `${dmy(m.period_from)} to ${dmy(m.period_to)}` : null],
      ["Opening balance", money(m.opening_balance)], ["Closing balance", money(m.closing_balance)]]);
    const hf = Object.entries(rep.header_fields || {});
    p.append(h("div", { class: "grid g2" },
      card("1 · Customer & account profile", "Read automatically from the statement header.", prof),
      card("All header fields found", "Every “label : value” pair above the transaction table, as printed.",
        hf.length ? table([{ k: 0, label: "Field" }, { k: 1, label: "Value" }], hf, { limit: 40 }) : h("p", { class: "muted", text: "No label/value pairs in the header." }))));
    const ok = (b) => h("span", { class: b ? "ok" : "notok", text: b ? "✓ OK" : "✗ Check" });
    const rc = I.reconcile;
    const checks = kv([
      ["Running balance", I.balance_checked ? h("span", null, ok(!I.balance_breaks), ` ${int(I.balance_breaks)} break(s)` +
        (I.same_day_order_only ? `; ${I.same_day_order_only} explained by same-day print order` : "")) : "Not checked (no balance column)"],
      ["Opening + credits − debits", h("span", null, ok(Math.abs(rc.difference) <= 1), ` ${money(rc.opening)} + ${money(rc.credits)} − ${money(rc.debits)} = ${money(rc.closing_expected)} (shown ${money(rc.closing_shown)})`)],
      ["Duplicate rows", h("span", null, ok(!I.duplicate_rows), " " + int(I.duplicate_rows))],
      ["Gaps of 30+ days", I.gaps_30d.length ? I.gaps_30d.map((g) => `${dmy(g.from)} → ${dmy(g.to)} (${g.days} d)`).join("; ") : "None"],
      ["Period covered", I.period_cover_ok == null ? `${dmy(I.period_data.from)} to ${dmy(I.period_data.to)}` :
        h("span", null, ok(I.period_cover_ok), ` data ${dmy(I.period_data.from)} to ${dmy(I.period_data.to)}; stated ${dmy(I.period_stated.from)} to ${dmy(I.period_stated.to)}`)],
      ["Value date > 3 days from txn date", I.value_date_lag_over_3d != null ? int(I.value_date_lag_over_3d) : null],
      ["File", `${I.source.file} · ${I.source.type}${I.source.sheet ? " · sheet " + I.source.sheet : ""} · ${I.source.size_kb} KB · ${I.source.rows} rows read`],
      ["Columns used", Object.entries(rep.column_map).map(([a, b]) => `${a} ← “${b}”`).join(", ")],
      ["Reader notes", I.parse_warnings.length ? I.parse_warnings.join(" ") : "None"]]);
    p.append(card("Statement integrity (tamper checks)", "A genuine statement reconciles row by row: previous balance + credit − debit = balance. Breaks can mean edited amounts, removed rows, or a reading problem — compare with the bank's copy.", checks));
    if (I.break_rows && I.break_rows.length) p.append(h("div", { style: "margin-top:12px" }, card("Rows where the balance breaks", null,
      table([{ k: "row", label: "Row", f: "int" }, { k: "date", label: "Date", f: "date" }, { k: "narration", label: "Narration", cls: "narr" },
        { k: "debit", label: "Debit", f: "money" }, { k: "credit", label: "Credit", f: "money" }, { k: "balance_shown", label: "Balance shown", f: "money" },
        { k: "balance_expected", label: "Expected", f: "money" }, { k: "difference", label: "Difference", f: "money" }], I.break_rows))));
  }

  // ============ 3. Activity & channels ============
  function renderActivity(rep, p) {
    const k = rep.kpis;
    p.append(h("div", { class: "tiles" },
      tile("Transactions", int(k.transactions), null, null, toTx({}, "Show all transactions")),
      tile("Credits", int(k.credits), pct(k.credit_share) + " of count", "credit", toTx({ dir: "CR" }, "Show all credits")),
      tile("Debits", int(k.debits), pct(k.debit_share) + " of count", "debit", toTx({ dir: "DR" }, "Show all debits")),
      tile("Average credit", short(k.avg_credit), "median " + short(k.median_credit), null, toTx({ dir: "CR", min: Math.floor(k.avg_credit) }, "Show credits above the average")),
      tile("Average debit", short(k.avg_debit), "median " + short(k.median_debit), null, toTx({ dir: "DR", min: Math.floor(k.avg_debit) }, "Show debits above the average")),
      tile("Largest credit", short(k.max_credit), null, null, toTx({ dir: "CR", min: k.max_credit }, "Show the largest credit")),
      tile("Largest debit", short(k.max_debit), null, null, toTx({ dir: "DR", min: k.max_debit }, "Show the largest debit")),
      tile("Monthly avg inflow", short(k.monthly_avg_credit), null, null, toCard("activity", "Monthly summary", "Show month by month")),
      tile("Monthly avg outflow", short(k.monthly_avg_debit), null, null, toCard("activity", "Monthly summary", "Show month by month"))));
    p.append(channelBreakdown(rep));
    p.append(activityCharts(rep));
  }

  function hourGrid(m) {
    const max = Math.max(1, ...m.flat());
    const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
    const g = h("div", { class: "hourgrid" }, h("div"));
    for (let hr = 0; hr < 24; hr++) g.append(h("div", { text: hr % 3 === 0 ? hr : "" }));
    m.forEach((row, di) => {
      g.append(h("div", { text: days[di] }));
      row.forEach((v, hr) => {
        const c = h("div", { class: "c", style: v ? `background:rgba(51,140,237,${0.15 + 0.85 * v / max})` : null });
        c.addEventListener("pointermove", (e) => tip(e, `${int(v)}`, `${days[di]} ${hr}:00–${hr}:59`));
        c.addEventListener("pointerleave", hideTip);
        g.append(c);
      });
    });
    return g;
  }
  const tipEl = () => $("#tip");
  function tip(e, strong, label) {
    const t = tipEl(); t.textContent = ""; t.append(h("b", { text: strong }), " ", h("span", { class: "muted", text: label }));
    t.hidden = false; t.style.left = e.clientX + 12 + "px"; t.style.top = e.clientY + 12 + "px";
  }
  function hideTip() { tipEl().hidden = true; }

  // Channel breakdown with an amount filter: recomputed in the browser from the transactions
  function channelBreakdown(rep) {
    const T = rep.transactions;
    const amt = (t) => t.debit || t.credit || 0;
    const minI = h("input", { type: "number", min: 0, placeholder: "Min ₹", style: "width:110px" });
    const maxI = h("input", { type: "number", min: 0, placeholder: "Max ₹", style: "width:110px" });
    const RANGES = [["All", null, null], ["< ₹10K", null, 9999.99], ["₹10K – 50K", 10000, 49999.99], ["₹50K – 2L", 50000, 199999.99],
      ["₹2L – 10L", 200000, 999999.99], ["≥ ₹10L", 1000000, null]];
    const btns = RANGES.map(([l, lo, hi]) => h("button", { text: l, onclick: () => { minI.value = lo ?? ""; maxI.value = hi ?? ""; draw(); } }));
    const seg = h("div", { class: "seg" }, ...btns);
    const clear = h("button", { text: "Clear", onclick: () => { minI.value = ""; maxI.value = ""; draw(); } });
    const info = h("span", { class: "small" });
    const out = h("div");
    const cols = [{ k: "channel", label: "Channel" }, { k: "dr_count", label: "DR count", f: "int" }, { k: "dr_sum", label: "DR value", f: "money" },
      { k: "cr_count", label: "CR count", f: "int" }, { k: "cr_sum", label: "CR value", f: "money" },
      { k: "count_share", label: "% of count", f: "pct" }, { k: "value_share", label: "% of value", f: "pct" }];
    function draw() {
      const lo = minI.value === "" ? null : parseFloat(minI.value), hi = maxI.value === "" ? null : parseFloat(maxI.value);
      btns.forEach((b, i) => b.classList.toggle("on", (RANGES[i][1] ?? null) === lo && (RANGES[i][2] ?? null) === hi));
      const rows = T.filter((t) => { const a = amt(t); return (lo == null || a >= lo) && (hi == null || a <= hi); });
      const by = new Map();
      for (const t of rows) {
        const g = by.get(t.channel) || { channel: t.channel, dr_count: 0, dr_sum: 0, cr_count: 0, cr_sum: 0 };
        if (t.debit) { g.dr_count++; g.dr_sum += t.debit; } else if (t.credit) { g.cr_count++; g.cr_sum += t.credit; }
        by.set(t.channel, g);
      }
      const n = rows.length, v = rows.reduce((a, t) => a + amt(t), 0);
      const res = [...by.values()].map((g) => ({ ...g, count_share: n ? (g.dr_count + g.cr_count) / n : 0, value_share: v ? (g.dr_sum + g.cr_sum) / v : 0 }))
        .sort((a, b) => b.dr_sum + b.cr_sum - (a.dr_sum + a.cr_sum));
      const filtered = lo != null || hi != null;
      info.textContent = filtered ? `${int(n)} of ${int(T.length)} transactions · ${money(v)}` : `${int(n)} transactions · ${money(v)}`;
      out.textContent = "";
      out.append(table(cols, res, { free: true, empty: "No transactions in this amount range.",
        onRow: (r) => openTxns({ channel: r.channel, min: lo, max: hi }) }));
    }
    [minI, maxI].forEach((e) => e.addEventListener("input", draw));
    draw();
    return card("2–3 · Payment channel breakdown", "Count and value by channel (UPI, IMPS, NEFT, RTGS, cash, ATM, cheque clearing, NACH/ECS, card, internal, charges …). Filter by amount; click a row to see its transactions.",
      h("div", { class: "filters" }, minI, maxI, seg, clear, info), out);
  }

  // ============ 4. Fund flow & pass-through ============
  function renderFlow(rep, p) {
    const pt = rep.pass_through, T = rep.transactions, dailyAll = rep.daily;
    const ORDER = ["Same day", "1 day", "2-3 days", "4-7 days", "8-30 days", "Over 30 days"];
    const dayNo = (d) => Math.round(new Date(String(d).slice(0, 10) + "T00:00:00") / 864e5);
    const bucketOf = (days) => (days <= 0 ? 0 : days === 1 ? 1 : days <= 3 ? 2 : days <= 7 ? 3 : days <= 30 ? 4 : 5);
    const inCh = (c) => (c === -1 ? "OPENING" : c === -2 ? "OVERDRAFT / UNMATCHED" : T[c].channel);
    const corr = (x, y) => {   // Pearson, as numpy corrcoef
      const n = x.length; if (n <= 2) return null;
      const mx = x.reduce((a, b) => a + b, 0) / n, my = y.reduce((a, b) => a + b, 0) / n;
      let sxy = 0, sxx = 0, syy = 0;
      for (let i = 0; i < n; i++) { sxy += (x[i] - mx) * (y[i] - my); sxx += (x[i] - mx) ** 2; syy += (y[i] - my) ** 2; }
      return sxx > 0 && syy > 0 ? sxy / Math.sqrt(sxx * syy) : null;
    };
    const mtx = (m) => {
      const from = [...m.keys()].sort((x, y) => sum(m.get(y)) - sum(m.get(x)));
      const colTot = new Map();
      for (const r of m.values()) for (const [c, v] of r) colTot.set(c, (colTot.get(c) || 0) + v);
      const to = [...colTot.keys()].sort((x, y) => colTot.get(y) - colTot.get(x));
      return { from, to, values: from.map((f) => to.map((c) => m.get(f).get(c) || 0)) };
    };
    const sum = (r) => [...r.values()].reduce((a, b) => a + b, 0);
    const add = (m, f, c, v) => { const r = m.get(f) || m.set(f, new Map()).get(f); r.set(c, (r.get(c) || 0) + v); };

    let method = "LIFO", cur = null;
    const tilesBox = h("div"), holdBox = h("div"), syncBox = h("div"), mBox = h("div"), sdBox = h("div"), rapidBox = h("div"), consBox = h("div");
    const holdHint = h("p", { class: "hint" }), rapidHint = h("p", { class: "hint" });

    function holding(segs, inP, totalCr) {
      const b = Array(6).fill(0); let retained = 0;
      for (const [c, d, v] of segs) {
        if (c < 0 || !inP(T[c].date)) continue;            // credits received in the period
        if (d === -1) retained += v; else b[bucketOf(dayNo(T[d].date) - dayNo(T[c].date))] += v;
      }
      const rows = ORDER.map((k, i) => ({ bucket: k, amount: b[i], share: totalCr ? b[i] / totalCr : 0 }));
      rows.push({ bucket: "Still in account", amount: retained, share: totalCr ? retained / totalCr : 0 });
      return rows;
    }
    function drawHold() {
      if (!cur) return;
      const rows = method === "LIFO" ? cur.lifo : cur.fifo;
      const chBox = h("div");
      holdBox.querySelectorAll("canvas").forEach((cv) => { const oc = Chart.getChart(cv); if (oc) { oc.destroy(); const i = charts.indexOf(oc); if (i >= 0) charts.splice(i, 1); } });
      holdBox.textContent = "";
      if (!cur.totalCr) { holdBox.append(h("p", { class: "hint", text: "No credits in this period." })); return; }
      chBox.append(chart("bar", rows.map((x) => x.bucket), [{ label: "Credited money", data: rows.map((x) => x.amount), color: C.credit }], { horizontal: true, size: "short" }));
      holdBox.append(chBox, table([{ k: "bucket", label: "Held for" }, { k: "amount", label: "Amount", f: "money" }, { k: "share", label: "% of credits", f: "pct" }], rows, { free: true }));
    }

    const pf = periodFilter(T, (rows, a, b) => {
      const inP = (d) => { const x = String(d).slice(0, 10); return (!a || x >= a) && (!b || x <= b); };
      const filtered = !!(a || b);
      const totalCr = rows.reduce((x, t) => x + (t.credit || 0), 0), totalDr = rows.reduce((x, t) => x + (t.debit || 0), 0);
      cur = { totalCr, lifo: holding(pt.segments, inP, totalCr), fifo: holding(pt.fifo_segments, inP, totalCr) };
      // matrices: money that LEFT in the period, by how it came in (latest money first)
      const m = new Map(), sd = new Map();
      for (const [c, d, v] of pt.segments) {
        if (d < 0 || !inP(T[d].date)) continue;
        add(m, inCh(c), T[d].channel, v);
        if (c >= 0 && dayNo(T[d].date) - dayNo(T[c].date) <= 0) add(sd, inCh(c), T[d].channel, v);
      }
      // daily sync (active days in the period)
      const days = dailyAll.filter((x) => inP(x.date));
      const act = days.filter((x) => x.dr_count > 0 || x.cr_count > 0);
      const S = { count_correlation: corr(act.map((x) => x.dr_count), act.map((x) => x.cr_count)),
        value_correlation: corr(act.map((x) => x.dr_sum), act.map((x) => x.cr_sum)),
        days_both_sides: days.filter((x) => x.dr_count > 0 && x.cr_count > 0).length,
        matched_days: days.filter((x) => { const mx = Math.max(x.dr_sum, x.cr_sum); return mx > 0 && Math.min(x.dr_sum, x.cr_sum) / mx >= 0.8; }).length };
      const ev = pt.rapid_events.filter((e) => inP(e.date));
      const L = cur.lifo, F = cur.fifo;
      const sameShare = L[0].share, w1 = L[0].share + L[1].share, w1f = F[0].share + F[1].share;
      const rapidVal = ev.reduce((x, e) => x + e.credit, 0);
      // tiles
      tilesBox.textContent = "";
      tilesBox.append(h("div", { class: "tiles" },
        tile("Money out same day", pct(sameShare, 0), "latest-money-out-first view", null, toCard("flow", "8 · How long", "Show the holding-time breakdown")),
        tile("Money out within 1 day", pct(w1, 0), `oldest-money-first: ${pct(w1f, 0)}`, null, toCard("flow", "8 · How long", "Show the holding-time breakdown")),
        tile("Rapid in-out events", int(ev.length), `credits ≥ ${money0(pt.rapid_min_credit)}, ≥80% out within 1 day`, null, toCard("flow", "Rapid in-out events", "Show each event")),
        tile("Value of those credits", short(rapidVal), null, null, toTx({ flag: "rapid_in_out", from: a, to: b }, "Show the rapid in-out credits")),
        tile("Daily count correlation", S.count_correlation == null ? "–" : S.count_correlation.toFixed(2), "debit count vs credit count", null, toCard("flow", "6 · Fund-flow", "Show the daily sync chart")),
        tile("Daily value correlation", S.value_correlation == null ? "–" : S.value_correlation.toFixed(2), "debit value vs credit value", null, toCard("flow", "6 · Fund-flow", "Show the daily sync chart")),
        tile("Days with both sides", int(S.days_both_sides), `${int(S.matched_days)} days in ≈ out (within 20%)`, null, toCard("flow", "7 · Daily fund consolidation", "Show every active day")),
        tile("Retention ratio", pct(totalCr ? (totalCr - totalDr) / totalCr : 0), "(credits − debits) ÷ credits", null, toCard("activity", "Monthly summary", "Show month by month"))));
      // cards
      holdHint.textContent = (filtered ? "Credits received in the selected period, and how long that money stayed (matching runs over the whole statement). " : "") +
        "Each debit is matched to earlier credits. ‘Latest money first’ exposes pass-through even when the account keeps a float; ‘oldest money first’ is the conservative view.";
      drawHold();
      swapChart(syncBox, act.length ? chart("line", act.map((x) => dmy(x.date)), [{ label: "Credits", data: act.map((x) => x.cr_count), color: C.credit },
        { label: "Debits", data: act.map((x) => x.dr_count), color: C.debit }], { fmt: int, tipFmt: int, size: "tall" }) : noData());
      mBox.textContent = ""; mBox.append(matrix(mtx(m)));
      sdBox.textContent = ""; sdBox.append(matrix(mtx(sd)));
      rapidHint.textContent = `Credits of ${money0(pt.rapid_min_credit)}+ after which the balance fell back by at least 80% of the credit by the end of the next day (money already in the account does not count).` +
        (filtered ? ` ${int(ev.length)} of ${int(pt.rapid_events.length)} events in the selected period.` : "");
      rapidBox.textContent = "";
      rapidBox.append(table([{ k: "date", label: "Date", f: "date" }, { k: "credit", label: "Credit", f: "money" }, { k: "channel", label: "In via" },
        { k: "from", label: "From" }, { k: "balance_before", label: "Balance before", f: "money0" }, { k: "out_amount", label: "Drawn down", f: "money" },
        { k: "out_share", label: "%", f: "pct" }, { k: "lowest_after", label: "Lowest after", f: "money0" },
        { k: "out_count", label: "# debits", f: "int" }, { k: "out_channels", label: "Out via" }, { k: "to", label: "To", cls: "narr" },
        { k: "same_day", label: "Same day", f: "yesno" }], ev, { empty: "No rapid in-out events in this period." }));
      consBox.textContent = "";
      consBox.append(table([{ k: "date", label: "Date", f: "date" }, { k: "dr_count", label: "DR #", f: "int" }, { k: "dr_sum", label: "∑ DR", f: "money" },
        { k: "cr_count", label: "CR #", f: "int" }, { k: "cr_sum", label: "∑ CR", f: "money" }, { k: "eod_balance", label: "EOD balance", f: "money" },
        { k: "burst", label: "Burst", f: "yesno" }], days, { limit: 60, empty: "No transactions in this period." }));
    });

    const seg = h("div", { class: "seg" }, ...["LIFO", "FIFO"].map((m) => h("button", { class: m === method ? "on" : "", text: m === "LIFO" ? "Latest money first" : "Oldest money first",
      onclick: (e) => { method = m; seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === e.target)); drawHold(); } })));
    p.append(h("div", { class: "periodwrap", style: "margin-top:0" }, pf.el), tilesBox);
    p.append(h("div", { class: "grid g2" },
      h("div", { class: "card" }, h("div", { class: "cardhead" }, h("div", null, h("h3", { text: "8 · How long credited money stays" }), holdHint), seg), holdBox),
      card("6 · Fund-flow synchronisation (daily)", "Debit and credit counts per active day. Lines that rise and fall together point to money passing through.",
        legend([["Credit count", "credit"], ["Debit count", "debit"]]), syncBox)));
    p.append(h("div", { class: "grid g2" },
      card("Debit–credit matrix: money in via → money out via", "Matched amounts (latest money first) for money that left in the selected period. Rows = how money came in, columns = how it left.", mBox),
      card("Same-day part of the matrix", "Only money that came in and went out on the same day.", sdBox)));
    p.append(h("div", { class: "card" }, h("h3", { text: "Rapid in-out events" }), rapidHint, rapidBox));
    p.append(h("div", { style: "margin-top:12px" }, card("7 · Daily fund consolidation", "Every active day in the period: count and value of debits and credits, end-of-day balance.", consBox)));
    pf.draw();
  }

  function matrix(mx) {
    if (!mx.from.length) return h("p", { class: "muted", text: "No matched flows." });
    const max = Math.max(1, ...mx.values.flat());
    const t = h("table", { class: "heat" });
    t.append(h("thead", null, h("tr", null, h("th", { text: "In ↓ / Out →" }), ...mx.to.map((c) => h("th", { class: "num", text: c })))));
    const tb = h("tbody");
    mx.from.forEach((r, i) => tb.append(h("tr", null, h("td", { text: r }), ...mx.values[i].map((v, j) => {
      const td = h("td", { text: v ? short(v) : "", style: v ? `background:rgba(51,140,237,${(0.08 + 0.6 * v / max).toFixed(2)})` : "" });
      td.addEventListener("pointermove", (e) => tip(e, money(v), `${r} → ${mx.to[j]}`));
      td.addEventListener("pointerleave", hideTip);
      return td;
    }))));
    t.append(tb);
    return h("div", { class: "tbl-wrap free" }, t);
  }

  // ============ 5. Benford & 13. structuring · 9–10 narration · 11–12 counterparties · financial (all period-filtered) ============
  // ---------- period-filtered tabs: shared helpers ----------
  const NON_PARTY = new Set(["CASH", "ATM", "CHARGES", "INTEREST", "TAX", "UNKNOWN"]);
  const amtOf = (t) => t.debit || t.credit || 0;
  const dmyKey = (d) => { const s = String(d).slice(0, 10); return `${s.slice(8, 10)}-${s.slice(5, 7)}-${s.slice(0, 4)}`; };
  function clearBox(box) {   // empty a box, destroying any charts inside it
    box.querySelectorAll("canvas").forEach((cv) => { const oc = Chart.getChart(cv); if (oc) { oc.destroy(); const i = charts.indexOf(oc); if (i >= 0) charts.splice(i, 1); } });
    box.textContent = "";
  }
  // Puts the period bar at the top of a tab; build(body, rows, P) redraws the tab. P.filtered = false → use the backend figures as they are.
  function periodTab(rep, p, build) {
    const body = h("div");
    const pf = periodFilter(rep.transactions, (rows, a, b, lo, hi) => { clearBox(body); build(body, rows, { a, b, lo, hi, filtered: !!(a || b) }); });
    p.append(h("div", { class: "periodwrap", style: "margin-top:0" }, pf.el), body);
    pf.draw();
  }
  const countBy = (arr, keyFn) => { const m = new Map(); for (const x of arr) { const k = keyFn(x); if (k != null && k !== "") m.set(k, (m.get(k) || 0) + 1); } return m; };
  const topCounts = (m, n) => [...m].sort((x, y) => y[1] - x[1]).slice(0, n);   // stable: ties keep first-seen order

  // ---------- 5 · Benford, round figures, thresholds, repeated amounts, cash ----------
  function benfordJS(amts) {
    const a = amts.filter((x) => x >= 10), n = a.length;
    if (!n) return { n: 0, rows: [] };
    const cnt = Array(10).fill(0);
    for (const x of a) cnt[+String(Math.trunc(x))[0]]++;
    let mad = 0, chi = 0; const rows = [];
    for (let d = 1; d <= 9; d++) {
      const c = cnt[d], po = c / n, pe = Math.log10(1 + 1 / d);
      const z = (Math.abs(po - pe) - 1 / (2 * n)) / Math.sqrt((pe * (1 - pe)) / n);
      mad += Math.abs(po - pe); chi += (c - n * pe) ** 2 / (n * pe);
      rows.push({ digit: d, count: c, observed: po, expected: pe, deviation: Math.abs(po - pe), z: Math.max(z, 0), significant: z > 1.96 });
    }
    mad /= 9;
    const verdict = mad < 0.006 ? "Close conformity" : mad < 0.012 ? "Acceptable conformity" : mad < 0.015 ? "Marginal conformity" : "Nonconformity";
    return { n, rows, mad, chi_square: chi, chi_critical_5pct: 15.507, verdict, reliable: n >= 300 };
  }
  function computeAnomalies(rows) {
    const cr = rows.filter((t) => t.direction === "CR"), dr = rows.filter((t) => t.direction === "DR");
    const mean = (arr, f) => (arr.length ? arr.filter(f).length / arr.length : 0);
    const round_amounts = [["Credits", cr], ["Debits", dr]].map(([side, g]) => {
      const a = g.map(amtOf), big = a.filter((x) => x >= 1000);
      return { side, n: a.length, mult_100: mean(a, (x) => x % 100 === 0), mult_1000: mean(a, (x) => x % 1000 === 0),
        mult_10000: mean(a, (x) => x % 10000 === 0), round_1000_of_large: mean(big, (x) => x % 1000 === 0),
        paise: mean(a, (x) => Math.round(x * 100) % 100 !== 0) };
    });
    const cashIn = cr.filter((t) => t.channel === "CASH");
    const bands = [["Cash deposit ₹45,000–49,999 (PAN reporting at ₹50,000)", cashIn, 45000, 49999.99], ["Any credit ₹45,000–49,999", cr, 45000, 49999.99],
      ["Cash ₹1,90,000–1,99,999 (Sec 269ST ₹2 lakh)", rows.filter((t) => t.channel === "CASH"), 190000, 199999.99],
      ["Any transaction ₹9,00,000–9,99,999 (just under ₹10 lakh)", rows, 900000, 999999.99],
      ["RTGS-sized credit split below ₹2 lakh (₹1,90,000–1,99,999)", cr.filter((t) => t.channel !== "CASH"), 190000, 199999.99]]
      .map(([band, g, lo, hi]) => { const x = g.filter((t) => amtOf(t) >= lo && amtOf(t) <= hi);
        return { band, count: x.length, total: x.reduce((s, t) => s + amtOf(t), 0), dates: [...new Set(x.map((t) => dmyKey(t.date)))].sort().slice(0, 8).join(", ") }; });
    const repeated = (g) => topCounts(countBy(g, (t) => Math.round(amtOf(t) * 100) / 100), 1e9).filter(([, c]) => c > 1).slice(0, 20)
      .map(([amount, count]) => ({ amount, count, total: amount * count }));
    const months = [...new Set(rows.map((t) => t.date.slice(0, 7)))].sort();
    const cash_by_month = months.map((m) => {
      const ci = rows.filter((t) => t.date.startsWith(m) && t.channel === "CASH" && t.direction === "CR").map(amtOf);
      const co = rows.filter((t) => t.date.startsWith(m) && (t.channel === "CASH" || t.channel === "ATM") && t.direction === "DR").map(amtOf);
      const si = ci.reduce((a, b) => a + b, 0), so = co.reduce((a, b) => a + b, 0);
      return { month: m, cash_in: si, cash_in_count: ci.length, cash_out: so, cash_out_count: co.length,
        ctr_level: si >= 1e6 || so >= 1e6, just_below_ctr: (si >= 9e5 && si < 1e6) || (so >= 9e5 && so < 1e6) };
    });
    const byDay = new Map(); for (const t of cashIn) (byDay.get(t.date) || byDay.set(t.date, []).get(t.date)).push(amtOf(t));
    const split_cash_days = [...byDay].sort((x, y) => (x[0] < y[0] ? -1 : 1)).filter(([, a]) => a.length >= 2 && a.reduce((s, v) => s + v, 0) >= 50000 && a.every((v) => v < 50000))
      .map(([date, a]) => ({ date, deposits: a.length, total: a.reduce((s, v) => s + v, 0), amounts: a.map((v) => Math.round(v).toLocaleString("en-US")).join(", ") }));
    return { benford: benfordJS(rows.map(amtOf)), benford_cr: benfordJS(cr.map(amtOf)), benford_dr: benfordJS(dr.map(amtOf)), round_amounts,
      structuring: { bands, repeated_dr: repeated(dr), repeated_cr: repeated(cr), cash_by_month, split_cash_days } };
  }

  function renderAnomalies(rep, p) {
    let side = "all";
    periodTab(rep, p, (body, rows, P) => {
      const D = P.filtered ? computeAnomalies(rows) : rep;
      const box = h("div");
      const draw = () => {
        const B = side === "all" ? D.benford : side === "cr" ? D.benford_cr : D.benford_dr;
        clearBox(box);
        if (!B.n) { box.append(h("p", { class: "muted", text: "No amounts ≥ ₹10 in this period." })); return; }
        box.append(h("p", { class: "hint" }, `n = ${int(B.n)} amounts ≥ ₹10 · MAD ${B.mad.toFixed(4)} → `, h("b", { text: B.verdict }),
          ` · χ² ${B.chi_square.toFixed(1)} (5% critical 15.5)` + (B.reliable ? "" : " · fewer than 300 amounts: treat as indicative")),
          legend([["Observed", "credit"], ["Benford expected", "balance"]]),
          chart("bar", B.rows.map((r) => String(r.digit)), [{ label: "Observed", data: B.rows.map((r) => r.observed), color: C.credit, order: 2 },
            { label: "Expected", data: B.rows.map((r) => r.expected), color: C.balance, type: "line", points: 3, order: 1 }],
            { fmt: (v) => pct(v, 0), tipFmt: (v) => pct(v, 1) }),
          table([{ k: "digit", label: "First digit", f: "int" }, { k: "count", label: "Count", f: "int" }, { k: "observed", label: "Observed", f: "pct" },
            { k: "expected", label: "Benford", f: "pct" }, { k: "deviation", label: "|Deviation|", f: "num4" }, { k: "z", label: "z", f: "num2" },
            { k: "significant", label: "Significant (z>1.96)", f: "yesno" }], B.rows, { free: true }));
      };
      const seg = h("div", { class: "seg" }, ...[["all", "All"], ["cr", "Credits"], ["dr", "Debits"]].map(([k, l]) => h("button", { class: k === side ? "on" : "", text: l,
        onclick: (e) => { side = k; seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === e.target)); draw(); } })));
      draw();
      const S = D.structuring;
      body.append(h("div", { class: "grid g2" },
        h("div", { class: "card" }, h("div", { class: "cardhead" }, h("div", null, h("h3", { text: "5 · Benford's law – first-digit test" }),
          h("p", { class: "hint", text: "Natural amounts start with 1 about 30% of the time. Big gaps (MAD > 0.015) mean amounts are chosen, not natural: limits, fixed tickets, split payments." })), seg), box),
        card("Round-figure amounts", "Share of amounts that are exact multiples. Fixed round amounts are typical of transfers, not of trade.",
          table([{ k: "side", label: "Side" }, { k: "n", label: "Count", f: "int" }, { k: "mult_100", label: "× ₹100", f: "pct" },
            { k: "mult_1000", label: "× ₹1,000", f: "pct" }, { k: "mult_10000", label: "× ₹10,000", f: "pct" },
            { k: "round_1000_of_large", label: "≥₹1,000 that are ×₹1,000", f: "pct" }, { k: "paise", label: "With paise", f: "pct" }], D.round_amounts, { free: true }),
          h("h3", { text: "Just-below-threshold amounts", style: "margin-top:14px" }),
          h("p", { class: "hint", text: "Amounts kept just under reporting limits (PAN at ₹50,000 cash, ₹2 lakh cash under Sec 269ST, ₹10 lakh)." }),
          table([{ k: "band", label: "Band" }, { k: "count", label: "Count", f: "int" }, { k: "total", label: "Total", f: "money" },
            { k: "dates", label: "Dates (first 8)", cls: "narr" }], S.bands, { free: true }))));
      const repCols = [{ k: "amount", label: "Amount", f: "money" }, { k: "count", label: "Times", f: "int" }, { k: "total", label: "Total", f: "money" }];
      const goAmt = (r) => openTxns({ min: r.amount, max: r.amount, from: P.a, to: P.b });
      body.append(h("div", { class: "grid g2" },
        card("13 · Repeated debit amounts", "Same amount more than once (top 20). Click a row to see those transactions.", table(repCols, S.repeated_dr, { free: true, empty: "None in this period.", onRow: goAmt })),
        card("13 · Repeated credit amounts", "Many identical small credits (e.g. ₹499.49) suggest fixed-price collections.", table(repCols, S.repeated_cr, { free: true, empty: "None in this period.", onRow: goAmt }))));
      body.append(h("div", { class: "grid g2" },
        card("Cash by month", "Monthly cash in and out. ‘CTR level’ = ₹10 lakh or more in the month." + (P.filtered ? " Months are cut to the selected period." : ""),
          table([{ k: "month", label: "Month" }, { k: "cash_in_count", label: "Dep #", f: "int" }, { k: "cash_in", label: "Cash in", f: "money0" },
            { k: "cash_out_count", label: "Wdl #", f: "int" }, { k: "cash_out", label: "Cash out", f: "money0" },
            { k: "ctr_level", label: "CTR level", f: "yesno" }, { k: "just_below_ctr", label: "₹9–10 L", f: "yesno" }], S.cash_by_month, { free: true, empty: "No transactions in this period." })),
        card("Split cash deposits", "Days with 2+ cash deposits each under ₹50,000 that add up to ₹50,000 or more.",
          table([{ k: "date", label: "Date", f: "date" }, { k: "deposits", label: "Deposits", f: "int" }, { k: "total", label: "Total", f: "money" },
            { k: "amounts", label: "Amounts" }], S.split_cash_days, { empty: "None." }))));
    });
  }

  // ---------- 9–10 · keywords and UPI narration ----------
  function computeNarration(rep, rows) {
    const cr = rows.filter((t) => t.direction === "CR"), dr = rows.filter((t) => t.direction === "DR");
    const totCr = cr.reduce((s, t) => s + amtOf(t), 0), totDr = dr.reduce((s, t) => s + amtOf(t), 0);
    const kwTable = (catMap, field) => {
      const out = [];
      for (const [word, category] of Object.entries(catMap)) {
        const sub = rows.filter((t) => t[field] && t[field].split(";").includes(word));
        if (!sub.length) continue;
        const d = sub.filter((t) => t.direction === "DR"), c = sub.filter((t) => t.direction === "CR");
        const dr_sum = d.reduce((s, t) => s + amtOf(t), 0), cr_sum = c.reduce((s, t) => s + amtOf(t), 0);
        out.push({ keyword: word, category, dr_count: d.length, dr_sum, cr_count: c.length, cr_sum, count: sub.length,
          dr_share: totDr ? dr_sum / totDr : 0, cr_share: totCr ? cr_sum / totCr : 0 });
      }
      return out;
    };
    const biz = kwTable(rep.business.kw_cat || {}, "biz_kws"), risk = kwTable(rep.risk_keywords.kw_cat || {}, "risk_kws");
    const bcat = new Map();
    for (const r of biz) { const g = bcat.get(r.category) || bcat.set(r.category, { category: r.category, dr_count: 0, dr_sum: 0, cr_count: 0, cr_sum: 0 }).get(r.category);
      g.dr_count += r.dr_count; g.dr_sum += r.dr_sum; g.cr_count += r.cr_count; g.cr_sum += r.cr_sum; }
    const rcat = new Map();
    for (const t of rows) for (const c of (t.risk_kw || "").split(",").map((x) => x.trim()).filter(Boolean)) {
      const g = rcat.get(c) || rcat.set(c, { category: c, count: 0, value: 0, keywords: new Set() }).get(c); g.count++; g.value += amtOf(t); }
    for (const r of risk) { const g = rcat.get(r.category) || rcat.set(r.category, { category: r.category, count: 0, value: 0, keywords: new Set() }).get(r.category); g.keywords.add(r.keyword); }
    const byTot = (x, y) => y.dr_sum + y.cr_sum - (x.dr_sum + x.cr_sum);
    const upi = rows.filter((t) => t.channel === "UPI");
    const apps = new Map();
    for (const t of upi) { const k = t.upi_app || "Unknown"; const g = apps.get(k) || apps.set(k, { app: k, cr_count: 0, dr_count: 0, cr_sum: 0, dr_sum: 0 }).get(k);
      if (t.direction === "CR") { g.cr_count++; g.cr_sum += amtOf(t); } else { g.dr_count++; g.dr_sum += amtOf(t); } }
    const machineTexts = new Set(upi.filter((t) => t.remark_machine && t.upi_remark).map((t) => t.upi_remark));
    const remarks = (sd) => topCounts(countBy(upi.filter((t) => t.direction === sd), (t) => t.upi_remark || null), 40).map(([text, count]) => ({ text, count, machine: machineTexts.has(text) }));
    const merch = upi.filter((t) => t.is_merchant), p2p = upi.filter((t) => !t.is_merchant);
    const sumA = (g) => g.reduce((s, t) => s + amtOf(t), 0);
    return {
      business: { library_size: rep.business.library_size, keywords: [...biz].sort(byTot), categories: [...bcat.values()].sort(byTot) },
      risk_keywords: { library_size: rep.risk_keywords.library_size, keywords: [...risk].sort(byTot),
        categories: [...rcat.values()].map((g) => ({ ...g, keywords: [...g.keywords].sort() })).sort((x, y) => y.value - x.value) },
      narration: { upi_count: upi.length, upi_share: rows.length ? upi.length / rows.length : 0,
        apps: [...apps.values()].sort((x, y) => (x.app < y.app ? -1 : 1)).sort((x, y) => y.cr_count + y.dr_count - (x.cr_count + x.dr_count)),   // ties alphabetical, as the backend
        handles: topCounts(countBy(upi, (t) => (t.vpa && t.vpa.includes("@") ? t.vpa.split("@")[1] : null)), 20).map(([k, c]) => ({ handle: "@" + k, count: c })),
        merchant_count: merch.length, p2p_count: p2p.length, merchant_value: sumA(merch), p2p_value: sumA(p2p),
        remarks_cr: remarks("CR"), remarks_dr: remarks("DR"),
        machine_remark_count: upi.filter((t) => t.remark_machine).length,
        machine_remark_share: upi.length ? upi.filter((t) => t.remark_machine).length / upi.length : 0,
        unique_vpas: new Set(upi.map((t) => t.vpa).filter(Boolean)).size } };
  }

  function renderNarration(rep, p) {
    periodTab(rep, p, (body, rows, P) => {
      const D = P.filtered ? computeNarration(rep, rows) : rep;
      const B = D.business, R = D.risk_keywords, N = D.narration;
      const tx = (f) => ({ ...f, from: P.a, to: P.b });
      body.append(h("div", { class: "grid g2" },
        card("9 · Business intelligence – categories", `Narrations matched against ${B.library_size} business keywords (edit backend/keywords.json).`,
          table([{ k: "category", label: "Category" }, { k: "dr_count", label: "DR #", f: "int" }, { k: "dr_sum", label: "∑ DR", f: "money0" },
            { k: "cr_count", label: "CR #", f: "int" }, { k: "cr_sum", label: "∑ CR", f: "money0" }], B.categories, { free: true, empty: "No business keywords found." })),
        card("Risk keyword categories", `Matched against ${R.library_size} risk keywords: gaming / betting, crypto, forex, scam words, lending apps, cash intermediaries, aggregators.`,
          table([{ k: "category", label: "Category" }, { k: "count", label: "Txns", f: "int" }, { k: "value", label: "Value", f: "money0" },
            { k: "keywords", label: "Keywords", f: (v) => (v || []).join(", "), cls: "narr" }], R.categories, { free: true, empty: "No risk keywords found." }))));
      const kwCols = [{ k: "keyword", label: "Keyword" }, { k: "category", label: "Category" }, { k: "dr_count", label: "DR", f: "int" },
        { k: "dr_sum", label: "∑ DR", f: "money0" }, { k: "dr_share", label: "%", f: "pct" }, { k: "cr_count", label: "CR", f: "int" },
        { k: "cr_sum", label: "∑ CR", f: "money0" }, { k: "cr_share", label: "%", f: "pct" }];
      const goSearch = (r) => openTxns(tx({ q: r.keyword }));
      body.append(h("div", { class: "grid g2" },
        card("Business keywords", "Click a row to see its transactions.", table(kwCols, B.keywords, { onRow: goSearch, limit: 30, empty: "None." })),
        card("Risk keywords", "Click a row to see its transactions.", table(kwCols, R.keywords, { onRow: goSearch, limit: 30, empty: "None." }))));
      const apps = N.apps;
      body.append(h("div", { class: "tiles", style: "margin-top:4px" },
        tile("UPI transactions", int(N.upi_count), pct(N.upi_share) + " of all", null, toTx(tx({ channel: "UPI" }), "Show UPI transactions")),
        tile("Distinct UPI IDs", int(N.unique_vpas), null, null, toCard("parties", "11 · All counterparties", "Show all counterparties")),
        tile("Person-to-person", int(N.p2p_count), short(N.p2p_value), null, toTx(tx({ channel: "UPI" }), "Show UPI transactions")),
        tile("To / from merchants", int(N.merchant_count), short(N.merchant_value), null, toTx(tx({ flag: "is_merchant" }), "Show merchant UPI transactions")),
        tile("Code-like UPI remarks", pct(N.machine_remark_share, 0), `${int(N.machine_remark_count)} txns, e.g. ‘zZk3cag’`, null, toTx(tx({ flag: "remark_machine" }), "Show transactions with code-like remarks"))));
      body.append(h("div", { class: "grid g2" },
        card("10 · UPI apps used by counterparties", "From the UPI handle (@ybl = PhonePe, @okaxis = Google Pay, @paytm …).",
          legend([["Credits", "credit"], ["Debits", "debit"]]),
          apps.length ? chart("bar", apps.map((a) => a.app), [{ label: "Credits", data: apps.map((a) => a.cr_count), color: C.credit },
            { label: "Debits", data: apps.map((a) => a.dr_count), color: C.debit }], { horizontal: true, fmt: int, tipFmt: int }) : noData()),
        card("UPI handles", null, table([{ k: "handle", label: "Handle" }, { k: "count", label: "Txns", f: "int" }], N.handles, { free: true, empty: "No UPI IDs in this period." }))));
      const remCols = [{ k: "text", label: "Remark text" }, { k: "count", label: "Times", f: "int" },
        { k: "machine", label: "Code-like", render: (v) => (v ? h("span", { class: "badge warn", text: "code" }) : "") }];
      body.append(h("div", { class: "grid g2" },
        card("10 · Text in UPI credits", "What payers wrote. Code-like strings often come from gaming / payment-gateway apps.", table(remCols, N.remarks_cr, { limit: 25, empty: "None.", onRow: (r) => openTxns(tx({ q: r.text })) })),
        card("10 · Text in UPI debits", null, table(remCols, N.remarks_dr, { limit: 25, empty: "None.", onRow: (r) => openTxns(tx({ q: r.text })) }))));
    });
  }

  // ---------- 11–12 · counterparties ----------
  function computeParties(rep, rows, P) {
    const cr = rows.filter((t) => t.direction === "CR"), dr = rows.filter((t) => t.direction === "DR");
    const totCr = cr.reduce((s, t) => s + amtOf(t), 0), totDr = dr.reduce((s, t) => s + amtOf(t), 0);
    const groups = new Map();
    for (const t of rows) if (t.cp_key && !NON_PARTY.has(t.cp_key)) (groups.get(t.cp_key) || groups.set(t.cp_key, []).get(t.cp_key)).push(t);
    const mode = (vals) => { const m = countBy(vals, (v) => v); let best = null, bc = 0; for (const [v, c] of m) if (c > bc || (c === bc && v < best)) { best = v; bc = c; } return best; };
    const cps = [...groups.keys()].sort().map((k) => {
      const g = groups.get(k), gc = g.filter((t) => t.direction === "CR"), gd = g.filter((t) => t.direction === "DR");
      const cs = gc.reduce((s, t) => s + amtOf(t), 0), ds = gd.reduce((s, t) => s + amtOf(t), 0), dates = g.map((t) => t.date).sort();
      return { key: k, name: mode(g.map((t) => t.cp_name).filter(Boolean)) ?? k, vpa: (g.find((t) => t.vpa) || {}).vpa ?? null,
        bank: (g.find((t) => t.cp_bank) || {}).cp_bank ?? null, channels: [...new Set(g.map((t) => t.channel))].sort().join(", "),
        cr_count: gc.length, cr_sum: cs, dr_count: gd.length, dr_sum: ds, cr_share: totCr ? cs / totCr : 0, dr_share: totDr ? ds / totDr : 0,
        first: dates[0], last: dates.at(-1), active_days: new Set(dates).size, two_way: !!(gc.length && gd.length),
        self: g.some((t) => t.is_self), merchant: g.some((t) => t.is_merchant), risk: [...new Set(g.map((t) => t.risk_kw).filter(Boolean))].sort().join(", ") };
    }).sort((x, y) => y.cr_sum + y.dr_sum - (x.cr_sum + x.dr_sum));
    const conc = (key, tot) => { const sh = cps.map((c) => c[key]).filter((v) => v > 0).sort((x, y) => y - x).map((v) => (tot ? v / tot : 0));
      const s = (n) => sh.slice(0, n).reduce((a, b) => a + b, 0);
      return { parties: sh.length, top1: s(1), top5: s(5), top10: s(10), hhi: sh.reduce((a, b) => a + b * b, 0) * 10000, named_share: s(sh.length) }; };
    // first appearance over the whole statement; count parties first seen inside the period
    const firstSeen = new Map();
    for (const t of rep.transactions) if (t.cp_key && !NON_PARTY.has(t.cp_key) && (!firstSeen.has(t.cp_key) || t.date < firstSeen.get(t.cp_key))) firstSeen.set(t.cp_key, t.date);
    const months = [...new Set(rows.map((t) => t.date.slice(0, 7)))].sort();
    const newBy = countBy([...firstSeen.values()].filter((d) => d >= P.lo && d <= P.hi), (d) => d.slice(0, 7));
    const accts = new Map();
    for (const t of rows) if (t.accounts_in_narration) for (const a of String(t.accounts_in_narration).split(";")) {
      const g = accts.get(a) || accts.set(a, { account: a, count: 0, cr: 0, dr: 0, narrations: [] }).get(a);
      g.count++; g.cr += t.credit || 0; g.dr += t.debit || 0; if (g.narrations.length < 2) g.narrations.push(t.narration.slice(0, 70)); }
    const selfR = rows.filter((t) => t.is_self);
    return {
      counterparties: { table: cps.slice(0, 500), total: cps.length, concentration: { credit: conc("cr_sum", totCr), debit: conc("dr_sum", totDr) },
        top_credit: cps.filter((c) => c.cr_sum > 0).sort((x, y) => y.cr_sum - x.cr_sum).slice(0, 15),
        top_debit: cps.filter((c) => c.dr_sum > 0).sort((x, y) => y.dr_sum - x.dr_sum).slice(0, 15),
        new_by_month: months.map((m) => ({ month: m, new: newBy.get(m) || 0 })) },
      relationships: { accounts_in_narration: [...accts.values()].sort((x, y) => y.count - x.count).slice(0, 100),
        self_transfer: { count: selfR.length, cr_sum: selfR.reduce((s, t) => s + (t.credit || 0), 0), dr_sum: selfR.reduce((s, t) => s + (t.debit || 0), 0) },
        two_way: cps.filter((c) => c.two_way).slice(0, 100),
        banks: topCounts(countBy(rows, (t) => t.cp_bank || null), 15).map(([bank, count]) => ({ bank, count })) } };
  }

  function renderParties(rep, p) {
    periodTab(rep, p, (body, rows, P) => {
      const D = P.filtered ? computeParties(rep, rows, P) : rep;
      const CP = D.counterparties, cc = CP.concentration.credit, dc = CP.concentration.debit, R = D.relationships;
      const tx = (f) => ({ ...f, from: P.a, to: P.b });
      body.append(h("div", { class: "tiles" },
        tile("Payers", int(cc.parties), "distinct parties paying in", "credit", toCard("parties", "11 · All counterparties", "Show all counterparties")),
        tile("Top payer share", pct(cc.top1), `top 5: ${pct(cc.top5)} · top 10: ${pct(cc.top10)}`, null, toCard("parties", "12 · Top payers", "Show the top payers")),
        tile("Payer HHI", int(cc.hhi), cc.hhi > 2500 ? "highly concentrated" : cc.hhi > 1500 ? "moderately concentrated" : "spread out", null, toCard("parties", "12 · Top payers", "Show the top payers")),
        tile("Payees", int(dc.parties), "distinct parties paid", "debit", toCard("parties", "11 · All counterparties", "Show all counterparties")),
        tile("Top payee share", pct(dc.top1), `top 5: ${pct(dc.top5)} · top 10: ${pct(dc.top10)}`, null, toCard("parties", "12 · Top payees", "Show the top payees")),
        tile("Payee HHI", int(dc.hhi), dc.hhi > 2500 ? "highly concentrated" : dc.hhi > 1500 ? "moderately concentrated" : "spread out", null, toCard("parties", "12 · Top payees", "Show the top payees")),
        tile("Self / own-account transfers", int(R.self_transfer.count), `out ${short(R.self_transfer.dr_sum)} · in ${short(R.self_transfer.cr_sum)}`, null, toTx(tx({ flag: "is_self" }), "Show self / own-account transfers")),
        tile("Two-way parties", int(R.two_way.length), "both paid and received", null, toCard("parties", "11 · Two-way parties", "Show the two-way parties"))));
      const tc = CP.top_credit, td = CP.top_debit;
      body.append(h("div", { class: "grid g2" },
        card("12 · Top payers (credit concentration)", null, tc.length ? chart("bar", tc.map((c) => c.name), [{ label: "Received", data: tc.map((c) => c.cr_sum), color: C.credit }], { horizontal: true, size: "tall" }) : noData()),
        card("12 · Top payees (debit concentration)", null, td.length ? chart("bar", td.map((c) => c.name), [{ label: "Paid", data: td.map((c) => c.dr_sum), color: C.debit }], { horizontal: true, size: "tall" }) : noData())));
      body.append(card("11 · All counterparties", "Grouped by UPI ID, else by name in the narration. Click a row to see its transactions." + (P.filtered ? " Counts, values and first / last dates are for the selected period." : ""),
        table([{ k: "name", label: "Name" }, { k: "vpa", label: "UPI ID" }, { k: "bank", label: "Bank" }, { k: "channels", label: "Channels" },
          { k: "cr_count", label: "CR #", f: "int" }, { k: "cr_sum", label: "∑ CR", f: "money0" }, { k: "cr_share", label: "% CR", f: "pct" },
          { k: "dr_count", label: "DR #", f: "int" }, { k: "dr_sum", label: "∑ DR", f: "money0" }, { k: "dr_share", label: "% DR", f: "pct" },
          { k: "first", label: "First", f: "date" }, { k: "last", label: "Last", f: "date" },
          { k: "two_way", label: "Tags", render: (v, r) => h("span", null, v ? h("span", { class: "badge warn", text: "two-way" }) : null,
            r.self ? h("span", { class: "badge", text: "self" }) : null, r.merchant ? h("span", { class: "badge", text: "merchant" }) : null,
            r.risk ? h("span", { class: "badge bad", text: r.risk }) : null) }],
        CP.table, { limit: 40, empty: "No counterparties in this period.", onRow: (r) => openTxns(tx({ q: r.vpa || r.name })) })));
      body.append(h("div", { class: "grid g2", style: "margin-top:12px" },
        card("11 · Related accounts found in narrations", "Account numbers printed in narrations (own accounts, beneficiaries). Same number across statements links accounts.",
          table([{ k: "account", label: "Account" }, { k: "count", label: "Txns", f: "int" }, { k: "cr", label: "∑ CR", f: "money0" }, { k: "dr", label: "∑ DR", f: "money0" },
            { k: "narrations", label: "Example", f: (v) => (v || [])[0] || "", cls: "narr" }], R.accounts_in_narration, { empty: "None found.", onRow: (r) => openTxns(tx({ q: r.account })) })),
        card("11 · Two-way parties (money both ways)", "Parties that both paid in and received money: related parties, round-tripping or trade.",
          table([{ k: "name", label: "Name" }, { k: "cr_sum", label: "∑ CR", f: "money0" }, { k: "dr_sum", label: "∑ DR", f: "money0" },
            { k: "cr_count", label: "CR #", f: "int" }, { k: "dr_count", label: "DR #", f: "int" }], R.two_way, { empty: "None.", onRow: (r) => openTxns(tx({ q: r.vpa || r.name })) }))));
      body.append(h("div", { class: "grid g2" },
        card("Counterparty banks (from IFSC in narration)", null, table([{ k: "bank", label: "Bank" }, { k: "count", label: "Txns", f: "int" }], R.banks, { free: true, empty: "No IFSC codes in narrations." })),
        card("New counterparties by month", "First month each party appears" + (P.filtered ? " (first appearance in the whole statement, counted when it falls in the selected period)." : ". A jump means a new network started using the account."),
          CP.new_by_month.length ? chart("bar", CP.new_by_month.map((x) => x.month), [{ label: "New parties", data: CP.new_by_month.map((x) => x.new), color: C.credit }], { fmt: int, tipFmt: int, size: "short" }) : noData())));
    });
  }

  // ---------- financial profile ----------
  function computeFinancial(rep, rows, P) {
    const F0 = rep.financial;
    const cr = rows.filter((t) => t.direction === "CR"), dr = rows.filter((t) => t.direction === "DR");
    const sumA = (g) => g.reduce((s, t) => s + amtOf(t), 0);
    const totCr = sumA(cr), totDr = sumA(dr);
    const monthsSpan = Math.max(daysBetween(P.lo, P.hi) / 30.44, 1);
    const bs = rep.balance_series, bal = bs.dates.map((d, i) => [d, bs.balance[i]]).filter(([d, v]) => d >= P.lo && d <= P.hi && v != null).map(([, v]) => v);
    const charges = rows.filter((t) => t.channel === "CHARGES");
    // recurring items are found over the whole statement (they need several months); show those active in the period with period totals
    const rec = (list, dir) => list.map((r) => { const g = rows.filter((t) => t.cp_key === r.key && t.direction === dir && !t.is_reversal);
      return g.length ? { ...r, months: new Set(g.map((t) => t.date.slice(0, 7))).size, total: sumA(g) } : null; }).filter(Boolean);
    return { ...F0,
      monthly_genuine_inflow: sumA(cr.filter((t) => !t.is_self && !t.is_reversal)) / monthsSpan, monthly_outflow: totDr / monthsSpan,
      recurring_credits: rec(F0.recurring_credits, "CR"), recurring_debits: rec(F0.recurring_debits, "DR"),
      bounces: rows.filter((t) => t.is_bounce).length,
      bounce_rows: rows.filter((t) => t.is_bounce).slice(0, 50).map((t) => ({ date: t.date, narration: t.narration, debit: t.debit, credit: t.credit })),
      reversals: rows.filter((t) => t.is_reversal).length,
      charges_total: charges.reduce((s, t) => s + (t.debit || 0), 0), charges_count: charges.length,
      interest_earned: sumA(rows.filter((t) => t.channel === "INTEREST" && t.direction === "CR")),
      interest_paid: sumA(rows.filter((t) => t.channel === "INTEREST" && t.direction === "DR")),
      cash_deposit_share: totCr ? sumA(cr.filter((t) => t.channel === "CASH")) / totCr : 0,
      cash_withdrawal_share: totDr ? sumA(dr.filter((t) => t.channel === "CASH" || t.channel === "ATM")) / totDr : 0,
      amb: bal.length ? bal.reduce((a, b) => a + b, 0) / bal.length : null, days_below_1000: bal.filter((v) => v < 1000).length,
      days_negative: bal.filter((v) => v < 0).length, min_balance: bal.length ? Math.min(...bal) : null,
      dormancy: rep.dormancy.filter((g) => String(g.from).slice(0, 10) <= P.hi && String(g.to).slice(0, 10) >= P.lo) };
  }

  function renderFinancial(rep, p) {
    periodTab(rep, p, (body, rows, P) => {
      const F_ = P.filtered ? computeFinancial(rep, rows, P) : { ...rep.financial, dormancy: rep.dormancy };
      const tx = (f) => ({ ...f, from: P.a, to: P.b });
      const whole = P.filtered ? " (whole statement)" : "";
      body.append(h("div", { class: "tiles" },
        tile("Monthly genuine inflow", short(F_.monthly_genuine_inflow), "excl. self transfers & reversals", "credit", toCard("activity", "Monthly summary", "Show month by month")),
        tile("Monthly outflow", short(F_.monthly_outflow), null, "debit", toCard("activity", "Monthly summary", "Show month by month")),
        tile("Estimated salary / income", F_.estimated_income ? short(F_.estimated_income) : "Not detected", (F_.salary.length ? F_.salary.map((s) => s.counterparty).join(", ") : "no recurring salary credit") + whole, null, toCard("financial", "Recurring credits", "Show recurring credits")),
        tile("Monthly EMI obligations", short(F_.monthly_emi), (F_.foir != null ? `FOIR ${pct(F_.foir, 0)}` : "FOIR needs income") + whole, null, toCard("financial", "Recurring debits", "Show recurring debits")),
        tile("Average monthly balance", F_.amb == null ? "–" : short(F_.amb), `min ${F_.min_balance == null ? "–" : short(F_.min_balance)}`, "balance", toCard("overview", "Balance trend", "Show the daily balance chart")),
        tile("Days balance < ₹1,000", int(F_.days_below_1000), `${int(F_.days_negative)} days negative`, null, toCard("overview", "Balance trend", "Show the daily balance chart")),
        tile("Bounces / returns", int(F_.bounces), `${int(F_.reversals)} reversal entries`, null, toCard("financial", "Bounce / return entries", "Show bounce and return entries")),
        tile("Bank charges", short(F_.charges_total), `${int(F_.charges_count)} entries`, null, toTx(tx({ channel: "CHARGES" }), "Show bank charges")),
        tile("Interest", `${short(F_.interest_earned)} in`, `${short(F_.interest_paid)} paid`, null, toTx(tx({ channel: "INTEREST" }), "Show interest entries")),
        tile("Cash share", `${pct(F_.cash_deposit_share, 0)} in`, `${pct(F_.cash_withdrawal_share, 0)} of debits as cash/ATM`, null, toTx(tx({ channel: "CASH" }), "Show cash transactions"))));
      const recCols = [{ k: "counterparty", label: "Party" }, { k: "kind", label: "Type" }, { k: "typical_amount", label: "Per month", f: "money" },
        { k: "months", label: "Months", f: "int" }, { k: "day_of_month", label: "Usual day", f: "int" }, { k: "channel", label: "Channel" }, { k: "total", label: "Total", f: "money0" }];
      const recNote = P.filtered ? " Found over the whole statement; Months and Total are for the selected period." : "";
      body.append(h("div", { class: "grid g2" },
        card("Recurring debits (EMI, SIP, insurance, rent…)", "Same party, similar amount, in 3+ months (2+ for mandates / loans)." + recNote, table(recCols, F_.recurring_debits, { free: true, empty: "None detected." })),
        card("Recurring credits (salary, rent received, business)", recNote.trim() || null, table(recCols, F_.recurring_credits, { free: true, empty: "None detected." }))));
      body.append(h("div", { class: "grid g2" },
        card("Bounce / return entries", null, table([{ k: "date", label: "Date", f: "date" }, { k: "narration", label: "Narration", cls: "narr" },
          { k: "debit", label: "Debit", f: "money" }, { k: "credit", label: "Credit", f: "money" }], F_.bounce_rows, { free: true, empty: "None." })),
        card("Dormancy", "Periods of 60+ days without any transaction" + (P.filtered ? " that overlap the selected period." : "."),
          table([{ k: "from", label: "Last txn", f: "date" }, { k: "to", label: "Restarted", f: "date" },
            { k: "days", label: "Days", f: "int" }, { k: "turnover_next_30d", label: "Next 30 days", f: "money0" },
            { k: "avg_30d_turnover_before", label: "Usual 30 days", f: "money0" }, { k: "burst", label: "Burst", f: "yesno" }], F_.dormancy, { free: true, empty: "No dormant periods." }))));
    });
  }

  // ============ Transactions ============
  let txnState = null;
  function openTxns(filter) {
    showTab("txns");
    if (txnState) txnState.set(filter);
  }
  function renderTxns(rep, p) {
    const T = rep.transactions;
    const chs = [...new Set(T.map((t) => t.channel))].sort();
    const q = h("input", { type: "search", placeholder: "Search narration, party, UPI ID, account, ref…" });
    const ch = h("select", null, h("option", { value: "", text: "All channels" }), ...chs.map((c) => h("option", { value: c, text: c })));
    const dir = h("select", null, h("option", { value: "", text: "Debits & credits" }), h("option", { value: "CR", text: "Credits" }), h("option", { value: "DR", text: "Debits" }));
    const fl = h("select", null, ...[["", "Any flag or none"], ["any", "Any flag"], ["risk_kw", "Risk keyword"], ["rapid_in_out", "Rapid in-out credit"],
      ["near_threshold", "Just below threshold"], ["remark_machine", "Code-like UPI remark"], ["is_reversal", "Reversal / return"], ["is_bounce", "Bounce"],
      ["is_self", "Self / own account"], ["is_merchant", "Merchant UPI"]].map(([v, l]) => h("option", { value: v, text: l })));
    const minA = h("input", { type: "number", placeholder: "Min ₹", style: "width:100px" });
    const maxA = h("input", { type: "number", placeholder: "Max ₹", style: "width:100px" });
    const fromD = h("input", { type: "date", title: "From date" }), toD = h("input", { type: "date", title: "To date" });
    const count = h("span", { class: "small txcount" });
    const out = h("div");
    const FL = ["risk_kw", "rapid_in_out", "near_threshold", "remark_machine", "is_reversal", "is_bounce", "is_self"];
    let page = 0;
    const per = 100;
    function rows() {
      const s = q.value.trim().toUpperCase(), c = ch.value, d = dir.value, f = fl.value, m = parseFloat(minA.value) || 0,
        mx = maxA.value === "" ? Infinity : parseFloat(maxA.value), fd = fromD.value, td = toD.value;
      return T.filter((t) => (!c || t.channel === c) && (!d || t.direction === d) && ((t.debit || t.credit) >= m) && ((t.debit || t.credit) <= mx) && (!fd || t.date >= fd) && (!td || t.date <= td) &&
        (!f || (f === "any" ? FL.some((k) => t[k]) : t[f])) &&
        (!s || [t.narration, t.cp_name, t.vpa, t.ref, t.upi_remark].some((v) => v && String(v).toUpperCase().includes(s))));
    }
    function draw() {
      const r = rows();
      const pages = Math.max(1, Math.ceil(r.length / per));
      page = Math.min(page, pages - 1);
      const sumDr = r.reduce((a, t) => a + (t.debit || 0), 0), sumCr = r.reduce((a, t) => a + (t.credit || 0), 0);
      count.textContent = `${int(r.length)} rows · debits ${money(sumDr)} · credits ${money(sumCr)}`;
      out.textContent = "";
      out.append(table([{ k: "row", label: "#", f: "int" }, { k: "date", label: "Date", f: "date" }, { k: "narration", label: "Narration", cls: "narr" },
        { k: "channel", label: "Channel", render: (v) => h("span", { class: "badge ch", text: v }) }, { k: "cp_name", label: "Party" },
        { k: "vpa", label: "UPI ID / app", render: (v, t) => (v ? `${v}${t.upi_app ? " · " + t.upi_app : ""}` : "") },
        { k: "debit", label: "Debit", f: "money", render: (v) => (v ? h("span", { class: "dr", text: money(v) }) : "") },
        { k: "credit", label: "Credit", f: "money", render: (v) => (v ? h("span", { class: "cr", text: money(v) }) : "") },
        { k: "balance", label: "Balance", f: "money" },
        { k: "risk_kw", label: "Flags", render: (v, t) => h("span", null, v ? h("span", { class: "badge bad", text: v }) : null,
          t.rapid_in_out ? h("span", { class: "badge bad", text: "rapid out" }) : null, t.near_threshold ? h("span", { class: "badge warn", text: "below threshold" }) : null,
          t.remark_machine ? h("span", { class: "badge warn", text: "code remark" }) : null, t.is_reversal ? h("span", { class: "badge", text: "reversal" }) : null,
          t.is_bounce ? h("span", { class: "badge bad", text: "bounce" }) : null, t.is_self ? h("span", { class: "badge", text: "self" }) : null,
          t.hour != null ? h("span", { class: "badge", text: String(t.hour).padStart(2, "0") + "h" }) : null) }],
        r.slice(page * per, page * per + per), { limit: per, free: true }));
      out.append(h("div", { class: "pager" }, h("button", { text: "‹ Prev", onclick: () => { page = Math.max(0, page - 1); draw(); } }),
        `Page ${page + 1} of ${pages}`, h("button", { text: "Next ›", onclick: () => { page = Math.min(pages - 1, page + 1); draw(); } })));
    }
    [q, minA, maxA].forEach((e) => e.addEventListener("input", () => { page = 0; draw(); }));
    [ch, dir, fl, fromD, toD].forEach((e) => e.addEventListener("change", () => { page = 0; draw(); }));
    txnState = { set: (f) => { q.value = f.q || ""; ch.value = f.channel || ""; dir.value = f.dir || ""; fl.value = f.flag || "";
      minA.value = f.min != null ? f.min : ""; maxA.value = f.max != null ? f.max : "";
      fromD.value = f.from || ""; toD.value = f.to || ""; page = 0; draw(); } };
    p.append(card("All transactions", "Enriched with channel, party, UPI app and flags. Use the Excel export for the full table.",
      h("div", { class: "filters" }, q, ch, dir, fl, minA, maxA, fromD, h("span", { class: "small", text: "to" }), toD, count), out));
    draw();
  }

  // ---------- upload / boot ----------
  function status(msg, err) {
    const s = $("#status");
    s.hidden = !msg; s.textContent = msg || ""; s.classList.toggle("err", !!err);
  }
  async function post(url, body) {
    status("Reading the statement and building the profile…");
    try {
      const r = await fetch(url, { method: "POST", body });
      const txt = await r.text();
      let j = null;
      try { j = JSON.parse(txt); } catch (_) { /* not JSON (proxy / server error page) */ }
      if (!r.ok || !j) {
        const hint = r.status === 502 || r.status === 503 || r.status === 504
          ? " — the server stopped or timed out (on a small hosted plan this usually means the statement was too large for its memory; try again or use a bigger instance)"
          : "";
        throw new Error(((j && j.detail) || `HTTP ${r.status} ${r.statusText}`) + hint);
      }
      status("");
      render(j);
    } catch (e) { status("Could not analyse: " + e.message, true); }
  }
  function boot() {
    initTheme();
    if (window.__REPORT__) {
      document.body.classList.add("report");
      render(window.__REPORT__);
      return;
    }
    $("#file").addEventListener("change", (e) => { $("#fileLabel").textContent = e.target.files[0]?.name || "Choose statement"; });
    $("#upload").addEventListener("submit", (e) => {
      e.preventDefault();
      const f = $("#file").files[0];
      if (!f) { status("Choose a statement file first.", true); return; }
      const fd = new FormData();
      fd.append("file", f); fd.append("password", $("#password").value); fd.append("rapid_min", $("#rapidMin").value || "10000");
      post("/api/analyze", fd);
    });
    fetch("/api/samples").then((r) => r.json()).then((list) => list.forEach((n) => $("#samples").append(h("option", { value: n, text: n })))).catch(() => {});
    $("#samples").addEventListener("change", (e) => { if (e.target.value) post("/api/analyze-sample/" + encodeURIComponent(e.target.value)); e.target.value = ""; });
  }
  boot();
})();
