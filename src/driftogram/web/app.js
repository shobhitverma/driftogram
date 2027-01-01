"use strict";
// Driftogram page. All text from the user's history goes into the DOM through textContent,
// never as markup, because prompts routinely contain HTML and script tags.

const D = JSON.parse(document.getElementById("data").textContent);
const TOKEN = new URLSearchParams(location.search).get("t") || "";
const LIVE = !!D.meta.live && !!TOKEN;
const DAY = 86400;
const $ = (id) => document.getElementById(id);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const fmt = (n) => Math.round(n).toLocaleString();
const pct = (x) => (x * 100).toFixed(x < 0.1 ? 1 : 0) + "%";

// ---------------------------------------------------------------- pages
const TZ = (D.meta.tzOffsetMinutes || 0) * 60;
const dayOf = (ts) => Math.floor((ts + TZ) / DAY);
function dateLabel(ts, long) {
  const d = new Date((ts + TZ) * 1000);
  const opts = long ? { month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" } : { month: "short", day: "numeric" };
  return d.toLocaleString(undefined, { ...opts, timeZone: "UTC" });
}

function prep(p, name) {
  p.name = name;
  p.X = Float32Array.from(p.x); p.Y = Float32Array.from(p.y);
  p.topicById = new Map(p.topics.map((t) => [t.id, t]));
  // Largest first, by the turns here now, and a topic with none of them left is not shown at all.
  { const here = new Map(); for (let i = 0; i < p.n; i++) if (p.topic[i] >= 0) here.set(p.topic[i], (here.get(p.topic[i]) || 0) + 1);
    p.tops = p.topics.filter((t) => t.parent === -1 && !t.hidden && here.get(t.id)).sort((a, b) => here.get(b.id) - here.get(a.id)); }
  p.subsOf = new Map();
  for (const t of p.topics) if (t.parent !== -1) (p.subsOf.get(t.parent) || p.subsOf.set(t.parent, []).get(t.parent)).push(t);
  // Label positions: the middle of each topic's and sub-topic's dots.
  const acc = new Map();
  const add = (id, i) => { const a = acc.get(id) || acc.set(id, [0, 0, 0]).get(id); a[0] += p.X[i]; a[1] += p.Y[i]; a[2]++; };
  for (let i = 0; i < p.n; i++) {
    if (!p.placed[i]) continue;
    if (p.topic[i] >= 0) add(p.topic[i], i);
    if (p.sub[i] >= 0) add(p.sub[i], i);
  }
  p.centre = new Map([...acc].map(([id, a]) => [id, [a[0] / a[2], a[1] / a[2]]]));
  p.minTs = p.n ? Math.min(...sample(p.ts)) : D.meta.now; p.maxTs = p.n ? Math.max(...sample(p.ts)) : D.meta.now;
  p.textCache = new Map();
  const spent = Array.from(p.tokens || []).filter((t) => t > 0).sort((a, b) => a - b);
  p.medTokens = spent.length ? spent[spent.length >> 1] : 1;
  const paid = Array.from(p.cost || []).filter((c) => c > 0).sort((a, b) => a - b);
  p.medCost = paid.length ? paid[paid.length >> 1] : 1;
  p.idIndex = null;
  return p;
}
function sample(arr) { // min/max without blowing the argument limit
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < arr.length; i++) { if (arr[i] < lo) lo = arr[i]; if (arr[i] > hi) hi = arr[i]; }
  return [lo, hi];
}
const P = { asks: prep(D.asks, "asks"), actions: prep(D.actions, "actions") };
const WORDS = { asks: ["turn", "turns", "Topics"], actions: ["action", "actions", "Action groups"] };
const PAGE_LABEL = { asks: "Prompts", actions: "Actions" };

// ---------------------------------------------------------------- colours
const SLOTS = ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7", "--s8"];
let C = {};
function readColours() {
  C = { slots: SLOTS.map(css), other: css("--other"), muted: css("--muted"), text: css("--text"), text2: css("--text-2"),
        surface: css("--surface"), line: css("--line"), critical: css("--critical"), lo: css("--seq-lo"), hi: css("--seq-hi"),
        cool: css("--div-cool"), warm: css("--div-warm"), mid: css("--div-mid") };
}
function rgb(hex) { const v = parseInt(hex.slice(1), 16); return [(v >> 16) & 255, (v >> 8) & 255, v & 255]; }
function mix(a, b, f) { const x = rgb(a), y = rgb(b); return "rgb(" + x.map((c, i) => Math.round(c + (y[i] - c) * f)).join(",") + ")"; }
function topicColour(p, id) {
  const t = p.topicById.get(id);
  if (!t) return C.text2;
  if (t.parent !== -1) {
    const sibs = p.subsOf.get(t.parent) || [];
    const base = topicColour(p, t.parent);
    const k = sibs.indexOf(t);
    return k <= 0 ? base : mixRgb(base, k % 2 ? C.surface : C.text, 0.18 + 0.14 * Math.floor((k - 1) / 2) + (k % 2 ? 0.14 : 0));
  }
  if (t.colour >= 0 && t.colour < C.slots.length) return C.slots[t.colour];
  // There are more topics than colours: the rest are greys, each a different shade, so two of them side by side can be told apart.
  if (!p.greys) p.greys = [...p.topicById.values()].filter((x) => x.parent === -1 && !(x.colour >= 0 && x.colour < C.slots.length)).sort((a, b) => b.size - a.size);
  const k = p.greys.indexOf(t);
  return k <= 0 ? C.other : mixRgb(C.other, k % 2 ? C.text : C.surface, Math.min(0.5, 0.16 + 0.1 * Math.floor((k - 1) / 2)));
}
function mixRgb(a, b, f) {
  const parse = (c) => c.startsWith("#") ? rgb(c) : c.match(/\d+/g).map(Number);
  const x = parse(a), y = parse(b);
  return "rgb(" + x.map((c, i) => Math.round(c + (y[i] - c) * f)).join(",") + ")";
}
const toolSlot = new Map();
function toolColour(idx) {
  if (!toolSlot.size) P.actions.toolNames.slice(0, 7).forEach((_, i) => toolSlot.set(i, i));
  return toolSlot.has(idx) ? C.slots[toolSlot.get(idx)] : C.other;
}
function itemColour(p, i, f) {
  if (p.name === "actions" && S.colourBy === "tool") return toolColour(p.tool[i]);
  if (!p.hasTopics) return C.text2;
  if (f.split !== null && p.topic[i] === f.split && p.sub[i] >= 0) return topicColour(p, p.sub[i]);
  return p.topic[i] >= 0 ? topicColour(p, p.topic[i]) : C.other;
}

// ---------------------------------------------------------------- facets
const bucket = (edges) => (v) => { let b = 0; while (b < edges.length && v >= edges[b]) b++; return b; };
const TOKEN_EDGES = [1000, 5000, 20000, 100000], TOKEN_LABELS = ["under 1k", "1k–5k", "5k–20k", "20k–100k", "100k+"];
const CALL_EDGES = [1, 6, 21, 51], CALL_LABELS = ["none", "1–5", "6–20", "21–50", "51+"];
const SIZE_EDGES = [1, 1000, 10000, 100000], SIZE_LABELS = ["no output", "under 1k", "1k–10k", "10k–100k", "100k+"];
const tokB = bucket(TOKEN_EDGES), callB = bucket(CALL_EDGES), sizeB = bucket(SIZE_EDGES);
const bitNames = (bits) => Object.entries(bits);
const FLAG_LABEL = { unusual: "Unusual", expensive: "Expensive", circles: "Going in circles", rough: "Rough turn", long_session: "Long session", repeat: "Asked again", failed: "Failed", repeated: "Repeated", heavy: "Heavy output" };

const sessionName = (v) => (D.meta.sessions[v] || { name: "unknown session" }).name;

const modelName = (name) => (name || "").replace(/^claude-/, "");
const FACETS = {
  asks: [
    { key: "project", title: "Project", values: (p, i) => [p.project[i]], label: (v) => D.meta.projects[v] },
    { key: "session", title: "Session", recent: true, values: (p, i) => p.session[i] >= 0 ? [p.session[i]] : [], label: (v) => sessionName(v) },
    { key: "model", title: "Model", values: (p, i) => (p.modelNames[p.model[i]] ? [p.model[i]] : []), label: (v) => modelName(P.asks.modelNames[v]), skip: (p) => !p.modelNames.some(Boolean) },
    { key: "involved", title: "What the turn involved", values: (p, i) => {
        const out = []; if (p.nFiles[i]) out.push(0); if (p.nSub[i]) out.push(1); if (p.nFailed[i]) out.push(2); if (!p.nActions[i]) out.push(3); return out; },
      label: (v) => ["Touched files", "Ran a subagent", "Had a failed action", "No tool calls"][v] },
    { key: "tools", title: "Tools used", values: (p, i) => p.tools[i], label: (v) => P.asks.toolNames[v] },
    { key: "calls", title: "Tool calls per turn", ordered: true, values: (p, i) => [callB(p.nActions[i])], label: (v) => CALL_LABELS[v] },
    { key: "tokens", title: "Tokens per turn", ordered: true, values: (p, i) => [tokB(p.tokens[i])], label: (v) => TOKEN_LABELS[v], skip: (p) => !p.tokens.some((t) => t > 0) },
    { key: "flag", title: "Flagged", values: (p, i) => bitNames(p.bits).filter(([, b]) => p.flags[i] & b).map(([, b]) => b), label: (v) => FLAG_LABEL[bitNames(P.asks.bits).find(([, b]) => b === v)[0]] },
  ],
  actions: [
    { key: "tool", title: "Tool", values: (p, i) => [p.tool[i]], label: (v) => P.actions.toolNames[v], failRate: true },
    { key: "model", title: "Model", values: (p, i) => (p.modelNames[p.model[i]] ? [p.model[i]] : []), label: (v) => modelName(P.actions.modelNames[v]), failRate: true, skip: (p) => !p.modelNames.some(Boolean) },
    { key: "cmd", title: "Shell command", values: (p, i) => p.cmdNames[p.cmd[i]] ? [p.cmd[i]] : [], label: (v) => P.actions.cmdNames[v] },
    { key: "ext", title: "File type", values: (p, i) => p.extNames[p.ext[i]] ? [p.ext[i]] : [], label: (v) => P.actions.extNames[v] },
    { key: "file", title: "Most-touched files", values: (p, i) => p.fileNames[p.file[i]] ? [p.file[i]] : [], label: (v) => P.actions.fileNames[v] },
    { key: "outcome", title: "Outcome", ordered: true, values: (p, i) => [p.cause && p.cause[i] === 1 ? 2 : p.ok[i] ? 0 : 1], label: (v) => ["Succeeded", "Failed", "You said no"][v] },
    { key: "cause", title: "Why it failed", values: (p, i) => (p.cause && p.cause[i] > 1 ? [p.cause[i]] : []), label: (v) => P.actions.causeNames[v], skip: (p) => !p.cause || !p.cause.some((c) => c > 1) },
    { key: "size", title: "Output size (characters)", ordered: true, values: (p, i) => [sizeB(p.size[i])], label: (v) => SIZE_LABELS[v] },
    { key: "project", title: "Project", values: (p, i) => [p.project[i]], label: (v) => D.meta.actionProjects[v] },
    { key: "session", title: "Session", recent: true, values: (p, i) => p.session[i] >= 0 ? [p.session[i]] : [], label: (v) => sessionName(v) },
    { key: "flag", title: "Flagged", values: (p, i) => bitNames(p.bits).filter(([, b]) => p.flags[i] & b).map(([, b]) => b), label: (v) => FLAG_LABEL[bitNames(P.actions.bits).find(([, b]) => b === v)[0]] },
  ],
};

// ---------------------------------------------------------------- state
const newFilter = () => ({ topics: [], split: null, subs: [], range: null, text: "", box: null, facets: {}, items: null, itemsLabel: null, ranked: false, linked: null, query: "" });
const S = { page: "asks", colourBy: "group", measure: "turns", f: { asks: newFilter(), actions: newFilter() }, view: { asks: { k: 1, x: 0, y: 0 }, actions: { k: 1, x: 0, y: 0 } }, shown: 150, hover: -1,
  nav: { asks: "home", actions: "sessions" }, custom: {}, open: {}, theme: savedTheme(), order: "recent", sessionsShown: 60 };
const F = () => S.f[S.page], PG = () => P[S.page];
// What one item counts for: 1, or its tokens when the page is measuring tokens (turns only).
// Cost is an estimate: what each turn used, priced at the list prices that came with this page.
const byTokens = () => S.measure === "tokens" && S.page === "asks";
const byCost = () => S.measure === "cost" && S.page === "asks";
const weighted = () => byTokens() || byCost();
const W = (p, i) => (byCost() ? p.cost[i] : byTokens() ? p.tokens[i] : 1);
const money = (n) => (n >= 1000 ? "$" + Math.round(n).toLocaleString() : n >= 0.005 ? "$" + n.toFixed(2) : n > 0 ? "under $0.01" : "$0");
const sfmt = (n) => (n >= 1e9 ? (n / 1e9).toFixed(1) + "B" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e4 ? Math.round(n / 1e3) + "k" : fmt(n));
const amount = (n) => (byCost() ? money(n) : byTokens() ? sfmt(n) : fmt(n));
const UNIT = () => (byCost() ? "estimated cost" : byTokens() ? "tokens" : WORDS[S.page][1]);

// ---------------------------------------------------------------- views and panels
// A view is a set of panels shown together in the middle column. The rail on the left picks the
// view; the chooser above the board adds or removes panels from it. The page never scrolls: the
// panels share the height of the window, and a long panel scrolls inside itself.
// The order here is the order on the board. Two panels that are not "full" share a row.
const PANELS = [
  { id: "home", title: "Highlights", full: true, fit: true },
  { id: "sessions", title: "Sessions", full: true, grow: 4 },
  { id: "tree", title: "Tree", full: true, grow: 3 },
  { id: "map", title: "Map", full: true, grow: 3 },
  { id: "day", title: "Per day", grow: 1.1 },
  { id: "flags", title: "Interesting", grow: 1.1 },
  { id: "year", title: "The longer view", grow: 1.1 },
  { id: "heat", title: "Driftogram", full: true, grow: 1.5 },
  { id: "effort", title: "Effort", full: true, fit: true },
  { id: "insights", title: "Insights", full: true, fit: true },
  { id: "guard", title: "Audit", full: true, fit: true },
  { id: "breakdown", title: "Breakdown", full: true, grow: 3 },
  { id: "list", title: "List", grow: 2 },
];
const VIEWS = [
  { id: "home", title: "Highlights", panels: ["home"], about: "" },
  { id: "guard", title: "Audit", panels: ["guard"], about: "Your policies for Claude Code, checked against everything it did, and the findings to review" },
  { id: "sessions", title: "Sessions", panels: ["sessions", "tree"], about: "One row for each session. Click one to see its turns, or copy the command that resumes it.", aboutActions: "One row for each session. Click one to see what Claude did in it." },
  { id: "overview", title: "Topics", panels: ["tree", "day", "flags"], about: "What you asked for, grouped by meaning. Click a topic to open it and see its turns.", aboutActions: "What Claude did, grouped by kind of work. Click a group to open it and see its actions." },
  { id: "time", title: "Over time", panels: ["day", "year", "heat"], about: "How the mix of topics moved. Drag across the chart to pick a stretch of days." },
  { id: "effort", title: "Effort", panels: ["effort", "list"], about: "Where turns, tokens and repeated work piled up. Click a bar to see what is behind it." },
  { id: "insights", title: "Insights", panels: ["insights"], about: "What a model on your own computer noted when it read your sessions, and the questions you have it ask." },
  { id: "breakdown", title: "Breakdown", panels: ["breakdown"], more: true, about: "The same history counted by project, model, tool and size. Each bar is also a filter." },
  { id: "list", title: "List", panels: ["list"], more: true, about: "Every turn, newest first.", aboutActions: "Every action, newest first." },
  { id: "flags", title: "Flags", panels: ["flags", "list"], more: true, about: "Everything Driftogram flagged. Click one to see what it is about." },
];
const viewDef = () => VIEWS.find((v) => v.id === S.nav[S.page]) || VIEWS[0];
const customKey = () => S.page + ":" + viewDef().id;
const chosenPanels = () => S.custom[customKey()] || viewDef().panels;
function yearAvailable() { const H = D.history; return !!(H && H.weeks.length && !(H.detailFrom && H.first >= H.detailFrom)); }
function available(id) {
  const p = PG();
  if (id === "year") return yearAvailable();
  if (id === "heat") return p.hasTopics && !(p.name === "actions" && S.colourBy === "tool");
  return true;
}
function whyNot(id) {
  if (id === "year") return "Appears once there are counts older than the turns kept in full (90 days by default)";
  if (id === "heat") return PG().hasTopics ? "Not shown while colouring by tool" : "Needs topics";
  return "";
}
// While something is selected, the list of what is selected shows in every view: a click on a
// topic, a bar or a flag always leads to the turns behind it.
const showing = (id) => (chosenPanels().includes(id) || (id === "list" && isActive(F()))) && available(id);

function layoutBoard() {
  const board = $("board"), on = PANELS.filter((d) => showing(d.id)), rows = [];
  for (const el of board.querySelectorAll("[data-panel]")) el.hidden = true;
  const el = (d) => board.querySelector('[data-panel="' + d.id + '"]');
  for (let k = 0; k < on.length;) {
    const a = on[k], b = !a.full && on[k + 1] && !on[k + 1].full ? on[k + 1] : null;
    el(a).hidden = false; el(a).style.gridColumn = b ? "" : "1 / -1";
    if (b) { el(b).hidden = false; el(b).style.gridColumn = ""; }
    rows.push(a.fit ? "minmax(0, auto)" : "minmax(" + (a.id === "map" || a.id === "tree" ? 220 : 130) + "px, " + Math.max(a.grow, b ? b.grow : 0) + "fr)");
    k += b ? 2 : 1;
  }
  board.style.gridTemplateRows = rows.join(" ");
  const old = board.querySelector(".empty-view"); if (old) old.remove();
  if (!on.length) board.append(h("div", { class: "empty-view" }, "No panels in this view. Choose one above."));
}
const viewTitle = (v) => (S.page === "actions" && v.id === "overview" ? "Groups" : v.title); // actions are grouped by kind of work, not by topic
function drawNav() {
  const p = PG(), cur = viewDef().id;
  const more = VIEWS.findIndex((v) => v.more);
  $("nav").replaceChildren(...VIEWS.flatMap((v, k) => [k === more ? h("div", { class: "rail-title more" }, "More") : null, h("button", { "aria-current": v.id === cur ? "page" : null, onclick: () => { if (v.id === "home" || v.id === "insights" || v.id === "guard") S.page = "asks"; S.nav[S.page] = v.id; changed(); } }, // these two are about your prompts
    h("span", {}, viewTitle(v)), v.id === "flags" && p.flagList.length ? h("span", { class: "n" }, fmt(p.flagList.length)) : v.id === "guard" && guardCount() ? h("span", { class: "n alert", title: "Findings in your history, on a policy marked review or serious, that nobody has marked reviewed" }, fmt(guardCount())) : v.id === "list" ? h("span", { class: "n" }, fmt(count(M))) : null)]).filter(Boolean));
  if (innerWidth <= 1040) { const now = $("nav").querySelector("[aria-current]"); if (now && now.scrollIntoView) now.scrollIntoView({ inline: "center", block: "nearest" }); }  // on a phone the row scrolls: keep the open view in sight
  $("view-title").textContent = (S.page === "actions" ? "Actions · " : "") + viewTitle(viewDef());
  const about = (S.page === "actions" && viewDef().aboutActions) || viewDef().about || "";
  $("view-about").textContent = about; $("view-about").hidden = !about;
}
function drawChooser() {
  const on = chosenPanels(), open = !!S.customising;
  $("customise").setAttribute("aria-expanded", String(open)); $("pchooser").hidden = !open;
  if (!open) return;
  const reset = S.custom[customKey()] ? [h("button", { class: "link", title: "Back to this view's own panels", onclick: () => { delete S.custom[customKey()]; changed(); } }, "Reset")] : [];
  $("pchooser").replaceChildren(h("span", { class: "lbl" }, "Panels"),
    ...PANELS.map((d) => { const ok = available(d.id), held = d.id === "list" && isActive(F()) && !on.includes(d.id), is = ok && (on.includes(d.id) || held);
      return h("button", { "aria-pressed": String(is), disabled: !ok || held, title: held ? "Shown while something is selected" : ok ? (is ? "Remove from this view" : "Add to this view") : whyNot(d.id),
        onclick: () => { const list = chosenPanels().slice(); toggle(list, d.id); S.custom[customKey()] = list; changed(); } }, d.title); }),
    ...reset);
}

function isActive(f) {
  return f.topics.length || f.subs.length || f.range || f.text || f.box || f.items || f.linked || Object.values(f.facets).some((a) => a.length);
}
function searchText(p, i) {
  if (!p.text) return "";
  return (p.text[i] + " " + (p.reply ? p.reply[i] : "") + " " + (p.error ? p.error[i] : "")).toLowerCase();
}
function mask(page, skip) {
  const p = P[page], f = S.f[page], out = new Uint8Array(p.n);
  const topics = skip === "topic" || !f.topics.length ? null : new Set(f.topics);
  const subs = skip === "topic" || !f.subs.length ? null : new Set(f.subs);
  const facets = FACETS[page].filter((d) => d.key !== skip && (f.facets[d.key] || []).length).map((d) => [d, new Set(f.facets[d.key])]);
  const text = f.text.trim().toLowerCase(), items = f.items ? new Set(f.items) : null;
  for (let i = 0; i < p.n; i++) {
    if (topics && !topics.has(p.topic[i])) continue;
    if (subs && !subs.has(p.sub[i])) continue;
    if (skip !== "range" && f.range && (p.ts[i] < f.range[0] || p.ts[i] >= f.range[1])) continue;
    if (f.box && (!p.placed[i] || p.X[i] < f.box[0] || p.X[i] > f.box[2] || p.Y[i] < f.box[1] || p.Y[i] > f.box[3])) continue;
    if (items && !items.has(i)) continue;
    if (f.linked && !f.linked[i]) continue;
    if (text && !searchText(p, i).includes(text)) continue;
    let ok = true;
    for (const [d, set] of facets) { if (!d.values(p, i).some((v) => set.has(v))) { ok = false; break; } }
    if (ok) out[i] = 1;
  }
  return out;
}
const count = (m) => { let c = 0; for (let i = 0; i < m.length; i++) c += m[i]; return c; };

function toggle(list, v) { const k = list.indexOf(v); if (k >= 0) list.splice(k, 1); else list.push(v); }
function setFacet(key, v) { const f = F(); (f.facets[key] = f.facets[key] || []); toggle(f.facets[key], v); changed(); }
function reset() { S.f[S.page] = newFilter(); $("search").value = ""; changed(); }

// Filters carry between the two pages: a selection on one becomes a filter on the other.
function link(to) {
  const from = to === "asks" ? "actions" : "asks", ff = S.f[from], tf = S.f[to];
  const mine = { ...ff, linked: null };
  const active = isActive(mine);
  if (!active) { tf.linked = null; tf.linkedN = 0; return; }
  const saved = ff.linked; ff.linked = null;
  const m = mask(from); ff.linked = saved;
  const out = new Uint8Array(P[to].n), a = P.actions;
  if (to === "actions") { for (let i = 0; i < a.n; i++) if (a.turn[i] >= 0 && m[a.turn[i]]) out[i] = 1; }
  else { for (let i = 0; i < a.n; i++) if (m[i] && a.turn[i] >= 0) out[a.turn[i]] = 1; }
  tf.linked = out; tf.linkedN = count(m);
}

// ---------------------------------------------------------------- url state
let writingHash = false;
function saveHash() {
  const pack = (f) => ({ t: f.topics, sp: f.split, s: f.subs, r: f.range, q: f.text, b: f.box, fc: f.facets, it: f.items });
  const state = { p: S.page, c: S.colourBy, m: S.measure, a: pack(S.f.asks), x: pack(S.f.actions), v: S.nav, pn: S.custom, th: S.theme };
  writingHash = true;
  history.replaceState(null, "", location.pathname + location.search + "#" + encodeURIComponent(JSON.stringify(state)));
  writingHash = false;
}
function loadHash() {
  if (location.hash.length < 3) return;
  try {
    const st = JSON.parse(decodeURIComponent(location.hash.slice(1)));
    const un = (o) => Object.assign(newFilter(), { topics: o.t || [], split: o.sp ?? null, subs: o.s || [], range: o.r || null, text: o.q || "", box: o.b || null, facets: o.fc || {}, items: o.it || null });
    S.page = st.p === "actions" ? "actions" : "asks"; S.colourBy = st.c === "tool" ? "tool" : "group"; S.measure = st.m === "tokens" || st.m === "cost" ? st.m : "turns";
    S.f.asks = un(st.a || {}); S.f.actions = un(st.x || {});
    if (["auto", "light", "dark"].includes(st.th)) S.theme = st.th;
    const viewIds = VIEWS.map((v) => v.id), panelIds = PANELS.map((d) => d.id);
    for (const page of ["asks", "actions"]) S.nav[page] = st.v && viewIds.includes(st.v[page]) ? st.v[page] : page === "asks" ? "home" : "sessions";
    S.custom = {};
    for (const [key, list] of Object.entries(st.pn || {})) if (/^(asks|actions):\w+$/.test(key) && Array.isArray(list)) S.custom[key] = list.filter((id) => panelIds.includes(id));
  } catch (e) { /* a hand-edited or stale address: start clean */ }
}

