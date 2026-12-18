import { AudioIO, speakBrowser } from "/static/audio.js";

const $ = (id) => document.getElementById(id);
let ws = null, audio = null, callId = null, expect = null, ended = false;
let mode = "voice", ani = null, thinking = false, humanMode = false, micLevel = 0, t0 = 0;
let tickTimer = null, clockTimer = null;

const EXPECT_LEN = { keypad_mobile: 10, keypad_last4: 4, keypad_otp: 6, csat: 1 };
const EXPECT_TEXT = {
  keypad_mobile: "Enter the 10-digit registered mobile number on the keypad",
  keypad_last4: "Enter the last 4 digits of a card or account on the keypad",
  keypad_otp: "Enter the OTP from the SMS on the keypad: don't say it aloud",
  yes_no: "Say yes or no (or press 1 for yes, 2 for no)",
  csat: "Rate the call from 1 to 5",
};
const SUGGESTIONS = [
  "What is the FD rate for senior citizens for 3 years?",
  "What's my credit card outstanding?",
  "मेरा कार्ड खो गया है, ब्लॉक कर दीजिए।",
  "Mera loan ka EMI kitna hai?",
  "Show my last 5 transactions",
  "What is the annual fee of the Zenith Plus card?",
  "मुझे FD के बारे में बता दीजिए।",
  "Connect me to an agent",
];
const LANG_NAME = { en: "English", hi: "Hindi", hinglish: "Hinglish" };

// ---------------------------------------------------------------- caller list
async function loadCustomers() {
  const r = await fetch("/api/demo/customers").then((x) => x.json()).catch(() => ({ customers: [] }));
  const list = [...r.customers.map((c) => ({
    mobile: c.mobile, name: c.name, hint: c.hint_last4,
    products: [`${c.products.savings_accounts} account${c.products.savings_accounts > 1 ? "s" : ""}`, c.products.fd && "FD", c.products.loan && "Loan", c.products.credit_card && "Credit card"].filter(Boolean),
  })), { mobile: "9000000001", name: "Unregistered number", hint: null, products: ["Must give mobile", "OTP required"], unknown: true }];
  const box = $("contacts");
  box.innerHTML = "";
  list.forEach((c, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "contact" + (c.unknown ? " unknown" : "");
    b.setAttribute("role", "radio");
    b.dataset.ani = c.mobile;
    const initials = c.unknown ? "?" : c.name.split(" ").map((p) => p[0]).slice(0, 2).join("");
    b.innerHTML = `<span class="avatar"></span><span class="c-main"><b></b><small></small><span class="c-tags"></span></span><span class="c-hint"></span>`;
    b.querySelector(".avatar").textContent = initials;
    b.querySelector("b").textContent = c.name;
    b.querySelector("small").textContent = `${c.mobile.slice(0, 2)}xxxxxx${c.mobile.slice(-2)}`;
    for (const p of c.products) { const s = document.createElement("span"); s.textContent = p; b.querySelector(".c-tags").appendChild(s); }
    if (c.hint) { b.querySelector(".c-hint").innerHTML = `verify with<b></b>`; b.querySelector(".c-hint b").textContent = c.hint; }
    b.onclick = () => pickContact(c.mobile);
    box.appendChild(b);
    if (i === 0) pickContact(c.mobile);
  });
}

function pickContact(m) {
  ani = m;
  for (const el of $("contacts").children) {
    const on = el.dataset.ani === m;
    el.classList.toggle("on", on);
    el.setAttribute("aria-checked", on);
  }
}

document.querySelectorAll(".seg button").forEach((b) => {
  b.onclick = () => {
    mode = b.dataset.mode;
    document.querySelectorAll(".seg button").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-checked", x === b); });
  };
});

function buildKeypad() {
  const kp = $("keypad");
  const sub = { 2: "ABC", 3: "DEF", 4: "GHI", 5: "JKL", 6: "MNO", 7: "PQRS", 8: "TUV", 9: "WXYZ" };
  for (const k of ["1", "2", "3", "4", "5", "6", "7", "8", "9", "⌫", "0", "✓"]) {
    const b = document.createElement("button");
    b.type = "button";
    b.innerHTML = `<b></b><small></small>`;
    b.querySelector("b").textContent = k;
    b.querySelector("small").textContent = sub[k] || "";
    b.setAttribute("aria-label", k === "⌫" ? "Delete digit" : k === "✓" ? "Send digits" : `Key ${k}`);
    if (k === "✓") b.className = "send";
    b.onclick = () => pressKey(k);
    kp.appendChild(b);
  }
}

