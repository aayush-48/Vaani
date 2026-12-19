// Operations console: watches every call through /ws/monitor (read-only).
const $ = (id) => document.getElementById(id);
const calls = new Map();          // call_id -> { id, msgs: [], meta, ended, activity, start, end, level, lang }
let selected = null, synced = false, pinned = false;

const LANG_NAME = { en: "English", hi: "Hindi", hinglish: "Hinglish" };
const ACTIVITY = {
  caller: "Caller speaking", thinking: "Vaani thinking", speaking: "Vaani speaking", listening: "Listening",
  human: "With bank executive", ended: "Call ended", idle: "No call selected",
};
const LEVEL = ["Anonymous", "Identified", "Verified", "OTP verified"];
const EV_LABEL = {
  intent: "Understood", policy_decision: "Policy", system_call: "Bank system (simulated)", auth_step: "Verification",
  confirmation_requested: "Asked to confirm", confirmation: "Confirmation", language_switch: "Language switched", escalation: "Transfer",
  security: "Security", barge_in: "Interrupted", kb_answer: "Knowledge base", clarification: "Clarifying", error: "Error",
  continuity: "Previous call found", csat: "Rating", human_joined: "Executive joined", latency: null, caller_turn: null, agent_turn: null,
  call_started: "Call started", providers: null, call_ended: "Call ended", stt_discarded: "Ignored noise", resumed: "Resumed speaking",
};

