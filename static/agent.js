import { AudioIO } from "/static/audio.js";

const $ = (id) => document.getElementById(id);
let selected = null, ws = null, audio = null, muted = false;
const DEPT = { cards: "Cards", loans: "Loans", deposits: "Deposits", accounts: "Accounts", disputes: "Disputes and fraud", customer_care: "Customer care" };
const REASON = {
  customer_request: "Caller asked for an executive", frustration: "Caller frustrated", kb_not_found: "Question not in approved knowledge",
  low_confidence: "Vaani could not understand", auth_failed: "Verification failed", dispute: "Transaction dispute",
  backend_unavailable: "Bank system unavailable", replacement_card: "Replacement card", follow_up_on_previous_call: "Follow-up on a previous call",
};

async function poll() {
  const list = await fetch("/api/handoffs?status=waiting").then((r) => r.json()).catch(() => []);
  const q = $("queue");
  if (!list.length) {
    if (!ws) q.innerHTML = '<p class="empty">No calls waiting. When Vaani transfers a call, it appears here with its context.</p>';
    return;
  }
  q.innerHTML = "";
  for (const h of list) {
    const c = h.context;
    const d = document.createElement("div");
    d.className = "queue-item" + (selected && selected.handoff_id === h.handoff_id ? " sel" : "");
    d.tabIndex = 0;
    d.innerHTML = `<div class="q1"></div><div class="q2"></div>`;
    d.querySelector(".q1").textContent = `${DEPT[h.department] || h.department} · ${c.customer_first_name || "Unverified caller"}`;
    d.querySelector(".q2").textContent = `${REASON[h.reason] || h.reason} · ${c.language === "hi" ? "Hindi" : "English"} · ${h.created_at.slice(11, 19)}`;
    d.onclick = d.onkeydown = (e) => { if (e.type === "click" || e.key === "Enter") select(h); };
    q.appendChild(d);
  }
}

function li(items) { return items && items.length ? items.map((x) => `<span class="pill"></span>`).join("") : "–"; }

function select(h) {
  selected = h;
  const c = h.context;
  $("ctx-title").textContent = `Call context – ${h.call_id}`;
  const verified = c.verified ? '<span class="pill ok">Verified</span>' : '<span class="pill warn">Not verified – verify before sharing details</span>';
  $("ctx").innerHTML = `
    <dl class="ctx">
      <dt>Customer</dt><dd><b id="c-name"></b> ${verified} <span class="pill" id="c-lang"></span>${c.frustration ? '<span class="pill warn">Frustrated</span>' : ""}</dd>
      <dt>Why transferred</dt><dd id="c-reason"></dd>
      <dt>Asked about</dt><dd id="c-intents"></dd>
      <dt>Already checked by Vaani</dt><dd id="c-checked"></dd>
      <dt>Open items</dt><dd id="c-open"></dd>
      <dt>Previous calls</dt><dd id="c-prev"></dd>
      <dt>Recent conversation</dt><dd id="c-tx"></dd>
    </dl>`;
  $("c-name").textContent = c.customer_first_name ? `${c.customer_first_name} (customer ref …${c.customer_ref})` : "Unknown caller";
  $("c-lang").textContent = `Speaks ${c.languages_seen?.join(" + ") || c.language}`;
  $("c-reason").textContent = REASON[h.reason] || h.reason;
  pills("c-intents", [...new Set(c.intents || [])]);
  pills("c-checked", c.checked || []);
  pills("c-open", (c.open_items || []).map((o) => o.topic_en || o.type));
  $("c-prev").textContent = (c.previous_calls || []).map((p) => `${p.date}: ${p.summary}`).join("  |  ") || "None";
  $("c-tx").innerHTML = (c.recent_transcript || []).map(() => `<div style="font-size:13px;margin:2px 0"></div>`).join("");
  [...$("c-tx").children].forEach((el, i) => { const t = c.recent_transcript[i]; el.textContent = `${t.role === "caller" ? "Caller" : "Vaani"}: ${t.text}`; });
  $("live").style.display = "block";
  poll();
}

function pills(id, arr) {
  const el = $(id);
  el.innerHTML = "";
  if (!arr.length) { el.textContent = "–"; return; }
  for (const a of arr) { const s = document.createElement("span"); s.className = "pill"; s.textContent = a; el.appendChild(s); }
}

function line(who, text) {
  const d = document.createElement("div");
  if (who === "System") {
    d.className = "msg system";
    d.textContent = text;
  } else {
    d.className = "msg " + (who === "Caller" ? "caller" : "human");
    d.innerHTML = '<span class="m-avatar" aria-hidden="true"></span><div class="bubble"><div class="who"><b></b></div><div class="tx"></div></div>';
    d.querySelector(".m-avatar").textContent = who === "Caller" ? "C" : "You";
    d.querySelector(".who b").textContent = who;
    d.querySelector(".tx").textContent = text;
  }
  $("talk").appendChild(d);
  d.scrollIntoView({ block: "end", behavior: "smooth" });
}

async function accept() {
  if (!selected) return;
  audio = new AudioIO({ onFrame: (b) => { if (ws && ws.readyState === 1 && !muted) ws.send(b); } });
  try { await audio.start(); } catch (e) { await audio.ensureCtx(); line("System", "No microphone: type to speak to the caller."); }
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/agent/${selected.call_id}`);
  ws.binaryType = "arraybuffer";
  ws.onmessage = (ev) => {
    if (ev.data instanceof ArrayBuffer) {
      const b = new Uint8Array(ev.data);
      if (b[0] === 2) audio.playPcm(ev.data.slice(1));
      return;
    }
    const m = JSON.parse(ev.data);
    if (m.type === "joined") line("System", "You are connected to the caller.");
    if (m.type === "caller_text") line("Caller", m.text);
    if (m.type === "caller_left" || m.type === "error") { line("System", m.text || "Caller has left the call."); hang(); }
  };
  $("accept").disabled = true; $("mute").disabled = false; $("endcall").disabled = false;
}

function hang() {
  if (ws) { try { ws.send(JSON.stringify({ type: "end_call" })); } catch (_) {} ws.close(); }
  ws = null;
  if (audio) audio.close();
  audio = null;
  $("accept").disabled = false; $("mute").disabled = true; $("endcall").disabled = true;
}

$("accept").onclick = accept;
$("endcall").onclick = hang;
$("mute").onclick = () => { muted = !muted; $("mute").textContent = muted ? "Unmute microphone" : "Mute microphone"; };
$("sayform").onsubmit = (e) => { e.preventDefault(); const t = $("say").value.trim(); if (t && ws) { ws.send(JSON.stringify({ type: "text", text: t })); line("You", t); $("say").value = ""; } };
setInterval(poll, 2000);
poll();