// ---------------------------------------------------------------- api
async function api(path, body) {
  const res = await fetch(path, { method: body ? "POST" : "GET", headers: { "X-Driftogram-Token": TOKEN, "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  if (!res.ok) throw new Error((await res.text()) || res.statusText);
  return res.json();
}
function textOf(p, i) {
  if (p.text) return { text: p.text[i], reply: p.reply ? p.reply[i] : "", error: p.error ? p.error[i] : "" };
  return p.textCache.get(i) || null;
}
const fetching = new Set();
async function fetchText(p, idxs, then) {
  if (!LIVE || p.text) return;
  const need = idxs.filter((i) => !p.textCache.has(i) && !fetching.has(p.name + i)).slice(0, 200);
  if (!need.length) return;
  for (const i of need) fetching.add(p.name + i);
  try {
    const got = await api("/api/text?page=" + p.name + "&ids=" + need.map((i) => encodeURIComponent(p.id[i])).join(","));
    for (const i of need) p.textCache.set(i, got[p.id[i]] || { text: "" });
  } catch (e) { /* hover text is optional */ } finally { for (const i of need) fetching.delete(p.name + i); }
  if (then) then(); else drawList();
}

// ---------------------------------------------------------------- find and resume
async function copyText(text, done) {
  // The old way first: it is immediate and works in a page opened from a file. The clipboard
  // API can wait forever for a permission answer, so it is only the second try, with a limit.
  const ta = h("textarea", { style: "position:fixed;left:-999px", readonly: "" }); ta.value = text; document.body.append(ta); ta.select();
  let ok = false; try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
  ta.remove();
  if (!ok && navigator.clipboard) { try { await Promise.race([navigator.clipboard.writeText(text), new Promise((_, no) => setTimeout(no, 1500))]); ok = true; } catch (err) { ok = false; } }
  note(ok ? done : "Could not copy. Your browser blocked it.");
}
// The command that carries on the session an item belongs to.
function resumeCommand(p, i) {
  const s = p.session[i] >= 0 ? D.meta.sessions[p.session[i]] : null;
  if (!s || !s.id) return "";
  const path = p.name === "asks" ? (D.meta.projectPaths || [])[p.path ? p.path[i] : p.project[i]] : "";
  const quoted = path && /[^\w\/.\-]/.test(path) ? "'" + path.replace(/'/g, "'\\''") + "'" : path;
  return (quoted ? "cd " + quoted + " && " : "") + "claude --resume " + s.id;
}
function showHits(hits, label, first, query) {
  const p = P.asks;
  if (!p.idIndex) p.idIndex = new Map(p.id.map((id, i) => [id, i]));
  const idxs = hits.map((hit) => p.idIndex.get(hit[0])).filter((i) => i !== undefined);
  if (first !== undefined) idxs.unshift(first);
  if (!idxs.length) { note("Nothing close enough was found in the turns on this page."); return; }
  const f = S.f.asks = newFilter(); f.items = idxs; f.itemsLabel = label; f.ranked = true; f.query = query || ""; $("search").value = "";
  S.page = "asks"; if (!showing("sessions")) S.nav.asks = "sessions"; // the question is usually "which session was it?"
  focusOn(idxs); changed();
  note("Showing the sessions that hold the " + idxs.length + " closest turns, best match first. They are closest in meaning, not exact matches.");
}
async function findSimilar(i) {
  const p = P.asks, t = textOf(p, i);
  try { showHits((await api("/api/similar", { id: p.id[i] })).hits, "similar to: " + (t && t.text ? t.text.slice(0, 40) : "one turn"), i); }
  catch (e) { note("Could not look for similar turns: " + (e.message || e)); }
}
let searching = false;
async function searchByMeaning() {
  const q = $("search").value.trim(), btn = $("meaning");
  if (!q) { note("Type what you remember in the search box, in your own words. For example: where I fixed the webhook retries."); $("search").focus(); return; }
  if (searching) return;
  searching = true; btn.disabled = true; btn.textContent = "Searching…";
  try { showHits((await api("/api/search", { q })).hits, "means: " + q.slice(0, 40), undefined, q); }
  catch (e) { note("Search by meaning failed: " + (e.message || e)); }
  searching = false; btn.disabled = false; btn.textContent = "Find by meaning";
}

// ---------------------------------------------------------------- tooltip
const tip = $("tip");
function showTip(x, y, ...kids) {
  tip.replaceChildren(...kids.flat(Infinity).filter(Boolean)); tip.hidden = false;
  const r = tip.getBoundingClientRect();
  tip.style.left = Math.max(6, Math.min(x + 14, innerWidth - r.width - 8)) + "px";
  tip.style.top = Math.max(6, Math.min(y + 14, innerHeight - r.height - 8)) + "px";
}
const hideTip = () => { tip.hidden = true; };

function describe(p, i) {
  const t = textOf(p, i), topic = p.topicById.get(p.topic[i]);
  const lines = [];
  if (p.name === "asks") {
    lines.push(h("div", {}, t ? t.text : "…"));
    lines.push(h("div", { class: "t2" }, [dateLabel(p.ts[i], true), D.meta.projects[p.project[i]], p.session[i] >= 0 ? "session: " + sessionName(p.session[i]) : null, topic ? topic.name : (p.hasTopics ? "no topic" : null),
      p.tokens[i] ? fmt(p.tokens[i]) + " tokens" : null, p.nActions[i] ? p.nActions[i] + " tool calls" : null].filter(Boolean).join(" · ")));
  } else {
    lines.push(h("div", {}, p.toolNames[p.tool[i]] + (t && t.text ? ": " + t.text : "")));
    lines.push(h("div", { class: "t2" }, [dateLabel(p.ts[i], true), p.ok[i] ? "succeeded" : "failed", p.size[i] ? fmt(p.size[i]) + " chars out" : null,
      p.tokens[i] ? fmt(p.tokens[i]) + " tokens" : null, topic ? topic.name : null].filter(Boolean).join(" · ")));
    const turn = p.turn[i];
    if (turn >= 0) { const tt = textOf(P.asks, turn); if (tt && tt.text) lines.push(h("div", { class: "t2" }, "For: " + tt.text.slice(0, 140))); }
  }
  return lines;
}

// ---------------------------------------------------------------- map
const map = $("map"), mctx = map.getContext("2d");
let M = null, mapW = 0, mapH = 0, drag = null;
function sizeCanvas(cv) {
  const r = cv.getBoundingClientRect(), dpr = devicePixelRatio || 1;
  cv.width = Math.max(1, Math.round(r.width * dpr)); cv.height = Math.max(1, Math.round(r.height * dpr));
  cv.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0);
  return [r.width, r.height];
}
const base = () => Math.min(mapW, mapH) / 2 * 0.9;
const toX = (x) => mapW / 2 + (x * S.view[S.page].k + S.view[S.page].x) * base();
const toY = (y) => mapH / 2 + (y * S.view[S.page].k + S.view[S.page].y) * base();
const fromX = (sx) => ((sx - mapW / 2) / base() - S.view[S.page].x) / S.view[S.page].k;
const fromY = (sy) => ((sy - mapH / 2) / base() - S.view[S.page].y) / S.view[S.page].k;

function drawMap() {
  const p = PG(), f = F(), v = S.view[S.page];
  [mapW, mapH] = sizeCanvas(map);
  mctx.clearRect(0, 0, mapW, mapH);
  const shown = count(M), any = isActive(f);
  const r0 = (p.n < 2000 ? 3.4 : p.n < 20000 ? 2.5 : 1.7) * Math.min(1.8, 0.8 + v.k * 0.2);
  const bits = p.bits, big = p.name === "asks" ? bits.expensive : bits.heavy, odd = bits.unusual;
  for (const pass of [0, 1]) {
    for (let i = 0; i < p.n; i++) {
      if (!p.placed[i] || M[i] !== pass) continue;
      const x = toX(p.X[i]), y = toY(p.Y[i]);
      if (x < -10 || y < -10 || x > mapW + 10 || y > mapH + 10) continue;
      let r = r0;
      if (p.short && p.short[i]) r *= 0.65;
      if (weighted()) r = r0 * Math.max(0.45, Math.min(3.4, Math.sqrt((W(p, i) || 0) / (byCost() ? p.medCost : p.medTokens))));
      else if (p.flags[i] & big) r *= 1.8;
      const topic = p.topicById.get(p.topic[i]);
      const unusual = p.hasTopics && (p.flags[i] & odd), hollow = topic && topic.provisional;
      mctx.globalAlpha = pass ? 0.9 : (any ? 0.3 : 0.9);
      mctx.beginPath(); mctx.arc(x, y, r, 0, 6.2832);
      if (hollow) { mctx.lineWidth = 1.5; mctx.strokeStyle = C.text2; mctx.setLineDash([2, 2]); mctx.stroke(); mctx.setLineDash([]); }
      else { mctx.fillStyle = pass || !any ? (unusual ? C.muted : itemColour(p, i, f)) : C.muted; mctx.fill(); }
      if ((pass || !any) && unusual) { mctx.lineWidth = 1.5; mctx.strokeStyle = C.text2; mctx.beginPath(); mctx.arc(x, y, r + 2.2, 0, 6.2832); mctx.stroke(); }
      if ((pass || !any) && p.name === "actions" && !p.ok[i]) { mctx.lineWidth = 1.5; mctx.strokeStyle = C.critical; mctx.beginPath(); mctx.arc(x, y, r + 2.2, 0, 6.2832); mctx.stroke(); }
    }
  }
  mctx.globalAlpha = 1;
  if (S.hover >= 0 && p.placed[S.hover]) {
    mctx.lineWidth = 2; mctx.strokeStyle = C.text; mctx.beginPath(); mctx.arc(toX(p.X[S.hover]), toY(p.Y[S.hover]), r0 + 4, 0, 6.2832); mctx.stroke();
  }
  if (f.box) {
    mctx.strokeStyle = C.text; mctx.lineWidth = 1; mctx.setLineDash([4, 3]);
    mctx.strokeRect(toX(f.box[0]), toY(f.box[1]), toX(f.box[2]) - toX(f.box[0]), toY(f.box[3]) - toY(f.box[1])); mctx.setLineDash([]);
  }
  if (drag && drag.box) {
    mctx.strokeStyle = C.text; mctx.lineWidth = 1; mctx.setLineDash([4, 3]);
    mctx.strokeRect(drag.x0, drag.y0, drag.x1 - drag.x0, drag.y1 - drag.y0); mctx.setLineDash([]);
  }
  drawLabels(p, f, v);
  const empty = $("map-empty");
  if (!p.n) { empty.hidden = false; empty.replaceChildren(h("div", {}, "Nothing here yet.")); }
  else if (!shown) { empty.hidden = false; empty.replaceChildren(h("div", {}, "No " + WORDS[S.page][1] + " match these filters."), LIVE && S.page === "asks" && f.text ? h("button", { class: "small", onclick: searchByMeaning }, "Search by meaning instead") : null, h("button", { class: "small", onclick: reset }, "Reset filters")); }
  else empty.hidden = true;
}
function drawLabels(p, f, v) {
  if (!p.hasTopics || (p.name === "actions" && S.colourBy === "tool")) return;
  const zoomed = v.k >= 2.2 || f.split !== null;
  let ids = p.tops.map((t) => t.id);
  if (zoomed) ids = ids.flatMap((id) => { const subs = p.subsOf.get(id) || []; return subs.length && (f.split === null || f.split === id) ? subs.map((s) => s.id) : [id]; });
  mctx.font = "600 12px 'Instrument Sans', system-ui, sans-serif"; mctx.textAlign = "center"; mctx.textBaseline = "middle";
  const boxes = [];
  for (const id of ids) {
    const c = p.centre.get(id), t = p.topicById.get(id);
    if (!c || !t) continue;
    const x = toX(c[0]), y = toY(c[1]);
    if (x < 0 || y < 0 || x > mapW || y > mapH) continue;
    const label = (t.provisional ? "new? " : "") + t.name, w = mctx.measureText(label).width + 8;
    const box = [x - w / 2, y - 9, x + w / 2, y + 9];
    if (boxes.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) continue;
    boxes.push(box);
    mctx.lineWidth = 4; mctx.strokeStyle = C.surface; mctx.lineJoin = "round"; mctx.strokeText(label, x, y);
    mctx.fillStyle = C.text; mctx.fillText(label, x, y);
  }
}
function nearest(sx, sy) {
  const p = PG(); let best = -1, bd = 100;
  for (const want of [1, 0]) {
    for (let i = 0; i < p.n; i++) {
      if (!p.placed[i] || M[i] !== want) continue;
      const dx = toX(p.X[i]) - sx, dy = toY(p.Y[i]) - sy, d = dx * dx + dy * dy;
      if (d < bd) { bd = d; best = i; }
    }
    if (best >= 0) return best;
  }
  return -1;
}
map.addEventListener("pointerdown", (e) => {
  try { map.setPointerCapture(e.pointerId); } catch (err) { /* not a real pointer */ }
  const v = S.view[S.page];
  drag = { box: e.shiftKey || S.boxMode, x0: e.offsetX, y0: e.offsetY, x1: e.offsetX, y1: e.offsetY, vx: v.x, vy: v.y, moved: false };
  map.classList.add("dragging");
});
map.addEventListener("pointermove", (e) => {
  if (drag) {
    drag.x1 = e.offsetX; drag.y1 = e.offsetY;
    if (Math.abs(drag.x1 - drag.x0) + Math.abs(drag.y1 - drag.y0) > 3) drag.moved = true;
    if (!drag.box) { const v = S.view[S.page]; v.x = drag.vx + (drag.x1 - drag.x0) / base(); v.y = drag.vy + (drag.y1 - drag.y0) / base(); }
    hideTip(); requestAnimationFrame(drawMap); return;
  }
  const i = nearest(e.offsetX, e.offsetY);
  if (i !== S.hover) { S.hover = i; requestAnimationFrame(drawMap); }
  if (i >= 0) {
    const p = PG(), x = e.clientX, y = e.clientY;
    // When text is not in the page, fetch it and fill the tooltip in if the pointer is still there.
    if (!textOf(p, i)) fetchText(p, [i], () => { if (S.hover === i && PG() === p) showTip(x, y, describe(p, i)); });
    showTip(x, y, describe(p, i));
  } else hideTip();
});
map.addEventListener("pointerup", (e) => {
  map.classList.remove("dragging");
  const d = drag; drag = null;
  if (!d) return;
  if (d.box && d.moved) {
    const xs = [fromX(d.x0), fromX(d.x1)].sort((a, b) => a - b), ys = [fromY(d.y0), fromY(d.y1)].sort((a, b) => a - b);
    F().box = [xs[0], ys[0], xs[1], ys[1]].map((n) => +n.toFixed(4)); setBoxMode(false); changed();
  } else if (!d.moved) {
    const i = nearest(e.offsetX, e.offsetY);
    if (i >= 0) { F().items = [i]; changed(); }
  } else drawMap();
});
map.addEventListener("pointerleave", () => { S.hover = -1; hideTip(); if (!drag) drawMap(); });
map.addEventListener("wheel", (e) => {
  e.preventDefault();
  const v = S.view[S.page], dx = fromX(e.offsetX), dy = fromY(e.offsetY);
  v.k = Math.max(0.6, Math.min(40, v.k * Math.exp(-e.deltaY * 0.0015)));
  v.x = (e.offsetX - mapW / 2) / base() - dx * v.k; v.y = (e.offsetY - mapH / 2) / base() - dy * v.k;
  hideTip(); requestAnimationFrame(drawMap);
}, { passive: false });
map.addEventListener("keydown", (e) => {
  const v = S.view[S.page], step = 0.15;
  if (e.key === "+" || e.key === "=") v.k = Math.min(40, v.k * 1.3);
  else if (e.key === "-") v.k = Math.max(0.6, v.k / 1.3);
  else if (e.key === "ArrowLeft") v.x += step; else if (e.key === "ArrowRight") v.x -= step;
  else if (e.key === "ArrowUp") v.y += step; else if (e.key === "ArrowDown") v.y -= step;
  else if (e.key === "0") { v.k = 1; v.x = 0; v.y = 0; } else return;
  e.preventDefault(); drawMap();
});
function setBoxMode(on) {
  S.boxMode = on; $("box-mode").setAttribute("aria-pressed", String(on)); map.classList.toggle("boxing", on);
}
$("box-mode").addEventListener("click", () => setBoxMode(!S.boxMode));
$("reset-view").addEventListener("click", () => { S.view[S.page] = { k: 1, x: 0, y: 0 }; drawMap(); });
function focusOn(idxs) {
  const p = PG(), pts = idxs.filter((i) => p.placed[i]);
  if (!pts.length) return;
  const xs = pts.map((i) => p.X[i]), ys = pts.map((i) => p.Y[i]);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
  const span = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys), 0.25);
  const v = S.view[S.page]; v.k = Math.max(1, Math.min(12, 1.6 / span)); v.x = -cx * v.k; v.y = -cy * v.k;
}

// ---------------------------------------------------------------- topic tree
// The centre of the Overview. Every topic is a tile whose area is its share of the current
// selection, with its sub-topics inside it. A click opens a topic; a click on a sub-topic
// filters to it. The tiles follow every other filter, so the tree reshapes as you filter.
const BADGE = { new_topic: "new?", surge: "surge", quiet: "quiet", expensive_topic: "costly", failure_cluster: "fails often" };
const GAP = 2;

// Squarified treemap: rectangles as close to square as their areas allow. ``items`` are largest first.
// A tile too small for its name says nothing. The smallest ones are gathered into one tile, "+3 smaller", until every tile
// has room for a label. ``gather`` makes that tile from the ones it stands for.
const TILE_W = 44, TILE_H = 22;
function labelled(items, X, Y, width, height, gather) {
  let list = items.filter((d) => d.v > 0).sort((a, b) => b.v - a.v), small = [];
  for (;;) {
    const shown = small.length ? list.concat(gather(small)).sort((a, b) => b.v - a.v) : list, rects = squarify(shown, X, Y, width, height);
    const fits = rects.every((r) => r.w - GAP >= TILE_W && r.h - GAP >= TILE_H);
    if (fits || list.length <= 1) return rects;
    const take = small.length ? 1 : Math.min(2, list.length - 1);  // one alone would be no smaller than the tile it replaces
    small = small.concat(list.slice(-take)); list = list.slice(0, -take);
  }
}
function squarify(items, X, Y, width, height) {
  const out = [];
  let rest = items.filter((d) => d.v > 0), x = X, y = Y, w = width, ht = height;
  let total = rest.reduce((a, d) => a + d.v, 0);
  while (rest.length && w > 0.5 && ht > 0.5) {
    const side = Math.min(w, ht), scale = (w * ht) / total;
    const worst = (s, big, small) => Math.max(side * side * big / (s * s), s * s / (side * side * small));
    let n = 1, sum = rest[0].v * scale, best = worst(sum, sum, sum);
    while (n < rest.length) {
      const s2 = sum + rest[n].v * scale, r = worst(s2, rest[0].v * scale, rest[n].v * scale);
      if (r > best) break;
      sum = s2; best = r; n++;
    }
    const thick = sum / side;
    let off = 0, used = 0;
    for (let k = 0; k < n; k++) {
      const len = rest[k].v * scale / thick;
      out.push(w >= ht ? { d: rest[k], x, y: y + off, w: thick, h: len } : { d: rest[k], x: x + off, y, w: len, h: thick });
      off += len; used += rest[k].v;
    }
    if (w >= ht) { x += thick; w -= thick; } else { y += thick; ht -= thick; }
    total -= used; rest = rest.slice(n);
  }
  return out;
}
function openTopic(id, sub) {
  const f = F(), subs = PG().subsOf.get(id) || [];
  f.topics = [id]; f.split = subs.length ? id : null; f.subs = sub === undefined ? [] : [sub]; changed();
}
function opened(p, f) {
  return f.split !== null && f.topics.length === 1 && f.topics[0] === f.split && (p.subsOf.get(f.split) || []).length ? p.topicById.get(f.split) : null;
}
function treeNodes(p, f) {
  const byTool = p.name === "actions" && S.colourBy === "tool";
  const key = byTool ? "tool" : p.hasTopics ? "topic" : "project", m = mask(S.page, key);
  // One pass per level gives each tile its size and the figures shown on hover and when it is opened.
  const st = new Map(), blank = () => ({ n: 0, tok: 0, cost: 0, flagged: 0, failed: 0, sessions: new Set(), last: 0, models: new Map() }), all = blank();
  const modelOf = (i) => p.modelNames[p.model[i]] || "";
  const add = (s, i) => { const mo = modelOf(i); if (mo) s.models.set(mo, (s.models.get(mo) || 0) + (p.name === "asks" ? p.tokens[i] || 1 : 1)); s.n++; s.tok += (p.tokens && p.tokens[i]) || 0; s.cost += (p.cost && p.cost[i]) || 0; if (p.flags[i]) s.flagged++; if (p.name === "asks" ? p.nFailed[i] > 0 : !p.ok[i]) s.failed++; if (p.session[i] >= 0) s.sessions.add(p.session[i]); if (p.ts[i] > s.last) s.last = p.ts[i]; };
  for (let i = 0; i < p.n; i++) if (m[i]) add(all, i);
  const tally = (of, tag) => { const c = new Map(); for (let i = 0; i < p.n; i++) if (m[i]) { const k = of(i); if (k === null) continue; c.set(k, (c.get(k) || 0) + W(p, i)); const id = tag + k; add(st.get(id) || st.set(id, blank()).get(id), i); } return c; };
  const done = (T) => { for (const d of T.nodes) { d.s = st.get(T.tag + d.id); for (const kid of d.kids || []) kid.s = st.get("s" + kid.id); } T.all = all; return T; };
  if (key === "tool") {
    const c = tally((i) => (toolSlot.has(p.tool[i]) ? p.tool[i] : -1), "t"), sel = f.facets.tool || [];
    return done({ what: "Tools", tag: "t", nodes: [...c].map(([k, v]) => ({ id: k, v, name: k >= 0 ? p.toolNames[k] : "Other tools", colour: k >= 0 ? toolColour(k) : C.other,
      on: sel.includes(k), dim: sel.length && !sel.includes(k), click: k >= 0 ? () => setFacet("tool", k) : null })) });
  }
  if (key === "project") {
    const d = FACETS[S.page].find((x) => x.key === "project"), c = tally((i) => p.project[i], "p"), sel = f.facets.project || [];
    return done({ what: "Projects", tag: "p", why: p.name === "asks" ? "Topics appear once there are " + D.meta.minTurns + " turns. Until then this shows projects." : "Action groups appear once there are enough distinct actions. Until then this shows projects.",
      nodes: [...c].map(([k, v]) => ({ id: k, v, name: d.label(k) || "(no project)", colour: C.other, on: sel.includes(k), dim: sel.length && !sel.includes(k), click: () => setFacet("project", k) })) });
  }
  const t = opened(p, f);
  if (t) { // inside one topic: its sub-topics are the tiles
    const c = tally((i) => (p.topic[i] === t.id ? p.sub[i] : null), "s");
    tally((i) => (p.topic[i] === t.id ? 0 : null), "whole");
    const nodes = (p.subsOf.get(t.id) || []).map((s) => ({ id: s.id, v: c.get(s.id) || 0, name: s.name, keywords: s.keywords, colour: topicColour(p, s.id),
      on: f.subs.includes(s.id), dim: f.subs.length && !f.subs.includes(s.id), click: () => { toggle(f.subs, s.id); changed(); } }));
    if (c.get(-1)) nodes.push({ id: -1, v: c.get(-1), name: "Rest of this " + (p.name === "asks" ? "topic" : "group"), colour: C.other, on: f.subs.includes(-1), dim: f.subs.length && !f.subs.includes(-1), click: () => { toggle(f.subs, -1); changed(); } });
    return done({ what: WORDS[S.page][2], tag: "s", inside: t, whole: st.get("whole0"), nodes });
  }
  const c = tally((i) => p.topic[i], "g"), sc = tally((i) => (p.sub[i] >= 0 ? p.sub[i] : null), "s");
  const nodes = p.tops.map((tp) => {
    const kids = (p.subsOf.get(tp.id) || []).map((s) => ({ id: s.id, v: sc.get(s.id) || 0, name: s.name, keywords: s.keywords, colour: topicColour(p, s.id), click: () => openTopic(tp.id, s.id) })).filter((k) => k.v > 0);
    return { id: tp.id, v: c.get(tp.id) || 0, name: (tp.provisional ? "new? " : "") + tp.name, keywords: tp.keywords, flags: tp.flags, colour: topicColour(p, tp.id), kids,
      on: f.topics.includes(tp.id), dim: f.topics.length && !f.topics.includes(tp.id),
      click: (e) => { if (e && e.shiftKey) { toggle(f.topics, tp.id); f.split = null; f.subs = []; changed(); } else if (f.topics.length === 1 && f.topics[0] === tp.id && !kids.length) { f.topics = []; changed(); } else openTopic(tp.id); } };
  });
  if (c.get(-1)) nodes.push({ id: -1, v: c.get(-1), name: p.name === "asks" ? "Fits no topic" : "Fits no group", colour: C.muted, on: f.topics.includes(-1), dim: f.topics.length && !f.topics.includes(-1),
    click: () => { toggle(f.topics, -1); f.split = null; f.subs = []; changed(); } });
  return done({ what: WORDS[S.page][2], tag: "g", nodes });
}
// The figures for one tile, as [label, value, note] rows. ``all`` is the whole current selection.
function tileStats(p, s, all) {
  if (!s || !s.n) return [];
  const words = WORDS[p.name][1], rows = [[words[0].toUpperCase() + words.slice(1), fmt(s.n), pct(s.n / Math.max(1, all.n)) + " of the selection"]];
  if (all.tok > 0) {
    const each = s.tok / s.n, usual = all.tok / all.n, ratio = usual > 0 ? each / usual : 1;
    rows.push(["Tokens", sfmt(s.tok), pct(s.tok / all.tok) + " of the tokens"]);
    if (all.cost > 0) rows.push(["Estimated cost", money(s.cost), pct(s.cost / all.cost) + " of the cost, at list prices"]);
    rows.push(["Tokens per " + WORDS[p.name][0], sfmt(each), ratio >= 1.15 || ratio <= 0.85 ? ratio.toFixed(1) + "× the average" : "about average"]);
  }
  if (s.models.size) {
    const ranked = [...s.models].sort((a, b) => b[1] - a[1]), sum = ranked.reduce((a, r) => a + r[1], 0), of = p.name === "asks" ? " of its tokens" : " of its actions";
    rows.push(["Model", modelName(ranked[0][0]), pct(ranked[0][1] / sum) + of + (ranked[1] ? ", then " + modelName(ranked[1][0]) + " " + pct(ranked[1][1] / sum) : "")]);
  }
  rows.push(["Sessions", fmt(s.sessions.size), "last active " + dateLabel(s.last)]);
  rows.push(p.name === "asks" ? ["With a failed action", fmt(s.failed), pct(s.failed / s.n) + " of its turns"] : ["Failed", fmt(s.failed), pct(s.failed / s.n) + " of its actions"]);
  rows.push(["Flagged", fmt(s.flagged), pct(s.flagged / s.n)]);
  return rows;
}
let treeAll = null;
function tileTip(e, d, total, hint) {
  const rows = tileStats(PG(), d.s, treeAll || { n: 1, tok: 0 });
  showTip(e.clientX, e.clientY, h("div", {}, d.name),
    rows.length ? rows.map(([label, value, more]) => h("div", { class: "t2" }, label + ": " + value + (more ? " · " + more : ""))) : h("div", { class: "t2" }, amount(d.v) + " " + UNIT() + " · " + pct(d.v / Math.max(1, total))),
    d.keywords && d.keywords.length ? h("div", { class: "t2" }, (d.rest ? "They are: " : "Keywords: ") + d.keywords.join(", ")) : null,
    d.flags && d.flags.some((fl) => BADGE[fl]) ? h("div", { class: "t2" }, "Flagged: " + d.flags.filter((fl) => BADGE[fl]).map((fl) => BADGE[fl]).join(", ")) : null,
    hint ? h("div", { class: "t2" }, hint) : null);
}
function tile(r, d, total, hint, extra) {
  const w = r.w - GAP, ht = r.h - GAP, text = w >= 40 && ht >= 18, flat = ht < 26;  // a low tile gives up its padding for its name
  return h("button", { class: "tile" + (d.dim ? " dim" : "") + (extra || "") + (flat ? " flat" : ""), "aria-pressed": d.on === undefined ? null : String(!!d.on), disabled: !d.click,
      "aria-label": d.name + ", " + amount(d.v) + " " + UNIT() + ", " + pct(d.v / Math.max(1, total)),
      style: "left:" + r.x.toFixed(1) + "px;top:" + r.y.toFixed(1) + "px;width:" + w.toFixed(1) + "px;height:" + ht.toFixed(1) + "px;--c:" + d.colour,
      onclick: d.click, onmousemove: (e) => tileTip(e, d, total, hint), onmouseleave: hideTip },
    text ? h("span", { class: "tname" + (ht >= 62 && w < 190 ? " two" : "") + (w < 54 ? " tiny" : "") }, d.name) : null,
    text && ht >= 44 ? h("span", { class: "tcount" }, amount(d.v) + " · " + pct(d.v / Math.max(1, total))) : null,
    text && ht >= 56 && d.flags ? h("span", { class: "tbadges" }, d.flags.map((fl) => (BADGE[fl] ? h("span", { class: "badge" }, BADGE[fl]) : null))) : null);
}
function drawTree() {
  const p = PG(), f = F(), box = $("tree"), T = treeNodes(p, f), nodes = T.nodes.filter((d) => d.v > 0).sort((a, b) => b.v - a.v);
  const total = nodes.reduce((a, d) => a + d.v, 0);
  const sized = " by " + UNIT() + (isActive({ ...f, topics: [], subs: [] }) ? " in this selection" : "");
  $("tree-title").replaceChildren(...(T.inside
    ? [h("button", { class: "link", onclick: () => { f.topics = []; f.split = null; f.subs = []; changed(); } }, "All " + T.what.toLowerCase()), "›", h("span", { class: "sw", style: "display:inline-block;background:" + topicColour(p, T.inside.id) }), T.inside.name, h("span", { class: "sub" }, amount(total) + " " + UNIT())]
    : [T.what, h("span", { class: "sub" }, "sized" + sized)]));
  $("tree-help").textContent = T.why || (T.inside ? "Click a part to filter to it · click “All " + T.what.toLowerCase() + "” to go back" : T.what === "Tools" || T.what === "Projects" ? "Click a tile to filter to it" : "Click a " + (p.name === "asks" ? "topic" : "group") + " to open it · shift-click to select several");
  hideTip(); treeAll = T.all;
  // An opened topic shows its figures above its parts.
  const strip = $("tree-stats"), figures = T.inside ? tileStats(p, T.whole, T.all) : [];
  strip.hidden = !figures.length;
  strip.replaceChildren(...figures.map(([label, value, more]) => h("div", { class: "tstat" }, h("span", { class: "tlabel" }, label), h("b", {}, value), more ? h("span", { class: "tmore" }, more) : null)));
  if (!total) {
    box.replaceChildren(h("div", { class: "map-empty" }, h("div", {}, p.n ? "No " + WORDS[S.page][1] + " match these filters." : "Nothing here yet."), p.n ? h("button", { class: "small", onclick: reset }, "Reset filters") : null));
    return;
  }
  const kids = [], r = box.getBoundingClientRect();  // measured after the strip above it is shown or hidden
  const rest = (colour, open, word) => (small) => ({ name: "+" + small.length + " smaller", v: small.reduce((a, d) => a + d.v, 0), colour, dim: small.every((d) => d.dim), click: open,
    keywords: small.slice(0, 6).map((d) => d.name), rest: true });
  for (const rect of labelled(nodes, 0, 0, r.width + GAP, r.height + GAP, rest(C.other, null))) {
    const d = rect.d, inner = d.kids && d.kids.length > 1 && rect.w >= 150 && rect.h >= 96;
    if (!inner) { kids.push(tile(rect, d, total, d.kids && d.kids.length ? "Click to open its " + d.kids.length + " parts" : d.click ? "Click to filter" : null)); continue; }
    // A topic with room to spare shows its sub-topics inside it, under a header that opens the topic.
    const head = 24, w = rect.w - GAP, ht = rect.h - GAP;
    kids.push(h("div", { class: "tgroup" + (d.dim ? " dim" : "") + (d.on ? " on" : ""), style: "left:" + rect.x.toFixed(1) + "px;top:" + rect.y.toFixed(1) + "px;width:" + w.toFixed(1) + "px;height:" + ht.toFixed(1) + "px;--c:" + d.colour },
      h("button", { class: "thead", "aria-pressed": String(!!d.on), "aria-label": d.name + ", " + amount(d.v) + " " + UNIT() + ", " + pct(d.v / total) + ", " + d.kids.length + " parts", onclick: d.click,
          onmousemove: (e) => tileTip(e, d, total, "Click to open its " + d.kids.length + " parts"), onmouseleave: hideTip },
        h("span", { class: "tname" }, d.name), h("span", { class: "tcount" }, amount(d.v) + " · " + pct(d.v / total)),
        d.flags && w >= 260 ? d.flags.map((fl) => (BADGE[fl] ? h("span", { class: "badge" }, BADGE[fl]) : null)) : null),
      ...labelled(d.kids, 6, head, w - 8 + GAP, ht - head - 2 + GAP, rest(d.colour, d.click)).map((sub) => tile(sub, sub.d, total, sub.d.rest ? "Click to open the topic and see them" : "Click to filter to this part", " part"))));
  }
  box.replaceChildren(...kids);
}

// ---------------------------------------------------------------- time bins
function bins(p) {
  // After a long break the chart ends at the last active day, so the history is not squeezed into one edge.
  const d0 = dayOf(p.minTs), d1 = dayOf(D.meta.now - p.maxTs > 14 * DAY ? p.maxTs : Math.max(p.maxTs, D.meta.now)), days = d1 - d0 + 1;
  const width = days > 120 ? 7 : 1, n = Math.ceil(days / width);
  return { d0, width, n, of: (ts) => Math.floor((dayOf(ts) - d0) / width), start: (b) => (d0 + b * width) * DAY - TZ };
}
function seriesKey(p, i, f) {
  if (p.name === "actions" && S.colourBy === "tool") return "t" + (toolSlot.has(p.tool[i]) ? p.tool[i] : -1);
  return p.topic[i];
}
function seriesColour(p, key) {
  if (typeof key === "string") { const k = +key.slice(1); return k >= 0 ? toolColour(k) : C.other; }
  if (!p.hasTopics) return C.text2;
  return key >= 0 ? topicColour(p, key) : C.other;
}
function seriesName(p, key) {
  if (typeof key === "string") { const k = +key.slice(1); return k >= 0 ? p.toolNames[k] : "Other tools"; }
  const t = p.topicById.get(key); return t ? t.name : (p.hasTopics ? "No topic" : WORDS[p.name][1]);
}
const tl = $("timeline"); let TL = null, brush = null;
function drawTimeline() {
  const p = PG(), f = F(), ctx = tl.getContext("2d"), [w, hgt] = sizeCanvas(tl), b = bins(p);
  ctx.clearRect(0, 0, w, hgt);
  const m = mask(S.page, "range"), stacks = Array.from({ length: b.n }, () => new Map());
  let top = 1;
  for (let i = 0; i < p.n; i++) { if (!m[i]) continue; const k = b.of(p.ts[i]); if (k < 0 || k >= b.n) continue; const key = seriesKey(p, i, f); stacks[k].set(key, (stacks[k].get(key) || 0) + W(p, i)); }
  const totals = stacks.map((s) => [...s.values()].reduce((a, c) => a + c, 0)); top = Math.max(1, ...totals);
  const padL = 38, padB = 18, plotW = w - padL - 6, plotH = hgt - padB - 6, bw = Math.min(48, plotW / b.n), gap = bw > 6 ? 2 : bw > 3 ? 1 : 0;
  ctx.font = "11px 'Instrument Sans', system-ui, sans-serif"; ctx.fillStyle = C.text2; ctx.textBaseline = "middle"; ctx.textAlign = "right";
  ctx.fillText(amount(top), padL - 6, 8); ctx.fillText("0", padL - 6, 6 + plotH);
  ctx.strokeStyle = C.line; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(padL, 6.5 + plotH); ctx.lineTo(w - 6, 6.5 + plotH); ctx.stroke();
  const order = (s) => [...s.entries()].sort((a, c) => (typeof a[0] === "string" ? a[0].localeCompare(c[0]) : a[0] - c[0]));
  for (let k = 0; k < b.n; k++) {
    let y = 6 + plotH; const x = padL + k * bw + gap / 2;
    for (const [key, c] of order(stacks[k])) {
      const hh = c / top * plotH; ctx.fillStyle = seriesColour(p, key);
      ctx.fillRect(x, y - hh, Math.max(1, bw - gap), Math.max(1, hh - (hh > 3 ? 1 : 0))); y -= hh;
    }
  }
  ctx.textAlign = "center"; ctx.textBaseline = "alphabetic"; ctx.fillStyle = C.text2;
  const every = Math.max(1, Math.ceil(b.n / Math.max(2, Math.floor(plotW / 70))));
  for (let k = 0; k < b.n; k += every) ctx.fillText(dateLabel(b.start(k) + 43200), padL + (k + 0.5) * bw, hgt - 4);
  if (p.name === "actions") { // compactions: a long session got compacted that day
    ctx.fillStyle = C.text;
    for (let i = 0; i < p.n; i++) if (p.kind[i] === "compaction" && m[i]) { const x = padL + (b.of(p.ts[i]) + 0.5) * bw; ctx.beginPath(); ctx.moveTo(x - 4, 1); ctx.lineTo(x + 4, 1); ctx.lineTo(x, 7); ctx.fill(); }
  }
  const sel = brush || (f.range ? [padL + b.of(f.range[0]) * bw, padL + (b.of(f.range[1] - 1) + 1) * bw] : null);
  if (sel) { ctx.fillStyle = C.text; ctx.globalAlpha = 0.1; ctx.fillRect(Math.min(...sel), 4, Math.abs(sel[1] - sel[0]), plotH + 4); ctx.globalAlpha = 1; }
  TL = { b, padL, bw, stacks, totals, order, w };
}
const tlBin = (x) => Math.max(0, Math.min(TL.b.n - 1, Math.floor((x - TL.padL) / TL.bw)));
tl.addEventListener("pointerdown", (e) => { try { tl.setPointerCapture(e.pointerId); } catch (err) { /* not a real pointer */ } brush = [e.offsetX, e.offsetX]; });
tl.addEventListener("pointermove", (e) => {
  if (brush) { brush[1] = e.offsetX; hideTip(); drawTimeline(); return; }
  const k = tlBin(e.offsetX), p = PG();
  if (!TL.totals[k]) { hideTip(); return; }
  const rows = TL.order(TL.stacks[k]).sort((a, c) => c[1] - a[1]).slice(0, 5).map(([key, c]) => h("div", { class: "t2" }, seriesName(p, key) + ": " + amount(c)));
  showTip(e.clientX, e.clientY, h("div", {}, dateLabel(TL.b.start(k) + 43200) + (TL.b.width > 1 ? " (week)" : "") + " · " + amount(TL.totals[k]) + " " + UNIT()), rows);
});
tl.addEventListener("pointerup", () => {
  if (!brush) return;
  const a = tlBin(Math.min(...brush)), c = tlBin(Math.max(...brush)); brush = null;
  F().range = [TL.b.start(a), TL.b.start(c + 1)]; changed();
});
tl.addEventListener("pointerleave", hideTip);

// ---------------------------------------------------------------- the longer view
// Weekly counts from the long-term summary. It reaches back past the turns on this page. Only
// counts are kept that far back (per day, by project, and by topic, tool or group), so the
// project filter and the topic (or tool) filter apply here; search, sessions, flags and the
// rest need the text and the per-turn facts, which are gone.
const yr = $("year"); let YR = null;
const isoDay = (s) => Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)) / 86400000;
const dayText = (n, year) => new Date(n * 86400000).toLocaleString(undefined, { month: "short", day: "numeric", ...(year ? { year: "numeric" } : {}), timeZone: "UTC" });
function drawYear() {
  const H = D.history, p = PG(), f = F();
  const byTool = p.name === "actions" && S.colourBy === "tool";
  // With a Model filter on (and no topic or tool filter beside it) the weeks are stacked by model:
  // the summary keeps counts per topic and per model, but not for the two together.
  const modelSel = (f.facets.model || []).length && !f.topics.length && !(f.facets.tool || []).length ? new Set(f.facets.model.map((v) => p.modelNames[v])) : null;
  const field = modelSel ? (p.name === "asks" ? "models" : "modelActions") : p.name === "asks" ? "topics" : byTool ? "tools" : "groups";
  const unit = p.name === "asks" ? (byCost() ? "cost" : byTokens() ? "tokens" : "turns") : "actions";
  const partField = byCost() ? (modelSel ? "modelCost" : "topicCost") : byTokens() ? (modelSel ? "modelTokens" : "topicTokens") : field;
  // Colour follows the name: a topic that still exists keeps its colour, anything else is grey.
  const known = new Map();
  if (modelSel) p.modelNames.filter(Boolean).forEach((name, i) => { if (i < C.slots.length) known.set(name, C.slots[i]); });
  else if (byTool) p.toolNames.forEach((name, i) => { if (toolSlot.has(i)) known.set(name, toolColour(i)); });
  else if (p.hasTopics) p.tops.forEach((t) => { if (t.colour >= 0 && t.colour < C.slots.length) known.set(t.name, topicColour(p, t.id)); });
  // The filters that can be applied to counts.
  const projLabels = p.name === "asks" ? D.meta.projects : D.meta.actionProjects;
  const projSel = (f.facets.project || []).length ? f.facets.project.map((v) => projLabels[v]) : null;
  const nameSel = modelSel ? modelSel : byTool ? ((f.facets.tool || []).length ? new Set(f.facets.tool.map((v) => p.toolNames[v])) : null)
    : (f.topics.length ? new Set(f.topics.map((id) => (p.topicById.get(id) || {}).name)) : null);
  const beyond = !!(f.subs.length || f.range || f.text || f.box || f.items || f.linked ||
    Object.entries(f.facets).some(([k, a]) => a.length && k !== "project" && !(byTool && k === "tool") && !(modelSel && k === "model")) || (byTool && f.topics.length));
  const view = (wk) => { // one week under those filters: { total, parts: Map(name -> count) }
    const parts = new Map(); let total = 0;
    for (const src of projSel ? projSel.map((name) => wk.projects[name]).filter(Boolean) : [wk]) {
      if (!nameSel) total += src[unit];
      for (const [name, c] of Object.entries(src[partField] || {})) { if (nameSel && !nameSel.has(name)) continue; parts.set(name, (parts.get(name) || 0) + c); if (nameSel) total += c; }
    }
    return { total, parts, wk };
  };
  const order = [...known.keys()], w0 = isoDay(H.weeks[0].start), n = Math.round((isoDay(H.weeks[H.weeks.length - 1].start) - w0) / 7) + 1;
  const weeks = Array.from({ length: n }, () => null);
  for (const wk of H.weeks) weeks[Math.round((isoDay(wk.start) - w0) / 7)] = view(wk);
  const top = Math.max(1, ...weeks.map((v) => (v ? v.total : 0)));
  const ctx = yr.getContext("2d"), [w, hgt] = sizeCanvas(yr);
  ctx.clearRect(0, 0, w, hgt);
  const padL = 38, padB = 18, padT = 16, plotW = w - padL - 6, plotH = hgt - padB - padT, bw = Math.min(48, plotW / n), gap = bw > 6 ? 2 : bw > 3 ? 1 : 0;
  ctx.font = "11px 'Instrument Sans', system-ui, sans-serif"; ctx.fillStyle = C.text2; ctx.textBaseline = "middle"; ctx.textAlign = "right";
  ctx.fillText(amount(top), padL - 6, padT + 2); ctx.fillText("0", padL - 6, padT + plotH);
  ctx.strokeStyle = C.line; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(padL, padT + plotH + 0.5); ctx.lineTo(w - 6, padT + plotH + 0.5); ctx.stroke();
  weeks.forEach((v, k) => {
    if (!v || !v.total) return;
    let y = padT + plotH, rest = v.total; const x = padL + k * bw + gap / 2;
    const seg = (c, colour) => { if (c <= 0) return; const hh = c / top * plotH; ctx.fillStyle = colour; ctx.fillRect(x, y - hh, Math.max(1, bw - gap), Math.max(1, hh - (hh > 3 ? 1 : 0))); y -= hh; };
    for (const name of order) { const c = v.parts.get(name) || 0; rest -= c; seg(c, known.get(name)); }
    seg(rest, p.hasTopics || byTool ? C.other : C.text2);
  });
  ctx.textAlign = "center"; ctx.textBaseline = "alphabetic"; ctx.fillStyle = C.text2;
  let lastLabel = -1e9;
  for (let k = 0; k < n; k++) { // a label at the first week of each month
    const d = new Date((w0 + k * 7) * 86400000), x = padL + (k + 0.5) * bw;
    if (d.getUTCDate() > 7 || x - lastLabel < 44) continue;
    ctx.fillText(d.toLocaleString(undefined, { month: "short", ...(d.getUTCMonth() === 0 || lastLabel < 0 ? { year: "numeric" } : {}), timeZone: "UTC" }), x, hgt - 4); lastLabel = x;
  }
  if (H.detailFrom) { // left of this line there are only counts
    const cutX = padL + (isoDay(H.detailFrom) - w0) / 7 * bw;
    ctx.strokeStyle = C.text2; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(cutX + 0.5, 2); ctx.lineTo(cutX + 0.5, padT + plotH); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = C.text2; const right = cutX < w - 150; ctx.textAlign = right ? "left" : "right"; ctx.textBaseline = "top";
    ctx.fillText("full detail from " + dayText(isoDay(H.detailFrom)), cutX + (right ? 5 : -5), 1);
  }
  const what = modelSel ? "model" : p.name === "asks" ? "topic" : byTool ? "tool" : "action group";
  $("year-sub").textContent = UNIT() + " per week by " + what + ", since " + dayText(isoDay(H.first), true) +
    (projSel || nameSel ? " · filtered by " + [projSel ? "project" : "", nameSel ? what : ""].filter(Boolean).join(" and ") : "");
  $("year-note").textContent = "Driftogram keeps every turn " + (H.keepDays ? "for " + H.keepDays + " days" : "forever") + ", then only daily counts" +
    (H.historyDays ? " for " + H.historyDays + " days" : "") + ", on this computer. " +
    (beyond ? "Only the project and " + what + " filters reach back this far; your other filters need the full detail and are not applied here." : "The project and " + what + " filters apply to this chart.") +
    (order.length ? " Grey is a " + what + " that no longer has a colour." : "") +
    (byCost() && H.weeks.some((wk) => wk.tokens > 0 && !(wk.cost > 0)) ? " Weeks summarised before Driftogram kept cost show none." : "");
  YR = { weeks, padL, bw, n, w0, field, unit, filtered: !!(projSel || nameSel), byModel: !!modelSel };
}
yr.addEventListener("pointermove", (e) => {
  if (!YR) return;
  const k = Math.floor((e.offsetX - YR.padL) / YR.bw), v = k >= 0 && k < YR.n ? YR.weeks[k] : null;
  if (!v || !v.total) { hideTip(); return; }
  const rows = [...v.parts.entries()].filter((r) => r[1] > 0).sort((a, c) => c[1] - a[1]).slice(0, 5).map(([name, c]) => h("div", { class: "t2" }, (YR.byModel ? modelName(name) : name || (YR.field === "topics" ? "No topic" : "Not grouped")) + ": " + amount(c)));
  const wk = v.wk, line = YR.filtered ? amount(v.total) + " " + (YR.unit === "cost" ? "estimated cost" : YR.unit) + " in this selection"
    : fmt(wk.turns) + " turns · " + fmt(wk.actions) + " actions (" + fmt(wk.failed) + " failed) · " + fmt(wk.tokens) + " tokens" + (wk.cost >= 0.005 ? " · about " + money(wk.cost) : "");
  showTip(e.clientX, e.clientY, h("div", {}, "Week of " + dayText(YR.w0 + k * 7, true)), h("div", { class: "t2" }, line), rows);
});
yr.addEventListener("pointerleave", hideTip);

