// Caller's phone: only what a customer would see. Vaani's reasoning lives on /monitor.
import { AudioIO, speakBrowser } from "/static/audio.js";

const $ = (id) => document.getElementById(id);
let ws = null, audio = null, expect = null, ended = false;
let mode = "voice", ani = null, thinking = false, humanMode = false, micLevel = 0, t0 = 0, captionsOn = false;
let tickTimer = null, clockTimer = null;

const EXPECT_LEN = { keypad_mobile: 10, keypad_last4: 4, keypad_otp: 6, csat: 1 };
const EXPECT_TEXT = {
  keypad_mobile: "Enter your 10-digit registered mobile number",
  keypad_last4: "Enter the last 4 digits of your card or account",
  keypad_otp: "Enter the OTP from the SMS: don't say it aloud",
  yes_no: "Say yes or no · or press 1 for yes, 2 for no",
  csat: "Rate the call from 1 to 5",
};

// ---------------------------------------------------------------- "calling from" (which SIM / customer)
async function loadCustomers() {
  const r = await fetch("/api/demo/customers").then((x) => x.json()).catch(() => ({ customers: [] }));
  const list = [...r.customers.map((c) => ({ mobile: c.mobile, name: c.name, hint: c.hint_last4 })),
                { mobile: "9000000001", name: "Unregistered number", hint: null, unknown: true }];
  const box = $("contacts");
  box.innerHTML = "";
  list.forEach((c, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "contact" + (c.unknown ? " unknown" : "");
    b.setAttribute("role", "radio");
    b.dataset.ani = c.mobile;
    const initials = c.unknown ? "?" : c.name.split(" ").map((p) => p[0]).slice(0, 2).join("");
    b.innerHTML = `<span class="avatar"></span><span class="c-main"><b></b><small></small></span><span class="c-hint"></span>`;
    b.querySelector(".avatar").textContent = initials;
    b.querySelector("b").textContent = c.name;
    b.querySelector("small").textContent = `+91 ${c.mobile.slice(0, 5)} ${c.mobile.slice(5)}`;
    if (c.hint) { b.querySelector(".c-hint").innerHTML = `card ends<b></b>`; b.querySelector(".c-hint b").textContent = c.hint; }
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

// ---------------------------------------------------------------- keypad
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

function showCaptions(on) {
  captionsOn = on;
  $("captions").classList.toggle("open", on);
  $("ccbtn").setAttribute("aria-pressed", on);
  $("ccbtn").classList.toggle("on", on);
}

// ---------------------------------------------------------------- call
async function startCall() {
  ended = false; humanMode = false; thinking = false;
  $("captions").innerHTML = "";
  $("sms").classList.remove("show");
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
    catch (e) { flash("Microphone not available. Choose Type instead."); audio = null; return; }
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
  document.body.classList.toggle("typing", mode === "text");
  $("pre").hidden = true;
  $("live").hidden = false;
  $("callbtn").classList.add("hang");
  $("callbtn").querySelector("span").textContent = "End call";
  $("callbtn").setAttribute("aria-label", "End call");
  $("typedform").hidden = mode !== "text";
  $("typed").disabled = $("sendtyped").disabled = false;
  $("mutebtn").hidden = mode !== "voice";
  $("ccbtn").hidden = mode !== "voice";
  showCaptions(mode === "text" || captionsOn);
  showKeypad(false);
  $("timer").textContent = "00:00";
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
  document.body.classList.remove("in-call", "typing");
  $("live").hidden = true;
  $("pre").hidden = false;
  $("callbtn").classList.remove("hang");
  $("callbtn").querySelector("span").textContent = "Call";
  $("callbtn").setAttribute("aria-label", "Call AU Bank customer care");
  $("typed").disabled = $("sendtyped").disabled = true;
  setExpect(null);
  flash(ended ? "Call ended · " + $("timer").textContent : "Call disconnected");
}

// orb + status line, refreshed continuously
function tick() {
  const orb = $("orb");
  const speaking = audio && audio.playing;
  let state, text;
  if (humanMode) { state = "human"; text = "Connected to a bank executive"; }
  else if (speaking) { state = "speaking"; text = "Vaani is speaking"; }
  else if (thinking) { state = "thinking"; text = "One moment…"; }
  else if (mode === "voice" && audio && audio.muted) { state = "muted"; text = "Microphone muted"; }
  else if (mode === "voice" && micLevel > 0.12) { state = "hearing"; text = "Listening…"; }
  else { state = mode === "voice" ? "listening" : "ready"; text = mode === "voice" ? "Vaani is listening" : "Vaani is listening · type below"; }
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
  thinking = true;
  if (expect && expect.startsWith("keypad")) setTimeout(() => showKeypad(false), 250);
}

function sendText(t) {
  if (!t || !ws) return;
  if (audio && audio.playing) { audio.stopAll(); send({ type: "barge_in" }); }
  send({ type: "text", text: t });
  thinking = !humanMode;
}

// ---------------------------------------------------------------- messages from the bank
async function onMessage(ev) {
  if (ev.data instanceof ArrayBuffer) {
    const bytes = new Uint8Array(ev.data);
    if (bytes[0] === 1) await audio.playWav(ev.data.slice(1));
    else if (bytes[0] === 2) audio.playPcm(ev.data.slice(1));
    return;
  }
  const m = JSON.parse(ev.data);
  switch (m.type) {
    case "transcript":
      if (m.role === "human_agent") caption("them", m.text);
      else { caption("me", m.text); thinking = !humanMode; }
      break;
    case "agent":
      thinking = false;
      caption("them", m.text);
      setExpect(m.expect);
      break;
    case "speak":
      speakBrowser(m.text, m.lang, m.rate, () => send({ type: "playback_done" }), () => send({ type: "clip_done" }));
      break;
    case "stop_audio": if (audio) audio.stopAll(); break;
    case "sms": showSms(m.text); break;
    case "transfer": thinking = false; $("callstate").textContent = "Transferring you…"; break;
    case "agent_joined": humanMode = true; break;
    case "notice": thinking = false; flash(m.text); break;
    case "end": ended = true; endCall(false); break;
  }
}

function caption(who, text) {
  if (!text || text.startsWith("[")) return;           // keypad entries stay private
  const box = $("captions");
  const d = document.createElement("p");
  d.className = who;
  if (/[\u0900-\u097F]/.test(text)) d.lang = "hi";
  d.textContent = text;
  box.appendChild(d);
  while (box.children.length > 30) box.firstChild.remove();
  box.scrollTop = box.scrollHeight;
}

function flash(text) {
  const el = $("sms");
  el.innerHTML = '<div class="sms-body"></div>';
  el.querySelector(".sms-body").textContent = text;
  el.onclick = () => el.classList.remove("show");
  el.classList.add("show");
  clearTimeout(showSms.t);
  showSms.t = setTimeout(() => el.classList.remove("show"), 4000);
}

function showSms(text) {
  const el = $("sms");
  const code = (text.match(/\b\d{6}\b/) || [])[0];
  el.innerHTML = `<div class="sms-head"><span class="sms-app">Messages · AU Bank</span><span>now</span></div><div class="sms-body"></div>${code ? '<button type="button" class="sms-fill">Fill keypad</button>' : ""}`;
  el.querySelector(".sms-body").textContent = text;
  if (code) el.querySelector(".sms-fill").onclick = (e) => { e.stopPropagation(); $("keys").value = code; showKeypad(true); el.classList.remove("show"); $("sendkeys").focus(); };
  el.onclick = () => el.classList.remove("show");
  el.classList.add("show");
  clearTimeout(showSms.t);
  showSms.t = setTimeout(() => el.classList.remove("show"), 30000);
}

function setExpect(e) {
  expect = e;
  $("expect").textContent = EXPECT_TEXT[e] || "";
  $("expect").classList.toggle("show", !!EXPECT_TEXT[e]);
  if (e && e.startsWith("keypad")) showKeypad(true);
}

// ---------------------------------------------------------------- controls
$("callbtn").onclick = () => (ws ? endCall(true) : startCall());
$("sendkeys").onclick = sendKeys;
$("kpbtn").onclick = () => showKeypad(!$("kpwrap").classList.contains("open"));
$("ccbtn").onclick = () => showCaptions(!captionsOn);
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
document.addEventListener("keydown", (e) => {
  if (!ws || document.activeElement === $("typed") || e.ctrlKey || e.metaKey || e.altKey) return;
  if (/^[0-9]$/.test(e.key)) { pressKey(e.key); e.preventDefault(); }
  else if (e.key === "Backspace") { pressKey("⌫"); e.preventDefault(); }
  else if (e.key === "Enter" && $("keys").value) { sendKeys(); e.preventDefault(); }
});
loadCustomers();
buildKeypad();
