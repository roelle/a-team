/* a-team's wiki: the norms and what each agent has written to memory, a page
   at a time. One request brings all of it, so turning a page, searching and
   "linked from" are instant. Where you are is in the address:

     #norms, #norms=how-we-ship, #norms=all     the norms, by section
     #page=coder/adapter-contract               one memory
     #agent=coder   #topic=review   #topics     lists of them
     #find=flaky suite                          a search                      */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const esc = escHTML;
const enc = encodeURIComponent;
const W = { team: null, state: null, raw: null, pages: [], byKey: new Map(), byName: new Map(),
            sections: [], topics: new Map(), from: null, editing: false, loaded: 0 };

async function api(path, body) {
  const opt = body ? { method: "POST", headers: { "Content-Type": "application/json" },
                       body: JSON.stringify({ team: W.team, ...body }) } : {};
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  if (!r.ok || j.error) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}
function toast(text, err) {
  const t = $("#toast"); t.textContent = text; t.className = "toast" + (err ? " err" : "");
  clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.add("hidden"), err ? 8000 : 2500);
}
const nameOf = (n) => (W.state?.agents || []).find((a) => a.name === n)?.alias || n;
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
// An agent names a memory for itself, in-words-like-these.
const titled = (name) => { const t = name.replace(/[-_]+/g, " ").trim()
    .replace(/\b(20\d\d) (\d\d) (\d\d)(?: ([0-2]\d)([0-5]\d))?\b/, (_, y, m, d, h, min) => `${y}-${m}-${d}${h ? ` ${h}:${min}` : ""}`); return t.charAt(0).toUpperCase() + t.slice(1); };