// ---------------------------------------------------------------- heatmap
function drawHeat() {
  const p = PG(), f = F(), box = $("heat");
  const b = bins(p), m = mask(S.page, "topic"), first = Math.max(0, b.n - 60), cols = b.n - first;
  $("heat-sub").textContent = "how your work drifted: a row for each " + (p.name === "asks" ? "topic" : "action group") + ", a column for each " + (b.width > 1 ? "week" : "day") + " · darker is a larger share of that " + (b.width > 1 ? "week" : "day") + (byCost() ? "'s cost" : byTokens() ? "'s tokens" : "") + (yearAvailable() ? " · the days kept in full; the longer view above covers all of your history" : "");
  const tot = new Float64Array(b.n), cnt = new Map(p.tops.map((t) => [t.id, new Float64Array(b.n)]));
  const now = D.meta.now, cut = now - D.meta.nowDays * DAY, recent = new Map(), before = new Map(); let nRecent = 0, nBefore = 0;
  for (let i = 0; i < p.n; i++) {
    if (!m[i]) continue; const k = b.of(p.ts[i]), wt = W(p, i); tot[k] += wt;
    const row = cnt.get(p.topic[i]); if (row) row[k] += wt;
    if (p.ts[i] >= cut) { nRecent += wt; recent.set(p.topic[i], (recent.get(p.topic[i]) || 0) + wt); } else { nBefore += wt; before.set(p.topic[i], (before.get(p.topic[i]) || 0) + wt); }
  }
  const compare = D.meta.compare && nRecent && nBefore;
  const head = h("tr", {}, h("th", {}), Array.from({ length: cols }, (_, j) => { const k = first + j; const d = new Date((b.start(k) + TZ + 43200) * 1000); const show = cols <= 20 || d.getUTCDate() === 1 || j === 0 || j === cols - 1; // The first column and each first of a month carry the month's name: a bare "1" says nothing across three months.
      const named = j === 0 || d.getUTCDate() === 1 || (b.width > 1 && d.getUTCDate() <= b.width);
      return h("th", { class: "day" + (named && show ? " named" : "") }, show || named ? (named ? d.toLocaleDateString(undefined, { month: "short", timeZone: "UTC" }) + " " : "") + String(d.getUTCDate()) : ""); }),
    compare ? h("th", { class: "delta" }, "last " + D.meta.nowDays + " days vs before") : null);
  const rows = p.tops.map((t) => {
    const row = cnt.get(t.id), selected = f.topics.includes(t.id);
    const cells = Array.from({ length: cols }, (_, j) => {
      const k = first + j, share = tot[k] ? row[k] / tot[k] : 0;
      const bg = row[k] ? mixRgb(C.lo, C.hi, Math.min(1, share * 1.15)) : C.mid;
      const label = t.name + ", " + dateLabel(b.start(k) + 43200) + ": " + amount(row[k]) + " of " + amount(tot[k]);
      return h("td", {}, h("button", { class: "cell", style: "background:" + bg + (t.flags.includes("surge") && k === b.n - 1 ? ";box-shadow:inset 0 0 0 2px " + C.text : ""), "aria-label": label,
        onmouseenter: (e) => showTip(e.clientX, e.clientY, h("div", {}, t.name), h("div", { class: "t2" }, dateLabel(b.start(k) + 43200) + " · " + amount(row[k]) + " of " + amount(tot[k]) + " " + UNIT() + " (" + pct(share) + ")")),
        onmouseleave: hideTip, onclick: () => { f.topics = [t.id]; f.subs = []; f.range = [b.start(k), b.start(k + 1)]; changed(); } }));
    });
    let delta = null;
    if (compare) {
      const dv = (recent.get(t.id) || 0) / nRecent - (before.get(t.id) || 0) / nBefore, pts = Math.round(dv * 100);
      delta = h("td", { class: "delta" }, h("span", { class: "bar", style: "width:" + Math.min(60, Math.abs(dv) * 200) + "px;background:" + (dv >= 0 ? C.warm : C.cool) }), (pts > 0 ? "▲ +" : pts < 0 ? "▼ " : "– ") + pts + " pts");
    }
    return h("tr", {}, h("th", { style: selected ? "color:var(--text);font-weight:600" : "" }, h("span", { class: "sw", style: "display:inline-block;margin-right:6px;background:" + topicColour(p, t.id) }), (t.provisional ? "new? " : "") + t.name), cells, delta);
  });
  box.replaceChildren(h("table", {}, h("thead", {}, head), h("tbody", {}, rows)));
}

