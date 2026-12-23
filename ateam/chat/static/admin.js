/* a-team's admin page: agents, norms, memories, update and restart.
   Reads and writes go through the server, which goes through ateam.actions. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const S = { teams: [], team: null, admin: null, tab: "agents", memories: [], updatePoll: null };

function load(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } }
function save(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} }
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const list = (v) => Array.isArray(v) ? v.join(", ") : (v || "");

async function api(path, body) {
  const opt = body ? { method: "POST", headers: { "Content-Type": "application/json" },
                       body: JSON.stringify({ team: S.team, ...body }) } : {};
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  if (!r.ok || j.error) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}
const q = (o) => new URLSearchParams({ team: S.team, ...o }).toString();

function toast(text, err) {
  const t = $("#toast"); t.textContent = text; t.className = "toast" + (err ? " err" : "");
  clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.add("hidden"), err ? 6000 : 2500);
}

function modal(html, onSubmit) {
  $("#modal-card").innerHTML = `<form>${html}<div class="modal-actions"><button type="button" class="btn ghost" data-cancel>Cancel</button><button class="btn">Save</button></div></form>`;
  $("#modal").classList.remove("hidden");
  const form = $("#modal-card form");
  form.querySelector("[data-cancel]").onclick = () => $("#modal").classList.add("hidden");
  form.onsubmit = async (e) => { e.preventDefault(); try { await onSubmit(new FormData(form)); $("#modal").classList.add("hidden"); } catch (err) { toast(err.message, true); } };
  form.querySelector("input,textarea")?.focus();
}

// --- tabs and team ------------------------------------------------------------------

function showTab(tab) {
  S.tab = tab; save("agychat.adminTab", tab);
  document.querySelectorAll(".admin-tabs .tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".pane").forEach((p) => p.classList.toggle("hidden", p.id !== `tab-${tab}`));
  history.replaceState(null, "", `?team=${encodeURIComponent(S.team)}#${tab}`);
  if (tab === "memories") loadMemories();
  if (tab === "update") refreshVersions();
  if (tab === "tasks") showLevels();
}
document.querySelectorAll(".admin-tabs .tab").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));

async function openTeam() {
  save("agychat.team", S.team);
  renderNav("admin", S.team);
  document.title = `${S.team} — admin — a-team`;
  S.admin = await api(`/api/admin?${q({})}`);
  renderAgents(); renderNorms();
  $("#mem-agent").innerHTML = S.admin.agents.map((a) => `<option>${esc(a.name)}</option>`).join("");
  showTab(S.tab);
}
$("#team").onchange = (e) => { S.team = e.target.value; openTeam(); };

// --- agents -------------------------------------------------------------------------

// Pictures: click one to choose a file; "remove" clears it.
function picHTML(who) {
  const has = (S.admin.avatars || {})[who];
  const label = who === "user" ? "you" : who;
  return `<span class="pic" data-pic="${esc(who)}" title="${has ? "Change" : "Set"} ${esc(label)}'s picture">${has
    ? `<img src="/api/avatar?${q({ who })}&v=${Date.now()}" alt="">` : esc(label[0] || "?").toUpperCase()}</span>`
    + (has ? ` <button class="link small-link" data-unpic="${esc(who)}">remove</button>` : "");
}
document.addEventListener("click", async (e) => {
  const set = e.target.closest("[data-pic]");
  if (set) { S.picFor = set.dataset.pic; return $("#pic-file").click(); }
  const un = e.target.closest("[data-unpic]");
  if (un) { try { await api("/api/avatar", { who: un.dataset.unpic }); await openTeam(); } catch (err) { toast(err.message, true); } }
});
$("#pic-file").onchange = async (e) => {
  const f = e.target.files[0]; e.target.value = ""; if (!f) return;
  const data = await new Promise((ok) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1]); r.readAsDataURL(f); });
  const ext = "." + ((f.name.split(".").pop() || "png").toLowerCase());
  try { await api("/api/avatar", { who: S.picFor, data, ext }); toast("picture saved"); await openTeam(); }
  catch (err) { toast(err.message, true); }
};

// What channel membership costs: posts that wake nobody, carried by later wakes.
function renderQuiet() {
  const q = S.admin.quiet_mail;
  if (!q) { $("#quiet").textContent = "Needs a newer a-team."; return; }
  if (!q.turns_with_quiet) { $("#quiet").textContent = `No quiet channel mail on ${q.turns} turns in the last ${q.days} days.`; return; }
  const share = q.share == null ? "" : `, ${(q.share * 100).toFixed(1)}% of uncached input`;
  const top = Object.entries(q.channels).slice(0, 8).map(([c, b]) => `${c === "direct" ? "direct" : "#" + c} ~${Math.round(b / 4).toLocaleString()}`).join(" · ");
  $("#quiet").innerHTML = `Last ${q.days} days: ${q.msgs} posts that mentioned nobody reached agents on ${q.turns_with_quiet} of ${q.turns} turns, about ${q.est_tokens.toLocaleString()} tokens${share}. Each then stays in context, re-read at the cached rate, until compaction.<br>Tokens by channel: ${esc(top)}`;
}

// The roster's operator: the name shown on what you post, whatever login
// a-team was started under, and the handles agents may @ you by.
function renderMe() {
  const op = S.admin.operator || {}; const login = S.admin.operator_author || "";
  const form = $("#me-form");
  $("[name=name]", form).value = op.name || "";
  $("[name=handles]", form).value =(op.handles || []).filter((h) => h.toLowerCase() !== (op.name || "").toLowerCase()).join(", ");
  $("#me-note").textContent = `a-team records your posts as ${login || "the operator"}`
    + (op.name ? `; they are shown as ${op.name}.` : `, and shows them that way until you give a name.`);
}
$("#me-form").onsubmit = async (e) => {
  e.preventDefault(); const fd = new FormData(e.target);
  try {
    const op = await api("/api/operator", { name: fd.get("name"), handles: String(fd.get("handles") || "").split(",") });
    toast(op.name ? `you are shown as ${op.name}` : "name cleared"); await openTeam();
  } catch (err) { toast(err.message, true); }
};

// The model that judges memory recall and triggers (roster memory_recall).
function renderJudge() {
  const j = S.admin.judge || {}; const form = $("#judge-form");
  const input = $("[name=model]", form);
  input.value = j.model || ""; input.placeholder = j.default ? `default: ${j.default}` : "";
  input.disabled = !j.on; $("button", form).disabled = !j.on;
  $("#judge-note").textContent = !j.on ? "Memory recall is off on this team, so nothing is judged."
    : `Judging on ${j.model || j.default}` + (j.via === "openai" && j.base_url ? ` through ${j.base_url}`
      : j.via ? ` (${Array.isArray(j.via) ? "a command" : j.via})` : "") + ".";
}
$("#judge-form").onsubmit = async (e) => {
  e.preventDefault(); const fd = new FormData(e.target);
  try {
    const j = await api("/api/judge", { model: fd.get("model") });
    toast(`judge: ${j.model || j.default}`); await openTeam();
  } catch (err) { toast(err.message, true); }
};

// Models that share a quota (ateam.pools): the roster's, with what is known of each.
const when = (iso) => (iso ? fmtTime(Date.parse(iso) / 1000, iso, "short") : "");
const listOf = (v) => String(v || "").split(",").map((x) => x.trim()).filter(Boolean);
function poolLeft(p) {
  if (p.out) return `<strong>used up</strong> <span class="sub">${p.reset_known ? "back" : "tried again"} ${esc(when(p.until))}</span>`;
  if (p.remaining == null) return `<span class="sub">not known</span>`;
  return `${Math.round(p.remaining * 100)}%${p.resets_at ? ` <span class="sub">resets ${esc(when(p.resets_at))}</span>` : ""}`;
}
function poolRecord(p) {
  const s = p.stats; if (!s) return `<span class="sub">no record yet</span>`;
  const tip = `${s.times_out} times, ${(s.out_s / 3600).toFixed(1)} hours in all`;
  return `<span title="${esc(tip)}">${s.days_out} of ${s.days} days</span>`
    + (s.resets ? ` <span class="sub" title="Average left when its window reset, over ${s.resets} resets">${Math.round(s.unused * 100)}% unused</span>` : "");
}
function renderPools() {
  const st = S.admin.pools || { pools: [], unpooled: [], fallback_models: [], priority: {} };
  $("#pools").innerHTML = st.pools.map((p) => `<tr data-name="${esc(p.name)}">
    <td class="name">${esc(p.name)}</td>
    <td data-label="Models" title="${esc(p.offered.length ? `Offered now: ${p.offered.join(", ")}` : "")}"><input type="text" data-f="models" value="${esc(p.models.join(", "))}"></td>
    <td data-label="Window"><input type="text" data-f="window" value="${esc(p.window ?? "")}" placeholder="not set" size="6"></td>
    <td data-label="Keep for priority"><input type="text" data-f="reserve" value="${p.reserve ? Math.round(p.reserve * 100) + "%" : ""}" placeholder="none" size="6"></td>
    <td data-label="Left">${poolLeft(p)}</td><td data-label="Ran out">${poolRecord(p)}</td>
    <td class="row-actions"><button class="btn small hidden" data-act="save">Save</button>
      <button class="btn small ghost" data-act="remove">Remove</button></td></tr>`).join("")
    || `<tr><td colspan="7" class="sub">None: a model that refuses is passed over by itself, for ten minutes.</td></tr>`;
  const notes = [st.error && `Not read: ${st.error}.`,
    st.unpooled.length && `Offered but in no pool: ${st.unpooled.join(", ")}.`,
    st.pools.length && !st.fallback_models.length && "No fallbacks are named, so agents on an empty pool wait for it.",
    st.pools.some((p) => p.reserve && p.remaining == null) && "Nothing says how much is left, so nothing is kept for priority work yet."];
  $("#pools-note").textContent = notes.filter(Boolean).join(" ");
  const form = $("#pool-rules"); const pr = st.priority || {};
  $("[name=fallback]", form).value = st.fallback_models.join(", ");
  $("[name=user]", form).checked = !!pr.user; $("[name=agents]", form).value = (pr.agents || []).join(", ");
  $("[name=tasks]", form).value = (pr.tasks || []).length ? String(Math.min(2, Math.max(...pr.tasks.map((t) => +t.slice(1))))) : "";
}
// Saved whole, from the roster's own entries, so what the table does not show is kept.
async function savePools(change, said) {
  const pools = structuredClone(S.admin.model_pools || {});
  try { change(pools); await api("/api/pools", { pools }); toast(said); await openTeam(); }
  catch (err) { toast(err.message, true); }
}
$("#pools").addEventListener("input", (e) => {
  const tr = e.target.closest("tr"); tr.classList.add("dirty"); tr.querySelector("[data-act=save]")?.classList.remove("hidden");
});
$("#pools").addEventListener("click", (e) => {
  const btn = e.target.closest("button"); if (!btn) return;
  const tr = btn.closest("tr"); const name = tr.dataset.name; const val = (f) => $(`[data-f=${f}]`, tr).value.trim();
  if (btn.dataset.act === "remove") {
    if (!confirm(`Remove the ${name} pool? Its models go back to being passed over one at a time. Its record is kept.`)) return;
    return void savePools((p) => { delete p[name]; }, `${name} removed`);
  }
  savePools((p) => {
    const old = p[name] && !Array.isArray(p[name]) && typeof p[name] === "object" ? p[name] : {};
    const keep = val("reserve").replace("%", ""); const share = Number(keep) / 100;
    if (keep && !(share >= 0 && share < 1)) throw new Error("Keep for priority is a percentage under 100");
    p[name] = { ...old, models: listOf(val("models")), window: val("window") || undefined, reserve: share || undefined };
  }, `${name} saved`);
});
$("#add-pool").onsubmit = async (e) => {
  e.preventDefault(); const fd = new FormData(e.target); const name = String(fd.get("name")).trim();
  await savePools((p) => {
    if (p[name]) throw new Error(`There is a ${name} pool already`);
    p[name] = { models: listOf(fd.get("models")), window: String(fd.get("window") || "").trim() || undefined };
    e.target.reset();
  }, `${name} added`);
};
$("#pool-rules").onsubmit = async (e) => {
  e.preventDefault(); const fd = new FormData(e.target); const upto = fd.get("tasks");
  try {
    await api("/api/pools", { fallback_models: listOf(fd.get("fallback")),
      priority: { user: fd.has("user"), agents: listOf(fd.get("agents")),
                  tasks: upto === "" ? [] : Array.from({ length: +upto + 1 }, (_, i) => `P${i}`) } });
    toast("saved"); await openTeam();
  } catch (err) { toast(err.message, true); }
};

// The roster's people, and the a-chat links (the app's, not the team's).
function renderPeople() {
  const rows = (S.admin.people || []).map((p) => `<tr data-name="${esc(p.name)}">
    <td class="name">${esc(p.name)}</td>
    <td data-label="Handles"><input type="text" data-f="handles" value="${esc(p.handles.filter((h) => h.toLowerCase() !== p.name.toLowerCase()).join(", "))}" placeholder="none"></td>
    <td data-label="About"><input type="text" data-f="about" value="${esc(p.about)}" placeholder="nothing yet"></td>
    <td data-label="Link">${p.link ? "yes" : "none"}</td>
    <td class="row-actions"><button class="btn small hidden" data-act="save">Save</button>
      <button class="btn small ghost" data-act="link">${p.link ? "New link" : "Make link"}</button>
      ${p.link ? `<button class="btn small ghost" data-act="unlink">End link</button>` : ""}
      <button class="btn small ghost" data-act="remove">Remove</button></td></tr>`);
  const loose = (S.admin.links || []).map((n) => `<tr data-name="${esc(n)}">
    <td class="name">${esc(n)}</td><td colspan="2" class="sub">has a link but is not on this team.s roster: what they post here reaches agents as yours, under their name</td>
    <td>yes</td><td class="row-actions"><button class="btn small ghost" data-act="unlink">End link</button></td></tr>`);
  $("#people").innerHTML = rows.concat(loose).join("") || `<tr><td colspan="5" class="sub">Nobody yet.</td></tr>`;
}
function showLink(r) {
  $("#link-url").value = `${location.origin}/?token=${r.token}`;
  $("#link-note").textContent = `${r.name}'s link, shown once. ${r.warning}`;
  $("#link-out").classList.remove("hidden"); $("#link-url").select();
}
$("#people").addEventListener("input", (e) => {
  const tr = e.target.closest("tr"); tr.classList.add("dirty"); tr.querySelector("[data-act=save]")?.classList.remove("hidden");
});
$("#people").addEventListener("click", async (e) => {
  const btn = e.target.closest("button"); if (!btn) return;
  const tr = btn.closest("tr"); const name = tr.dataset.name; const act = btn.dataset.act;
  try {
    if (act === "save") {
      await api("/api/person", { action: "set", name, handles: $("[data-f=handles]", tr).value, about: $("[data-f=about]", tr).value });
      toast(`${name} saved`);
    } else if (act === "link") {
      if (btn.textContent === "New link" && !confirm(`Make a new link for ${name}? Their old one stops working.`)) return;
      showLink(await api("/api/person", { action: "link", name }));
    } else if (act === "unlink") {
      if (!confirm(`End ${name}'s link? It stops working at once, on every team.`)) return;
      await api("/api/person", { action: "unlink", name }); toast(`${name}'s link ended`);
    } else if (act === "remove") {
      if (!confirm(`Take ${name} off this team? Their mailbox and what they wrote stay. A link they have keeps working, and what they post here then reaches agents as yours; end it too if they should not post.`)) return;
      await api("/api/person", { action: "remove", name }); toast(`${name} removed`);
    }
    await openTeam();
  } catch (err) { toast(err.message, true); }
});
$("#add-person").onsubmit = async (e) => {
  e.preventDefault(); const fd = new FormData(e.target);
  try {
    const p = await api("/api/person", { action: "set", name: fd.get("name"), about: fd.get("about") });
    toast(`${p.name} added`); e.target.reset(); await openTeam();
  } catch (err) { toast(err.message, true); }
};

function renderAgents() {
  renderQuiet(); renderMe(); renderJudge(); renderPools(); renderPeople();
  $("#me-pic").innerHTML = picHTML("user");
  $("#agents").innerHTML = S.admin.agents.map((a) => `<tr data-name="${esc(a.name)}">
    <td data-label="Picture">${picHTML(a.name)}</td>
    <td class="name">${esc(a.name)}</td>
    <td data-label="Role"><input type="text" data-f="role" value="${esc(a.role)}"></td>
    <td data-label="Default model"><input type="text" data-f="model" value="${esc(a.model)}" placeholder="runner default"></td>
    <td data-label="Memory model"><input type="text" data-f="memory_model" value="${esc(a.memory_model)}" placeholder="${esc(S.admin.memory_model || "same")}" title="Model for distill, memory review and retro turns"></td>
    <td data-label="Principal"><input type="checkbox" data-f="is_principal" ${a.is_principal ? "checked" : ""} title="Faces the user and gates what reaches them"></td>
    <td data-label="Tools off"><input type="text" data-f="tools_off" value="${esc(list(a.tools_off))}" placeholder="none"></td>
    <td data-label="Alias"><input type="text" data-f="alias" value="${esc(a.alias)}" placeholder="none" title="The name it is shown by, and answers to as @alias"></td>
    <td class="row-actions"><button class="btn small hidden" data-act="save">Save</button>
      <button class="btn small ghost" data-act="remove">Remove</button></td></tr>`).join("")
    || `<tr><td colspan="9" class="sub">No agents on the roster.</td></tr>`;
}
$("#agents").addEventListener("input", (e) => {
  const tr = e.target.closest("tr"); tr.classList.add("dirty"); tr.querySelector("[data-act=save]").classList.remove("hidden");
});
$("#agents").addEventListener("click", async (e) => {
  const btn = e.target.closest("button"); if (!btn) return;
  const tr = btn.closest("tr"); const name = tr.dataset.name;
  try {
    if (btn.dataset.act === "save") {
      const body = { action: "update", name };
      tr.querySelectorAll("[data-f]").forEach((el) => { body[el.dataset.f] = el.type === "checkbox" ? el.checked : el.value; });
      await api("/api/agent", body);
      toast(`${name} saved`);
    } else if (btn.dataset.act === "remove") {
      if (!confirm(`Remove ${name} from the team? A turn it is running is cancelled. Its memories and history stay on disk; adding it back by the same name picks them up.`)) return;
      await api("/api/agent", { action: "remove", name });
      toast(`${name} removed`);
    }
    await openTeam();
  } catch (err) { toast(err.message, true); }
});
$("#add-agent").onsubmit = async (e) => {
  e.preventDefault(); const fd = new FormData(e.target);
  try {
    const r = await api("/api/agent", { action: "add", name: fd.get("name"), role: fd.get("role"),
                                         model: fd.get("model"), all_channels: !!fd.get("all_channels") });
    toast(`${r.name} added` + (r.channels?.length ? ` to ${r.channels.map((c) => "#" + c).join(", ")}` : ""));
    e.target.reset(); await openTeam();
  } catch (err) { toast(err.message, true); }
};

// --- norms --------------------------------------------------------------------------

function renderNorms() {
  $("#norms").value = S.admin.norms || "";
  $("#norms-state").textContent = S.admin.norms ? "" : "No NORMS.md yet.";
  loadCandidates();
}
async function loadCandidates() {
  let groups = [];
  try { groups = (await api(`/api/norm_candidates?${q({})}`)).groups; } catch (err) { toast(err.message, true); }
  S.candidates = groups;
  $("#candidates").innerHTML = groups.map((g, i) => `<div class="card"><div class="head">
      <strong>${esc(g.agents.join(", "))}</strong><span class="sub"> · ${esc(g.terms.slice(0, 6).join(", "))}</span>
      <button class="btn small ghost" data-draft="${i}" style="float:right">Draft</button></div>
      <ul>${g.memories.map((m) => `<li><strong>${esc(m.agent)}</strong>: ${esc(m.name)} <span class="sub">— ${esc(m.description)}</span></li>`).join("")}</ul></div>`).join("")
    || `<p class="sub">None: no lesson is in three or more agents' memories in similar words.</p>`;
}
$("#candidates").addEventListener("click", (e) => {
  const i = e.target.closest("[data-draft]")?.dataset.draft; if (i == null) return;
  const g = S.candidates[+i]; const ta = $("#norms");
  const line = `- ${g.memories[0].description} (learned separately by ${g.agents.join(", ")}: rewrite as the rule you want)`;
  ta.value = ta.value.replace(/\s*$/, "\n") + line + "\n";
  ta.focus(); ta.scrollTop = ta.scrollHeight;
  $("#norms-state").textContent = "unsaved changes"; window.scrollTo(0, 0);
});
$("#norms").oninput = () => { $("#norms-state").textContent = "unsaved changes"; };
$("#save-norms").onclick = async () => {
  try { await api("/api/norms", { text: $("#norms").value }); $("#norms-state").textContent = "saved"; toast("norms saved"); }
  catch (err) { toast(err.message, true); }
};

// --- memories -------------------------------------------------------------------------

const day = (ts) => (ts || "").slice(0, 10);
const recallOf = (m) => S.mem?.recall?.memories?.[m.name] || {};
function memoryMeta(m) {
  const since = m.created ? day(m.created) : m.known_since ? `before ${day(m.known_since)}` : "?";
  const r = recallOf(m);
  const recalled = r.offered ? ` · recalled ${r.offered}×, last ${esc(day(r.last_offered))}` : "";
  const missed = r.missed ? ` · <span class="state-bad">missed ${r.missed}×</span>` : "";
  const used = r.used ? ` · used ${r.used}×` : "";
  const ignored = r.ignored ? ` · <span class="state-bad">ignored ${r.ignored}×</span>` : "";
  return `since ${esc(since)} · ${m.revisions || 0} revision${m.revisions === 1 ? "" : "s"} · `
    + `${m.reads ? `${m.reads} read${m.reads === 1 ? "" : "s"}, last ${esc(day(m.last_read))}` : `<span class="state-warn">never read</span>`}`
    + recalled + used + ignored + missed + memoryOrigin(m);
}
function memoryOrigin(m) {
  const from = m.origin?.by ? ` · saved by ${esc(m.origin.by)}`
    : m.origin?.from?.length ? ` · saved on a turn from ${esc(m.origin.from.join(", "))}` : "";
  const read = m.outside?.length
    ? ` · <span class="state-warn" title="This agent had read this outside content when it saved the memory. Saving the memory yourself clears the mark.">read outside: ${esc(m.outside.join(", "))}</span>` : "";
  return from + read;
}
const PLURALS = { memory: "memories", miss: "misses" };
const plural = (n, w) => `${n} ${n === 1 ? w : PLURALS[w] || w + "s"}`;
function renderRecall() {
  const box = $("#recall"); const r = S.mem?.recall;
  if (!r || (!r.enabled && !r.days.some((d) => d.wakes || d.misses))) {
    box.classList.toggle("hidden", !r);
    if (r) box.innerHTML = `<div class="recall-head"><strong>Recall</strong><span class="sub">Off for this team. With
      <code>"memory_recall": true</code> in the roster, each wake is offered the agent's own memories that bear on it.</span></div>`;
    return;
  }
  box.classList.remove("hidden");
  const days = r.days; const top = Math.max(1, ...days.map((d) => d.wakes));
  const tot = days.reduce((a, d) => ({ wakes: a.wakes + d.wakes, offered: a.offered + d.offered,
    memories: a.memories + d.memories, misses: a.misses + d.misses, errors: a.errors + d.errors }),
    { wakes: 0, offered: 0, memories: 0, misses: 0, errors: 0 });
  const cols = days.map((d) => {
    const tip = `${d.day}: ${plural(d.wakes, "wake")}, ${d.offered} offered memories (${plural(d.memories, "memory")}), `
      + `${plural(d.misses, "miss")}${d.errors ? `, ${plural(d.errors, "judge error")}` : ""}`;
    const h = (n) => `${(64 - 2) * n / top}px`;
    return `<div class="recall-day" title="${esc(tip)}">
      <div class="col">${d.wakes - d.offered ? `<span class="none" style="height:${h(d.wakes - d.offered)}"></span>` : ""}${d.offered ? `<span class="offered" style="height:${h(d.offered)}"></span>` : ""}</div>
      <div class="miss">${d.misses ? `<i></i>${d.misses > 1 ? d.misses : ""}` : ""}</div>
      <div class="lbl">${esc(d.day.slice(8))}</div></div>`;
  }).join("");
  const misses = (r.misses || []).map((x) => `<li><strong>${esc(x.memory || "?")}</strong>
    <span class="sub">${esc(x.ts || "")}${x.learned?.length ? ` · learned: ${esc(x.learned.slice(0, 8).join(", "))}` : ""}</span>
    ${x.correction ? `<div class="sub">“${esc(x.correction.slice(0, 200))}”</div>` : ""}</li>`).join("");
  const c = r.checks || {}; const checked = (c.used || 0) + (c.ignored || 0) + (c.overruled || 0);
  const useLine = checked ? `<div class="sub">Of ${plural(checked, "offer")} checked on real turns: ${c.used || 0} used, ${c.ignored || 0} ignored, ${c.overruled || 0} overruled on visible evidence.</div>` : "";
  const ignoredList = (r.ignored || []).map((x) => `<li><strong>${esc(x.memory || "?")}</strong>
    <span class="sub">${esc(x.ts || "")}</span>
    ${x.correction ? `<div class="sub">“${esc(x.correction.slice(0, 200))}”</div>` : ""}</li>`).join("");
  box.innerHTML = `<div class="recall-head"><strong>Recall, last ${days.length} days</strong>
      <span class="sub">${plural(tot.wakes, "wake")}; ${tot.offered} offered ${plural(tot.memories, "memory")}; ${plural(tot.misses, "miss")}${tot.errors ? `; ${plural(tot.errors, "judge error")}` : ""}${r.enabled ? "" : " · now off"}</span>
      <span class="recall-legend"><span><i style="background:var(--accent)"></i>memories offered</span>
        <span><i style="background:var(--line)"></i>nothing offered</span>
        <span><i class="miss" style="background:var(--bad)"></i>miss</span></span></div>
    <div class="recall-chart" role="img" aria-label="Wakes per day for the last ${days.length} days, split by whether memories were offered">${cols}</div>
    ${useLine}
    ${misses ? `<details><summary class="sub">Recent misses: a correction restated a memory the agent was not shown</summary><ul class="recall-misses">${misses}</ul></details>` : ""}
    ${ignoredList ? `<details><summary class="sub">Shown and still corrected: a correction restated a memory the agent had in front of it</summary><ul class="recall-misses">${ignoredList}</ul></details>` : ""}`;
}
async function loadMemories() {
  const agent = $("#mem-agent").value; if (!agent) { $("#memories").innerHTML = ""; return; }
  let r;
  try { r = await api(`/api/memories?${q({ agent })}`); }
  catch (err) { toast(err.message, true); r = { memories: [], archived: [], reviews: [] }; }
  S.mem = r; renderRecall(); renderMemories();
}
function renderMemories() {
  const r = S.mem || { memories: [], archived: [], reviews: [] }; const agent = $("#mem-agent").value;
  const sorts = {
    name: (a, b) => a.name.localeCompare(b.name),
    least: (a, b) => (a.reads || 0) - (b.reads || 0) || a.name.localeCompare(b.name),
    most: (a, b) => (b.reads || 0) - (a.reads || 0),
    oldest: (a, b) => String(a.created || a.known_since || "").localeCompare(String(b.created || b.known_since || "")),
    revised: (a, b) => (b.revisions || 0) - (a.revisions || 0),
    recalled: (a, b) => (recallOf(b).offered || 0) - (recallOf(a).offered || 0) || a.name.localeCompare(b.name),
    missed: (a, b) => (recallOf(b).missed || 0) - (recallOf(a).missed || 0) || a.name.localeCompare(b.name),
  };
  S.memories = [...r.memories].filter((m) => !$("#mem-unread").checked || !m.reads).sort(sorts[$("#mem-sort").value] || sorts.name);
  const unread = r.memories.filter((m) => !m.reads).length;
  $("#mem-summary").textContent = r.memories.length
    ? `${r.memories.length} memories; ${unread} never read back.` + (r.review_queued ? " A review is queued." : "") : "";
  $("#review-now").disabled = !!r.review_queued || !r.memories.length;
  $("#memories").innerHTML = S.memories.map((m, i) => `<div class="card memory" data-i="${i}">
    <div class="head"><span class="name">${m.pinned ? '<span title="Pinned: shown, short, on every wake">📌 </span>' : ""}${esc(m.name)}${m.kind === "principle" ? ' <span class="sub" title="A principle: judged on its own bar by recall">principle</span>' : ""}</span><span class="desc">${esc(m.description)}</span>
      <button class="btn small ghost" data-act="edit">Edit</button><button class="btn small ghost" data-act="delete">Delete</button></div>
    <div class="meta">${memoryMeta(m)}${m.why ? ` · why: ${esc(m.why)}` : ""}</div>
    <pre>${esc(m.content)}</pre></div>`).join("") || `<p class="sub">${esc(agent)} has saved nothing${$("#mem-unread").checked ? " unread" : ""}.</p>`;
  $("#reviews").innerHTML = (r.reviews || []).map((v) => `<div class="card"><div class="head"><strong>${esc(v.ts)}</strong>
      <span class="sub"> by ${esc(v.by || "?")} · ${v.before} → ${v.after} · ${v.removed?.length || 0} removed, ${v.added?.length || 0} new, ${v.rewritten?.length || 0} rewritten${v.failed ? ' · <span class="state-bad">failed</span>' : ""}</span></div>
      ${v.summary ? `<pre>${esc(v.summary)}</pre>` : ""}</div>`).join("") || `<p class="sub">No reviews yet.</p>`;
  $("#archive").innerHTML = (r.archived || []).map((d) => `<div class="card memory">
      <div class="head"><span class="name">${esc(d.name)}</span><span class="desc">${esc(d.reason)} · ${esc(d.archived)} · by ${esc(d.by)}</span>
      <button class="btn small ghost" data-restore="${esc(d.id)}">Restore</button></div>
      <details><summary class="sub">${esc(d.description)}</summary><pre>${esc(d.content)}</pre></details></div>`).join("")
    || `<p class="sub">Nothing archived.</p>`;
}
$("#mem-sort").onchange = renderMemories;
$("#mem-unread").onchange = renderMemories;
$("#review-now").onclick = async () => {
  const agent = $("#mem-agent").value;
  if (!confirm(`Ask ${agent} to review its memories? It is one turn, run by the supervisor when ${agent} is between turns. Anything it removes is archived.`)) return;
  try { await api("/api/memory", { action: "review", agent }); toast("review queued"); await loadMemories(); }
  catch (err) { toast(err.message, true); }
};
$("#archive").addEventListener("click", async (e) => {
  const id = e.target.closest("[data-restore]")?.dataset.restore; if (!id) return;
  try { await api("/api/memory", { action: "restore", agent: $("#mem-agent").value, id }); toast("restored"); await loadMemories(); }
  catch (err) { toast(err.message, true); }
});
$("#mem-agent").onchange = loadMemories;
function memoryModal(m) {
  const agent = $("#mem-agent").value;
  modal(`<h3>${m ? "Edit" : "New"} memory for ${esc(agent)}</h3>
    <label>Name</label><input type="text" name="name" value="${esc(m?.name)}" ${m ? "readonly" : "required"}>
    <label>One-line description</label><input type="text" name="description" value="${esc(m?.description)}">
    <label>Content</label><textarea name="content" rows="10" required>${esc(m?.content)}</textarea>
    <label title="Shown, short, on every wake, whatever the message; at most 5 per agent"><input type="checkbox" name="pinned" ${m?.pinned ? "checked" : ""}> Pinned: on every wake</label>
    <label>Kind</label><select name="kind"><option value="detail">detail: a fact, a recipe, a gotcha</option>
      <option value="principle" ${m?.kind === "principle" ? "selected" : ""}>principle: a rule for how it works</option></select>
    ${m?.triggers?.length ? `<p class="sub">Comes up before ${esc(m.triggers.join("; "))}; kept when you save.</p>` : ""}`,
    async (fd) => {
      await api("/api/memory", { action: "save", agent, name: fd.get("name"), description: fd.get("description"), content: fd.get("content"),
                                 pinned: fd.get("pinned") === "on", kind: fd.get("kind") });
      toast("memory saved"); await loadMemories();
    });
}
$("#new-memory").onclick = () => memoryModal(null);
$("#memories").addEventListener("click", async (e) => {
  const btn = e.target.closest("button"); if (!btn) return;
  const m = S.memories[+btn.closest(".memory").dataset.i]; const agent = $("#mem-agent").value;
  if (btn.dataset.act === "edit") return memoryModal(m);
  if (!confirm(`Delete ${agent}'s memory "${m.name}"? A copy goes to the archive.`)) return;
  try { await api("/api/memory", { action: "delete", agent, name: m.name }); toast("deleted"); await loadMemories(); }
  catch (err) { toast(err.message, true); }
});

// --- tasks: levels and moving off project labels -----------------------------------

async function showLevels() {
  try { const st = await api(`/api/state?${q({})}`);
    $("#level-names").textContent = (st.task_levels || []).map((n, i) => `${i} ${n}`).join(", "); }
  catch (err) { toast(err.message, true); }
}
function migTable(plan, done) {
  if (!plan.length) return `<p class="sub">No project labels left to convert.</p>`;
  return `<table class="grid"><thead><tr><th>Label</th><th>Tasks</th><th>Becomes</th></tr></thead><tbody>${plan.map((r) =>
    `<tr><td>${esc(r.project)}</td><td>${r.tasks}</td><td>${r.parent && !done ? "goes under the existing " + esc(r.parent) : r.closed ? "a closed, archived parent" : "an open project"}</td></tr>`).join("")}</tbody></table>`;
}
$("#mig-preview").onclick = async () => {
  try { const { plan } = await api("/api/task", { action: "migrate_labels", dry_run: true });
    $("#mig-out").innerHTML = migTable(plan); $("#mig-run").disabled = !plan.length; }
  catch (err) { toast(err.message, true); }
};
$("#mig-run").onclick = async () => {
  if (!confirm("Turn these project labels into parent tasks?")) return;
  try { const { plan } = await api("/api/task", { action: "migrate_labels" });
    $("#mig-out").innerHTML = `<p class="sub">Done: ${plan.length} label${plan.length === 1 ? "" : "s"} converted.</p>` + migTable(plan, true);
    $("#mig-run").disabled = true; toast("converted"); }
  catch (err) { toast(err.message, true); }
};

// --- update and restart ---------------------------------------------------------------

function teamState(t) {
  if (!t.running) return `<span class="sub">not running</span>`;
  if (t.draining) return `<span class="state-warn">draining — waiting for ${esc(t.inflight.join(", ") || "the restart")}</span>`;
  return `<span class="state-ok">running</span>${t.version ? ` on ${esc(t.version)}` : ` <span class="state-warn">(older than graceful restart)</span>`}`;
}
async function refreshVersions() {
  let v;
  try { v = await api("/api/versions"); }
  catch { $("#versions").innerHTML = `<span class="state-warn">a-team is restarting…</span>`; return false; }
  $("#versions").innerHTML = `<table class="vers"><tr><td>a-team</td><td>${esc(v.version)}</td></tr>
    ${v.teams.map((t) => `<tr><td>team ${esc(t.name)}</td><td>${teamState(t)}</td><td>${t.running
      ? `<button class="btn small ghost" data-restart="${esc(t.name)}" ${t.draining ? "disabled" : ""}>Restart</button>` : ""}</td></tr>`).join("")}</table>`;
  $("#log").textContent = (v.log || []).join("\n") || "(nothing yet)";
  $("#run-update").disabled = v.update.state === "running" || v.update.state === "restarting";
  return v;
}
$("#versions").addEventListener("click", async (e) => {
  const team = e.target.closest("[data-restart]")?.dataset.restart; if (!team) return;
  const now = $("#now").checked;
  if (!confirm(`Restart ${team}'s supervisor on the installed code? ${now ? "Turns in flight are cancelled and their mail goes back." : "It starts no new turns and restarts when the ones in flight finish."}`)) return;
  try { await api("/api/supervisor", { team, action: "restart", now }); toast(`${team}: restart requested`); refreshVersions(); }
  catch (err) { toast(err.message, true); }
});
$("#check").onclick = async () => {
  const out = $("#check-out"); out.classList.remove("hidden"); out.textContent = "checking…";
  try {
    const r = await api("/api/update", { action: "check" });
    const say = (p) => !p ? "unknown" : p.error ? p.error
      : p.kind === "git" ? `${p.repo}: ${p.behind ? `${p.behind} new commit(s) on ${p.upstream}` : "up to date"}${p.dirty ? " (has local changes: update will refuse)" : ""}`
      : p.kind === "git-tag" ? `${p.repo}: ${p.current || "untagged"} → ${p.target}`
      : p.kind === "pip" ? `pip install from ${p.url}: newest ${p.target}` : "installed some other way";
    out.textContent = `a-team: ${say(r)}`;
  } catch (err) { out.textContent = err.message; }
};
$("#run-update").onclick = async () => {
  const now = $("#now").checked;
  if (!confirm(`Update a-team, then restart every running team${now ? ", cancelling turns in flight" : " gracefully"}, then this app?`)) return;
  try { await api("/api/update", { action: "run", now }); toast("updating…"); watchUpdate(); }
  catch (err) { toast(err.message, true); }
};
function watchUpdate() {
  clearInterval(S.updatePoll);
  let restarting = false;
  S.updatePoll = setInterval(async () => {
    const v = await refreshVersions();
    if (v && v.update.state === "restarting") restarting = true;
    if (v && restarting && v.update.state === "idle") { clearInterval(S.updatePoll); toast("updated"); setTimeout(() => location.reload(), 600); }
    if (v && v.update.state === "error") { clearInterval(S.updatePoll); toast(v.update.error || "update failed", true); }
  }, 1500);
}

// --- start ----------------------------------------------------------------------------

(async () => {
  try {
    const { teams } = await api("/api/teams");
    S.teams = teams;
    $("#team").innerHTML = teams.map((t) => `<option value="${esc(t.name)}">${esc(t.name)}</option>`).join("");
    const asked = new URLSearchParams(location.search).get("team");
    const want = asked || load("agychat.team", null);
    S.team = teams.some((t) => t.name === want) ? want : teams[0]?.name;
    $("#team").value = S.team;
    S.tab = (location.hash || "").slice(1) || load("agychat.adminTab", "agents");
    if (!["agents", "norms", "memories", "tasks", "update"].includes(S.tab)) S.tab = "agents";
    if (S.team) await openTeam();
    const v = await refreshVersions();
    if (v && v.update.state === "running") watchUpdate();
  } catch (err) { toast(err.message, true); }
})();