const slug = (t) => t.toLowerCase().replace(/[`*_]/g, "").replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "") || "section";
const day = (x) => fmtTime(x.t, x.when || x.ts, "date").replace(/^\w+, /, "");

// --- what there is ------------------------------------------------------------------

// The norms' sections: at the shallowest heading level used more than once.
// What comes before the first is the introduction.
function sectionsOf(text) {
  const lines = text.split("\n"); const heads = []; let fenced = false;
  lines.forEach((l, i) => {
    if (l.startsWith("```")) fenced = !fenced;
    const m = !fenced && l.match(/^(#{1,6}) +(.*?)\s*#*$/);
    if (m) heads.push({ depth: m[1].length, title: m[2], start: i });
  });
  const depth = [1, 2, 3, 4, 5, 6].find((d) => heads.filter((h) => h.depth === d).length > 1) ?? heads[0]?.depth;
  const tops = heads.filter((h) => h.depth === depth); const used = new Set();
  const intro = lines.slice(0, tops[0]?.start ?? lines.length).filter((l) => !/^# /.test(l)).join("\n").trim();
  return { intro, list: tops.map((h, i) => {
    const end = tops[i + 1]?.start ?? lines.length;
    let id = slug(h.title); while (used.has(id) || id === "all") id += "-2"; used.add(id);
    return { id, title: h.title.replace(/[`*]/g, ""), start: h.start, end, body: lines.slice(h.start + 1, end).join("\n").trim() };
  }) };
}

// Topics: words that several memories' names share, whoever wrote them.
const DULL = new Set(("about after again agent agents also always and any are ask async back based been before being but "
  + "can cannot case cases check does done each empty every first for from get gets has have how into its just keep "
  + "last like made make makes more must need needs never new not now old one only other out over own path real "
  + "rule rules run runs same see set should show shows size some state stays still take team teams than that the their them then "
  + "there these they this too two use used uses using via was way were what when where which who why will with work works "
  + "without would wrong you your handover handovers").split(" "));
const stem = (w) => (w.length > 4 && /[^siu]s$/.test(w) ? w.slice(0, -1) : w);
const wordsOf = (t) => [...new Set((t.toLowerCase().match(/[\p{L}][\p{L}\p{N}]{2,}/gu) || []).filter((w) => !DULL.has(w)).map(stem))];

function index(raw) {
  W.raw = raw; W.pages = []; W.byKey.clear(); W.byName.clear(); W.topics.clear();
  const s = sectionsOf(raw.norms || ""); W.intro = s.intro; W.sections = s.list;
  for (const [agent, items] of Object.entries(raw.memories || {}))
    for (const m of items) {
      const p = { ...m, agent, key: `${agent}/${m.name}`, title: titled(m.name), links: new Set(), linked: new Set(), norms: [] };
      p.lower = `${p.title}\n${m.name}\n${m.description}\n${m.body}`.toLowerCase();
      W.pages.push(p); W.byKey.set(p.key, p);
      if (!W.byName.has(m.name)) W.byName.set(m.name, []);
      W.byName.get(m.name).push(p);
    }
  const uses = new Map();
  for (const p of W.pages) {
    p.nameWords = wordsOf(p.title);
    for (const w of p.nameWords) uses.set(w, [...(uses.get(w) || []), p]);
  }
  const some = [...uses].filter(([, ps]) => ps.length >= 3).sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  for (const [w, ps] of some) W.topics.set(w, ps);
  for (const p of W.pages) {
    for (const to of namedIn(p.body, p.agent)) if (to !== p) { p.links.add(to); to.linked.add(p); }
    p.words = new Set([...p.nameWords, ...wordsOf(p.description || "")]);
  }
  for (const s of W.sections) for (const to of namedIn(s.body, null)) to.norms.push(s);
  W.rarity = new Map();
  for (const p of W.pages) for (const w of p.words) W.rarity.set(w, (W.rarity.get(w) || 0) + 1);
}
// A name two agents both use is the writer's own, else the first.
function resolve(name, agent) {
  const ps = W.byName.get(name);
  return ps ? ps.find((p) => p.agent === agent) || ps[0] : null;
}
// The pages a text names: as [[name]], as `name`, or in passing when the
// name has a hyphen in it (a one-word name is too likely to be just a word).
function namedIn(text, agent) {
  const names = [...text.matchAll(/\[\[([^\]\n|]+)/g), ...text.matchAll(/`([^`\n]+)`/g)].map((m) => m[1].trim());
  return new Set([...names, ...[...text.matchAll(PAGE_NAME)].map((m) => m[0])].map((n) => resolve(n, agent)).filter(Boolean));
}
// Pages that share unusual words with this one, and are not linked already.
function related(p) {
  const score = (o) => [...p.words].reduce((n, w) => n + (o.words.has(w) ? Math.log(W.pages.length / W.rarity.get(w)) : 0), 0);
  return W.pages.filter((o) => o !== p && !p.links.has(o) && !p.linked.has(o)).map((o) => [score(o), o])
    .filter(([n]) => n >= 5).sort((a, b) => b[0] - a[0]).slice(0, 5).map(([, o]) => o);
}

// --- links ----------------------------------------------------------------------------

const PAGE_NAME = /(?<![\w\/.@#-])[a-z0-9]+(?:[-_][a-z0-9]+)+(?![\w\/-])/g;
INLINE_RULES.push(["wikilink", /\[\[([^\]\n|]+)(?:\|([^\]\n]+))?\]\]/g], ["page", PAGE_NAME],
                  ["msgid", /(?<![\w-])[0-9a-f]{12}(?![\w-])/g]);
const pageURL = (p) => `#page=${enc(p.agent)}/${enc(p.name)}`;
const chatURL = (hash) => `/?team=${enc(W.team)}#${hash}`;
const pageLink = (p, label) => `<a href="${esc(pageURL(p))}" title="${esc(p.description || p.title)}">${label ?? esc(p.title)}</a>`;
function named(name, label) { const p = resolve(unesc(name).trim(), W.from); return p && p.key !== W.here ? pageLink(p, label) : null; }
function messageLink(id) {
  const m = W.raw?.messages?.[id]; if (!m) return null;
  const who = m.from === "user" ? W.state?.operator?.name || "you" : nameOf(m.from);
  return `<a class="app-link" href="${esc(chatURL(`msg=${id}`))}" title="${esc(m.text)}">↪ ${esc(who)}, ${esc(day(m))}</a>`;
}
Object.assign(RenderCtx, {
  mention: (h) => { const a = (W.state?.agents || []).find((x) => x.name === h || (x.alias || "").toLowerCase() === h.toLowerCase());
                    return a ? { label: nameOf(a.name), title: a.name } : null; },
  channel: (c) => !!(W.state?.channels || {})[c],
  channelURL: (c) => chatURL(`channel=${enc(c)}`),
  task: (id) => W.raw?.tasks?.[id] || null,
  taskURL: (id) => `/board?team=${enc(W.team)}#task=${enc(id)}`,
  fileURL: (p) => `/api/file?team=${enc(W.team)}&path=${enc(p)}`,
  code: (c) => named(c, `<code>${c}</code>`),
  token: (kind, m) => kind === "wikilink" ? named(m[1], m[2]) : kind === "page" ? named(m[0]) : kind === "msgid" ? messageLink(m[0]) : null,
});

// --- pages ----------------------------------------------------------------------------

function row(p, extra = "") {
  return `<li><div class="t">${pageLink(p)}<span class="by">${esc(nameOf(p.agent))}${p.when ? `, ${esc(day(p))}` : ""}</span></div>
    ${extra || p.description ? `<div class="d">${extra || esc(p.description)}</div>` : ""}</li>`;
}
const list = (ps) => `<ul class="wiki-list">${ps.map((p) => row(p)).join("")}</ul>`;
const newest = (a, b) => String(b.when || "").localeCompare(String(a.when || ""));
const byTitle = (a, b) => a.title.localeCompare(b.title);
const editButton = () => (W.state?.member ? "" : `<button class="btn small ghost" data-edit>Edit</button>`);
const head = (title, crumb = "", tools = "") => `${crumb ? `<div class="wiki-crumb">${crumb}</div>` : ""}<div class="wiki-head"><h1>${title}</h1>${tools}</div>`;
const sectionLinks = () => `<ul class="wiki-list wiki-plain">${W.sections.map((s) => `<li><a href="#norms=${enc(s.id)}">${esc(s.title)}</a></li>`).join("")}</ul>`;

function homePage() {
  const rules = W.pages.filter((p) => p.kind === "principle").sort(byTitle);
  const latest = [...W.pages].sort(newest).slice(0, 10);
  return head(`${esc(W.team)} wiki`) + `<p class="wiki-lede">What the team has agreed on, and what each agent has learned and written down.</p>`
    + `<h2>Norms</h2>${W.sections.length ? sectionLinks() : W.raw.norms ? `<a href="#norms">Read the norms</a>` : `<p class="wiki-lede">None yet. Norms are written on the <a href="/admin?team=${enc(W.team)}#norms">Admin page</a>.</p>`}`
    + `<h2>Latest</h2>${latest.length ? list(latest) : `<p class="wiki-lede">No agent has saved a memory yet.</p>`}`
    + (rules.length ? `<h2>Principles</h2><ul class="wiki-list wiki-plain">${rules.map((p) => `<li>${pageLink(p)} <span class="by">${esc(nameOf(p.agent))}</span></li>`).join("")}</ul>` : "");
}
function normsPage(id) {
  if (!W.raw.norms) return head("Norms") + `<p class="wiki-lede">The team has not adopted any norms yet.</p>`;
  if (id === "all" || !W.sections.length)
    return head("Norms", id === "all" ? `<a href="#norms">Norms</a> / everything` : "", editButton()) + `<div class="wiki-text body" style="max-width:72ch">${markdownHTML(W.raw.norms.replace(/^# .*\n/, ""))}</div>`;
  const i = W.sections.findIndex((s) => s.id === id);
  if (i < 0) return head("Norms") + (W.intro ? `<div class="wiki-text body" style="max-width:72ch">${markdownHTML(W.intro)}</div>` : "")
    + `<h2>Sections</h2>${sectionLinks()}<p><a href="#norms=all">Read them all on one page</a></p>`;
  const s = W.sections[i], before = W.sections[i - 1], after = W.sections[i + 1];
  return head(esc(s.title), `<a href="#norms">Norms</a>`, editButton())
    + `<div class="wiki-text body" style="max-width:72ch">${markdownHTML(s.body)}</div>
       <div class="wiki-turn"><span>${before ? `← <a href="#norms=${enc(before.id)}">${esc(before.title)}</a>` : ""}</span>
       <span>${after ? `<a href="#norms=${enc(after.id)}">${esc(after.title)}</a> →` : ""}</span></div>`;
}
function memoryPage(p) {
  const fact = (k, v) => (v ? `<dt>${k}</dt><dd>${v}</dd>` : "");
  const links = (ps) => ps.map((o) => pageLink(o)).join("");
  const topics = p.nameWords.filter((w) => W.topics.has(w));
  return head(esc(p.title), `<a href="#agent=${enc(p.agent)}">${esc(nameOf(p.agent))}</a>`, p.cut ? "" : editButton())
    + (p.cut ? `<p class="wiki-lede">Only the first 20,000 characters are shown.</p>` : "")
    + (p.description ? `<p class="wiki-lede">${esc(p.description)}</p>` : "")
    + `<div class="wiki-cols"><div class="wiki-text body">${markdownHTML(p.body)}</div><aside><dl class="wiki-facts">
      ${fact("Linked from", p.norms.map((s) => `<a href="#norms=${enc(s.id)}">${esc(s.title)} (norms)</a>`).join("") + links([...p.linked].sort(byTitle)))}
      ${fact("Related", links(related(p)))}
      ${fact("Topics", topics.length ? `<span class="tags">${topics.map((w) => `<a href="#topic=${enc(w)}">${esc(w)}</a>`).join("")}</span>` : "")}
      ${fact("Saved", esc(p.when ? fmtTime(p.t, p.when) : ""))}
      ${fact("Why it was saved", p.why ? inlineHTML(esc(p.why)) : "")}
      ${fact("Kind", p.kind === "principle" ? "A principle: how to act, whatever the task" : "")}
      ${fact("Pinned", p.pinned ? "Shown to the agent on every wake" : "")}
      ${fact("Comes up before", (p.triggers || []).length ? `<code>${esc(p.triggers.join(", "))}</code>` : "")}
      ${fact("The agent's name for it", `<code>${esc(p.name)}</code>`)}
    </dl></aside></div>`;
}
function agentPage(name) {
  const mine = W.pages.filter((p) => p.agent === name);
  const role = (W.state?.agents || []).find((a) => a.name === name)?.role;
  const rules = mine.filter((p) => p.kind === "principle").sort(byTitle), rest = mine.filter((p) => p.kind !== "principle").sort(newest);
  return head(esc(nameOf(name))) + (role ? `<p class="wiki-lede">${esc(role)}</p>` : "")
    + (rules.length ? `<h2>Principles</h2>${list(rules)}` : "")
    + (rest.length ? `<h2>${rules.length ? "What it has learned" : "Memories"}, newest first</h2>${list(rest)}` : "")
    + (mine.length ? "" : `<p class="wiki-lede">Nothing saved yet.</p>`);
}
function topicPage(w) {
  const ps = [...(W.topics.get(w) || [])].sort(newest);
  return head(esc(titled(w)), `<a href="#topics">Topics</a>`) + (ps.length ? list(ps) : `<p class="wiki-lede">No pages on this.</p>`);
}
function topicsPage() {
  return head("Topics") + `<p class="wiki-lede">Words that three or more pages have in their titles.</p><ul class="wiki-list wiki-plain">`
    + [...W.topics].sort((a, b) => a[0].localeCompare(b[0])).map(([w, ps]) => `<li><a href="#topic=${enc(w)}">${esc(titled(w))}</a> <span class="by">${ps.length}</span></li>`).join("") + `</ul>`;
}
// Every word must appear; a title counts most, then the description.
function findPage(text) {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const hits = W.pages.filter((p) => words.every((w) => p.lower.includes(w)))
    .map((p) => [words.reduce((n, w) => n + (`${p.title}\n${p.name}`.toLowerCase().includes(w) ? 5 : (p.description || "").toLowerCase().includes(w) ? 2 : 0), 0), p])
    .sort((a, b) => b[0] - a[0] || newest(a[1], b[1])).map(([, p]) => p);
  const norms = W.sections.filter((s) => words.every((w) => `${s.title}\n${s.body}`.toLowerCase().includes(w)));
  const mark = (t) => { const at = Math.min(...words.map((w) => t.toLowerCase().indexOf(w)).filter((i) => i >= 0));
    if (!isFinite(at)) return "";
    const from = Math.max(0, at - 60), cut = t.slice(from, from + 200);
    const re = new RegExp(`(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
    return (from ? "…" : "") + cut.split(re).map((x, i) => (i % 2 ? `<mark>${esc(x)}</mark>` : esc(x))).join("") + "…"; };
  return head(`Search: ${esc(text)}`) + `<p class="wiki-lede">${plural(hits.length + norms.length, "page")}</p><ul class="wiki-list">`
    + norms.map((s) => `<li><div class="t"><a href="#norms=${enc(s.id)}">${esc(s.title)}</a><span class="by">Norms</span></div><div class="d">${mark(s.body.replace(/\s+/g, " "))}</div></li>`).join("")
    + hits.map((p) => row(p, mark(`${p.description || ""} ${p.body}`.replace(/\s+/g, " ")))).join("") + `</ul>`;
}

// --- where you are --------------------------------------------------------------------

function place() {
  const h = location.hash.slice(1); const eq = h.indexOf("=");
  const [kind, raw] = eq < 0 ? [h, ""] : [h.slice(0, eq), h.slice(eq + 1)];
  if (kind === "page") {
    const cut = raw.indexOf("/");
    return { kind, value: `${dec(raw.slice(0, cut))}/${dec(raw.slice(cut + 1))}` };
  }
  return { kind: kind || "home", value: dec(raw) };
}
function dec(s) { try { return decodeURIComponent(s); } catch { return s; } }

function contents(at) {
  const p = at.kind === "page" ? W.byKey.get(at.value) : null;
  const link = (href, label, on, n, cls = "") => `<a href="${esc(href)}" class="${on ? "on" : ""} ${cls}" ${on ? 'aria-current="page"' : ""}>${esc(label)}${n != null ? `<span class="n">${n}</span>` : ""}</a>`;
  const under = (inner) => `<div class="under">${inner}</div>`;
  const agent = p?.agent || (at.kind === "agent" ? at.value : null);
  const top = [...W.topics].slice(0, 8); if (at.kind === "topic" && W.topics.has(at.value) && !top.some(([w]) => w === at.value)) top.push([at.value, W.topics.get(at.value)]);
  const agents = Object.keys(W.raw.memories || {});
  $("#contents").innerHTML = link("#", "Home", at.kind === "home")
    + link("#norms", "Norms", at.kind === "norms" && !W.sections.some((s) => s.id === at.value))
    + (at.kind === "norms" ? under(W.sections.map((s) => link(`#norms=${enc(s.id)}`, s.title, s.id === at.value)).join("")) : "")
    + `<h2>Agents</h2>` + agents.map((a) => {
      const mine = W.pages.filter((x) => x.agent === a);
      return link(`#agent=${enc(a)}`, nameOf(a), at.kind === "agent" && at.value === a, mine.length)
        + (a === agent ? under([...mine].sort(byTitle).map((x) => link(pageURL(x), x.title, x === p)).join("")) : "");
    }).join("")
    + (top.length ? `<h2>Topics</h2>` + top.map(([w, ps]) => link(`#topic=${enc(w)}`, titled(w), at.kind === "topic" && at.value === w, ps.length)).join("")
      + (W.topics.size > top.length ? link("#topics", "All topics", at.kind === "topics", W.topics.size) : "") : "");
  $("#contents .on")?.scrollIntoView({ block: "nearest" });
}

function show({ keep = false } = {}) {
  const at = place(); const p = at.kind === "page" ? W.byKey.get(at.value) : null;
  W.editing = false; W.at = location.href; W.from = p?.agent || null; W.here = p?.key || null;
  const html = at.kind === "page" ? (p ? memoryPage(p) : head(esc(titled(at.value.split("/").pop()))) + `<p class="wiki-lede">There is no such page. It may have been merged into another or archived; try a search.</p>`)
    : at.kind === "norms" ? normsPage(at.value) : at.kind === "agent" ? agentPage(at.value)
    : at.kind === "topic" ? topicPage(at.value) : at.kind === "topics" ? topicsPage()
    : at.kind === "find" && at.value.trim() ? findPage(at.value.trim()) : homePage();
  const main = $("#page"); const scroll = main.scrollTop;
  main.innerHTML = html; main.scrollTop = keep ? scroll : 0;
  document.title = `${$("h1", main)?.textContent || "Wiki"} — a-team`;
  if (at.kind !== "find" && document.activeElement !== $("#find")) $("#find").value = "";
  if (at.kind === "find" && document.activeElement !== $("#find")) $("#find").value = at.value;
  contents(at);
}

// --- editing, in place ------------------------------------------------------------------

function edit() {
  const at = place(); const p = at.kind === "page" ? W.byKey.get(at.value) : null;
  const s = at.kind === "norms" ? W.sections.find((x) => x.id === at.value) : null;
  const was = p ? p.body : s ? W.raw.norms.split("\n").slice(s.start, s.end).join("\n").trimEnd() : W.raw.norms;
  W.editing = true;
  const main = $("#page");
  main.innerHTML = head(p ? esc(p.title) : s ? esc(s.title) : "Norms") + `<form class="wiki-edit">
    ${p ? `<label for="e-desc">When it applies. The agent chooses what to read by this line.</label><input id="e-desc" type="text" name="description" value="${esc(p.description || "")}">` : ""}
    <label for="e-text">Text</label><textarea id="e-text" name="text">${esc(was)}</textarea>
    ${p ? `<div class="row"><label><input type="checkbox" name="principle" ${p.kind === "principle" ? "checked" : ""}> A principle</label>
      <label><input type="checkbox" name="pinned" ${p.pinned ? "checked" : ""}> Pinned: shown on every wake</label></div>` : ""}
    <div class="row"><button class="btn">Save</button><button type="button" class="btn ghost" data-cancel>Cancel</button></div></form>`;
  main.scrollTop = 0; $("#e-text").focus({ preventScroll: true });
  $("[data-cancel]", main).onclick = () => show();
  $("form", main).onsubmit = async (e) => {
    e.preventDefault(); const fd = new FormData(e.target); const text = String(fd.get("text")).replace(/\r\n/g, "\n");
    const button = $("button.btn", e.target); button.disabled = true;
    try {
      // The agents write here too: do not save over what changed meanwhile.
      const now = await api(`/api/wiki?team=${enc(W.team)}`);
      const same = p ? now.memories[p.agent]?.find((m) => m.name === p.name)?.content === p.content : now.norms === W.raw.norms;
      if (!same) throw new Error("This page changed while you were editing. Copy your text, reload, and make the change again.");
      if (p) await api("/api/memory", { action: "save", agent: p.agent, name: p.name, description: fd.get("description"), content: text,
                                        pinned: fd.has("pinned"), kind: fd.has("principle") ? "principle" : "detail" });
      else {
        const lines = W.raw.norms.split("\n");
        await api("/api/norms", { text: s ? [...lines.slice(0, s.start), text.trimEnd(), "", ...lines.slice(s.end)].join("\n") : text });
      }
      const title = s && text.match(/^#+ +(.*)$/m)?.[1];
      await fetchAll();
      if (title && slug(title) !== s.id) history.replaceState(null, "", `#norms=${enc(slug(title))}`);
      show(); toast("Saved");
    } catch (err) { button.disabled = false; toast(err.message, true); }
  };
}

// --- loading ----------------------------------------------------------------------------

async function fetchAll() {
  const q = `team=${enc(W.team)}`;
  const team = W.team;
  const [state, raw] = await Promise.all([api(`/api/state?${q}&quick=1`), api(`/api/wiki?${q}`)]);
  if (team !== W.team) return;                // another team was opened meanwhile
  W.state = state; W.loaded = Date.now(); index(raw);
}
async function openTeam() {
  try { localStorage.setItem("agychat.team", JSON.stringify(W.team)); } catch {}
  renderNav("wiki", W.team, () => { if (!W.editing) show({ keep: true }); });
  await fetchAll(); show();
}
// May the page be left? A page being edited is asked about first.
function leave() {
  if (W.editing && !confirm("Leave without saving?")) return false;
  W.editing = false; return true;
}
const teamHere = () => new URLSearchParams(location.search).get("team");
// Every move lands here: a link followed, Back, Forward.
window.addEventListener("popstate", () => {
  if (!leave()) return history.pushState(null, "", W.at);
  if (teamHere() && teamHere() !== W.team && [...$("#team").options].some((o) => o.value === teamHere())) {
    W.team = $("#team").value = teamHere(); return void openTeam().catch((err) => toast(err.message, true));
  }
  document.body.classList.remove("browsing"); $("#menu").setAttribute("aria-expanded", "false");
  if (W.raw) show();
  if (document.activeElement !== $("#find")) $("#page").focus({ preventScroll: true });
});
// Back after a while: what the agents have written since.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && W.raw && !W.editing && Date.now() - W.loaded > 60000)
    fetchAll().then(() => { if (!W.editing) show({ keep: true }); }).catch(() => {});
});
$("#find").oninput = (e) => {
  const v = e.target.value.trim(); if (!W.raw) return;
  if (!leave()) { e.target.value = ""; return; }
  // One history entry for a search, not one a letter.
  const to = v ? `#find=${enc(v)}` : "#";
  if (place().kind === "find") history.replaceState(null, "", location.pathname + location.search + to); else history.pushState(null, "", location.pathname + location.search + to);
  show();
};
$("#find").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); document.body.classList.remove("browsing"); $("#page .wiki-list a")?.focus(); } };
$("#menu").onclick = () => $("#menu").setAttribute("aria-expanded", String(document.body.classList.toggle("browsing")));
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey && !e.target.closest("input, textarea, select")) { e.preventDefault(); $("#find").focus(); $("#find").select(); }
});
window.addEventListener("beforeunload", (e) => { if (W.editing) e.preventDefault(); });
document.addEventListener("click", async (e) => {
  if (e.target.closest("[data-edit]")) return edit();
  const f = e.target.closest(".pill-file");
  if (!f) return;
  const url = RenderCtx.fileURL(f.dataset.path);
  const r = await fetch(url).catch(() => null);
  if (r?.ok) window.open(url, "_blank", "noopener");
  else toast((await r?.json().catch(() => null))?.error || "Could not open that file", true);
});

(async () => {
  const { teams } = await api("/api/teams");
  const sel = $("#team");
  sel.innerHTML = teams.map((t) => `<option value="${esc(t.name)}">${esc(t.name)}</option>`).join("");
  let saved = null; try { saved = JSON.parse(localStorage.getItem("agychat.team")); } catch {}
  const want = new URLSearchParams(location.search).get("team") || saved;
  W.team = teams.some((t) => t.name === want) ? want : teams[0]?.name;
  if (!W.team) { $("#page").innerHTML = `<div class="empty">No teams yet. <a href="/">Start one in Chat.</a></div>`; return; }
  sel.value = W.team;
  sel.onchange = (e) => {
    if (!leave()) { sel.value = W.team; return; }
    W.team = e.target.value; history.pushState(null, "", `/wiki?team=${enc(W.team)}`); openTeam().catch((err) => toast(err.message, true));
  };
  if (new URLSearchParams(location.search).get("team") !== W.team) history.replaceState(null, "", `/wiki?team=${enc(W.team)}${location.hash}`);
  await openTeam();
})().catch((e) => { $("#page").innerHTML = `<div class="empty">${esc(e.message)}</div>`; });