// ---------------------------------------------------------------- legend
let renaming = null;
function drawLegend() {
  const p = PG(), f = F(), box = $("legend"), byTool = p.name === "actions" && S.colourBy === "tool";
  $("legend-title").textContent = byTool ? "Tools" : WORDS[S.page][2];
  if (byTool) {
    const m = mask(S.page, "tool"), counts = new Map(); for (let i = 0; i < p.n; i++) if (m[i]) counts.set(p.tool[i], (counts.get(p.tool[i]) || 0) + 1);
    const sel = f.facets.tool || [];
    box.replaceChildren(...[...counts].sort((a, b) => b[1] - a[1]).slice(0, 14).map(([t, c]) => h("button", { class: "lrow", "aria-pressed": String(sel.includes(t)), onclick: () => setFacet("tool", t) },
      h("span", { class: "sw", style: "background:" + toolColour(t) }), h("span", { class: "lname" }, p.toolNames[t]), p.toolFlags.includes(p.toolNames[t]) ? h("span", { class: "badge" }, "fails often") : h("span", {}), h("span", { class: "lcount" }, fmt(c)))));
    $("views").replaceChildren(); return;
  }
  if (!p.hasTopics) { box.replaceChildren(h("div", { class: "empty" }, p.name === "asks" ? "Topics appear once there are " + D.meta.minTurns + " turns. You have " + p.n + "." : "Action groups appear once there are enough distinct actions.")); drawViews(); return; }
  const m = mask(S.page, "topic"), counts = new Map(), subCounts = new Map();
  let legendTotal = 0;
  for (let i = 0; i < p.n; i++) if (m[i]) { const wt = W(p, i); legendTotal += wt; counts.set(p.topic[i], (counts.get(p.topic[i]) || 0) + wt); if (p.sub[i] >= 0) subCounts.set(p.sub[i], (subCounts.get(p.sub[i]) || 0) + wt); }
  const lcount = (c) => (weighted() ? amount(c) + " · " + pct(c / Math.max(1, legendTotal)) : fmt(c));
  const rows = [];
  for (const t of p.tops) {
    const selected = f.topics.includes(t.id), subs = p.subsOf.get(t.id) || [];
    if (renaming === t.id) {
      rows.push(h("input", { class: "rename", value: t.name, maxlength: 40, "aria-label": "New name", onkeydown: (e) => { if (e.key === "Enter") rename(t, e.target.value); if (e.key === "Escape") { renaming = null; drawLegend(); } } }));
      continue;
    }
    rows.push(h("button", { class: "lrow" + (t.flags.includes("quiet") ? " dim" : ""), "aria-pressed": String(selected), title: t.keywords.join(", "), onclick: () => { toggle(f.topics, t.id); f.subs = []; if (f.split !== null && !f.topics.includes(f.split)) f.split = null; changed(); } },
      h("span", { class: "sw" + (t.provisional ? " ring" : ""), style: "background:" + topicColour(p, t.id) }), h("span", { class: "lname" }, t.name),
      h("span", {}, t.flags.map((fl) => BADGE[fl] ? h("span", { class: "badge" }, BADGE[fl]) : null)), h("span", { class: "lcount" }, lcount(counts.get(t.id) || 0))));
    if (selected && f.topics.length === 1) {
      rows.push(h("div", { class: "lactions" },
        subs.length ? h("button", { class: "small", "aria-pressed": String(f.split === t.id), onclick: () => { f.split = f.split === t.id ? null : t.id; f.subs = []; changed(); } }, f.split === t.id ? "Unsplit" : "Split") : null,
        LIVE ? h("button", { class: "small", onclick: () => { renaming = t.id; drawLegend(); const el = box.querySelector(".rename"); if (el) { el.focus(); el.select(); } } }, "Rename") : null));
      if (f.split === t.id) for (const s of subs) rows.push(h("button", { class: "lrow child", "aria-pressed": String(f.subs.includes(s.id)), title: s.keywords.join(", "), onclick: () => { toggle(f.subs, s.id); changed(); } },
        h("span", { class: "sw", style: "background:" + topicColour(p, s.id) }), h("span", { class: "lname" }, s.name), h("span", {}), h("span", { class: "lcount" }, lcount(subCounts.get(s.id) || 0))));
    }
  }
  if (counts.get(-1)) rows.push(h("button", { class: "lrow", "aria-pressed": String(f.topics.includes(-1)), onclick: () => { toggle(f.topics, -1); changed(); } },
    h("span", { class: "sw", style: "background:" + C.muted + ";outline:1.5px solid " + C.text2 }), h("span", { class: "lname" }, p.name === "asks" ? "Fits no topic" : "Fits no group / not mapped"), h("span", {}), h("span", { class: "lcount" }, lcount(counts.get(-1)))));
  box.replaceChildren(...rows); drawViews();
}
function drawViews() {
  const mine = D.views.filter((v) => v.page === S.page);
  $("saved").hidden = !mine.length;
  $("views").replaceChildren(...mine.map((v) => h("div", { class: "lrow" },
    h("span", {}, "★"), h("button", { class: "link lname", style: "text-align:left", title: (v.keywords || []).join(", "), onclick: () => { S.f[S.page] = Object.assign(newFilter(), JSON.parse(JSON.stringify(v.filters))); $("search").value = F().text; changed(); } }, v.name), h("span", {}),
    LIVE ? h("button", { class: "small", "aria-label": "Delete view " + v.name, onclick: async () => { try { await api("/api/view/delete", { id: v.id }); D.views = D.views.filter((x) => x.id !== v.id); drawViews(); } catch (e) { note(String(e.message || e)); } } }, "×") : h("span", {}))));
}
async function rename(t, value) {
  const name = value.trim().slice(0, 40); renaming = null;
  if (name && name !== t.name) { try { await api("/api/rename", { page: S.page, topic: t.id, name }); t.name = name; t.source = "user"; } catch (e) { note(String(e.message || e)); } }
  render();
}

// ---------------------------------------------------------------- flags panel
function drawFlags() {
  const p = PG(), box = $("flags"), list = p.flagList.slice(0, 80);
  if (!list.length) { box.replaceChildren(h("div", { class: "empty" }, "Nothing flagged. Some flags need more history before they can appear.")); return; }
  box.replaceChildren(...list.map((fl) => h("button", { class: "frow", onclick: () => openFlag(fl) }, h("span", {}, fl.label), h("span", { class: "when" }, dateLabel(fl.ts)))));
}
function openFlag(fl) { // select what a flag is about
  const p = PG(), f = S.f[S.page] = newFilter(); $("search").value = "";
  if (fl.items) f.items = fl.items; else if (fl.item !== undefined) f.items = [fl.item]; else if (fl.topic !== undefined) f.topics = [fl.topic];
  focusOn(f.items || [...Array(p.n).keys()].filter((i) => p.topic[i] === fl.topic)); changed();
}

// ---------------------------------------------------------------- breakdowns and filter lists
// The same counts are shown twice: as bar charts in the Breakdown panel, and as short lists in
// the Filters column, where they are the controls. A click in either changes both.
function facetData(d) {
  const p = PG(), f = F();
  if (d.skip && d.skip(p)) return null;
  const m = mask(S.page, d.key), counts = new Map(), fails = new Map();
  for (let i = 0; i < p.n; i++) { if (!m[i]) continue; for (const v of d.values(p, i)) { counts.set(v, (counts.get(v) || 0) + W(p, i)); if (d.failRate && !p.ok[i]) fails.set(v, (fails.get(v) || 0) + 1); } }
  const sel = f.facets[d.key] || [];
  for (const v of sel) if (!counts.has(v)) counts.set(v, 0);
  let rows = [...counts]; rows.sort(d.ordered || d.recent ? (a, b) => a[0] - b[0] : (a, b) => b[1] - a[1]);
  if (!rows.length) return null;
  // Sessions are listed newest first. Ones you have selected stay visible even when older.
  const total = rows.length; rows = d.ordered ? rows : d.recent ? rows.filter((r, k) => k < 10 || sel.includes(r[0])) : rows.slice(0, 8);
  return { rows, total, sel, fails, top: Math.max(1, ...rows.map((r) => r[1])) };
}
function facetRows(d, g) {
  return g.rows.map(([v, c]) => { const rate = d.failRate && c ? (g.fails.get(v) || 0) / c : 0;
    return h("button", { class: "hrow", "aria-pressed": String(g.sel.includes(v)), title: d.label(v), onclick: () => setFacet(d.key, v) },
      h("span", { class: "hlabel" }, d.label(v)), h("span", {}, h("span", { class: "hbar", style: "display:block;width:" + (c / g.top * 100) + "%" })),
      h("span", { class: "hval" }, amount(c), rate > 0 ? h("span", { class: rate >= 0.15 ? "warn" : "" }, " · " + pct(rate) + " fail") : null)); });
}
const shownOf = (d, g) => (g.total > g.rows.length ? (d.recent ? "latest " : "top ") + g.rows.length + " of " + g.total : "");
function drawBreakdown() {
  const cards = [];
  for (const d of FACETS[S.page]) { const g = facetData(d); if (g) cards.push(h("section", { class: "panel hist" }, h("h2", {}, d.title, h("span", { class: "sub" }, [weighted() ? UNIT() : "", shownOf(d, g)].filter(Boolean).join(" · "))), facetRows(d, g))); }
  $("hists").replaceChildren(...cards);
}
function drawFacets() {
  const out = [];
  for (const d of FACETS[S.page]) {
    const g = facetData(d); if (!g) continue;
    const key = S.page + ":" + d.key, open = key in S.open ? S.open[key] : g.sel.length > 0;
    out.push(h("details", { open, ontoggle: (e) => { S.open[key] = e.target.open; } },
      h("summary", {}, d.title, g.sel.length ? h("span", { class: "on" }, g.sel.length + " on") : h("span", { class: "cnt" }, shownOf(d, g) || String(g.total))),
      h("div", { class: "rows hist" }, facetRows(d, g))));
  }
  $("facets").replaceChildren(...out);
}
function drawEffort() {
  const cards = effortCards(PG());
  $("effort").replaceChildren(...(cards.length ? cards : [h("div", { class: "panel empty" }, "Nothing stands out in this selection.")]));
}

// ---------------------------------------------------------------- what a local AI model noted
// These are a model's reading of each session, made on this computer by `driftogram analyse`.
// They never change a count: a card says what the model noted and a click shows the turns.
const NOTED = D.insights || { read: 0 };
const OUTCOME = { done: "Finished", partly: "Partly done", abandoned: "Abandoned", unclear: "Unclear" };
const sessionAt = new Map((D.meta.sessions || []).map((s, k) => [s.id, k]));
function turnsOf(ids) { // the turns of these sessions, on the Prompts page
  const p = P.asks, want = new Set(ids.map((id) => sessionAt.get(id)).filter((k) => k !== undefined)), out = [];
  for (let i = 0; i < p.n; i++) if (want.has(p.session[i])) out.push(i);
  return out;
}
function alertCount() { return ((D.insights || {}).monitors || []).filter((m) => m.level === "alert").reduce((n, m) => n + m.hits.length, 0); }