// ---------------------------------------------------------------- feed
function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/monitor`);
  synced = false;
  ws.onopen = () => {                       // the server replays everything, so start clean
    setConn("on", "Live");
    calls.clear();
    $("calllist").querySelectorAll(".call-item").forEach((el) => el.remove());
    selected = null;
  };
  ws.onmessage = (ev) => ingest(JSON.parse(ev.data));
  ws.onclose = () => { setConn("off", "Reconnecting…"); setTimeout(connect, 1500); };
}

function setConn(state, text) { $("conn").dataset.state = state; $("conn").textContent = text; }

function ingest(m) {
  if (m.type === "synced") {
    synced = true;
    if (!selected) { const live = [...calls.values()].filter((c) => !c.ended).pop() || [...calls.values()].pop(); if (live) select(live.id); }
    renderList();
    return;
  }
  const id = m.call_id;
  if (!id) return;
  let c = calls.get(id);
  if (!c) {
    c = { id, msgs: [], meta: {}, ended: false, activity: "listening", start: m.ts, end: null, level: 0, lang: null };
    calls.set(id, c);
  }
  if (m.type === "activity") { c.activity = m.state; if (id === selected) setActivity(c); renderList(); return; }
  c.msgs.push(m);
  if (m.type === "call") { c.meta = m; c.start = m.started_at || m.ts; }
  if (m.type === "agent") { c.level = m.meta?.auth_level || 0; c.lang = m.lang; }
  if (m.type === "call_closed") { c.ended = true; c.activity = "ended"; c.end = m.ts; }
  if (m.type === "call" && synced && (!pinned || !selected || calls.get(selected)?.ended)) select(id);
  else if (id === selected) apply(m);
  renderList();
}

// ---------------------------------------------------------------- call list
function renderList() {
  const box = $("calllist");
  const list = [...calls.values()].reverse();
  $("noCalls")?.toggleAttribute("hidden", list.length > 0);
  const live = list.filter((c) => !c.ended).length;
  $("livecount").textContent = list.length ? `${live} live` : "";
  for (const c of list) {
    let el = box.querySelector(`[data-id="${c.id}"]`);
    if (!el) {
      el = document.createElement("button");
      el.type = "button";
      el.className = "call-item";
      el.dataset.id = c.id;
      el.innerHTML = `<span class="ci-dot"></span><span class="ci-main"><b></b><small></small></span><span class="ci-side"><time></time><span class="ci-level"></span></span>`;
      el.onclick = () => { pinned = true; select(c.id); };
    }
    box.insertBefore(el, box.children[list.indexOf(c)] || null);
    el.classList.toggle("sel", c.id === selected);
    el.classList.toggle("ended", c.ended);
    el.dataset.act = c.ended ? "ended" : c.activity;
    el.querySelector("b").textContent = c.meta.ani ? `+91 ${c.meta.ani}` : "Unknown number";
    el.querySelector("small").textContent = (c.ended ? "Ended" : ACTIVITY[c.activity] || "Live") + (c.meta.mode === "text" ? " · typed" : "") + (c.lang ? ` · ${c.lang === "hi" ? "Hindi" : "English"}` : "");
    el.querySelector(".ci-level").textContent = LEVEL[c.level] || "";
    el.querySelector(".ci-level").className = "ci-level l" + c.level;
  }
  tickTimes();
}

function dur(c) {
  if (!c.start) return "";
  const s = Math.max(0, Math.floor((c.end || Date.now() / 1000) - c.start));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

function tickTimes() {
  for (const el of $("calllist").querySelectorAll(".call-item")) {
    const c = calls.get(el.dataset.id);
    if (c) el.querySelector("time").textContent = dur(c);
  }
  const c = calls.get(selected);
  if (c) $("csub").textContent = `${dur(c)} · ${c.id}`;
}

// ---------------------------------------------------------------- selected call
function select(id) {
  selected = id;
  const c = calls.get(id);
  $("msgs").innerHTML = "";
  $("feed").innerHTML = '<p class="muted small">Every decision, verification step and bank call appears here.</p>';
  $("ribbon").innerHTML = "";
  $("bars").innerHTML = '<p class="muted small">Appears after the caller\'s first spoken turn.</p>';
  $("replylang").textContent = "–"; $("replylang").className = "lang-chip";
  setLevel(0);
  $("ctitle").textContent = c.meta.ani ? `Caller +91 ${c.meta.ani}` : "Caller";
  for (const m of c.msgs) apply(m, true);
  setActivity(c);
  renderList();
  $("msgs").scrollTop = $("msgs").scrollHeight;
}

function setActivity(c) {
  const el = $("activity");
  const st = c.ended ? "ended" : c.activity;
  el.dataset.state = st;
  el.querySelector("span").textContent = ACTIVITY[st] || st;
  if (st === "thinking") showThinking(); else hideThinking();
}

function apply(m, replay = false) {
  switch (m.type) {
    case "call":
      $("callid").textContent = m.call_id;
      $("providers").textContent = `${m.providers.stt} · ${m.providers.llm} · ${m.providers.tts}`;
      $("auditlink").href = `/audit/${m.call_id}`;
      $("auditlink").hidden = false;
      addSystem(`Incoming ${m.mode === "text" ? "typed" : "voice"} call from ${m.ani ? "+91 " + m.ani : "an unknown number"}`, "", m.ts);
      break;
    case "transcript":
      if (m.role === "human_agent") addMsg("human", "Bank executive", m.text, null, m.ts, replay);
      else { addMsg("caller", "Caller", m.text, langOf(m.text), m.ts, replay); addRibbonFor(m.text); }
      break;
    case "agent":
      addMsg("agent", "Vaani", m.text, m.lang === "hi" ? "hi" : "en", m.ts, replay);
      setReplyLang(m.lang);
      setLevel(m.meta?.auth_level || 0);
      $("ribbon").insertAdjacentHTML("beforeend", '<span class="agent-tick"></span>');
      break;
    case "stop_audio": if (!m.silent) addSystem("Caller interrupted · Vaani stopped to listen", "", m.ts); break;
    case "sms": addSystem(`SMS sent to caller: ${m.text}`, "", m.ts); break;
    case "transfer": addSystem(`Transferred to the ${m.department.replace("_", " ")} team with full context · pick it up on the Agent desk`, "transfer", m.ts); break;
    case "agent_joined": addSystem("A bank executive joined the call", "transfer", m.ts); break;
    case "metrics": showMetrics(m); break;
    case "event": showEvent(m.event); break;
    case "notice": addSystem(m.text, "", m.ts); break;
    case "call_closed": addSystem("Call ended", "", m.ts); setActivity(calls.get(m.call_id)); break;
  }
}

function langOf(t) {
  if (t.startsWith("[")) return null;
  const dev = (t.match(/[\u0900-\u097F]/g) || []).length;
  const lat = (t.match(/[A-Za-z]/g) || []).length;
  const hinglishWords = /\b(hai|kya|mera|meri|mere|nahi|kar|karo|batao|kitna|kitne|mujhe|hua|hui|kal|abhi|chahiye|dijiye)\b/i.test(t);
  return dev > lat * 2 ? "hi" : (dev > 0 || hinglishWords) ? "hinglish" : "en";
}

function clock(ts) { return new Date((ts || Date.now() / 1000) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }); }

function addMsg(cls, who, text, lang, ts, replay) {
  $("empty")?.remove();
  const d = document.createElement("div");
  d.className = `msg ${cls}`;
  if (/[\u0900-\u097F]/.test(text)) d.lang = "hi";
  d.innerHTML = `<span class="m-avatar" aria-hidden="true"></span><div class="bubble"><div class="who"><b></b><span class="tag"></span><time></time></div><div class="tx"></div></div>`;
  d.querySelector(".m-avatar").textContent = cls === "agent" ? "V" : cls === "human" ? "E" : "C";
  d.querySelector(".who b").textContent = who;
  const tag = d.querySelector(".tag");
  if (lang) { tag.textContent = LANG_NAME[lang]; tag.classList.add(lang); } else tag.remove();
  d.querySelector("time").textContent = clock(ts);
  d.querySelector(".tx").textContent = text;
  insertMsg(d, replay);
}

function addSystem(text, kind, ts) {
  $("empty")?.remove();
  const d = document.createElement("div");
  d.className = `msg system ${kind}`;
  d.textContent = text;
  d.title = clock(ts);
  insertMsg(d, true);
}

function insertMsg(el, replay) {
  $("msgs").insertBefore(el, $("thinking") || null);
  const box = $("msgs");
  box.scrollTo({ top: box.scrollHeight, behavior: replay ? "auto" : "smooth" });
}

function showThinking() {
  if ($("thinking")) return;
  const d = document.createElement("div");
  d.className = "msg agent thinking";
  d.id = "thinking";
  d.innerHTML = '<span class="m-avatar" aria-hidden="true">V</span><div class="bubble" aria-label="Vaani is thinking"><span class="dots"><i></i><i></i><i></i></span></div>';
  $("msgs").appendChild(d);
  $("msgs").scrollTop = $("msgs").scrollHeight;
}
function hideThinking() { $("thinking")?.remove(); }

function setReplyLang(l) {
  $("replylang").textContent = l === "hi" ? "Hindi" : "English";
  $("replylang").className = "lang-chip " + (l === "hi" ? "hi" : "en");
}

function setLevel(level) {
  [...$("steps").children].forEach((el, i) => {
    el.classList.toggle("done", i < level || (i === 0 && level > 0));
    el.classList.toggle("current", i === level);
  });
}

function showMetrics(m) {
  const rows = [["Speech to text", m.stt_ms], ["Understanding + bank", m.brain_ms], ["Voice synthesis", m.tts_first_ms],
                ["Caller stops → Vaani speaks", m.end_of_speech_to_first_audio_ms]];
  const max = Math.max(1500, ...rows.map((r) => r[1] || 0));
  $("bars").innerHTML = rows.map(([l, v], i) => `<div class="bar ${i === 3 ? "total" : ""}"><span>${l}</span><div class="track"><div class="fill" style="width:${((v || 0) / max) * 100}%"></div></div><span class="v">${v == null ? "–" : (v >= 1000 ? (v / 1000).toFixed(1) + " s" : v + " ms")}</span></div>`).join("")
    + (m.filler ? '<p class="muted small">A filler phrase played while the bank responded.</p>' : "");
}

function showEvent(e) {
  const label = EV_LABEL[e.type];
  if (label === null || label === undefined) return;
  const p = e.payload || {};
  let cls = "", detail = "";
  switch (e.type) {
    case "intent": detail = `${String(p.intent).replaceAll("_", " ")} · via ${p.source}${p.confidence ? " · " + Number(p.confidence).toFixed(2) : ""} ${fmtEntities(p.entities)}`; break;
    case "policy_decision": cls = p.allowed ? "allow" : "deny"; detail = `${p.allowed ? "Allowed" : "Denied"}: ${p.tool} · ${p.reason}`; break;
    case "system_call": cls = p.ok === false ? "deny" : "allow"; detail = `${p.tool} · ${p.latency_ms} ms ${p.ok === false ? "· failed" : ""} ${p.result_summary ? JSON.stringify(p.result_summary) : ""}`; break;
    case "auth_step": cls = p.result === "ok" ? "allow" : ""; detail = `${p.step}: ${p.result || ""}${p.level ? " → level " + p.level : ""}`; break;
    case "language_switch": cls = "lang"; detail = `Reply language → ${p.to === "hi" ? "Hindi" : "English"} (heard ${p.detected})`; break;
    case "kb_answer": cls = "kb"; detail = `${p.method}${p.sources?.length ? " · " + p.sources.join("; ") : ""}`; break;
    case "security": case "error": cls = "deny";
      detail = p.event === "concurrent_call_same_number" ? "Another live call from this number (possible spoofed caller ID)" : (p.event || p.error || p.where || ""); break;
    case "escalation": cls = "lang"; detail = `${p.department} (${p.reason})`; break;
    case "continuity":
      if (p.found) { cls = "lang"; detail = `Open issue from ${p.from_call}: ${String(p.item_type).replaceAll("_", " ")} (last ${p.within_days} days)`; }
      else if (p.closed) { cls = "allow"; detail = p.closed === "resolved" ? `Earlier issue settled in this call · won't be raised again` : `Caller moved on · earlier issue closed, won't be raised again`; }
      else if (p.answer) { detail = `Caller: same issue (${p.answer}) · stays open for follow-up`; }
      break;
    default: detail = Object.entries(p).filter(([k]) => k !== "text").map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ");
  }
  if (!$("feed").querySelector(".ev")) $("feed").innerHTML = "";
  const d = document.createElement("div");
  d.className = `ev ${cls}`;
  d.innerHTML = `<span class="ev-dot"></span><div class="ev-main"><div class="t"><b></b><span class="h" title="hash-chained audit record"></span></div><div class="d"></div></div>`;
  d.querySelector(".h").textContent = "#" + e.seq + " · " + (e.hash || "").slice(0, 6);
  d.querySelector(".t b").textContent = label;
  d.querySelector(".d").textContent = detail;
  $("feed").prepend(d);
}

function addRibbonFor(t) {
  const lang = langOf(t);
  if (!lang) return;
  const s = document.createElement("span");
  s.className = lang;
  s.title = LANG_NAME[lang];
  $("ribbon").appendChild(s);
}

function fmtEntities(e) {
  if (!e) return "";
  const keep = Object.entries(e).filter(([, v]) => v !== null && v !== undefined && v !== "" && !(typeof v === "object" && !Object.keys(v).length));
  return keep.length ? "· " + keep.map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(" ") : "";
}

// ---------------------------------------------------------------- failure drills
async function setFailure() {
  await fetch("/api/admin/failure", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ force_fail: $("f-down").checked, delay_ms: $("f-slow").checked ? 2500 : 0 }),
  });
}
$("f-down").onchange = setFailure;
$("f-slow").onchange = setFailure;
$("reset").onclick = async () => {
  await fetch("/api/admin/reset", { method: "POST" });
  $("f-down").checked = $("f-slow").checked = false;
  $("reset").textContent = "Reset done ✓";
  setTimeout(() => { $("reset").textContent = "Reset card blocks and settings"; }, 2000);
};

setInterval(tickTimes, 1000);
connect();