function pressKey(k) {
  if (k === "⌫") $("keys").value = $("keys").value.slice(0, -1);
  else if (k === "✓") { sendKeys(); return; }
  else $("keys").value += k;
  const need = EXPECT_LEN[expect];
  if (need && $("keys").value.length === need) sendKeys();
}

function showKeypad(on) {
  $("kpwrap").classList.toggle("open", on);
  $("kpbtn").setAttribute("aria-pressed", on);
  $("kpbtn").classList.toggle("on", on);
}

// ---------------------------------------------------------------- call
async function startCall() {
  ended = false; humanMode = false; thinking = false;
  $("msgs").innerHTML = "";
  $("feed").innerHTML = "";
  $("ribbon").innerHTML = "";
  $("bars").innerHTML = '<p class="muted small">Appears after your first spoken turn.</p>';
  $("sms").classList.remove("show");
  setLevel(0);
  audio = new AudioIO({
    onFrame: (buf) => {
      if (ws && ws.readyState === 1) ws.send(buf);
      const s = new Int16Array(buf);
      let sum = 0;
      for (let i = 0; i < s.length; i += 4) sum += s[i] * s[i];
      micLevel = micLevel * 0.7 + Math.min(1, Math.sqrt(sum / (s.length / 4)) / 4000) * 0.3;
    },
    onPlaybackDone: () => send({ type: "playback_done" }),
    onClipDone: () => send({ type: "clip_done" }),
  });
  if (mode === "voice") {
    try { await audio.start(); }
    catch (e) { addSystem("Microphone not available: choose Type instead. " + e.message); audio = null; return; }
  } else {
    await audio.ensureCtx();
  }
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/call`);
  ws.binaryType = "arraybuffer";
  ws.onopen = () => send({ type: "start", ani, mode });
  ws.onmessage = onMessage;
  ws.onclose = () => endCall(false);

  document.body.classList.add("in-call");
  $("pre").hidden = true;
  $("live").hidden = false;
  $("callbtn").classList.add("hang");
  $("callbtn").querySelector("span").textContent = "Hang up";
  $("callbtn").setAttribute("aria-label", "Hang up");
  $("typed").disabled = $("sendtyped").disabled = false;
  $("mutebtn").hidden = mode !== "voice";
  showKeypad(mode === "text");
  renderChips();
  $("suggest").hidden = false;
  t0 = Date.now();
  clockTimer = setInterval(() => {
    const s = Math.floor((Date.now() - t0) / 1000);
    $("timer").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }, 500);
  tickTimer = setInterval(tick, 120);
  if (mode === "text") $("typed").focus();
}

function endCall(sendHangup = true) {
  if (sendHangup && ws && ws.readyState === 1) send({ type: "hangup" });
  if (audio) audio.close();
  audio = null;
  if (ws) { ws.onclose = null; try { ws.close(); } catch (_) {} }
  ws = null;
  clearInterval(clockTimer); clearInterval(tickTimer);
  thinking = false;
  hideThinking();
  document.body.classList.remove("in-call");
  $("pre").hidden = false;
  $("live").hidden = true;
  $("callbtn").classList.remove("hang");
  $("callbtn").querySelector("span").textContent = "Start call";
  $("callbtn").setAttribute("aria-label", "Start call");
  $("typed").disabled = $("sendtyped").disabled = true;
  $("suggest").hidden = true;
  setExpect(null);
  if (callId) addSystem(ended ? "Call ended" : "Call disconnected");
}

// what the orb and status line show, refreshed continuously
function tick() {
  const orb = $("orb");
  const speaking = audio && audio.playing;
  let state, text;
  if (humanMode) { state = "human"; text = "Connected to a bank executive"; }
  else if (speaking) { state = "speaking"; text = mode === "voice" ? "Vaani is speaking · you can interrupt" : "Vaani is speaking"; }
  else if (thinking) { state = "thinking"; text = "Vaani is thinking…"; }
  else if (mode === "voice" && audio && audio.muted) { state = "muted"; text = "Microphone muted"; }
  else if (mode === "voice" && micLevel > 0.12) { state = "hearing"; text = "Listening to you…"; }
  else { state = mode === "voice" ? "listening" : "ready"; text = mode === "voice" ? "Listening · speak any time" : "Type a message below"; }
  orb.dataset.state = state;
  orb.style.setProperty("--lvl", mode === "voice" && state !== "muted" ? micLevel.toFixed(2) : 0);
  if ($("callstate").textContent !== text) $("callstate").textContent = text;
}

function send(o) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(o)); }

function sendKeys() {
  const d = $("keys").value;
  if (!d || !ws) return;
  send({ type: "dtmf", digits: d });
  $("keys").value = "";
  setThinking(true);
}

function sendText(t) {
  if (!t || !ws) return;
  if (audio && audio.playing) { audio.stopAll(); send({ type: "barge_in" }); }
  send({ type: "text", text: t });
  setThinking(!humanMode);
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
      $("auditlink").hidden = false;
      break;
    case "transcript":
      if (m.role === "human_agent") addMsg("human", "Bank executive", m.text);
      else { addMsg("caller", "You", m.text, langOf(m.text)); addRibbonFor(m.text); setThinking(!humanMode); }
      break;
    case "agent":
      setThinking(false);
      addMsg("agent", "Vaani", m.text, m.lang === "hi" ? "hi" : "en");
      setReplyLang(m.lang);
      setLevel(m.meta?.auth_level || 0);
      setExpect(m.expect);
      $("ribbon").insertAdjacentHTML("beforeend", '<span class="agent-tick"></span>');
      break;
    case "speak":
      speakBrowser(m.text, m.lang, m.rate, () => send({ type: "playback_done" }), () => send({ type: "clip_done" }));
      break;
    case "stop_audio":
      if (audio) audio.stopAll();
      if (!m.silent) addSystem("You interrupted · Vaani stopped to listen");
      break;
    case "sms": showSms(m.text); break;
    case "transfer":
      setThinking(false);
      addSystem(`Transferring to the ${m.department.replace("_", " ")} team with the call context. Open the Agent desk to pick it up.`, "transfer");
      break;
    case "agent_joined":
      humanMode = true;
      addSystem("A bank executive joined the call", "transfer");
      break;
    case "metrics": showMetrics(m); break;
    case "event": showEvent(m.event); break;
    case "notice": setThinking(false); addSystem(m.text); break;
    case "end":
      ended = true;
      endCall(false);
      break;
  }
}

function langOf(t) {
  const dev = (t.match(/[\u0900-\u097F]/g) || []).length;
  const lat = (t.match(/[A-Za-z]/g) || []).length;
  const hinglishWords = /\b(hai|kya|mera|meri|mere|nahi|kar|karo|batao|kitna|kitne|mujhe|hua|hui|kal|abhi|chahiye|dijiye)\b/i.test(t);
  if (t.startsWith("[")) return null;
  return dev > lat * 2 ? "hi" : (dev > 0 || hinglishWords) ? "hinglish" : "en";
}

function addMsg(cls, who, text, lang) {
  $("empty")?.remove();
  const d = document.createElement("div");
  d.className = `msg ${cls}`;
  if (/[\u0900-\u097F]/.test(text)) d.lang = "hi";
  const time = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  d.innerHTML = `<span class="m-avatar" aria-hidden="true"></span><div class="bubble"><div class="who"><b></b><span class="tag"></span><time></time></div><div class="tx"></div></div>`;
  d.querySelector(".m-avatar").textContent = cls === "agent" ? "V" : cls === "human" ? "E" : "You";
  d.querySelector(".who b").textContent = who;
  const tag = d.querySelector(".tag");
  if (lang) { tag.textContent = LANG_NAME[lang]; tag.classList.add(lang); } else tag.remove();
  d.querySelector("time").textContent = time;
  d.querySelector(".tx").textContent = text;
  insertMsg(d);
}

function addSystem(text, kind = "") {
  $("empty")?.remove();
  const d = document.createElement("div");
  d.className = `msg system ${kind}`;
  d.textContent = text;
  insertMsg(d);
}

function insertMsg(el) {
  const th = $("thinking");
  $("msgs").insertBefore(el, th || null);
  el.scrollIntoView({ block: "end", behavior: "smooth" });
}

function setThinking(on) {
  thinking = on;
  if (on && !$("thinking")) {
    const d = document.createElement("div");
    d.className = "msg agent thinking";
    d.id = "thinking";
    d.innerHTML = '<span class="m-avatar" aria-hidden="true">V</span><div class="bubble" aria-label="Vaani is thinking"><span class="dots"><i></i><i></i><i></i></span></div>';
    $("msgs").appendChild(d);
    d.scrollIntoView({ block: "end", behavior: "smooth" });
  } else if (!on) hideThinking();
}
function hideThinking() { $("thinking")?.remove(); }

function showSms(text) {
  const el = $("sms");
  const code = (text.match(/\b\d{6}\b/) || [])[0];
  el.innerHTML = `<div class="sms-head"><span class="sms-app">Messages</span><span>now</span></div><div class="sms-body"></div>${code ? '<button type="button" class="sms-fill">Fill keypad</button>' : ""}`;
  el.querySelector(".sms-body").textContent = text;
  if (code) el.querySelector(".sms-fill").onclick = (e) => { e.stopPropagation(); $("keys").value = code; showKeypad(true); el.classList.remove("show"); $("sendkeys").focus(); };
  el.onclick = () => el.classList.remove("show");          // tap to dismiss
  el.classList.add("show");
  clearTimeout(showSms.t);
  showSms.t = setTimeout(() => el.classList.remove("show"), 30000);
}

function setReplyLang(l) {
  const el = $("replylang");
  el.textContent = l === "hi" ? "Hindi" : "English";
  el.className = "lang-chip " + (l === "hi" ? "hi" : "en");
}

function setLevel(level) {
  [...$("steps").children].forEach((el, i) => {
    el.classList.toggle("done", i < level || (i === 0 && level > 0));
    el.classList.toggle("current", i === level);
  });
}

function setExpect(e) {
  expect = e;
  $("expect").textContent = EXPECT_TEXT[e] || "";
  $("expect").classList.toggle("show", !!EXPECT_TEXT[e]);
  if (e && e.startsWith("keypad")) showKeypad(true);
}

function showMetrics(m) {
  const rows = [["Speech to text", m.stt_ms], ["Understanding + bank", m.brain_ms], ["Voice synthesis", m.tts_first_ms],
                ["You stop → Vaani speaks", m.end_of_speech_to_first_audio_ms]];
  const max = Math.max(1500, ...rows.map((r) => r[1] || 0));
  $("bars").innerHTML = rows.map(([l, v], i) => `<div class="bar ${i === 3 ? "total" : ""}"><span>${l}</span><div class="track"><div class="fill" style="width:${((v || 0) / max) * 100}%"></div></div><span class="v">${v == null ? "–" : (v >= 1000 ? (v / 1000).toFixed(1) + " s" : v + " ms")}</span></div>`).join("")
    + (m.filler ? '<p class="muted small">A filler phrase played while the bank responded.</p>' : "");
}

const EV_LABEL = {
  intent: "Understood", policy_decision: "Policy", system_call: "Bank system (simulated)", auth_step: "Verification",
  confirmation_requested: "Asked to confirm", confirmation: "Confirmation", language_switch: "Language switched", escalation: "Transfer",
  security: "Security", barge_in: "Interrupted", kb_answer: "Knowledge base", clarification: "Clarifying", error: "Error",
  continuity: "Previous call found", csat: "Rating", human_joined: "Executive joined", latency: null, caller_turn: null, agent_turn: null,
  call_started: "Call started", providers: null, call_ended: "Call ended", stt_discarded: "Ignored noise", resumed: "Resumed speaking",
};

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
    case "security": case "error": cls = "deny"; detail = p.event || p.error || p.where || ""; break;
    case "escalation": cls = "lang"; detail = `${p.department} (${p.reason})`; break;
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

function renderChips() {
  const box = $("chips");
  box.innerHTML = "";
  for (const s of SUGGESTIONS) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "chip";
    b.textContent = s;
    if (/[\u0900-\u097F]/.test(s)) b.lang = "hi";
    b.onclick = () => sendText(s);
    box.appendChild(b);
  }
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
$("kpbtn").onclick = () => showKeypad(!$("kpwrap").classList.contains("open"));
$("mutebtn").onclick = () => {
  if (!audio) return;
  audio.muted = !audio.muted;
  $("mutebtn").setAttribute("aria-pressed", audio.muted);
  $("mutebtn").classList.toggle("on", audio.muted);
  $("mutebtn").querySelector("use").setAttribute("href", audio.muted ? "#i-mic-off" : "#i-mic");
  $("mutebtn").querySelector("span").textContent = audio.muted ? "Unmute" : "Mute";
};
$("typedform").onsubmit = (e) => {
  e.preventDefault();
  const t = $("typed").value.trim();
  if (!t) return;
  sendText(t);
  $("typed").value = "";
};
$("f-down").onchange = setFailure;
$("f-slow").onchange = setFailure;
$("reset").onclick = async () => { await fetch("/api/admin/reset", { method: "POST" }); $("f-down").checked = $("f-slow").checked = false; addSystem("Demo state reset"); };
document.addEventListener("keydown", (e) => {
  if (!ws || document.activeElement === $("typed") || e.ctrlKey || e.metaKey || e.altKey) return;
  if (/^[0-9]$/.test(e.key)) { pressKey(e.key); e.preventDefault(); }
  else if (e.key === "Backspace") { pressKey("⌫"); e.preventDefault(); }
  else if (e.key === "Enter" && $("keys").value) { sendKeys(); e.preventDefault(); }
});
loadCustomers();
buildKeypad();
setLevel(0);