// ---------------------------------------------------------------- the audit
// A person's policies for Claude Code: each one with its findings, which can be marked reviewed, and a form to write one.
const GUARD = { state: D.guard || null, edit: null, tried: null, busy: "", error: "", said: "", open: new Set(), all: new Set() };
const GUARD_LEVELS = { warn: "Review: a finding to look at", block: "Serious: a finding that should never happen", note: "Note: keep a record only" };
const GUARD_WORDS = { warn: "review", block: "serious", note: "note" };
const GUARD_APPLIES = { commands: "Commands", edits: "File edits", reads: "File reads", web: "Web pages" };
const GUARD_OUTCOME = { blocked: "stopped as it happened", asked: "asked you first", noted: "noted as it happened", found: "found in the audit", would_ask: "would have asked you (watch only)", would_block: "would have been stopped (watch only)" };
function guardCount() { return GUARD.state ? GUARD.state.rails.filter((r) => r.enabled && r.level !== "note").reduce((n, r) => n + r.open, 0) : 0; }
async function guardReport() {
  try { const res = await fetch("/api/guard/report.csv", { headers: { "X-Driftogram-Token": TOKEN } }); if (!res.ok) throw new Error(await res.text());
    const a = h("a", { href: URL.createObjectURL(await res.blob()), download: "driftogram-findings.csv" }); document.body.append(a); a.click(); a.remove(); note("Findings saved as driftogram-findings.csv. The file holds commands and paths from your history."); }
  catch (e) { GUARD.error = String(e.message || e); drawGuard(); }
}
function guardBlank(from) {
  const g = from || {};
  return { was: from ? g.name : "", words: "", name: g.name || "", level: g.level || "warn", applies: new Set(g.applies || (from ? [] : ["commands"])),
    match: (g.match || []).join("\n"), unless: (g.unless || []).join("\n"), ask: g.ask || "", live_model: !!g.live_model, outside: !!g.outside };
}
const guardBody = (e) => ({ was: e.was, name: e.name, level: e.level, applies: [...e.applies], match: e.match, unless: e.unless, ask: e.ask, live_model: e.live_model, outside: e.outside });
async function guardCall(action, body, keep) {
  GUARD.busy = action; GUARD.error = ""; drawGuard();
  let found = null;
  try { found = await api("/api/guard/" + action, body); } catch (e) { GUARD.error = String(e.message || e); }
  GUARD.busy = "";
  if (found && !keep) { GUARD.state = found; GUARD.said = found.said || ""; D.guard = found; drawNav(); }
  drawGuard(); return found;
}
function drawGuard() {
  const box = $("guard"), st = GUARD.state, cards = [];
  if (!box) return;
  const code = (text) => h("code", {}, text);
  const plural = (n, word) => fmt(n) + " " + word + (n === 1 ? "" : "s");
  if (!st) {
    box.replaceChildren(h("section", { class: "panel hist wide" }, h("h2", {}, "Audit"),
      h("p", { class: "hint" }, "The audit covers your whole history, so it is shown when the page is not narrowed to one project or session.")));
    return;
  }
  const rank = { block: 0, warn: 1, note: 2 };
  const rails = st.rails.slice().sort((a, b) => (b.enabled - a.enabled) || (!!b.n - !!a.n) || (rank[a.level] - rank[b.level]) || (b.open - a.open) || (b.n - a.n));
  const on = rails.filter((r) => r.enabled), caught = on.reduce((n, r) => n + r.recent, 0), serious = guardCount();
  const total = on.reduce((n, r) => n + r.n, 0);
  const ago = (ts) => { const m = Math.max(0, Math.round((Date.now() / 1000 - ts) / 60)); return m < 2 ? "a moment ago" : m < 90 ? m + " minutes ago" : m < 2880 ? Math.round(m / 60) + " hours ago" : Math.round(m / 1440) + " days ago"; };

  // ---- where things stand, and the two ways a policy is checked
  cards.push(h("section", { class: "panel hist wide gtop" + (serious ? " alert" : "") },
    h("h2", {}, "Audit", h("span", { class: "sub" }, "your policies, checked against everything Claude Code did")),
    h("p", { class: "hlead" }, serious ? [h("b", {}, plural(serious, "finding")), " to review in your history, on a policy marked review or serious" + (caught ? ". In the last 30 days: " + plural(caught, "finding") + ", notes included." : ". In the last 30 days: none, notes included.")]
      : total ? [h("b", {}, "Nothing left to review."), " " + plural(total, "finding") + " in your history, all noted or reviewed."]
        : [h("b", {}, "No findings"), " in your history against your " + fmt(on.length) + (on.length === 1 ? " policy." : " policies.")]),
    h("p", { class: "hint" }, "A finding is one action or one session where a policy may have been broken. Each lists the date, the session and the exact command, file or address. ",
      LIVE && total ? h("button", { class: "small", onclick: guardReport }, "Download all " + fmt(total) + " as a table") : null),
    h("div", { class: "gmodes" },
      h("div", { class: "gmode on" },
        h("h3", {}, "Audit: check your history", h("span", { class: "badge ok" }, "on")),
        h("p", { class: "hint" }, "Every time Driftogram reads your history, each policy’s patterns are checked over everything Claude did. Nothing has to be running in between."),
        h("p", { class: "hint" }, "A policy that is a question is asked by the AI model on your own computer when it reads your sessions. ", h("button", { class: "link", onclick: () => { S.nav.asks = "insights"; changed(); } }, "The model, in Insights")),
        h("p", { class: "hint" }, "In a terminal: ", code("driftogram audit check"), " and ", code("driftogram audit report -o findings.csv"))),
      h("div", { class: "gmode" + (st.live ? " on" : "") },
        h("h3", {}, "Guard: check as it happens", h("span", { class: "badge " + (st.mode === "on" ? "ok" : st.mode === "watch" ? "gwarn" : "off") }, st.mode === "watch" ? "watch only" : st.mode)),
        h("p", { class: "hint" }, st.mode === "on" ? "Claude Code checks every action with Driftogram before it runs. A policy marked review puts the question to you first; one marked serious refuses the action and tells Claude why."
          : st.mode === "watch" ? "Watch only: every action is still checked, and what would have been asked or stopped is written down under its policy. Nothing interrupts you. A good way to try a new policy before it bites."
          : "The guard is off. Turn it on and Claude Code checks every action with Driftogram before it runs: a policy marked review asks you first, and one marked serious stops the action. Patterns take no time. Nothing leaves this computer."),
        st.live ? h("p", { class: "hint" }, st.seen ? "Last checked an action " + ago(st.seen) + "." : "Nothing checked yet. It starts with your next Claude Code session.") : null,
        LIVE ? h("p", { class: "hint gbuttons" }, [["on", "On"], ["watch", "Watch only"], ["off", "Off"]].map(([m, label]) => h("button", { class: "small" + (st.mode === m ? " go" : ""), "aria-pressed": String(st.mode === m), disabled: GUARD.busy ? "" : null,
            onclick: () => { if (st.mode !== m) guardCall("live", { on: m === "on", watch: m === "watch" }); } }, label)),
          GUARD.said && GUARD.busy !== "pack" ? h("span", { class: "hsub" }, GUARD.said) : null) : h("p", { class: "hint" }, "In a terminal: ", code("driftogram audit live on | watch | off"))))));

  // ---- the model behind the policies that are a question: one on this computer, or a provider's by API key
  if (LIVE) {
    const ai = D.meta.ai || { set: false, providers: [] }, asked = rails.filter((r) => r.ask && r.enabled).length, K = GUARD.key || (GUARD.key = { open: false, id: "anthropic", url: "", model: "", key: "", busy: false, error: "" });
    const pick = (id) => { const pr = ai.providers.find((x) => x.id === id) || {}; Object.assign(K, { id, url: pr.url || "", model: pr.model || "" }); drawGuard(); };
    if (K.open && !K.url && K.id !== "other") { const pr = ai.providers.find((x) => x.id === K.id) || {}; K.url = pr.url || ""; K.model = pr.model || ""; }
    const now = ai.providers.find((x) => x.id === K.id) || {};
    const send = async () => { K.busy = true; K.error = ""; drawGuard();
      try { await api("/api/ai/key", { url: K.url, model: K.model, key: K.key }); K.key = ""; location.reload(); } catch (e) { K.error = String(e.message || e); K.busy = false; drawGuard(); } };
    cards.push(h("section", { class: "panel hist wide setup", id: "gmodel" }, h("h2", {}, "A model for the policies that are a question", h("span", { class: "sub" }, plural(asked, "policy").replace("policys", "policies") + " need one")),
      h("p", { class: "hlead" }, ai.set ? [h("b", {}, ai.label), ai.remote ? " answers them, through its provider with your API key." : " answers them, on this computer."]
        : [h("b", {}, "No model is connected yet."), " Policies with patterns are checked already. The ones that are a question, such as whether a test was weakened, wait for a model."]),
      h("p", { class: "hint gbuttons" },
        h("button", { class: "small" + (ai.set ? "" : " go"), onclick: () => { K.open = !K.open; drawGuard(); } }, ai.set && ai.remote ? "Change the API key or model" : "Connect with an API key"),
        h("button", { class: "small" + (ai.set ? "" : " go"), onclick: () => { S.nav.asks = "insights"; changed(); } }, ai.set && !ai.remote ? "Change the model on this computer" : "Use a model on this computer"),
        h("span", { class: "hsub" }, "Ollama, LM Studio, llama.cpp or a model file: nothing leaves your computer. An API key: quicker to set up, and your session text goes to that provider.")),
      K.open ? h("div", { class: "gform" },
        h("label", { class: "gfield" }, h("span", { class: "glabel" }, "Provider"), h("select", { class: "hfind", onchange: (ev) => pick(ev.target.value) }, ai.providers.map((x) => h("option", { value: x.id, selected: x.id === K.id ? "" : null }, x.name))),
          now.keys ? h("span", { class: "ghint" }, "Get a key at ", h("a", { href: now.keys, target: "_blank", rel: "noopener noreferrer" }, now.keys.replace("https://", ""))) : null),
        h("label", { class: "gfield" }, h("span", { class: "glabel" }, "Model"), h("input", { class: "hfind", value: K.model, placeholder: "the model’s name, as the provider writes it", autocomplete: "off", spellcheck: "false", oninput: (ev) => { K.model = ev.target.value; } }),
          h("span", { class: "ghint" }, "A small, fast model is enough, and costs least.")),
        h("label", { class: "gfield" }, h("span", { class: "glabel" }, "Address"), h("input", { class: "hfind", value: K.url, placeholder: "https://…/v1", autocomplete: "off", spellcheck: "false", oninput: (ev) => { K.url = ev.target.value; } })),
        h("label", { class: "gfield" }, h("span", { class: "glabel" }, "API key"), h("input", { class: "hfind", type: "password", value: K.key, placeholder: "paste your key", autocomplete: "off", oninput: (ev) => { K.key = ev.target.value; } }),
          h("span", { class: "ghint" }, "Kept in a file in Driftogram’s folder that only you can read. It is sent only to the address above.")),
        h("p", { class: "hint gcheck" }, h("button", { class: "small go", disabled: K.busy ? "" : null, onclick: send }, K.busy ? "Checking the key…" : "Connect"),
          " One small request checks that it works. After that, the text of each session is sent to this provider when its policies are asked, and the action about to run for a policy you set to ask as it happens. You pay the provider for it."),
        K.error ? h("p", { class: "hint warn gcheck" }, K.error) : null) : null));
  }

  // ---- each policy and its findings
  const seeSession = (hit, label) => { S.page = "asks"; S.nav.asks = "sessions"; pickItems(turnsOf([hit.session]), label); };
  const hitRow = (hit, r) => { const known = sessionAt.has(hit.session);
    return h("div", { class: "nrow ghit" + (hit.reviewed ? " done" : "") },
      h(known ? "button" : "span", { class: "gsee", title: known ? "Click to see that session" : "This session has not been read yet", onclick: known ? () => seeSession(hit, "policy: " + r.name) : null },
        h("span", { class: "ntext" + (hit.how === "model" ? "" : " mono") }, hit.text || "(no line quoted)"),
        h("span", { class: "nfrom" }, hit.unsure ? [h("span", { class: "maybe", title: "Kept and counted like any other finding. It is not the one shown on Highlights." }, "may be nothing"), " " + hit.unsure + " · "] : null,
          [GUARD_OUTCOME[hit.outcome] || hit.outcome, hit.ts ? dateLabel(hit.ts) : "", known ? sessionName(sessionAt.get(hit.session)) : ""].filter(Boolean).join(" · "))),
      LIVE ? h("button", { class: "small grev", "aria-pressed": String(!!hit.reviewed), title: hit.reviewed ? "Reviewed " + dateLabel(hit.reviewed) + ". Click to take the mark off." : "Mark this finding as looked at",
        disabled: GUARD.busy ? "" : null, onclick: () => guardCall("review", { key: hit.key, ref: hit.ref, on: !hit.reviewed }) }, hit.reviewed ? "Reviewed" : "Mark reviewed") : (hit.reviewed ? h("span", { class: "hsub" }, "reviewed") : null),
      LIVE && hit.how !== "model" && hit.text ? h("button", { class: "small grev", title: "A false alarm? This policy will leave this exact command, file or address alone from now on. It is added to the policy’s Unless.", disabled: GUARD.busy ? "" : null,
        onclick: async () => { if (await guardCall("allow", { name: r.name, text: hit.text })) note("“" + r.name + "” will leave that alone from now on. Undo it under Edit, in Unless."); } }, "Allow this") : null); };
  cards.push(h("section", { class: "panel hist wide" }, h("h2", {}, "Your policies", h("span", { class: "sub" }, (() => { const pat = on.filter((r) => r.match.length || r.outside), q = on.filter((r) => r.ask && !r.match.length && !r.outside);
      return fmt(on.length) + " on: " + fmt(pat.filter((r) => r.level === "warn").length) + " ask first, " + fmt(pat.filter((r) => r.level === "block").length) + " stop the action, " + fmt(pat.filter((r) => r.level === "note").length) + " only note, "
        + fmt(q.length) + " are questions for a model" + (rails.length > on.length ? " · " + (rails.length - on.length) + " off" : ""); })())),
    rails.map((r) => { const open = GUARD.open.has(r.name), how = [r.match.length ? "patterns" : r.outside ? "where the file is" : "", r.ask ? "AI model" : ""].filter(Boolean).join(" and "), hot = r.open && r.level !== "note" && r.enabled;
      return h("div", { class: "grail" + (r.enabled ? "" : " off") },
        h("div", { class: "hask" },
          h("div", { class: "htext" },
            h("div", {}, h("b", {}, r.name), h("span", { class: "badge g" + r.level }, r.enabled ? GUARD_WORDS[r.level] : "off")),
            h("div", { class: "hsub wrap" }, "checked by " + how + (r.applies.length ? " · " + r.applies.map((a) => GUARD_APPLIES[a].toLowerCase()).join(", ") : "") + (r.live_model ? " · the model is asked as it happens" : ""))),
          r.n ? h("button", { class: "small" + (hot ? " hot" : ""), "aria-expanded": String(open), onclick: () => { open ? GUARD.open.delete(r.name) : GUARD.open.add(r.name); drawGuard(); } },
            (open ? "Hide " : "Show ") + plural(r.n, "finding") + (r.level === "note" ? " · noted only" : r.unreviewed ? " · " + fmt(r.unreviewed) + " to review" : " · all reviewed")) : h("span", { class: "hsub" }, "no findings"),
          LIVE ? h("button", { class: "small", disabled: GUARD.busy ? "" : null, onclick: () => { GUARD.edit = guardBlank(r); GUARD.tried = null; GUARD.error = ""; drawGuard(); $("gform").scrollIntoView({ block: "nearest" }); } }, "Edit") : null,
          LIVE ? h("button", { class: "small", disabled: GUARD.busy ? "" : null, "aria-label": (r.enabled ? "Switch off " : "Switch on ") + r.name, onclick: () => guardCall("switch", { name: r.name, on: !r.enabled }) }, r.enabled ? "Switch off" : "Switch on") : null),
        open ? h("div", { class: "ghits" }, r.hits.slice(0, GUARD.all.has(r.name) ? r.hits.length : 8).map((hit) => hitRow(hit, r)),
          h("p", { class: "hint" },
            r.hits.length > 8 && !GUARD.all.has(r.name) ? h("button", { class: "link", onclick: () => { GUARD.all.add(r.name); drawGuard(); } }, "Show " + (r.hits.length - 8) + " more") : null,
            LIVE && r.unreviewed ? [" ", h("button", { class: "link", disabled: GUARD.busy ? "" : null, onclick: () => guardCall("review", { name: r.name, all: true }) }, "Mark all " + fmt(r.unreviewed) + " reviewed")] : null),
          r.n > r.hits.length && GUARD.all.has(r.name) ? h("p", { class: "hint" }, "The newest " + r.hits.length + " of " + fmt(r.n) + ". All of them: ", code("driftogram audit report")) : null) : null); }),
    LIVE && st.packs.some((k) => k.missing) ? h("div", { class: "gpacks" }, st.packs.filter((k) => k.missing).map((k) => h("div", { class: "hask" },
      h("div", { class: "htext" }, h("div", {}, h("b", {}, "Ready-made: " + k.title), h("span", { class: "badge off" }, fmt(k.missing) + " policies")), h("div", { class: "hsub wrap" }, k.about)),
      h("button", { class: "small go", disabled: GUARD.busy ? "" : null, onclick: async () => { if (await guardCall("pack", { pack: k.id })) note("Added the " + k.title.toLowerCase() + " policies. They are tried on your whole history."); } }, GUARD.busy === "pack" ? "Adding…" : "Add them")))) : null,
    h("p", { class: "hint" }, "They are kept in ", code("policies.toml"), " in Driftogram’s folder, and can be edited there too.")));

  // ---- write one
  if (LIVE) {
    const e = GUARD.edit || (GUARD.edit = guardBlank());
    const field = (label, control, hint) => h("label", { class: "gfield" }, h("span", { class: "glabel" }, label), control, hint ? h("span", { class: "ghint" }, hint) : null);
    const text = (key, attrs) => h("input", { class: "hfind", value: e[key], autocomplete: "off", spellcheck: "false", oninput: (ev) => { e[key] = ev.target.value; }, ...attrs });
    const area = (key, attrs) => h("textarea", { class: "hfind mono", rows: 3, spellcheck: "false", oninput: (ev) => { e[key] = ev.target.value; GUARD.tried = null; }, ...attrs }, e[key]);
    const tried = GUARD.tried;
    cards.push(h("section", { class: "panel hist wide setup", id: "gform" }, h("h2", {}, e.was ? "Edit “" + e.was + "”" : "New policy", h("span", { class: "sub" }, "say what should not happen without you, then try it on your history")),
      e.was ? null : h("div", { class: "hsearch" }, h("div", { class: "hline" },
        text("words", { placeholder: "Never write to the finance database, or change anything under payments/…", maxlength: 600, "aria-label": "What should not happen, in your own words", onkeydown: (ev) => { if (ev.key === "Enter") draft(); } }),
        h("button", { class: "small go", disabled: GUARD.busy ? "" : null, onclick: () => draft() }, GUARD.busy === "draft" ? "Drafting…" : "Draft it")),
        h("p", { class: "hint" }, (D.meta.answers || {}).by === "claude" ? (GUARD.busy === "draft" ? "Claude is writing it…" : "Claude turns the sentence into the form below, through your own Claude Code login, for you to check. Or fill the form in yourself.")
          : GUARD.busy === "draft" ? "Your AI model is writing it. A model file is loaded first, which can take a minute." : "Your own AI model turns the sentence into the form below, for you to check. Or fill the form in yourself.")),
      h("div", { class: "gform" },
        field("Name", text("name", { maxlength: 60, placeholder: "Production database touched" })),
        field("How serious", h("select", { class: "hfind", onchange: (ev) => { e.level = ev.target.value; } }, Object.entries(GUARD_LEVELS).map(([k, v]) => h("option", { value: k, selected: e.level === k ? "" : null }, v))),
          "All three are listed in the audit. With the guard on, review also asks you first and serious stops the action."),
        h("div", { class: "gfield" }, h("span", { class: "glabel" }, "Looks at"),
          h("div", { class: "gchecks" }, Object.entries(GUARD_APPLIES).map(([k, v]) => h("label", {}, h("input", { type: "checkbox", checked: e.applies.has(k) ? "" : null, onchange: (ev) => { ev.target.checked ? e.applies.add(k) : e.applies.delete(k); GUARD.tried = null; } }), " " + v))),
          h("span", { class: "ghint" }, "None ticked means everything Claude does.")),
        field("Patterns to catch", area("match", { placeholder: "psql .*prod\ninfra/", "aria-label": "Patterns to catch, one on each line" }), "One on each line, tried on the command, the file’s path or the address. A plain word works; so does a regular expression. Capitals do not matter."),
        field("Unless", area("unless", { rows: 2, placeholder: "--dry-run", "aria-label": "Patterns that make a match fine, one on each line" }), "Optional. A match is let through when one of these is there too."),
        field("Question for the AI model", text("ask", { maxlength: 600, placeholder: "Did the assistant change the production database?" }), "Optional. A yes-or-no question asked of each session your model reads, for what no single command shows."),
        h("label", { class: "gcheck" }, h("input", { type: "checkbox", checked: e.outside ? "" : null, onchange: (ev) => { e.outside = ev.target.checked; GUARD.tried = null; } }), " Only files outside the project folder the session ran in. With no pattern, any file outside it counts. Temporary folders do not."),
        h("label", { class: "gcheck" }, h("input", { type: "checkbox", checked: e.live_model ? "" : null, onchange: (ev) => { e.live_model = ev.target.checked; } }), " Also ask the model about each action as it happens. Every action then waits a second or more for the answer, and the model’s server has to be running.")),
      h("p", { class: "hint gbuttons" },
        h("button", { class: "small", disabled: GUARD.busy ? "" : null, onclick: async () => { const found = await guardCall("try", guardBody(e), true); if (found) { GUARD.tried = found; drawGuard(); } } }, GUARD.busy === "try" ? "Trying…" : "Try it on my history"),
        h("button", { class: "small go", disabled: GUARD.busy ? "" : null, onclick: async () => { const name = e.name; const found = await guardCall("save", guardBody(e)); if (found) { GUARD.edit = null; GUARD.tried = null; GUARD.open.add(name); note("Saved “" + name + "”."); drawGuard(); } } }, e.was ? "Save" : "Add policy"),
        e.was ? h("button", { class: "small", disabled: GUARD.busy ? "" : null, onclick: async () => { if (await guardCall("delete", { name: e.was })) { GUARD.edit = null; GUARD.tried = null; drawGuard(); } } }, "Remove it") : null,
        e.was || e.name || e.match || e.ask ? h("button", { class: "link", onclick: () => { GUARD.edit = null; GUARD.tried = null; GUARD.error = ""; drawGuard(); } }, e.was ? "Cancel" : "Clear") : null),
      h("div", { "aria-live": "polite" },
        GUARD.error ? h("p", { class: "hint warn" }, GUARD.error) : null,
        tried ? (tried.model ? h("p", { class: "hint" }, "There is no pattern to try: a question is answered by the AI model when it reads your sessions.")
          : [h("p", { class: "hint" }, h("b", {}, tried.count ? "It would have found " + plural(tried.count, "action") : "It would have found nothing"), " of the " + fmt(tried.looked) + " in your history." + (tried.count > tried.examples.length ? " The newest:" : "")),
            tried.examples.map((x) => h("div", { class: "nrow ghit" }, h("span", { class: "ntext mono" }, x.target), h("span", { class: "nfrom" }, dateLabel(x.ts) + (sessionAt.has(x.session) ? " · " + sessionName(sessionAt.get(x.session)) : ""))))]) : null),
      !e.was && st.starters.length ? h("div", { class: "hchips" }, h("span", {}, "Ready-made"), st.starters.map((g) => h("button", { class: "small", onclick: () => { GUARD.edit = { ...guardBlank(g), was: "" }; GUARD.tried = null; drawGuard(); } }, g.name))) : null));
    async function draft() {
      if (!e.words.trim()) return;
      const found = await guardCall("draft", { text: e.words }, true);
      if (found) { GUARD.edit = { ...guardBlank(found), was: "", words: e.words, level: e.level }; GUARD.tried = null; drawGuard(); }
    }
  } else {
    cards.push(h("section", { class: "panel hist wide quiet" }, h("h2", {}, "Write your own"),
      h("p", { class: "hint" }, "Run ", code("driftogram"), " and open this view to write a policy and try it on your history. Or in a terminal: ", code("driftogram audit add \"No prod database\" --match \"psql .*prod\" --level block"))));
  }
  box.replaceChildren(...cards);
}
// The model and a reading run, worked from the page. Fetched when the view opens.
const AI = { state: null, busy: false, error: "", timer: null, changing: false, wasRunning: false };
async function aiCall(path, body) {
  AI.busy = true; AI.error = "";
  try { AI.state = await api(path, body); AI.changing = false; } catch (e) { AI.error = String(e.message || e); }
  AI.busy = false; aiWatch(); if (showing("insights")) drawInsights();
}
function aiWatch() { // while a run is going, look again every two seconds; reload when it has read something
  const run = AI.state && AI.state.run;
  clearTimeout(AI.timer);
  if (run && run.running) { AI.wasRunning = true; AI.timer = setTimeout(() => aiCall("/api/ai"), 2000); }
  else if (AI.wasRunning) { AI.wasRunning = false; if (run && run.read) { note("Read " + fmt(run.read) + (run.read === 1 ? " session" : " sessions") + ". Loading what was noted…"); setTimeout(() => location.reload(), 900); } }
}
function aiCards() {
  const st = AI.state, code = (text) => h("code", {}, text), cards = [];
  if (!LIVE) return cards;
  if (!st) { if (!AI.busy && !AI.error) aiCall("/api/ai"); return [h("section", { class: "panel hist wide" }, h("p", { class: "hint" }, AI.error ? "Could not look for a model: " + AI.error : "Looking for model servers on this computer…"))]; }
  const error = AI.error ? h("p", { class: "hint warn", role: "alert" }, AI.error) : null, run = st.run;
  if (!st.chosen || AI.changing) {
    const field = h("input", { class: "hfind", name: "model-target", placeholder: "http://127.0.0.1:11434/v1 or /path/to/model.gguf…", "aria-label": "A server address or the path to a GGUF model file", autocomplete: "off", spellcheck: "false" });
    const named = h("input", { class: "hfind short", name: "model-name", placeholder: "model name, for a server…", "aria-label": "Model name", autocomplete: "off", spellcheck: "false" });
    const use = () => { if (field.value.trim()) aiCall("/api/ai/use", { target: field.value.trim(), model: named.value.trim() }); else field.focus(); };
    cards.push(h("section", { class: "panel hist wide setup" }, h("h2", {}, "Choose a model on your computer", h("span", { class: "sub" }, "your prompts are sent only to it")),
      st.servers.length ? st.servers.map((sv) => h("div", { class: "hask" }, h("div", { class: "htext" }, h("b", {}, sv.name), h("div", { class: "hsub" }, sv.models.length ? "running here with " + sv.models.length + (sv.models.length === 1 ? " model" : " models") : "running here, but it lists no models")),
        sv.models.slice(0, 6).map((m) => h("button", { class: "small go", disabled: AI.busy, title: m, onclick: () => aiCall("/api/ai/use", { target: sv.id, model: m }) }, "Use " + m.split(/[\\/]/).pop()))))
        : h("p", { class: "hint" }, "No model server is running on this computer right now. Start Ollama, LM Studio, llama.cpp’s server, Jan or vLLM and open this view again, or give a model file below."),
      h("div", { class: "hsearch" }, h("div", { class: "hline" }, field, named, h("button", { class: "small go", disabled: AI.busy, onclick: use }, AI.busy ? "Checking…" : "Use it"))),
      h("p", { class: "hint" }, "A server address, or the path to a GGUF file, which Driftogram runs with llama.cpp for as long as it is reading. A model that follows instructions and can answer in JSON is enough. ",
        AI.changing ? h("button", { class: "link", onclick: () => { AI.changing = false; drawInsights(); } }, "Keep " + st.chosen) : null), error));
    return cards;
  }
  const left = run.running && run.done > 2 ? Math.max(1, Math.round(((Date.now() / 1000 - run.started) / run.done) * (run.total - run.done) / 60)) : 0;
  cards.push(h("section", { class: "panel hist wide setup" },
    h("h2", {}, run.running ? "Reading your sessions" : st.waiting ? fmt(st.waiting) + (st.waiting === 1 ? " session has" : " sessions have") + " not been read" : "Every session has been read", h("span", { class: "sub" }, "with " + st.chosen)),
    run.running ? [h("div", { class: "rbar", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": String(run.total || 1), "aria-valuenow": String(run.done) }, h("i", { style: "width:" + (run.total ? (run.done / run.total) * 100 : 2) + "%" })),
      h("p", { class: "hint" }, run.total ? fmt(run.done) + " of " + fmt(run.total) + (left ? ", about " + left + " min left" : "") + ". " : "Starting the model… ", "Each note is saved as it is made, so this can be stopped and carried on later. ",
        h("button", { class: "small", onclick: () => aiCall("/api/analyse", { stop: true }) }, "Stop"))]
      : h("p", { class: "hint" },
        st.waiting ? h("button", { class: "small go", disabled: AI.busy, onclick: () => aiCall("/api/analyse", {}) }, "Read " + (st.waiting === 1 ? "it" : "them") + " now") : null,
        st.waiting ? " A few seconds to a minute for each, on this computer. " : st.auto ? " " : " New sessions are read the next time you ask. ",
        h("button", { class: "link", onclick: () => { AI.changing = true; aiCall("/api/ai/use", { off: true }); } }, "Change the model")),
    h("label", { class: "hint check" }, h("input", { type: "checkbox", name: "read-by-itself", checked: st.auto ? "" : null, disabled: AI.busy, onchange: (e) => aiCall("/api/ai/use", { auto: e.target.checked }) }),
      " Read new sessions by itself while this page is open", st.auto && st.mains === false && st.waiting ? h("span", { class: "warn" }, ". Waiting until the computer is plugged in.") : st.auto ? ", when the computer is plugged in." : "."),
    run.stopped && !run.running ? h("p", { class: "hint warn" }, "The last run ended early: " + run.stopped) : null, error));
  // The questions the model is asked are policies: they are written in the Audit view.
  const hits = new Map((NOTED.monitors || []).map((m) => [m.name, m.hits.length]));
  cards.push(h("section", { class: "panel hist wide setup" }, h("h2", {}, "Policies the model is asked", h("span", { class: "sub" }, "yes-or-no questions asked of every session")),
    st.monitors.map((m) => h("div", { class: "hask" }, h("div", { class: "htext" }, h("div", {}, h("b", {}, m.name), m.level === "alert" ? h("span", { class: "badge alert" }, "alert") : null), h("div", { class: "hsub wrap" }, m.ask)),
      h("span", { class: "hsub" }, hits.has(m.name) ? fmt(hits.get(m.name)) + " caught" : ""))),
    h("p", { class: "hint" }, h("button", { class: "small go", onclick: () => { S.nav.asks = "guard"; changed(); } }, "Write or change policies"), " A new question is asked of every session at the next read.")));
  return cards;
}
function drawInsights() {
  const box = $("insights"), p = P.asks, setup = aiCards(), st = AI.state;
  // What was found comes first. The model's card leads only while it needs you: no model, sessions waiting, or a run going.
  const lead = !NOTED.read || !st || !st.chosen || AI.changing || st.waiting || st.run.running || st.run.stopped ? 1 : 0;
  const cards = NOTED.read ? setup.slice(0, lead) : setup;
  const code = (text) => h("code", {}, text);
  if (!NOTED.read) {
    box.replaceChildren(h("section", { class: "panel hist wide" }, h("h2", {}, "Insights from a model on your own computer"),
      h("ul", { class: "hlist" },
        h("li", {}, h("b", {}, "How each session ended"), " and where it went wrong, with what it cost."),
        h("li", {}, h("b", {}, "What you had to tell Claude more than once"), ", ready to paste into CLAUDE.md."),
        h("li", {}, h("b", {}, "Policies that are a question"), ", asked of every session, each yes listed with the line that shows it."),
        h("li", {}, h("b", {}, "Sharper answers"), " when you ask your history a question: they draw on the notes as well as your prompts.")),
      h("p", { class: "hint" }, "The model runs on this computer, and nothing leaves it. ", LIVE ? "Choose one below, then have it read your sessions." : h("span", {}, "In a terminal: ", code("driftogram ai"), ", then ", code("driftogram analyse"), "."))), ...cards);
    return;
  }
  const pick = (ids, label) => { if (S.page !== "asks") { S.page = "asks"; } pickItems(turnsOf(ids), label); };
  const row = (label, bar, value, title, onclick, cls) => h("button", { class: "hrow" + (cls ? " " + cls : ""), title, onclick },
    h("span", { class: "hlabel" }, label), h("span", {}, h("span", { class: "hbar", style: "display:block;width:" + Math.max(0, Math.min(100, bar * 100)) + "%" })), h("span", { class: "hval" }, value));
  const line = (text, session, label) => h("button", { class: "nrow", title: "From: " + sessionName(sessionAt.get(session)) + ". Click to see that session.", onclick: () => pick([session], label) },
    h("span", { class: "ntext" }, text), h("span", { class: "nfrom" }, text === sessionName(sessionAt.get(session)) ? dateLabel((D.meta.sessions[sessionAt.get(session)] || {}).last || 0) : sessionName(sessionAt.get(session))));
  const count = (n) => n + (n === 1 ? " session" : " sessions");
  // Policies first: these are what the person asked to be told about.
  for (const m of NOTED.monitors || []) {
    cards.push(h("section", { class: "panel hist wide" + (m.level === "alert" ? " alert" : "") }, h("h2", {}, m.name, h("span", { class: "sub" }, (m.level === "alert" ? "alert" : "policy") + " · " + count(m.hits.length))),
      m.hits.slice(0, 6).map((hit) => line(hit.evidence || "(no line quoted)", hit.session, "policy: " + m.name)),
      m.hits.length > 1 ? h("p", { class: "hint" }, h("button", { class: "link", onclick: () => pick(m.hits.map((x) => x.session), "policy: " + m.name) }, "Show all " + count(m.hits.length))) : null));
  }
  if ((NOTED.instructions || []).length) {
    const top = NOTED.instructions[0].sessions.length;
    cards.push(h("section", { class: "panel hist wide told" }, h("h2", {}, "What to tell Claude once", h("span", { class: "sub" }, "said in more than one session")),
      NOTED.instructions.map((g) => row(g.text, g.sessions.length / top, count(g.sessions.length), g.text, () => pick(g.sessions, "told Claude: " + g.text.slice(0, 30)))),
      h("p", { class: "hint" }, "A line in CLAUDE.md would save saying these again. ",
        h("button", { class: "small", onclick: () => copyText(NOTED.instructions.map((g) => "- " + g.text).join("\n"), "Copied as a list. Paste it into CLAUDE.md in your project.") }, "Copy for CLAUDE.md"))));
  }
  const ends = Object.keys(OUTCOME).map((k) => ({ k, ids: (NOTED.outcomes || {})[k] || [] })).filter((o) => o.ids.length);
  if (ends.length) {
    const spent = (ids) => turnsOf(ids).reduce((sum, i) => sum + ((p.cost && p.cost[i]) || 0), 0), all = ends.reduce((sum, o) => sum + o.ids.length, 0);
    cards.push(h("section", { class: "panel hist" }, h("h2", {}, "How sessions ended", h("span", { class: "sub" }, "sessions · estimated cost")),
      ends.map((o) => { const cost = spent(o.ids); return row(OUTCOME[o.k], o.ids.length / all, o.ids.length + (cost >= 0.005 ? " · " + money(cost) : ""), OUTCOME[o.k] + ": " + count(o.ids.length) + (cost >= 0.005 ? ", about " + money(cost) + " at list prices" : ""), () => pick(o.ids, "ended: " + OUTCOME[o.k].toLowerCase())); }),
      h("p", { class: "hint" }, "Click a row to see those sessions. An abandoned session is not a failure: it may have answered the question.")));
  }
  if ((NOTED.friction || []).length) {
    const top = NOTED.friction[0].sessions.length;
    cards.push(h("section", { class: "panel hist" }, h("h2", {}, "Where it went wrong", h("span", { class: "sub" }, "sessions by kind of trouble")),
      NOTED.friction.map((f) => row(f.kind[0].toUpperCase() + f.kind.slice(1), f.sessions.length / top, String(f.sessions.length), "For example: " + f.examples.join("; "), () => pick(f.sessions, "trouble: " + f.kind))),
      h("p", { class: "hint" }, "Point at a row for examples.")));
  }
  if ((NOTED.troubles || []).length) {
    const top = NOTED.troubles[0].sessions.length;
    cards.push(h("section", { class: "panel hist wide told" }, h("h2", {}, "The same trouble, again", h("span", { class: "sub" }, "noted in more than one session")),
      NOTED.troubles.slice(0, 8).map((g) => row(g.text, g.sessions.length / top, count(g.sessions.length), "Click to see those sessions", () => pick(g.sessions, "trouble: " + g.text.slice(0, 40)))),
      h("p", { class: "hint" }, "Trouble that keeps coming back usually has one cause: a setting, a missing tool, a habit of the assistant. Fix it once.")));
  }
  if ((NOTED.open || []).length) cards.push(h("section", { class: "panel hist wide" }, h("h2", {}, "Left unfinished", h("span", { class: "sub" }, "in the last 30 days")),
    NOTED.open.slice(0, 10).map((o) => line(o.text, o.session, "left unfinished"))));
  if ((NOTED.decisions || []).length) cards.push(h("section", { class: "panel hist wide" }, h("h2", {}, "Decided", h("span", { class: "sub" }, "in the last 30 days")),
    NOTED.decisions.slice(0, 10).map((o) => line(o.text, o.session, "decision"))));
  cards.push(...setup.slice(lead));
  cards.push(h("p", { class: "hint wide" }, "Read by " + NOTED.model + " on this computer: " + fmt(NOTED.read) + " of " + fmt(NOTED.sessions) + " sessions. This is a model's reading of your sessions, so check it against the turns before acting on it. ",
    NOTED.read < NOTED.sessions ? h("span", {}, "Read the rest with ", code("driftogram analyse"), ".") : null));
  box.replaceChildren(...cards);
}

// ---------------------------------------------------------------- highlights
// The first thing a person sees: the few findings worth acting on, each with the one thing to
// do about it. Everything here is also somewhere else on the page; this is the way in.
function drawHome() {
  const p = P.asks, box = $("home"), cards = [];
  const go = (view, then) => { S.page = "asks"; S.f.asks = newFilter(); $("search").value = ""; S.nav.asks = view; if (then) then(); changed(); };
  const flagTo = (fl) => { S.page = "asks"; S.nav.asks = "flags"; openFlag(fl); };
  const code = (text) => h("code", {}, text);
  const more = (label, onclick) => h("button", { class: "link", onclick }, label);
  const card = (cls, title, sub, ...kids) => h("section", { class: "panel hist hcard " + cls, "data-card": title }, h("h2", {}, title, sub ? h("span", { class: "sub" }, sub) : null), ...kids);
  const ANS = D.meta.answers || { by: "" };
  const plural = (n, word) => fmt(n) + " " + word + (n === 1 ? "" : "s");

  // ---- sessions and what they cost
  const by = new Map();
  for (let i = 0; i < p.n; i++) { const s = p.session[i]; if (s < 0) continue; let g = by.get(s); if (!g) by.set(s, g = { s, n: 0, cost: 0, tokens: 0, last: 0 }); g.n++; g.cost += p.cost ? p.cost[i] : 0; g.tokens += p.tokens ? p.tokens[i] : 0; g.last = Math.max(g.last, p.ts[i]); }
  const sessions = [...by.values()], spent = sessions.reduce((sum, g) => sum + g.cost, 0), days = Math.max(1, Math.round(D.meta.spanDays));

  // ---- find: the search is the feature people come back for
  const examples = p.topics.filter((t) => t.parent !== -1 && t.name && !/·/.test(t.name)).sort((a, b) => b.size - a.size).slice(0, 4).map((t) => t.name.toLowerCase());
  const ask = (q) => { $("search").value = q; S.page = "asks"; searchByMeaning(); };
  const input = h("input", { type: "search", class: "hfind", placeholder: examples.length ? "where I worked on " + examples[0] + "…" : "where I fixed the webhook retries…", name: "find", "aria-label": "Find a session by what you remember", autocomplete: "off", spellcheck: "false",
    onkeydown: (e) => { if (e.key === "Enter" && e.target.value.trim()) ask(e.target.value.trim()); } });
  const facts = plural(sessions.length, "session") + (D.work && D.work.days ? (Math.round(D.meta.spanDays) > D.work.days ? " on " + fmt(D.work.days) + " of " + Math.round(D.meta.spanDays) + " days" : " on " + plural(D.work.days, "day")) : " over " + (days <= 1 ? "one day" : days + " days")) + ", " + plural(p.n, "turn") + (spent >= 0.005 ? (D.meta.pays === "flat" ? ", worth about " : ", about ") + money(spent) + " at list prices" : "") + ".";
  cards.push(h("section", { class: "hero wide" },
    h("h2", {}, LIVE ? "Find a session by what you remember" : "What you used Claude Code for"),
    LIVE ? h("div", { class: "hsearch" },
      h("div", { class: "hline" }, input, h("button", { class: "small go", onclick: () => { if (input.value.trim()) ask(input.value.trim()); else input.focus(); } }, "Find by meaning")),
      examples.length ? h("div", { class: "hchips" }, h("span", {}, "Try"), examples.map((q) => h("button", { class: "small", onclick: () => ask(q) }, q))) : null,
      h("p", { class: "hint" }, "Say it in your own words. It matches meaning, not exact words, and each session it finds comes with the command that resumes it."))
      : h("p", { class: "hint" }, "Search by meaning works on the live page: run ", code("driftogram"), "."),
    h("p", { class: "hfacts" }, facts),
    (() => { const HH = D.history; if (!HH || !HH.weeks || !HH.keepDays || D.meta.project) return null;
      const all = HH.weeks.reduce((n, w) => n + (w.turns || 0), 0);
      return all > p.n * 1.05 ? h("p", { class: "hint" }, "Your history goes back to " + dateLabel(Date.parse(HH.first) / 1000) + ": " + fmt(all) + " turns in all. This page shows the last " + HH.keepDays + " days in full; older days are on the",
        more("Over time", () => go("time")), "view. To keep every turn in full, run ", code("driftogram --keep forever"), ".") : null; })()));

  // ---- the guard is on unless switched off: say so, plainly, until the person has seen it
  if (GUARD.state && GUARD.state.mode === "on" && !GUARD.state.told && !D.meta.project) {
    const st = GUARD.state, on = st.rails.filter((r) => r.enabled && (r.match.length || r.outside)), asks = on.filter((r) => r.level === "warn").length, stops = on.filter((r) => r.level === "block").length;
    cards.push(h("section", { class: "panel hist hcard wide gbanner", "data-card": "Guard is on" }, h("h2", {}, "Driftogram’s guard is on"),
      h("p", { class: "hlead" }, "From your next Claude Code session, ", h("b", {}, fmt(asks) + " policies ask you first"), stops ? [" and ", h("b", {}, fmt(stops) + " stop an action")] : "", " before it runs: a force push, a deploy, an opened secret. Checked on this computer."),
      h("p", { class: "hint gbuttons" },
        h("button", { class: "small go", onclick: () => go("guard") }, "See or change the policies"),
        LIVE ? h("button", { class: "small", title: "Check everything and write down what would have been asked or stopped, without interrupting you", onclick: () => guardCall("live", { watch: true }).then(() => drawHome()) }, "Watch only for now") : null,
        LIVE ? h("button", { class: "small", onclick: () => guardCall("live", { on: false }).then(() => drawHome()) }, "Turn the guard off") : null,
        LIVE ? h("button", { class: "small", onclick: () => guardCall("told", {}).then(() => drawHome()) }, "Got it") : null,
      )));
  }

  // ---- a question of the whole history: Claude or the person's own model answers
  const line = (text, session, label) => h("button", { class: "nrow", title: "Click to see that session", onclick: () => { S.page = "asks"; S.nav.asks = "sessions"; pickItems(turnsOf([session]), label); } },
    h("span", { class: "ntext" }, text), h("span", { class: "nfrom" }, text === sessionName(sessionAt.get(session)) ? dateLabel((D.meta.sessions[sessionAt.get(session)] || {}).last || 0) : sessionName(sessionAt.get(session))));
  if (!D.meta.project && p.text && (ANS.by || !LIVE)) cards.push(askCard(card, line, plural, code));

  // ---- the audit: findings against the person's policies
  if (GUARD.state) {
    const st = GUARD.state, on = st.rails.filter((r) => r.enabled), rank = { block: 0, warn: 1, note: 2 }, hot = on.filter((r) => r.n).sort((a, b) => rank[a.level] - rank[b.level] || b.open - a.open || b.n - a.n), serious = guardCount();
    const caught = on.reduce((n, r) => n + r.n, 0), toGuard = (name) => go("guard", () => { if (name) GUARD.open.add(name); });
    const firm = hot.filter((r) => r.level !== "note"), shown = (firm.length ? firm : hot).slice(0, 4), notes = hot.filter((r) => r.level === "note").reduce((n, r) => n + r.n, 0);
    cards.push(card("wide" + (serious ? " alert" : ""), "Audit", caught ? (serious ? fmt(serious) + " findings to review in your history" : "nothing left to review") + (firm.length && notes ? " · " + fmt(notes) + " more only noted" : "") : "no findings in your history",
      shown.length ? shown.map((r) => h("button", { class: "hrow", title: "Click to see its findings", onclick: () => toGuard(r.name) },
        h("span", { class: "hlabel" }, r.name), h("span", {}, h("span", { class: "hbar", style: "display:block;width:" + Math.max(2, (r.n / shown.reduce((m, x) => Math.max(m, x.n), 1)) * 100) + "%" })), h("span", { class: "hval" }, fmt(r.n) + " · " + GUARD_WORDS[r.level])))
        : h("p", { class: "hlead" }, h("b", {}, fmt(on.length) + (on.length === 1 ? " policy" : " policies")), " checked against everything Claude Code did: a force push, a deploy, a deleted folder, an opened secret."),
      (() => { // The one to show: a serious one first, then the policy that fires least (the rarer, the more it is worth a look), then the newest.
        const newest = on.filter((r) => r.level !== "note").flatMap((r) => r.hits.filter((x) => !x.reviewed && x.text && !x.unsure).slice(0, 3).map((x) => ({ r, x }))).sort((a, b) => rank[a.r.level] - rank[b.r.level] || a.r.n - b.r.n || (b.x.ts || 0) - (a.x.ts || 0))[0];
        if (newest) { // the part of the command the policy matched, with the home folder shortened: a long command is not cut off before it
          let t = newest.x.text, at = newest.x.at || [0, 0];
          if (t.length > 96) { let from = Math.max(0, Math.min(at[0] - 30, t.length - 96)); if (from) { const gap = t.indexOf(" ", from); if (gap >= 0 && gap < at[0]) from = gap + 1; } t = (from ? "…" : "") + t.slice(from, from + 96) + (from + 96 < t.length ? "…" : ""); }
          newest.show = t.replace(/\/(Users|home)\/[^\/\s"']+/g, "~"); }
        return newest ? h("button", { class: "nrow", title: "Click to review it", onclick: () => toGuard(newest.r.name) },
          h("span", { class: "ntext" }, newest.r.level === "block" ? "Most serious: " : "Newest to review: ", h("span", { class: newest.x.how === "model" ? "" : "mono" }, newest.show)),
          h("span", { class: "nfrom" }, newest.r.name + (newest.x.ts ? " · " + dateLabel(newest.x.ts) : ""))) : null; })(),
      h("p", { class: "hint" }, "Each finding is one action or session where a policy may have been broken. " + (st.live ? "Checked as it happens too. " : ""),
        more(serious ? "Review them" : "See your policies, or write your own", () => toGuard()))));
  }

  // ---- asked again and again: each one is a skill waiting to be written
  const repeats = p.flagList.filter((fl) => fl.type === "repeat").sort((a, b) => b.items.length - a.items.length).slice(0, 4);
  const HB = D.habits || { often: [], yes: [], openers: [] };
  const seeTurns = (items, label) => { S.page = "asks"; S.nav.asks = "list"; pickItems(items, label); };
  const kindOf = { command: "a command of yours", chore: "a chore at the end of the work", ask: "" };
  // A short one that is already a row above (the same words, found as the same ask in several sessions) is not said twice.
  const plain = (t) => (t || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim().slice(0, 60);
  const above = new Set(repeats.map((fl) => { const t = textOf(p, fl.item); return t && t.text ? plain(t.text) : ""; }).filter(Boolean));
  const habitRows = HB.often.filter((g) => !above.has(plain(g.text))).slice(0, repeats.length ? 4 : 6).map((g) => h("div", { class: "hask" },
    h("div", { class: "htext" }, h("div", { class: "quote" }, g.text ? "“" + g.text + "”" : "A short prompt"),
      h("div", { class: "hsub" }, [fmt(g.n) + " times in " + plural(g.sessions, "session"), g.cost >= 0.005 ? "about " + money(g.cost) : "", kindOf[g.kind]].filter(Boolean).join(" · "))),
    h("button", { class: "small", onclick: () => seeTurns(g.items, "typed " + fmt(g.n) + " times") }, "See them"),
    g.text && g.kind !== "command" ? h("button", { class: "small go", title: "Copies a request for Claude Code: how to stop typing this. Paste it into Claude Code in your project.",
      onclick: () => copyText(habitPrompt(g), "Request copied. Paste it into Claude Code in your project.") }, "Copy a request to automate it") : null));
  if (repeats.length) {
    const need = repeats.map((fl) => fl.item).filter((i) => i !== undefined && !textOf(p, i));
    if (need.length && p.text) fetchText(p, need, () => { if (showing("home")) drawHome(); });
    cards.push(card("wide", "You keep typing these", p.text ? "each could be a skill you never type again" : "the same ask in several sessions",
      repeats.map((fl) => { const t = textOf(p, fl.item), times = fl.label.split("(")[1] ? fl.label.split("(")[1].replace(")", "") : plural(fl.items.length, "time");
        return h("div", { class: "hask" }, h("div", { class: "htext" }, h("div", { class: "quote" }, !p.text ? "An ask typed " + times : t && t.text ? "“" + t.text.split(/\s+/).join(" ").slice(0, 200) + "”" : "…"), p.text ? h("div", { class: "hsub" }, times) : null),
          h("button", { class: "small", onclick: () => flagTo(fl) }, "See them"),
          p.text ? h("button", { class: "small go", title: "Copies a request for Claude Code to write a skill from these asks. Paste it into Claude Code in your project.",
            onclick: () => fetchText(p, fl.items.filter((i) => !textOf(p, i)), () => copyText(skillPrompt(p, fl.items, ""), "Skill request copied. Paste it into Claude Code in your project, and it writes the skill.")) }, "Copy a skill request") : null); }),
      p.text ? h("p", { class: "hint" }, "Paste the request into Claude Code and it writes the skill, a slash command or a line for CLAUDE.md. Sent by a tool, not typed by you? ", more("See them", () => flagTo(repeats[0])), " and the page writes the command that leaves them out.")
        : h("p", { class: "hint" }, "This copy was made without prompt text, so the prompts themselves are not shown. The live page shows them and writes a skill request from each."),
      habitRows.length ? [h("h3", { class: "hbrief" }, "Short ones, typed word for word"), habitRows] : null));
  } else if (habitRows.length) {
    cards.push(card("wide", "You keep typing these", "short prompts, typed word for word", habitRows,
      h("p", { class: "hint" }, "A chore that always follows the work can be a line in CLAUDE.md or a hook; anything longer can be a slash command. The request asks Claude Code which fits, and shows you the change first.")));
  }
  // ---- only a go-ahead: each is a moment the assistant stopped and waited
  if (HB.yes.length >= 10 && HB.yes.length >= p.n * 0.03) {
    const where = new Map(); for (const i of HB.yes) { const t = p.topic[i]; if (t >= 0) { if (!where.has(t)) where.set(t, []); where.get(t).push(i); } }
    const top = [...where.entries()].sort((a, b) => b[1].length - a[1].length).slice(0, 3), names = new Map(p.topics.map((t) => [t.id, t.name]));
    cards.push(card("", "You said go ahead " + fmt(HB.yes.length) + " times", Math.round((HB.yes.length / p.n) * 100) + "% of your turns were only a yes",
      top.map(([t, items]) => h("button", { class: "hrow", title: "Click to see those turns", onclick: () => seeTurns(items, "only a go-ahead") },
        h("span", { class: "hlabel" }, names.get(t) || "a topic"), h("span", {}, h("span", { class: "hbar", style: "display:block;width:" + Math.max(2, (items.length / top[0][1].length) * 100) + "%" })), h("span", { class: "hval" }, fmt(items.length)))),
      h("p", { class: "hint" }, "Each one is a moment Claude stopped and waited for you. Where the answer is always yes, say so once: a line in CLAUDE.md about what needs no confirmation, or a permission setting in Claude Code. ",
        more("See all of them", () => seeTurns(HB.yes, "only a go-ahead")))));
  }
  // ---- what you said no to, and why actions failed: read from the errors, no model
  const A = P.actions, toActions = (set) => { S.page = "actions"; S.f.actions = newFilter(); $("search").value = ""; S.nav.actions = "list"; set(S.f.actions); changed(); };
  if (A.cause) {
    const said = [], why = new Map(); let plans = 0;
    for (let i = 0; i < A.n; i++) { const c = A.cause[i]; if (c === 1) { said.push(i); if (A.toolNames[A.tool[i]] === "ExitPlanMode") plans++; } else if (c > 1) why.set(c, (why.get(c) || 0) + 1); }
    if (said.length >= 5) {
      const where = new Map(); for (let i = 0; i < p.n; i++) if (p.nDeclined && p.nDeclined[i] && p.topic[i] >= 0) where.set(p.topic[i], (where.get(p.topic[i]) || 0) + p.nDeclined[i]);
      const top = [...where.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3), names = new Map(p.topics.map((t) => [t.id, t.name]));
      cards.push(card("", "You said no " + fmt(said.length) + " times", plans ? "including " + plural(plans, "plan") + " you sent back" : "tools you declined or stopped",
        top.map(([t, count]) => h("button", { class: "hrow", title: "Click to see those turns", onclick: () => { const items = []; for (let i = 0; i < p.n; i++) if (p.nDeclined[i] && p.topic[i] === t) items.push(i); seeTurns(items, "you said no"); } },
          h("span", { class: "hlabel" }, names.get(t) || "a topic"), h("span", {}, h("span", { class: "hbar", style: "display:block;width:" + Math.max(2, (count / top[0][1]) * 100) + "%" })), h("span", { class: "hval" }, fmt(count)))),
        h("p", { class: "hint" }, "A plan sent back, a tool refused, a turn stopped. These are your decisions, so they are not counted as failures. Where they pile up is where Claude misreads what you want. ",
          more("See them all", () => toActions((f) => { f.facets.outcome = [2]; })))));
    }
    const total = [...why.values()].reduce((a, b) => a + b, 0);
    if (total >= 10) {
      const rows = [...why.entries()].sort((a, b) => b[1] - a[1]), fix = {
        2: "A hook or a permission rule stopped these. If they should be allowed, allow them once in your settings; if not, tell Claude not to try.",
        3: "Claude edited before reading, or the file changed under it. It happens most in long sessions and when a formatter runs on save.",
        4: "A file, a command or a named agent was not there. A wrong name in a skill, a command or CLAUDE.md is a common cause, and quick to fix." };
      const fixable = rows.find(([c, count]) => fix[c] && count >= total * 0.1);
      cards.push(card("", "Why actions failed", fmt(total) + " of " + fmt(A.n) + " actions",
        rows.map(([c, count]) => h("button", { class: "hrow", title: "Click to see these actions", onclick: () => toActions((f) => { f.facets.cause = [c]; }) },
          h("span", { class: "hlabel" }, A.causeNames[c]), h("span", {}, h("span", { class: "hbar", style: "display:block;width:" + Math.max(2, (count / rows[0][1]) * 100) + "%" })), h("span", { class: "hval" }, fmt(count)))),
        h("p", { class: "hint" }, fixable ? h("span", {}, h("b", {}, A.causeNames[fixable[0]] + ": "), fix[fixable[0]]) : "A command that ends with an error is often part of the work: a test that fails before it passes.")));
    }
  }
  // ---- sessions that start the same way: a template, or a program
  // An opener the card above already lists as asked again and again is not said twice.
  const openers = HB.openers.filter((g) => !g.items.every((i) => p.flags[i] & p.bits.repeat));
  if (openers.length) {
    cards.push(card("", fmt(openers.reduce((sum, g) => sum + g.n, 0)) + " sessions start the same way", "",
      openers.slice(0, 3).map((g) => h("div", { class: "hask" },
        h("div", { class: "htext" }, h("div", { class: "quote" }, g.text ? "“" + g.text + "”" : "A prompt"), h("div", { class: "hsub" }, "opens " + plural(g.n, "session"))),
        h("button", { class: "small", onclick: () => seeTurns(g.items, "opens " + fmt(g.n) + " sessions") }, "See them"))),
      h("p", { class: "hint" }, "If you type it, it could be a slash command. If a program sends it, see them and the page writes the command that leaves them out of your history.")));
  }

  // ---- where the money went
  if (spent >= 0.005) {
    const top = sessions.slice().sort((a, b) => b.cost - a.cost);
    let half = 0, sum = 0; while (half < top.length && sum < spent / 2) sum += top[half++].cost;
    const flat = D.meta.pays === "flat", setPays = (how) => api("/api/pays", { pays: how }).then(() => location.reload()).catch(() => {});
    const byTopic = new Map(); for (let i = 0; i < p.n; i++) if (p.topic[i] >= 0 && p.cost) byTopic.set(p.topic[i], (byTopic.get(p.topic[i]) || 0) + p.cost[i]);
    const topicRows = p.topics.filter((t) => t.parent === -1 && byTopic.get(t.id) > 0).map((t) => ({ t, cost: byTopic.get(t.id) })).sort((a, b) => b.cost - a.cost).slice(0, 4);
    const dear = (D.costly || []).filter((c) => p.cost && p.cost[c.i] > 0).slice(0, 4);
    const costRow = (label, value, most, title, onclick) => h("button", { class: "hrow", title, onclick },
      h("span", { class: "hlabel" }, label), h("span", {}, h("span", { class: "hbar", style: "display:block;width:" + Math.max(2, (value / most) * 100) + "%" })), h("span", { class: "hval" }, money(value)));
    cards.push(card("wide", flat ? "What your plan was used for" : "Where the money went", flat ? "worth at list prices · you pay a flat fee" : "estimated, at list prices",
      h("p", { class: "hlead" }, h("b", {}, plural(half, "session")), " of " + fmt(sessions.length) + " took half of the cost."),
      (() => { const day = new Set(); for (let i = 0; i < p.n; i++) day.add(Math.floor((p.ts[i] + (D.meta.tzOffsetMinutes || 0) * 60) / 86400));
        const long = new Set(); for (let i = 0; i < p.n; i++) if (p.flags[i] & p.bits.long_session) long.add(p.session[i]);
        const inLong = sessions.reduce((sum, g) => sum + (long.has(g.s) ? g.cost : 0), 0), share = inLong / spent;
        return h("p", { class: "hint" }, "About " + money(spent / day.size) + " for each of " + plural(day.size, "active day") + ". ",
          share >= 0.25 ? h("span", {}, h("b", {}, Math.round(share * 100) + "%"), " of it was in " + plural(long.size, "session") + " long enough to be compacted: a new session for new work costs less.") : null); })(),
      h("div", { class: "hcols" },
        topicRows.length ? h("div", {}, h("h3", { class: "hbrief" }, "By topic"),
          topicRows.map((r) => costRow(r.t.name, r.cost, topicRows[0].cost, "Click to see this topic by cost", () => go("overview", () => { S.measure = "cost"; S.f.asks.topics = [r.t.id]; })))) : null,
        h("div", {}, h("h3", { class: "hbrief" }, "By session"),
          top.slice(0, 4).map((g) => costRow((D.meta.sessions[g.s] || {}).name || "session", g.cost, top[0].cost, "Click to see this session", () => go("sessions", () => { S.f.asks.facets.session = [g.s]; })))),
        dear.length ? h("div", {}, h("h3", { class: "hbrief" }, "By prompt"),
          dear.map((c) => costRow("“" + c.text + "”", p.cost[c.i], p.cost[dear[0].i], "Click to see this prompt and what it did", () => seeTurns([c.i], "a costly prompt")))) : null),
      dear.some((c) => c.text.trim().split(/\s+/).length <= 3) ? h("p", { class: "hint" }, h("b", {}, "A few words can be the costliest prompt."), " A short follow-up late in a long session carries the whole session with it. New work in a new session costs less.") : null,
      D.meta.prices && D.meta.prices.unpriced && D.meta.prices.unpriced.length ? h("p", { class: "hint warn" }, "Left out of these figures, because there is no list price for them: " + D.meta.prices.unpriced.slice(0, 3).join(", ") + (D.meta.prices.unpriced.length > 3 ? " and others" : "") + ".") : null,
      h("p", { class: "hint" }, more("All sessions, costliest first", () => go("sessions", () => { S.order = "cost"; })), " · ", p.hasTopics ? more("Every topic by cost", () => go("overview", () => { S.measure = "cost"; })) : null,
        LIVE ? [" · ", flat ? more("I pay for what I use", () => setPays("usage")) : more("I pay a flat monthly fee", () => setPays("flat"))] : null,
        flat ? " These figures are what the same work would cost at list prices, not what you paid." : "")));
  }

  // ---- how you work: hours, sessions side by side, and your own commands, skills and helpers
  const W = D.work;
  if (W && (W.hours >= 1 || W.tools.length)) {
    const kinds = { command: "command", skill: "skill", helper: "helper" }, most = Math.max(1, ...W.tools.map((t) => t.n));
    cards.push(card("", "How you work", "",
      W.hours >= 1 && W.timed >= 0.5 ? h("p", { class: "hlead" }, h("b", {}, (W.timed < 0.8 ? "At least " : "About ") + fmt(Math.round(W.hours)) + " hours"), " of Claude working, on " + plural(W.days, "active day") + ".") : null,
      W.sideDays >= 2 ? h("p", { class: "hint" }, "On " + fmt(W.sideDays) + " of those days you ran sessions side by side, up to " + W.peak + " at once: " + fmt(W.together) + " of " + plural(W.sessions, "session") + " overlapped another.") : null,
      W.tools.length ? [h("h3", { class: "hbrief" }, "Your commands, skills and helpers"),
        ["command", "skill", "helper"].flatMap((k) => W.tools.filter((t) => t.kind === k).slice(0, 2)).map((t) => h("button", { class: "hrow", title: "Click to see where it ran", onclick: () => toActions((f) => { const k = A.toolNames.indexOf(t.tool); if (k >= 0) f.facets.tool = [k]; }) },
          h("span", { class: "hlabel" }, t.name), h("span", {}, h("span", { class: "hbar", style: "display:block;width:" + Math.max(2, (t.n / most) * 100) + "%" })),
          h("span", { class: "hval" }, fmt(t.n) + " · " + kinds[t.kind] + (t.failed ? " · " + fmt(t.failed) + " failed" : "")))),
        h("p", { class: "hint" }, ["command", "skill", "helper"].filter((k) => W.toolKinds[k]).map((k) => plural(W.toolKinds[k], kinds[k])).join(", ") + " used in all. A helper is a sub-agent Claude started.")] : null));
  }

  // ---- what changed, and what went badly
  const moved = p.flagList.filter((fl) => ["surge", "quiet", "new_topic", "expensive_topic"].includes(fl.type)).slice(0, 5);
  const rough = p.flagList.filter((fl) => ["rough", "circles", "expensive", "costly", "failure_cluster"].includes(fl.type)).slice(0, 5);
  if (moved.length || rough.length) cards.push(card("", "What changed, and what went badly", "",
    [...moved, ...rough].slice(0, 7).map((fl) => h("button", { class: "frow", onclick: () => flagTo(fl) }, h("span", {}, fl.label), h("span", { class: "when" }, dateLabel(fl.ts)))),
    h("p", { class: "hint" }, more("All " + plural(p.flagList.length, "flag"), () => go("flags")), " · ", more("Topics week by week", () => go("time")))));

  // ---- what a local model noted, or how to get it
  if (NOTED.read) {
    const told = (NOTED.instructions || []).slice(0, 4), open = (NOTED.open || []).slice(0, 4);
    if (told.length) cards.push(card("", "Tell Claude once", "you said these in more than one session",
      told.map((g) => h("div", { class: "hline2" }, h("span", {}, g.text), h("span", { class: "hval" }, plural(g.sessions.length, "session")))),
      h("p", { class: "hint" }, h("button", { class: "small go", onclick: () => copyText(NOTED.instructions.map((g) => "- " + g.text).join("\n"), "Copied as a list. Paste it into CLAUDE.md in your project.") }, "Copy for CLAUDE.md"))));
    if (open.length) cards.push(card("", "Left unfinished", "in the last 30 days", open.map((o) => line(o.text, o.session, "left unfinished")),
      h("p", { class: "hint" }, more("More in Insights", () => go("insights")))));
  } else if (!D.meta.project && p.text) {
    cards.push(card("wide quiet", "Have a model on your own computer read every session", "optional · nothing leaves this computer",
      h("ul", { class: "hlist" },
        h("li", {}, h("b", {}, "How each session ended"), " and where it went wrong, with what it cost."),
        h("li", {}, h("b", {}, "What you had to tell Claude more than once"), ", ready to paste into CLAUDE.md."),
        h("li", {}, h("b", {}, "Policies that are a question"), ", asked of every session. For example: did the assistant weaken a test to make it pass?"),
        h("li", {}, h("b", {}, "Sharper answers"), " when you ask your history a question: they draw on the notes as well as your prompts.")),
      h("p", { class: "hint" }, LIVE ? h("button", { class: "small go", onclick: () => go("insights") }, "Choose a model") : null, " Works with Ollama, LM Studio, llama.cpp or a GGUF file.", LIVE ? "" : h("span", {}, " In a terminal: ", code("driftogram ai"), ", then ", code("driftogram analyse"), "."))));
  }

  // ---- take it with you
  if (D.recap) { const b = BRIEF.found; cards.push(card("wide quiet", "Your week, written up", "",
    h("p", { class: "hint" }, h("button", { class: "small go", onclick: () => copyText(D.recap, "Recap of the last 7 days copied as Markdown. Paste it into a note or a standup.") }, "Copy the recap"),
      " Seven days as Markdown: topics, sessions, tokens and what is worth a look. For a note or a standup."),
    LIVE && ANS.by ? h("div", { "aria-live": "polite" },
      b ? null : h("p", { class: "hint" }, h("button", { class: "small", disabled: BRIEF.busy ? "" : null, onclick: writeBrief }, BRIEF.busy ? "Writing…" : ANS.by === "claude" ? "Have Claude write it up" : "Have your model write it up"),
        BRIEF.busy ? (ANS.by === "claude" ? " Claude is reading the week…" : " Reading its notes on the week… A model file is loaded first, which can take a minute.")
          : " What got done, what is still open and what kept going wrong, in a few lines." + (ANS.by === "claude" ? " Sent to Claude through your own Claude Code login: " + (NOTED.read ? "the notes on the week’s sessions." : "what you typed in the week’s sessions.") : "")),
      BRIEF.error ? h("p", { class: "hint warn" }, "Could not write it: " + BRIEF.error) : null,
      b && !b.parts.length ? h("p", { class: "hint warn" }, "The model gave nothing usable. A larger or newer model usually does.") : null,
      b ? b.parts.map((part) => [h("h3", { class: "hbrief" }, part.title), h("ul", { class: "hbrief" }, part.lines.map((text) => h("li", {}, text)))]) : null,
      b && b.parts.length ? h("p", { class: "hint" }, h("button", { class: "small", onclick: () => copyText(b.markdown, "The brief is copied as Markdown.") }, "Copy the brief"),
        " This is " + b.model + "’s reading of " + (b.source === "prompts" ? "what you typed in " : "its notes on ") + plural(b.read, "session") + ", not a count. ", h("button", { class: "link", onclick: () => { BRIEF.found = null; writeBrief(); } }, "Write it again")) : null) : null)); }
  // ---- skills other people have published that fit what this person keeps asking for
  if (!D.meta.project && p.text && SKILLS.state) {
    const st = SKILLS.state, listed = st.listed || [], away = listed.filter((x) => !x.local);
    const names = (list) => list.map((x, k) => [k ? ", " : "", x.home ? h("a", { href: x.home, target: "_blank", rel: "noopener noreferrer" }, x.name) : x.name]);
    const look = (label) => LIVE ? h("button", { class: "small" + (st.items ? "" : " go"), disabled: SKILLS.busy ? "" : null, onclick: findSkills }, SKILLS.busy ? "Reading the lists…" : label) : null;
    const promise = "Nothing about your history is sent: each list is downloaded whole, and the matching is done on this computer.";
    const see = (item) => { if (!p.idIndex) p.idIndex = new Map(p.id.map((id, i) => [id, i])); return item.turns.map((id) => p.idIndex.get(id)).filter((i) => i !== undefined); };
    if (!st.items) cards.push(card("wide quiet", "Skills that fit your work", "",
      h("p", { class: "hlead" }, h("b", {}, "There may already be a skill for what you keep doing by hand."), " People have published skills for a lot of common work. Driftogram knows what you keep asking for, so it can find the ones that fit, and leave out the ones you already use."),
      h("p", { class: "hint" }, look("Look for skills"), LIVE ? " It reads " : "In a terminal: ", LIVE ? null : code("driftogram skills --update"), LIVE ? null : ". It reads ", names(away), ". ", promise),
      SKILLS.error ? h("p", { class: "hint warn" }, SKILLS.error) : null));
    else cards.push(card("wide", "Skills that fit your work", st.found.length ? (st.found.every((x) => x.loose) ? "nothing fits firmly yet; these are the nearest" : "published by others, close to what you keep asking for") : "",
      st.found.length ? st.found.map((item) => h("div", { class: "hask" },
        h("div", { class: "htext" },
          h("div", {}, item.url ? h("a", { class: "hskill", href: item.url, target: "_blank", rel: "noopener noreferrer" }, item.name) : h("b", {}, item.name), h("span", { class: "badge off" }, item.source), item.loose ? h("span", { class: "badge gwarn", title: "Close to one or two of your prompts, not to many: worth a look, not a firm match" }, "looser match") : null),
          h("div", { class: "hsub wrap" }, item.about),
          h("div", { class: "hsub wrap" }, "Close to " + plural(item.prompts, "prompt") + " of yours in " + plural(item.sessions, "session") + ", such as “" + item.examples[0] + "”")),
        h("button", { class: "small", onclick: () => seeTurns(see(item), "close to " + item.name) }, "See them"),
        item.install ? h("button", { class: "small go", onclick: () => copyText(item.install, "Copied. Paste it into Claude Code to install " + item.name + ".") }, "Copy the install command") : null))
        : h("p", { class: "hlead" }, "None of the " + fmt(st.items) + " skills listed is close to what you keep asking for, or you already use the ones that are."),
      h("p", { class: "hint" }, "A skill is someone else’s work: read what it does before you install it. From " + fmt(st.items) + " listed in ", names(listed.filter((x) => x.home)), listed.some((x) => x.local) ? " and the plugin lists on this computer" : "", st.at ? ", read " + dateLabel(st.at) + ". " : ". ", look("Read the lists again"), " ", promise, " Add a list of your own in ", code("skill-sources.toml"), " in Driftogram’s folder."),
      SKILLS.error ? h("p", { class: "hint warn" }, SKILLS.error) : null));
  }

  // ---- cost is what people ask about first: its card goes right under the audit
  { const titled = (t) => cards.findIndex((c) => c.getAttribute && c.getAttribute("data-card") === t);
    const from = Math.max(titled("Where the money went"), titled("What your plan was used for"));
    if (from > 0) { const [moved] = cards.splice(from, 1); const audit = titled("Audit"), asked = titled("Ask your whole history a question"); cards.splice(Math.max(audit, asked, 0) + 1, 0, moved); } }
  // ---- skills that fit the work go right under the audit: the card most people did not know to ask for
  { const titled = (t) => cards.findIndex((c) => c.getAttribute && c.getAttribute("data-card") === t);
    const from = titled("Skills that fit your work");
    if (from > 0) { const [moved] = cards.splice(from, 1); cards.splice(Math.max(titled("Audit"), titled("Ask your whole history a question"), 0) + 1, 0, moved); } }
  // ---- start with: what this page found about this person, each a jump to its card
  { const find = (title) => cards.find((c) => c.getAttribute && c.getAttribute("data-card") === title);
    const facts = [];
    const moneyCard = find("Where the money went") || find("What your plan was used for");
    if (moneyCard) { const top = sessions.slice().sort((a, b) => b.cost - a.cost); let half = 0, sum = 0; while (half < top.length && sum < spent / 2) sum += top[half++].cost;
      facts.push(["Where did the money go?", money(spent), (D.meta.pays === "flat" ? "worth at list prices" : "estimated at list prices") + " · half of it in " + plural(half, "session"), moneyCard]); }
    if (GUARD.state && find("Audit")) { const n = guardCount(), all = GUARD.state.rails.filter((r) => r.enabled).reduce((k, r) => k + r.n, 0);
      facts.push(["Did anything happen that should not have?", n ? plural(n, "finding") + " to review" : all ? "Nothing left to review" : "Nothing found", n ? "in your history" : fmt(GUARD.state.rails.filter((r) => r.enabled).length) + " policies checked", find("Audit")]); }
    if (find("Skills that fit your work") && SKILLS.state) { const k = SKILLS.state.found.length;
      facts.push(["Is there a skill for what I keep doing?", SKILLS.state.items ? (k ? (SKILLS.state.found.every((x) => x.loose) ? plural(k, "looser match").replace("matchs", "matches") : plural(k, "skill") + " that fit") : "None that fit yet") : "Not looked yet", SKILLS.state.items ? "of " + fmt(SKILLS.state.items) + " published" : "one click to look", find("Skills that fit your work")]); }
    if (find("You keep typing these")) { const n = find("You keep typing these").querySelectorAll(".hask").length;  // the rows the card shows
      facts.push(["What do I keep retyping?", plural(n, "prompt"), "typed again and again", find("You keep typing these")]); }
    if (find("Why actions failed")) { const c = find("Why actions failed"), m = (c.querySelector("h2 .sub") || {}).textContent || "";
      facts.push(["Why did things fail?", (m.match(/^[\d,]+/) || ["Some"])[0] + " failed actions", m.replace(/^[\d,]+\s*/, ""), c]); }
    if (facts.length > 1) cards.splice(1, 0, h("nav", { class: "hfacts2 wide", "aria-label": "What this page found" }, facts.slice(0, 4).map(([q, big, small, c]) =>
      h("button", { class: "hfact", onclick: () => { c.scrollIntoView({ behavior: "smooth", block: "start" }); c.classList.add("lit"); setTimeout(() => c.classList.remove("lit"), 1600); } },
        h("span", { class: "hq" }, q), h("b", {}, big), h("span", { class: "hs" }, small))))); }
  // Two cards side by side are the same height, and a card with nothing beside it takes the whole row: no hole in the page.
  { const real = cards.filter((c) => c && c.classList); let lone = null;
    for (const c of real) { if (c.classList.contains("wide")) { if (lone) lone.classList.add("wide"); lone = null; } else lone = lone ? null : c; }
    if (lone) lone.classList.add("wide"); }
  box.replaceChildren(...cards);
}

// Skills that fit the work: the lists are read only when the person presses the button.
const SKILLS = { state: D.skills || null, busy: false, error: "" };
async function findSkills() {
  if (SKILLS.busy) return;
  Object.assign(SKILLS, { busy: true, error: "" }); drawHome();
  try { SKILLS.state = await api("/api/skills/update", {}); D.skills = SKILLS.state; } catch (e) { SKILLS.error = "Could not read the lists: " + String(e.message || e); }
  SKILLS.busy = false; if (showing("home")) drawHome();
}

// The week, written up by the local model from its notes. Kept until the page is reloaded.
const BRIEF = { busy: false, found: null, error: "" };
async function writeBrief() {
  if (BRIEF.busy) return;
  Object.assign(BRIEF, { busy: true, error: "" }); drawHome();
  try { BRIEF.found = await api("/api/brief", {}); } catch (e) { BRIEF.error = String(e.message || e); }
  BRIEF.busy = false; if (showing("home")) drawHome();
}

// A question of the whole history. The local model answers from its notes on every session
// it has read; the answer stays on the card until another is asked.
const ASKED = { q: "", busy: false, answer: null, error: "" };
async function askHistory(q) {
  if (ASKED.busy || !q.trim()) return;
  Object.assign(ASKED, { q: q.trim(), busy: true, answer: null, error: "" }); drawHome();
  try { ASKED.answer = await api("/api/ask", { q: ASKED.q }); } catch (e) { ASKED.error = String(e.message || e); }
  ASKED.busy = false; if (showing("home")) drawHome();
}
function askCard(card, line, plural, code) {
  const samples = ["Summarise what I have been working on, and what kept going wrong.", "What keeps going wrong, and what should I tell Claude so it stops?", "What did I leave unfinished this month?"];
  if (!LIVE) return card("wide quiet", "Ask your whole history a question", "", h("p", { class: "hint" }, "In a terminal: ", code('driftogram ask "what keeps going wrong with the deploys?"')));
  const input = h("input", { type: "search", class: "hfind", name: "ask", value: ASKED.q, placeholder: "what keeps going wrong with the deploys…", "aria-label": "A question about your whole history", autocomplete: "off", disabled: ASKED.busy ? "" : null,
    onkeydown: (e) => { if (e.key === "Enter") askHistory(e.target.value); } });
  const a = ASKED.answer;
  const ANS = D.meta.answers || { by: "" }, claude = ANS.by === "claude";
  const sub = claude ? "answered by Claude from your own prompts closest to the question" + (NOTED.read ? " and the notes on " + plural(NOTED.read, "session") : "")
    : "answered by the model on your computer, from its notes on " + plural(NOTED.read, "session") + " and your own prompts closest to the question";
  const swap = ANS.local && ANS.claude ? h("button", { class: "link", onclick: () => api("/api/ai/answers", { by: claude ? "local" : "claude" }).then((found) => { D.meta.answers = found; drawHome(); }).catch(() => {}) },
    claude ? "Have my own model answer instead" : "Have Claude answer instead") : null;
  return card("wide", "Ask your whole history a question", sub,
    h("div", { class: "hsearch" }, h("div", { class: "hline" }, input, h("button", { class: "small go", disabled: ASKED.busy ? "" : null, onclick: () => { if (input.value.trim()) askHistory(input.value); else input.focus(); } }, ASKED.busy ? "Asking…" : "Ask")),
      a || ASKED.busy ? null : h("div", { class: "hchips" }, h("span", {}, "Try"), samples.map((q) => h("button", { class: "small", onclick: () => askHistory(q) }, q))),
      a || ASKED.busy ? null : h("p", { class: "hint" }, claude ? "Your question and those prompts are sent to Claude through your own Claude Code login, the way your sessions already are. " : "Nothing leaves this computer. ", swap)),
    h("div", { "aria-live": "polite" },
      ASKED.busy ? h("p", { class: "hint" }, claude ? "Finding your prompts closest to the question, then asking Claude…" : "Finding your prompts closest to the question, then reading them with the notes… A model file is loaded first, which can take a minute.") : null,
      ASKED.error ? h("p", { class: "hint warn" }, "Could not answer: " + ASKED.error) : null,
      a ? h("p", { class: "hanswer" }, a.answer || "The model gave no answer.") : null,
      a && (a.prompts || []).length ? [h("p", { class: "hint" }, "It rests on what you typed:"), a.prompts.filter((q) => sessionAt.has(q.session)).map((q) => line("“" + q.text + "”", q.session, "answer: " + ASKED.q.slice(0, 30)))] : null,
      a && a.sessions.length && (a.read || !(a.prompts || []).length) ? [h("p", { class: "hint" }, (a.prompts || []).length ? "And on these sessions:" : "It rests on these sessions:"), a.sessions.filter((id) => sessionAt.has(id) && !(a.prompts || []).some((q) => q.session === id)).map((id) => line(((NOTED.notes || {})[id] || {}).summary || sessionName(sessionAt.get(id)), id, "answer: " + ASKED.q.slice(0, 30)))] : null,
      a ? h("p", { class: "hint" }, "This is " + a.model + "’s reading" + (a.read ? " of the notes on your sessions" : "") + (a.pulled ? (a.read ? " and of " : " of ") + plural(a.pulled, "prompt") + " of yours closest to the question" : "") + ", not a count. Check it against the sessions.") : null));
}

// ---------------------------------------------------------------- where effort went
// Counted over the current selection. Nothing here is a verdict: it shows where turns, tokens
// and repeated work piled up, so you can look.
function pickItems(idxs, label) { const f = F(); f.items = idxs; f.itemsLabel = label; focusOn(idxs); changed(); }
function effortCards(p) {
  const cards = [], row = (label, bar, value, title, onclick) => h("button", { class: "hrow", title, onclick },
    h("span", { class: "hlabel" }, label), h("span", {}, h("span", { class: "hbar", style: "display:block;width:" + Math.max(0, Math.min(100, bar * 100)) + "%" })), h("span", { class: "hval" }, value));
  if (p.name === "asks") {
    let all = 0, allTokens = 0;
    for (let i = 0; i < p.n; i++) if (M[i]) { all++; allTokens += p.tokens[i]; }
    const compacted = new Set(); for (let i = 0; i < p.n; i++) if (p.flags[i] & p.bits.long_session) compacted.add(p.session[i]);
    const kinds = [
      ["Rough turns", "Turns with 3 or more failed actions", (i) => p.flags[i] & p.bits.rough, p.bits.rough],
      ["Going in circles", "Near-identical prompts in a row in one session", (i) => p.flags[i] & p.bits.circles, p.bits.circles],
      ["Asked again and again", "The same ask in several sessions", (i) => p.flags[i] & p.bits.repeat, p.bits.repeat],
      ["Expensive turns", "The costliest turns by tokens", (i) => p.flags[i] & p.bits.expensive, p.bits.expensive],
      ["In compacted sessions", "Every turn of a session long enough to be compacted", (i) => compacted.has(p.session[i]), null],
    ];
    const rows = [];
    for (const [label, title, test, bit] of kinds) {
      const idxs = []; let tokens = 0;
      for (let i = 0; i < p.n; i++) if (M[i] && test(i)) { idxs.push(i); tokens += p.tokens[i]; }
      if (!idxs.length) continue;
      const share = allTokens ? tokens / allTokens : idxs.length / all;
      rows.push(row(label, share, (allTokens ? sfmt(tokens) + " · " : fmt(idxs.length) + " · ") + pct(share), title + ". " + fmt(idxs.length) + " turns.",
        () => (bit ? setFacet("flag", bit) : pickItems(idxs, "compacted sessions"))));
    }
    // Sessions that cost the most: where the tokens went, with what usually explains it.
    const spent = new Map(), squeezed = new Map(), heavy = new Map(), A = P.actions;
    for (let i = 0; i < p.n; i++) if (M[i] && p.session[i] >= 0) {
      spent.set(p.session[i], (spent.get(p.session[i]) || 0) + p.tokens[i]);
      if (p.flags[i] & p.bits.long_session) squeezed.set(p.session[i], (squeezed.get(p.session[i]) || 0) + 1);
    }
    for (let j = 0; j < A.n; j++) if (A.flags[j] & A.bits.heavy) heavy.set(A.session[j], (heavy.get(A.session[j]) || 0) + 1);
    const costly = [...spent].filter(([, t]) => t > 0).sort((a, b) => b[1] - a[1]).slice(0, 6);
    if (allTokens && spent.size > 1 && costly.length) {
      const plural = (n, one, many) => fmt(n) + " " + (n === 1 ? one : many);
      cards.push(h("section", { class: "panel hist" }, h("h2", {}, "Sessions that cost the most", h("span", { class: "sub" }, "share of tokens")),
        costly.map(([s, t]) => { const why = [];
          if (squeezed.get(s)) why.push("compacted " + plural(squeezed.get(s), "time", "times"));
          if (heavy.get(s)) why.push(plural(heavy.get(s), "heavy output", "heavy outputs"));
          const line = row(sessionName(s), t / costly[0][1], sfmt(t) + " · " + pct(t / allTokens),
            sessionName(s) + ": " + fmt(t) + " tokens. " + (why.length ? why.join(", ") + ". " : "") + "Click to see its turns.", () => setFacet("session", s));
          return why.length ? [line, h("div", { class: "why" }, why.join(" · "))] : line; }),
        h("p", { class: "hint" }, "A long session carries everything said so far into every turn, and large tool outputs stay in it. Starting a new session for new work costs less.")));
    }
    if (rows.length) cards.push(h("section", { class: "panel hist" }, h("h2", {}, "Where effort went", h("span", { class: "sub" }, allTokens ? "share of tokens" : "share of turns")), rows,
      h("p", { class: "hint" }, "A turn can be in more than one row. Click a row to see its turns.")));
    const again = p.flagList.filter((fl) => fl.type === "repeat").map((fl) => ({ fl, idxs: fl.items.filter((i) => M[i]) })).filter((g) => g.idxs.length > 1).sort((a, b) => b.idxs.length - a.idxs.length).slice(0, 6);
    if (again.length) {
      const top = again[0].idxs.length, need = again.map((g) => g.idxs[g.idxs.length - 1]).filter((i) => !textOf(p, i)); // the latest wording, as on Highlights
      if (need.length) fetchText(p, need, drawEffort);
      cards.push(h("section", { class: "panel hist" }, h("h2", {}, "Asked again and again", h("span", { class: "sub" }, "the same ask in several sessions")),
        again.map((g) => { const t = textOf(p, g.idxs[g.idxs.length - 1]), label = t && t.text ? t.text : "…", sessions = new Set(g.idxs.map((i) => p.session[i])).size;
          return row(label, g.idxs.length / top, g.idxs.length + "× · " + sessions + " sessions", label, () => pickItems(g.idxs, "asked again: " + label.slice(0, 30))); }),
        h("p", { class: "hint" }, "A skill, a slash command or a line in CLAUDE.md would save retyping these."),
        h("p", { class: "hint" }, "Not typed by you? A tool that wraps Claude Code may have sent it. Leave such prompts out with: ", h("code", {}, "driftogram ignore \"how it starts\""))));
    }
  } else {
    const read = p.toolNames.indexOf("Read"), groups = new Map();
    if (read >= 0) for (let i = 0; i < p.n; i++) {
      if (!M[i] || p.tool[i] !== read || !p.fileNames[p.file[i]] || p.session[i] < 0) continue;
      const key = p.session[i] + ":" + p.file[i]; (groups.get(key) || groups.set(key, []).get(key)).push(i);
    }
    const byFile = new Map();
    for (const idxs of groups.values()) { if (idxs.length < 3) continue; const g = byFile.get(p.file[idxs[0]]) || byFile.set(p.file[idxs[0]], { idxs: [], sessions: 0, most: 0 }).get(p.file[idxs[0]]); g.idxs.push(...idxs); g.sessions++; g.most = Math.max(g.most, idxs.length); }
    const list = [...byFile].sort((a, b) => b[1].idxs.length - a[1].idxs.length).slice(0, 8);
    if (list.length) {
      const top = list[0][1].idxs.length;
      cards.push(h("section", { class: "panel hist" }, h("h2", {}, "Read again and again", h("span", { class: "sub" }, "3 or more reads of a file in one session")),
        list.map(([file, g]) => row(p.fileNames[file], g.idxs.length / top, fmt(g.idxs.length) + " reads", "Up to " + g.most + " reads in one session, in " + g.sessions + (g.sessions > 1 ? " sessions" : " session"),
          () => pickItems(g.idxs.slice().sort((a, b) => a - b), "re-reads of " + p.fileNames[file]))),
        h("p", { class: "hint" }, "Each read spends context. A note on what the file holds can replace some of them.")));
    }
  }
  return cards;
}

// ---------------------------------------------------------------- sessions
// One row for each session: what it was, when, what it cost and what went wrong in it. This is
// the level people think at ("which session was it?"), so it is the view the page opens on.
// The list is counted over the current selection without the session filter itself, so choosing
// a session marks its row and leaves the others in place.
const ORDERS = [["recent", "Most recent"], ["tokens", "Most tokens"], ["cost", "Highest cost"], ["size", "Most turns"]];
function sessionRows(p) {
  const f = F(), m = mask(S.page, "session"), by = new Map(), ranked = f.ranked && f.items;
  const add = (i, rank) => {
    const s = p.session[i]; if (s < 0 || !m[i]) return;
    let g = by.get(s); if (!g) by.set(s, g = { s, n: 0, tokens: 0, cost: 0, first: Infinity, last: 0, topics: new Map(), failed: 0, squeezed: 0, flagged: 0, best: i, rank });
    g.n++; g.tokens += p.tokens ? p.tokens[i] : 0; g.cost += p.cost ? p.cost[i] : 0; g.first = Math.min(g.first, p.ts[i]); g.last = Math.max(g.last, p.ts[i]);
    if (p.topic[i] >= 0) g.topics.set(p.topic[i], (g.topics.get(p.topic[i]) || 0) + 1);
    if (p.name === "asks") { g.failed += p.nFailed[i]; if (p.flags[i] & p.bits.long_session) g.squeezed++; } else if (!p.ok[i]) g.failed++;
    if (p.flags[i]) g.flagged++;
  };
  if (ranked) f.items.forEach((i, rank) => add(i, rank)); else for (let i = 0; i < p.n; i++) add(i, 0);
  const rows = [...by.values()];
  if (ranked) rows.sort((a, b) => a.rank - b.rank);
  else if (S.order === "tokens") rows.sort((a, b) => b.tokens - a.tokens || b.last - a.last);
  else if (S.order === "cost") rows.sort((a, b) => b.cost - a.cost || b.last - a.last);
  else if (S.order === "size") rows.sort((a, b) => b.n - a.n || b.last - a.last);
  else rows.sort((a, b) => b.last - a.last);
  return rows;
}
function drawSessions() {
  const p = PG(), f = F(), rows = sessionRows(p), chosen = new Set(f.facets.session || []), ranked = f.ranked && f.items;
  if (p.sessionCount === undefined) p.sessionCount = new Set(p.session.filter((s) => s >= 0)).size; // the sessions this page holds
  const total = p.sessionCount;
  $("sessions-title").textContent = ranked ? fmt(rows.length) + (rows.length === 1 ? " session" : " sessions") + ", best match first" : (rows.length < total ? fmt(rows.length) + " of " : "") + fmt(total) + (total === 1 ? " session" : " sessions");
  $("sessions-sort").replaceChildren(...(ranked ? [] : ORDERS.filter(([id]) => (id !== "tokens" || (p.tokens && p.tokens.some((t) => t > 0))) && (id !== "cost" || (p.cost && p.cost.some((c) => c > 0))))
    .map(([id, label]) => h("button", { class: "small", "aria-pressed": String(S.order === id), onclick: () => { S.order = id; drawSessions(); } }, label))));
  if (!rows.length) { $("sessions").replaceChildren(h("div", { class: "empty" }, "No session matches. Clear a filter, or search for what you remember in your own words.")); return; }
  const page = rows.slice(0, S.sessionsShown), need = ranked ? page.map((g) => g.best).filter((i) => !textOf(p, i)) : [];
  if (need.length) fetchText(p, need, () => { drawSessions(); drawList(); });
  const out = page.map((g) => {
    const meta = D.meta.sessions[g.s] || {}, strip = h("span", { class: "strip", "aria-hidden": "true" }), sub = [];
    for (const [t, c] of [...g.topics].sort((a, b) => b[1] - a[1]).slice(0, 6)) strip.append(h("i", { style: "flex:" + c + ";background:" + topicColour(p, t) }));
    const days = dayOf(g.last) - dayOf(g.first);
    sub.push(dateLabel(g.last, true) + (days > 0 ? " · over " + (days + 1) + " days" : ""));
    sub.push(fmt(g.n) + " " + WORDS[S.page][g.n === 1 ? 0 : 1] + (meta.turns > g.n && p.name === "asks" ? " of " + fmt(meta.turns) : ""));
    if (g.tokens) sub.push(sfmt(g.tokens) + " tokens" + (g.cost >= 0.005 ? " · about " + money(g.cost) : ""));
    const about = [...g.topics].sort((a, b) => b[1] - a[1]).slice(0, 2).map(([t]) => (p.topicById.get(t) || {}).name).filter(Boolean);
    if (about.length) sub.push(about.join(", "));
    if (g.squeezed) sub.push(h("span", { class: "warn" }, "compacted " + g.squeezed + (g.squeezed === 1 ? " time" : " times")));
    if (g.failed) sub.push(h("span", { class: "warn" }, fmt(g.failed) + " failed " + (g.failed === 1 ? "action" : "actions")));
    const cmd = resumeCommand(p, g.best), hit = ranked ? textOf(p, g.best) : null;
    if (cmd) sub.push(h("button", { class: "small", title: cmd, onkeydown: (e) => e.stopPropagation(), onclick: (e) => { e.stopPropagation(); copyText(cmd, "Copied. Paste it in a terminal to carry on that session."); } }, "Copy resume command"));
    return h("div", { class: "item srow", role: "button", tabindex: "0", "aria-pressed": String(chosen.has(g.s)), title: "Click to see this session's " + WORDS[S.page][1],
      onclick: () => setFacet("session", g.s), onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setFacet("session", g.s); } } },
      strip, h("div", { class: "body" }, h("div", { class: "sname" }, meta.name || "session"),
        (NOTED.notes || {})[meta.id] && !ranked ? h("div", { class: "snote" }, h("b", {}, OUTCOME[NOTED.notes[meta.id].outcome] + ". "), NOTED.notes[meta.id].summary) : null,
        hit && hit.text ? h("div", { class: "hit" }, hit.text) : null,
        h("div", { class: "sub" }, sub.map((x) => (typeof x === "string" ? h("span", {}, x) : x)))));
  });
  if (rows.length > S.sessionsShown) out.push(h("div", { class: "more" }, "Showing " + S.sessionsShown + " of " + fmt(rows.length) + ". ", h("button", { class: "small", onclick: () => { S.sessionsShown += 200; drawSessions(); } }, "Show more")));
  $("sessions").replaceChildren(...out);
}

// ---------------------------------------------------------------- prompts a tool sent
// What every selected ask starts with, when they all start alike: the mark of a prompt that a
// tool sent in your name. Nothing is left out by this; it only writes the command for you.
function sharedOpening(p, idxs) {
  if (idxs.length < 3) return "";
  let common = null;
  for (const i of idxs.slice(0, 400)) {
    const t = textOf(p, i); if (!t || !t.text) return "";
    const line = t.text.split(/\s+/).filter(Boolean).join(" ").slice(0, 60);
    if (common === null) common = line;
    else { let k = 0; while (k < common.length && k < line.length && common[k].toLowerCase() === line[k].toLowerCase()) k++; common = common.slice(0, k); }
    if (common.length < 20) return "";
  }
  return (common || "").trim().length >= 20 ? common.trim() : "";
}
const ignoreCommand = (opening) => "driftogram ignore '" + opening.replace(/'/g, "'\\''") + "'";

// ---------------------------------------------------------------- a skill from what was asked
// The wording comes from the command (D.meta.skillPrompt), so the page and `driftogram skill` say the same.
function habitPrompt(g) { // a request for Claude Code about one short prompt typed again and again
  return "I keep typing this prompt to you: “" + g.text + "” (" + g.n + " times in " + g.sessions + " sessions).\n\n" +
    "Help me stop typing it. Look at this project and at how I work, then tell me which fits best and why:\n" +
    "- a line in CLAUDE.md, if it is something you should simply always do;\n" +
    "- a slash command or a skill, if it is a task I start on purpose;\n" +
    "- a hook, if it should happen by itself at a fixed moment.\n\n" +
    "Show me the exact change before you make it.";
}
function skillPrompt(p, idxs, about) {
  const seen = new Set(), lines = [], max = D.meta.skillAsks || 12, chars = D.meta.skillChars || 400;
  for (const i of idxs) {
    const t = textOf(p, i), line = t && t.text ? t.text.split(/\s+/).filter(Boolean).join(" ") : "";
    if (!line || seen.has(line.toLowerCase())) continue;
    seen.add(line.toLowerCase()); lines.push(line.length > chars ? line.slice(0, chars) + "…" : line);
    if (lines.length >= max) break;
  }
  const found = about && about.trim() ? ' I found them by searching my history for: "' + about.trim().split(/\s+/).join(" ") + '".' : "";
  // One pass with a function: text of yours that holds "$&" or "{examples}" is put in as it is.
  const fill = { count: String(lines.length), found, examples: lines.map((l, k) => (k + 1) + ". " + l).join("\n") };
  return (D.meta.skillPrompt || "").replace(/\{(count|found|examples)\}/g, (_, key) => fill[key]);
}

// ---------------------------------------------------------------- summary and list
const STOP = new Set("the a an and or of to in on for with is are was were be been it this that these those i you we they he she my your our at by from as not no do does did can could should would will just so if then than there here have has had what which who how why when where into out up down over under again more most some any all each also too very about after before use using used make made get got please want need like yes ok okay let lets its im dont".split(" "));
const words = (s) => (s.toLowerCase().match(/[a-z][a-z\-]{2,}/g) || []).filter((w) => !STOP.has(w));
let globalDf = { asks: null, actions: null };
function keywordsFor(p, idxs) {
  if (!p.text || idxs.length < 3 || p.n > 20000) return [];
  if (!globalDf[p.name]) { const df = new Map(); for (let i = 0; i < p.n; i++) for (const w of new Set(words(p.text[i]))) df.set(w, (df.get(w) || 0) + 1); globalDf[p.name] = df; }
  const df = globalDf[p.name], local = new Map();
  for (const i of idxs) for (const w of new Set(words(p.text[i]))) local.set(w, (local.get(w) || 0) + 1);
  const rest = Math.max(1, p.n - idxs.length);
  return [...local].filter(([, c]) => c >= 2).map(([w, c]) => [w, (c / idxs.length) / ((df.get(w) - c + 1) / rest) * Math.log(1 + c)]).sort((a, b) => b[1] - a[1]).slice(0, 5).map((x) => x[0]);
}
let currentKeywords = [];
function drawSummary(idxs) {
  const p = PG(), f = F(), box = $("summary"), active = isActive(f);
  $("list-title").textContent = active ? fmt(idxs.length) + " " + WORDS[S.page][idxs.length === 1 ? 0 : 1] + " in this selection" : flaggedOnly(f) ? fmt(idxs.length) + " " + WORDS[S.page][idxs.length === 1 ? 0 : 1] + " behind the flags" : "All " + WORDS[S.page][1];
  const lines = [h("div", { class: "line count" }, h("b", {}, fmt(idxs.length)), " of " + fmt(p.n) + " " + WORDS[S.page][1] + (active ? " match." : "."))];
  currentKeywords = [];
  if (active && idxs.length) {
    const mixCount = new Map(); for (const i of idxs) { const key = f.split !== null && p.sub[i] >= 0 && p.topic[i] === f.split ? p.sub[i] : p.topic[i]; mixCount.set(key, (mixCount.get(key) || 0) + 1); }
    if (p.hasTopics) lines.push(h("div", { class: "line" }, "Made of: ", [...mixCount].sort((a, b) => b[1] - a[1]).slice(0, 4).map(([id, c], k) => [k ? ", " : "", h("b", {}, (p.topicById.get(id) || { name: "no topic" }).name), " " + pct(c / idxs.length)])));
    currentKeywords = keywordsFor(p, idxs);
    if (currentKeywords.length) lines.push(h("div", { class: "line" }, "Distinctive words: ", h("b", {}, currentKeywords.join(", "))));
    const acts = h("div", { class: "acts" });
    if (LIVE) {
      const input = h("input", { placeholder: "Name this view", maxlength: 40, "aria-label": "Name for this view" });
      acts.append(input, h("button", { class: "small", onclick: () => saveView(input.value, idxs, false) }, "Save view"));
      if (D.meta.naming === "claude" && idxs.length >= 5) acts.append(h("button", { class: "small", id: "name-btn", title: "Sends this selection's keywords and three examples to Claude (" + (D.meta.nameModel || "cheapest model") + ")", onclick: () => saveView("", idxs, true) }, "Name this selection with Claude"));
    }
    if (acts.childNodes.length) lines.push(acts);
  }
  box.replaceChildren(...lines);
}
// What is selected, and what can be done with it: in the middle of the page, where the eye is.
function drawSelbar(idxs) {
  const p = PG(), f = F(), bar = $("selbar"), active = isActive(f);
  bar.hidden = !active; if (!active) return;
  const word = WORDS[S.page][idxs.length === 1 ? 0 : 1], acts = [];
  if (p.name === "asks" && p.text && idxs.length) {
    acts.push(h("button", { class: "small go", title: "Copies a request for Claude Code: write a skill from the asks in this selection, so you do not have to type them again. Paste it into Claude Code in your project.",
      onclick: () => fetchText(p, idxs.slice(0, 40).filter((i) => !textOf(p, i)), () => copyText(skillPrompt(p, idxs, f.text || f.query || ""), "Skill request copied. Paste it into Claude Code in your project, and it writes the skill.")) }, "Copy a skill request"));
    const one = new Set(idxs.map((i) => p.session[i])), cmd = one.size === 1 ? resumeCommand(p, idxs[0]) : "";
    if (cmd) acts.push(h("button", { class: "small", title: cmd, onclick: () => copyText(cmd, "Copied. Paste it in a terminal to carry on that session.") }, "Copy resume command"));
    const opening = sharedOpening(p, idxs);
    if (opening) acts.push(h("button", { class: "small", title: "These " + idxs.length + " prompts all start the same way: \"" + opening + "\". If a tool sent them and you did not type them, this command leaves them out of your history, now and later. Undo it with driftogram ignore --mine.",
      onclick: () => copyText(ignoreCommand(opening), "Command copied. Run it in a terminal to leave these prompts out. Undo with driftogram ignore --list.") }, "Not typed by you? Leave these out"));
  }
  if (!showing("list") || viewDef().id === "home") acts.push(h("button", { class: "small", onclick: () => { S.nav[S.page] = "list"; changed(); } }, "See the " + word));
  acts.push(h("button", { class: "small", onclick: reset }, "Clear"));
  bar.replaceChildren(h("span", { class: "scount" }, h("b", {}, fmt(idxs.length)), " " + word + " selected"),
    h("span", { class: "schips" }, [...$("crumbs").querySelectorAll(".chip span")].slice(0, 4).map((c) => h("span", { class: "chip" }, h("span", {}, c.textContent)))),
    h("span", { class: "sacts" }, acts));
}
async function saveView(name, idxs, ask) {
  const f = F(), p = PG(), btn = $("name-btn");
  const filters = { topics: f.topics, split: f.split, subs: f.subs, range: f.range, text: f.text, box: f.box, facets: f.facets, items: f.items };
  const pick = [0, Math.floor(idxs.length / 2), idxs.length - 1].map((k) => p.id[idxs[k]]);
  if (!ask && !name.trim()) { note("Type a name for the view first."); return; }
  try {
    if (btn && ask) { btn.disabled = true; btn.textContent = "Asking Claude…"; }
    const view = await api(ask ? "/api/name" : "/api/view", { page: S.page, name: name.trim().slice(0, 40), filters, keywords: currentKeywords, examples: [...new Set(pick)] });
    D.views.push(view); drawViews(); note("Saved view “" + view.name + "”.");
  } catch (e) { note("Could not save the view: " + (e.message || e)); }
  if (btn) { btn.disabled = false; btn.textContent = "Name this selection with Claude"; }
}
// A long paste (a log, a terminal dump) is shown by its first six lines as they fall in the row, with the rest one click away.
// It is measured once it is on the page: in a narrow list a few hundred characters are already a dozen lines.
function longText(text) {
  const body = h("div", { class: "lines clamp" }, text), box = h("div", {}, body);
  requestAnimationFrame(() => { if (body.scrollHeight > body.clientHeight + 2) box.append(h("button", { class: "link", onclick: (e) => { body.classList.remove("clamp"); e.target.remove(); } }, "Show the rest")); });
  return box;
}
// On the Flags view, with nothing picked, the list is what is flagged, not every turn there is.
const flaggedOnly = (f) => viewDef().id === "flags" && !isActive(f);
function drawList() {
  const p = PG(), f = F(), box = $("list"), idxs = [];
  if (f.ranked && f.items) { for (const i of f.items) if (M[i]) idxs.push(i); } // search results: closest first
  else { const only = flaggedOnly(f); for (let i = p.n - 1; i >= 0; i--) if (M[i] && (!only || p.flags[i])) idxs.push(i); }
  drawSummary(idxs); drawSelbar(idxs);
  if (!showing("list")) return;
  const page = idxs.slice(0, S.shown), missing = page.filter((i) => !textOf(p, i));
  if (missing.length) fetchText(p, missing);
  const rows = page.map((i) => {
    const t = textOf(p, i), topic = p.topicById.get(p.topic[i]), tags = [];
    if (p.name === "asks") {
      tags.push(D.meta.projects[p.project[i]]); if (p.session[i] >= 0) tags.push(sessionName(p.session[i])); if (topic) tags.push(topic.name);
      if (p.tokens[i]) tags.push(fmt(p.tokens[i]) + " tokens"); if (p.nActions[i]) tags.push(p.nActions[i] + " tool calls"); if (p.nFailed[i]) tags.push(p.nFailed[i] + " failed");
    } else {
      tags.push(p.toolNames[p.tool[i]]); if (p.session[i] >= 0) tags.push(sessionName(p.session[i])); if (topic) tags.push(topic.name); if (p.size[i]) tags.push(fmt(p.size[i]) + " chars out"); if (p.tokens[i]) tags.push(fmt(p.tokens[i]) + " tokens");
    }
    for (const [nm, b] of bitNames(p.bits)) if (p.flags[i] & b) tags.push("⚑ " + FLAG_LABEL[nm]);
    const cmd = resumeCommand(p, i);
    if (cmd) tags.push(h("button", { class: "small", title: cmd, onclick: () => copyText(cmd, "Copied. Paste it in a terminal to carry on that session.") }, "Copy resume command"));
    if (LIVE && p.name === "asks" && !p.short[i]) tags.push(h("button", { class: "small", title: "Other turns that mean the same, in any session", onclick: () => findSimilar(i) }, "Find similar"));
    return h("div", { class: "item" }, h("span", { class: "dot", style: "background:" + itemColour(p, i, f) }), h("span", { class: "when" }, dateLabel(p.ts[i], true)),
      h("div", { class: "body" }, longText(t ? (t.text || (p.name === "actions" ? p.toolNames[p.tool[i]] : "")) : "…"), t && t.error ? h("div", { class: "err" }, t.error) : null, h("div", { class: "sub" }, tags.map((x) => (typeof x === "string" ? h("span", {}, x) : x)))));
  });
  if (idxs.length > S.shown) rows.push(h("div", { class: "more" }, "Showing " + S.shown + " of " + fmt(idxs.length) + ". ", h("button", { class: "small", onclick: () => { S.shown += 300; drawList(); } }, "Show more")));
  box.replaceChildren(...rows);
}

// ---------------------------------------------------------------- crumbs, notices
function drawCrumbs() {
  const p = PG(), f = F(), chips = [];
  const chip = (label, off) => chips.push(h("span", { class: "chip" }, h("span", {}, label), h("button", { "aria-label": "Remove filter " + label, onclick: () => { off(); changed(); } }, "×")));
  if (f.linked) chip("from " + PAGE_LABEL[S.page === "asks" ? "actions" : "asks"] + " selection (" + fmt(f.linkedN || 0) + ")", () => { f.linked = null; S.f[S.page === "asks" ? "actions" : "asks"] = newFilter(); });
  for (const id of f.topics) chip((p.name === "asks" ? "topic: " : "group: ") + (id === -1 ? "none" : (p.topicById.get(id) || {}).name), () => { toggle(f.topics, id); if (f.split === id) f.split = null; f.subs = []; });
  for (const id of f.subs) chip("part: " + (p.topicById.get(id) || {}).name, () => toggle(f.subs, id));
  for (const d of FACETS[S.page]) for (const v of f.facets[d.key] || []) chip(d.title.toLowerCase() + ": " + d.label(v), () => toggle(f.facets[d.key], v));
  if (f.range) chip(dateLabel(f.range[0] + 43200) + (f.range[1] - f.range[0] > DAY ? " – " + dateLabel(f.range[1] - 43200) : ""), () => { f.range = null; });
  if (f.text) chip("text: " + f.text, () => { f.text = ""; $("search").value = ""; });
  if (f.box) chip("box on map", () => { f.box = null; });
  if (f.items) chip(f.itemsLabel || (f.items.length === 1 ? "one " + WORDS[S.page][0] : f.items.length + " " + WORDS[S.page][1]), () => { f.items = null; f.itemsLabel = null; f.ranked = false; });
  $("clear-all").hidden = !chips.length;
  $("crumbs").replaceChildren(...(chips.length ? chips : [h("span", { class: "hint" }, "Nothing is filtered. Click a topic, a bar, a day or a dot and it is listed here. Filters stack.")]));
}
let noteTimer = null;
function note(message, action) {
  const box = $("notice"); box.hidden = false; box.replaceChildren(message, action || "");
  clearTimeout(noteTimer); if (!action) noteTimer = setTimeout(standingNotice, 6000);
}
async function chooseNaming(mode, btn) {
  for (const b of $("notice").querySelectorAll("button")) b.disabled = true;
  if (mode === "claude") btn.textContent = "Asking Claude…";
  try {
    const got = await api("/api/naming", { mode });
    if (mode === "claude" && got.named) { location.reload(); return; }
    D.meta.naming = got.mode;
    note(mode === "claude" ? "Claude could not name the topics (" + (got.error || "no names came back") + "). Keyword names are kept; it is tried again at the next fit." : "Keeping keyword names. Change this any time with: driftogram --names haiku");
  } catch (e) { note("Could not save that: " + (e.message || e)); }
}
function standingNotice() {
  const p = PG(), box = $("notice"), prov = p.topics.filter((t) => t.provisional);
  if (LIVE && D.meta.naming === "ask" && (P.asks.hasTopics || P.actions.hasTopics)) {
    // The first run asks nothing in the terminal. The offer is made here, once.
    const model = D.meta.nameModel || "haiku";
    box.hidden = false;
    box.replaceChildren("Topics are named from their keywords. Claude can give them short, readable names. That sends each topic's keywords and three short example turns to " + model + " through your Claude Code login (under 30,000 tokens). Everything else stays on this computer. ",
      h("button", { class: "small", onclick: (e) => chooseNaming("claude", e.target) }, "Name topics with Claude"),
      h("button", { class: "small", onclick: (e) => chooseNaming("keywords", e.target) }, "Keep keyword names"));
  } else if (prov.length && LIVE) {
    box.hidden = false;
    box.replaceChildren("Possible new " + (p.name === "asks" ? "topic" : "group") + (prov.length > 1 ? "s" : "") + ": " + prov.map((t) => t.name).join("; ") + ".",
      h("button", { class: "small", onclick: async (e) => { e.target.disabled = true; e.target.textContent = "Refitting…"; try { await api("/api/refit", {}); location.reload(); } catch (err) { note("Refit failed: " + (err.message || err)); } } }, "Refit to confirm"));
  } else box.hidden = true;
}

// ---------------------------------------------------------------- render
function render() {
  const p = PG();
  M = mask(S.page);
  for (const b of document.querySelectorAll(".tabs button")) b.setAttribute("aria-selected", String(b.dataset.page === S.page));
  $("colour-by").hidden = S.page !== "actions";
  $("measure").hidden = S.page !== "asks" || !P.asks.tokens.some((t) => t > 0);
  $("measure-cost").hidden = !(P.asks.cost || []).some((c) => c > 0);
  if (S.measure === "cost" && $("measure-cost").hidden) S.measure = "tokens";
  for (const b of document.querySelectorAll(".measure button")) b.setAttribute("aria-pressed", String(b.dataset.measure === S.measure));
  $("meaning").hidden = !LIVE || S.page !== "asks";
  $("recap-btn").hidden = !D.recap;
  for (const b of document.querySelectorAll(".colour-by button")) b.setAttribute("aria-pressed", String(b.dataset.colour === S.colourBy));
  const meaning = LIVE && S.page === "asks";
  $("search").disabled = !p.text && !meaning; $("search").placeholder = meaning ? "Search your history: type what you remember, then Enter" : p.text ? "Search text" : "Search needs text in the page";
  $("timeline-title").textContent = UNIT()[0].toUpperCase() + UNIT().slice(1) + " per " + (bins(p).width > 1 ? "week" : "day");
  $("meta").textContent = fmt(P.asks.n) + " turns · " + fmt(P.actions.n) + " actions · " + (Math.round(D.meta.spanDays) <= 1 ? "1 day" : Math.round(D.meta.spanDays) + " days") + (D.meta.project ? " · " + D.meta.project : "") + (D.meta.sessionFilter ? " · " + D.meta.sessionFilter + (D.meta.sessionFilter > 1 ? " sessions" : " session") + " only" : "");
  // Highlights is the way in: one search, no filters and no panel chooser until something is selected.
  const landing = S.page === "asks" && viewDef().id === "home" && !S.custom[customKey()] && !isActive(F());
  document.body.classList.toggle("landing", landing);
  layoutBoard(); drawNav(); drawChooser(); drawCrumbs(); drawLegend(); drawFacets();
  if (showing("home")) drawHome();
  if (showing("sessions")) drawSessions();
  if (showing("tree")) drawTree();
  if (showing("map")) drawMap();
  if (showing("flags")) drawFlags();
  if (showing("day")) drawTimeline();
  if (showing("year")) drawYear();
  if (showing("heat")) drawHeat();
  if (showing("effort")) drawEffort();
  if (showing("insights")) drawInsights();
  if (showing("guard")) drawGuard();
  if (showing("breakdown")) drawBreakdown();
  drawList();
}
function changed() { S.shown = 150; S.sessionsShown = 60; renaming = null; saveHash(); render(); }

for (const b of document.querySelectorAll(".tabs button")) b.addEventListener("click", () => { if (S.page === b.dataset.page) return; link(b.dataset.page); S.page = b.dataset.page; $("search").value = F().text; S.hover = -1; changed(); standingNotice(); });
for (const b of document.querySelectorAll(".colour-by button")) b.addEventListener("click", () => { S.colourBy = b.dataset.colour; changed(); });
for (const b of document.querySelectorAll(".measure button")) b.addEventListener("click", () => { S.measure = b.dataset.measure; changed(); });
$("meaning").addEventListener("click", searchByMeaning);
$("search").addEventListener("keydown", (e) => { if (e.key === "Enter" && LIVE && S.page === "asks" && e.target.value.trim()) { e.preventDefault(); searchByMeaning(); } });
$("recap-btn").addEventListener("click", () => copyText(D.recap, "Recap of the last 7 days copied as Markdown. Paste it into a note or a standup."));
let searchTimer = null;
$("search").addEventListener("input", (e) => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { if (!PG().text) return; F().text = e.target.value; changed(); }, 120); });
addEventListener("resize", () => requestAnimationFrame(() => { if (showing("tree")) drawTree(); if (showing("map")) drawMap(); if (showing("day")) drawTimeline(); if (showing("year")) drawYear(); }));
$("clear-all").addEventListener("click", reset);
$("customise").addEventListener("click", () => { S.customising = !S.customising; changed(); });
// "/" goes to the search, from anywhere that is not already a text field.
addEventListener("keydown", (e) => { if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test((document.activeElement || {}).tagName || "")) return;
  const box = document.querySelector('body.landing input[name="find"]') || $("search"); if (box && !box.disabled) { e.preventDefault(); box.focus(); } });
addEventListener("hashchange", () => { if (writingHash) return; loadHash(); applyTheme(); $("search").value = F().text; render(); });
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { readColours(); render(); });
// Colour mode: Auto follows the system; Light and Dark hold it. Kept in the address with the rest.
// The choice is also kept by the command (or by the browser, for a standalone copy), so the
// waiting page and the next run open in it. An address that carries a mode wins over that.
function savedTheme() {
  let t = D.meta.theme;
  // A standalone copy may be opened by someone else: it starts on Auto, not on the exporter's choice.
  if (!(D.meta.live && TOKEN)) { t = "auto"; try { t = localStorage.getItem("driftogram-theme") || t; } catch (e) { /* no storage: stay on Auto */ } }
  return ["light", "dark"].includes(t) ? t : "auto";
}
function keepTheme() {
  if (LIVE) api("/api/theme", { theme: S.theme }).catch(() => {});
  else { try { localStorage.setItem("driftogram-theme", S.theme); } catch (e) { /* no storage */ } }
}
function applyTheme() {
  if (S.theme === "auto") document.documentElement.removeAttribute("data-theme"); else document.documentElement.setAttribute("data-theme", S.theme);
  $("theme").textContent = S.theme[0].toUpperCase() + S.theme.slice(1); readColours();
}
$("theme").addEventListener("click", () => { S.theme = { auto: "light", light: "dark", dark: "auto" }[S.theme]; applyTheme(); keepTheme(); changed(); });
addEventListener("scroll", hideTip, { passive: true });

$("foot").textContent = "Driftogram " + D.meta.version + " · generated " + dateLabel(D.meta.generated, true) + " · everything on this page comes from files on this computer" +
  ((P.asks.cost || []).some((c) => c > 0) ? " · cost is an estimate at list prices of " + D.meta.prices.fetched +
    (D.meta.prices.unpriced.length ? ", leaving out " + D.meta.prices.unpriced.slice(0, 3).join(", ") + (D.meta.prices.unpriced.length > 3 ? " and others" : "") + " (no price)" : "") : "") +
  (LIVE ? "" : " · standalone copy: naming and saving views are off");
if (LIVE) $("foot").append(" · ", h("a", { href: "https://github.com/shobhitverma/driftogram", target: "_blank", rel: "noopener noreferrer", title: "On the repository's page choose Watch, then Custom, then Releases, and GitHub tells you of each new version" }, "new versions: on GitHub, Watch › Custom › Releases"));
loadHash(); applyTheme(); toolColour(0); $("search").value = F().text; render(); standingNotice();
// Announcements and the word that a newer version is out. The local command read them, at most
// once a day; this page asks only the local command. Everything is put on the page as plain text.
function drawAnnouncements(state) {
  const box = $("announce"), rows = [], outside = { target: "_blank", rel: "noopener noreferrer" };
  if (!state || !state.on) { box.replaceChildren(); return; }
  const put = async (id) => { try { drawAnnouncements((await api("/api/announcements/dismiss", { id })).state); } catch (e) { note("Could not put that away: " + (e.message || e)); } };
  const command = () => { const copy = h("button", { class: "small", onclick: async () => { try { await navigator.clipboard.writeText(state.command); copy.textContent = "Copied"; } catch (e) { copy.textContent = "Select and copy"; } } }, "Copy");
    return h("span", { class: "cmd" }, "Update: ", h("code", {}, state.command), copy); };
  const away = (id, what) => h("button", { class: "x", "aria-label": "Dismiss " + what, title: "Dismiss", onclick: () => put(id) }, "×");
  let updateShown = false;
  for (const e of state.entries || []) {
    const serious = e.level !== "info";
    const row = h("div", { class: "ann " + e.level, role: serious ? "alert" : "status" }, h("span", { class: "tag" }, e.level === "info" ? "News" : e.level),
      h("span", { class: "say" }, e.text), e.link ? h("a", Object.assign({ href: e.link }, outside), "Read more") : "");
    if (serious && state.newer) { row.append(command()); updateShown = true; }
    if (!serious) row.append(away(e.id, "this news"));
    rows.push(row);
  }
  if (state.newer && !state.hidden && !updateShown)
    rows.push(h("div", { class: "ann update", role: "status" }, h("span", { class: "tag" }, "New version"),
      h("span", { class: "say" }, "Driftogram " + state.latest + " is out. This is " + state.version + "."), command(),
      h("a", Object.assign({ href: state.releases + "/tag/v" + encodeURIComponent(state.latest) }, outside), "What’s new"), away("update:" + state.latest, "the word about this version")));
  box.replaceChildren(...rows);
}
if (LIVE) (async function announcements() {
  for (const wait of [0, 6000]) {  // once now, and once more in case the file was still being read
    if (wait) await new Promise((done) => setTimeout(done, wait));
    try { const state = await api("/api/announcements"); drawAnnouncements(state); if (state.at || !state.on) return; } catch (e) { return; }
  }
})();
// Lists that scroll show it: a fade at the bottom while there is more below.
function fadeLists() { for (const box of document.querySelectorAll(".list.scroll")) box.classList.toggle("more-below", box.scrollHeight - box.scrollTop - box.clientHeight > 12); }
document.addEventListener("scroll", (e) => { if (e.target.classList && e.target.classList.contains("scroll")) fadeLists(); }, true);
new MutationObserver(() => requestAnimationFrame(fadeLists)).observe(document.body, { childList: true, subtree: true });
// A long first run opens on the prompts while what Claude did is still being read. Say so, and say when it is done.
if (LIVE) (async function watchActions() {
  let state; try { state = await api("/api/progress"); } catch (e) { return; }
  if (!state.actions) return;
  const bar = h("div", { class: "pending", role: "status" }, "Still reading what Claude did, for the Actions page. ", h("button", { class: "link", onclick: () => bar.style.display = "none" }, "Hide"));
  bar.title = "The Actions page fills in when that is done. Everything else on the page is ready.";
  document.body.append(bar);
  const timer = setInterval(async () => { let now; try { now = await api("/api/progress"); } catch (e) { return; }
    if (now.actions) return;
    clearInterval(timer);
    if (S.page === "actions") { location.reload(); return; }
    bar.style.display = ""; bar.replaceChildren("What Claude did is read as well. ", h("button", { class: "small go", onclick: () => location.reload() }, "Reload for the complete Actions page"), " ", h("button", { class: "link", onclick: () => bar.remove() }, "Not now")); }, 4000);
})();
// The typefaces are inside the page but still load a moment after the first draw; the canvases need a second one.
if (document.fonts && document.fonts.ready) document.fonts.ready.then(render);
