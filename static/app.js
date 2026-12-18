import { AudioIO, speakBrowser } from "/static/audio.js";

const $ = (id) => document.getElementById(id);
let ws = null, audio = null, callId = null, expect = null, ended = false;
const EXPECT_LEN = { keypad_mobile: 10, keypad_last4: 4, keypad_otp: 6, csat: 1 };
const EXPECT_TEXT = {
  keypad_mobile: "Enter the 10-digit registered mobile number on the keypad.",
  keypad_last4: "Enter the last 4 digits of a card or account on the keypad.",
  keypad_otp: "Enter the OTP from the simulated SMS on the keypad.",
  yes_no: "Say yes or no (or press 1 for yes, 2 for no).",
  csat: "Rate the call from 1 to 5.",
};

// ---------------------------------------------------------------- setup
async function loadCustomers() {
  const r = await fetch("/api/demo/customers").then((x) => x.json());
  const sel = $("ani");
  for (const c of r.customers) {
    const o = document.createElement("option");
    o.value = c.mobile;
    const p = c.products;
    o.textContent = `${c.name} – ${c.mobile.slice(0, 2)}xxxxxx${c.mobile.slice(-2)} (${p.savings_accounts} acct${p.fd ? ", FD" : ""}${p.loan ? ", loan" : ""}${p.credit_card ? ", credit card" : ""})`;
    o.dataset.hint = c.hint_last4;
    sel.appendChild(o);
  }
  const unk = document.createElement("option");
  unk.value = "9000000001";
  unk.textContent = "Unregistered number (caller must give mobile; OTP required)";
  sel.appendChild(unk);
}

function buildKeypad() {
  const kp = $("keypad");
  for (const k of ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "⌫"]) {
    const b = document.createElement("button");
    b.textContent = k;
    b.setAttribute("aria-label", k === "⌫" ? "Delete digit" : `Key ${k}`);
    b.onclick = () => {
      if (k === "⌫") $("keys").value = $("keys").value.slice(0, -1);
      else if (k !== "*") $("keys").value += k;
      const need = EXPECT_LEN[expect];
      if (need && $("keys").value.length === need) sendKeys();
    };
    kp.appendChild(b);
  }
}

// ---------------------------------------------------------------- call
async function startCall() {
  ended = false;
  $("msgs").innerHTML = "";
  $("feed").innerHTML = "";
  $("ribbon").innerHTML = "";
  $("sms").classList.remove("show");
  const mode = $("mode").value;
  audio = new AudioIO({
    onFrame: (buf) => { if (ws && ws.readyState === 1) ws.send(buf); },
    onPlaybackDone: () => send({ type: "playback_done" }),
  });
  if (mode === "voice") {
    try { await audio.start(); }
    catch (e) { addSystem("Microphone not available: switch Input to 'Type only'. " + e.message); return; }
  } else {
    await audio.ensureCtx();
  }
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/call`);
  ws.binaryType = "arraybuffer";
  ws.onopen = () => send({ type: "start", ani: $("ani").value, mode });
  ws.onmessage = onMessage;
  ws.onclose = () => endCall(false);
  $("callbtn").textContent = "Hang up";
  $("callbtn").classList.add("hang");
  setState(mode === "voice" ? "live" : "", mode === "voice" ? "Connected – speak any time, even while Vaani is talking" : "Connected – type below");
}

function endCall(sendHangup = true) {
  if (sendHangup && ws && ws.readyState === 1) send({ type: "hangup" });
  if (audio) audio.close();
  audio = null;
  if (ws) { ws.onclose = null; try { ws.close(); } catch (_) {} }
  ws = null;
  $("callbtn").textContent = "Start call";
  $("callbtn").classList.remove("hang");
  setState("", ended ? "Call ended" : "Not connected");
  setExpect(null);
}

function send(o) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(o)); }

function sendKeys() {
  const d = $("keys").value;
  if (!d) return;
  send({ type: "dtmf", digits: d });
  $("keys").value = "";
}

function sendTyped() {
  const t = $("typed").value.trim();
  if (!t) return;
  if (audio && audio.playing) { audio.stopAll(); send({ type: "barge_in" }); }
  send({ type: "text", text: t });
  $("typed").value = "";
}

// ---------------------------------------------------------------- messages
async function onMessage(ev) {
  if (ev.data instanceof ArrayBuffer) {
    const bytes = new Uint8Array(ev.data);
    if (bytes[0] === 1) await audio.playWav(ev.data.slice(1));
    else if (bytes[0] === 2) audio.playPcm(ev.data.slice(1));
    return;
  }
  const m = JSON.parse(ev.data);
  switch (m.type) {
    case "call":
      callId = m.call_id;
      $("callid").textContent = m.call_id;
      $("providers").textContent = `${m.providers.stt} · ${m.providers.llm} · ${m.providers.tts}`;
      $("auditlink").href = `/audit/${m.call_id}`;
      $("auditlink").style.display = "inline";
      break;
    case "transcript":
      addMsg(m.role === "human_agent" ? "human" : "caller", m.role === "human_agent" ? "Bank executive" : "Caller", m.text, m.lang);
      if (m.role === "caller") addRibbonFor(m.text);
      break;
    case "agent":
      addMsg("agent", "Vaani", m.text, m.lang);
      $("replylang").textContent = m.lang === "hi" ? "Hindi" : "English";
      setLevel(m.meta?.auth_level || 0);
      setExpect(m.expect);
      $("ribbon").insertAdjacentHTML("beforeend", '<span class="agent-tick"></span>');
      break;
    case "speak":
      speakBrowser(m.text, m.lang, m.rate, () => send({ type: "playback_done" }));
      break;
    case "stop_audio":
      if (audio) audio.stopAll();
      addSystem("Caller interrupted – Vaani stopped speaking");
      break;
    case "sms":
      $("sms").textContent = "📱 " + m.text;
      $("sms").classList.add("show");
      break;
    case "transfer":
      addSystem(`Transferring to the ${m.department.replace("_", " ")} team with call context. Open the Agent desk to pick it up.`);
      setState("live", "Waiting for a bank executive…");
      break;
    case "agent_joined":
      addSystem("A bank executive joined the call");
      setState("live", "Connected to a bank executive");
      break;
    case "metrics":
      showMetrics(m);
      break;
    case "event":
      showEvent(m.event);
      break;
    case "notice":
      addSystem(m.text);
      break;
    case "end":
      ended = true;
      addSystem("Call ended");
      endCall(false);
      break;
  }
}

function addMsg(cls, who, text, lang) {
  $("empty")?.remove();
  const d = document.createElement("div");
  d.className = `msg ${cls}`;
  const isHi = /[\u0900-\u097F]/.test(text);
  if (isHi) d.lang = "hi";
  d.innerHTML = `<div class="who"></div><div class="tx"></div>`;
  d.querySelector(".who").textContent = who;
  d.querySelector(".tx").textContent = text;
  $("msgs").appendChild(d);
  d.scrollIntoView({ block: "end", behavior: "smooth" });
}

function addSystem(text) {
  $("empty")?.remove();
  const d = document.createElement("div");
  d.className = "msg system";
  d.textContent = text;
  $("msgs").appendChild(d);
}

function setState(mic, text) {
  $("callstate").innerHTML = `<span class="mic ${mic}" id="mic"></span>`;
  $("callstate").append(text);
}

function setLevel(level) {
  [...$("steps").children].forEach((el, i) => el.classList.toggle("on", i <= level && level > 0 || i === 0));
}

function setExpect(e) {
  expect = e;
  $("expect").textContent = EXPECT_TEXT[e] || "";
}

function showMetrics(m) {
  const rows = [["Speech to text", m.stt_ms], ["Understanding + bank", m.brain_ms], ["Voice synthesis", m.tts_first_ms],
                ["Caller stops → reply audio", m.end_of_speech_to_first_audio_ms]];
  const max = Math.max(1500, ...rows.map((r) => r[1] || 0));
  $("bars").innerHTML = rows.map(([l, v], i) => `<div class="bar ${i === 3 ? "total" : ""}"><span>${l}</span><div class="track"><div class="fill" style="width:${((v || 0) / max) * 100}%"></div></div><span>${v == null ? "–" : v + " ms"}</span></div>`).join("")
    + (m.filler ? '<p style="font-size:12px;color:var(--muted);margin:4px 0 0">Filler phrase played while the bank responded.</p>' : "");
}

const EV_LABEL = {
  intent: "Understood", policy_decision: "Policy", system_call: "Bank system (simulated)", auth_step: "Verification",
  confirmation_requested: "Asked to confirm", confirmation: "Confirmation", language_switch: "Language switched", escalation: "Transfer",
  security: "Security", barge_in: "Barge-in", kb_answer: "Knowledge base", clarification: "Clarifying", error: "Error",
  continuity: "Previous call found", csat: "Rating", human_joined: "Executive joined", latency: null, caller_turn: null, agent_turn: null,
  call_started: "Call started", providers: null, call_ended: "Call ended", stt_discarded: "Ignored noise",
};

function showEvent(e) {
  const label = EV_LABEL[e.type];
  if (label === null || label === undefined) return;
  const p = e.payload || {};
  let cls = "", detail = "";
  switch (e.type) {
    case "intent": detail = `${p.intent} (${p.source}${p.confidence ? ", " + Number(p.confidence).toFixed(2) : ""}) ${fmtEntities(p.entities)}`; break;
    case "policy_decision": cls = p.allowed ? "allow" : "deny"; detail = `${p.allowed ? "Allowed" : "Denied"}: ${p.tool} – ${p.reason}`; break;
    case "system_call": cls = p.ok === false ? "deny" : "allow"; detail = `${p.tool} · ${p.latency_ms} ms ${p.ok === false ? "· failed" : ""} ${p.result_summary ? JSON.stringify(p.result_summary) : ""}`; break;
    case "auth_step": detail = `${p.step}: ${p.result || ""}${p.level ? " → level " + p.level : ""}`; break;
    case "language_switch": cls = "lang"; detail = `Reply language → ${p.to === "hi" ? "Hindi" : "English"} (heard ${p.detected})`; break;
    case "kb_answer": detail = `${p.method}${p.sources?.length ? " · " + p.sources.join("; ") : ""}`; break;
    case "security": case "error": cls = e.type; detail = p.event || p.error || p.where || ""; break;
    case "escalation": detail = `${p.department} (${p.reason})`; break;
    default: detail = Object.entries(p).filter(([k]) => k !== "text").map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ");
  }
  const d = document.createElement("div");
  d.className = `ev ${cls}`;
  d.innerHTML = `<span class="h" title="hash-chained audit record"></span><div class="t"></div><div class="d"></div>`;
  d.querySelector(".h").textContent = "#" + e.seq + " " + (e.hash || "").slice(0, 6);
  d.querySelector(".t").textContent = label;
  d.querySelector(".d").textContent = detail;
  $("feed").prepend(d);
}

function addRibbonFor(t) {
  if (!t || t.startsWith("[")) return;
  const dev = (t.match(/[\u0900-\u097F]/g) || []).length;
  const lat = (t.match(/[A-Za-z]/g) || []).length;
  const hinglishWords = /\b(hai|kya|mera|meri|mere|nahi|kar|karo|batao|kitna|kitne|mujhe|hua|hui|kal|abhi)\b/i.test(t);
  const lang = dev > lat * 2 ? "hi" : (dev > 0 || hinglishWords) ? "hinglish" : "en";
  const s = document.createElement("span");
  s.className = lang;
  s.title = { en: "English", hi: "Hindi", hinglish: "Hinglish" }[lang];
  $("ribbon").appendChild(s);
}

function fmtEntities(e) {
  if (!e) return "";
  const keep = Object.entries(e).filter(([, v]) => v !== null && v !== undefined && v !== "" && !(typeof v === "object" && !Object.keys(v).length));
  return keep.length ? "· " + keep.map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(" ") : "";
}

// ---------------------------------------------------------------- demo controls
async function setFailure() {
  await fetch("/api/admin/failure", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ force_fail: $("f-down").checked, delay_ms: $("f-slow").checked ? 2500 : 0 }),
  });
}

$("callbtn").onclick = () => (ws ? endCall(true) : startCall());
$("sendkeys").onclick = sendKeys;
$("sendtyped").onclick = sendTyped;
$("typed").addEventListener("keydown", (e) => { if (e.key === "Enter") sendTyped(); });
$("f-down").onchange = setFailure;
$("f-slow").onchange = setFailure;
$("reset").onclick = async () => { await fetch("/api/admin/reset", { method: "POST" }); $("f-down").checked = $("f-slow").checked = false; addSystem("Demo state reset"); };
document.addEventListener("keydown", (e) => {
  if (!ws || document.activeElement === $("typed")) return;
  if (/^[0-9]$/.test(e.key)) { $("keys").value += e.key; const need = EXPECT_LEN[expect]; if (need && $("keys").value.length === need) sendKeys(); }
  if (e.key === "Backspace" && document.activeElement !== $("typed")) $("keys").value = $("keys").value.slice(0, -1);
  if (e.key === "Enter" && $("keys").value) sendKeys();
});
loadCustomers();
buildKeypad();
setLevel(0);
