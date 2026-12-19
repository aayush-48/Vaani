// Shared browser audio: microphone capture as 16 kHz PCM16 frames, playback of agent
// speech clips (WAV) and of a live PCM stream (human agent), with instant stop for barge-in.
// Uses one AudioContext at 16 kHz (best supported in Chrome / Edge).

export class AudioIO {
  constructor({ onFrame, onPlaybackDone, onClipDone }) {
    this.onFrame = onFrame;
    this.onPlaybackDone = onPlaybackDone || (() => {});
    this.onClipDone = onClipDone || (() => {});
    this.ctx = null;
    this.sources = new Set();
    this.nextTime = 0;
    this.streamTime = 0;
    this.muted = false;
  }

  async start() {
    this.ctx = new AudioContext({ sampleRate: 16000 });
    await this.ctx.audioWorklet.addModule("/static/capture-worklet.js");
    this.mic = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const src = this.ctx.createMediaStreamSource(this.mic);
    this.node = new AudioWorkletNode(this.ctx, "capture");
    this.node.port.onmessage = (e) => { if (!this.muted) this.onFrame(e.data); };
    src.connect(this.node);
    // the worklet must reach the destination to keep running; it outputs silence
    this.node.connect(this.ctx.destination);
  }

  async ensureCtx() {
    if (!this.ctx) this.ctx = new AudioContext({ sampleRate: 16000 });
    if (this.ctx.state === "suspended") await this.ctx.resume();
  }

  // Clips are decoded asynchronously, and a short cached clip ("Is there anything else...?") can finish decoding
  // before the longer answer that arrived just ahead of it. Chain them so they are scheduled in arrival order.
  playWav(arrayBuffer) {
    const gen = this.gen || 0;
    this.chain = (this.chain || Promise.resolve()).then(() => this._playWav(arrayBuffer, gen)).catch(() => {});
    return this.chain;
  }

  async _playWav(arrayBuffer, gen) {
    await this.ensureCtx();
    const buf = await this.ctx.decodeAudioData(arrayBuffer);
    if (gen !== (this.gen || 0)) return;   // stopped (barge-in) while this clip was waiting: drop it
    const s = this.ctx.createBufferSource();
    s.buffer = buf;
    s.connect(this.ctx.destination);
    const at = Math.max(this.ctx.currentTime + 0.02, this.nextTime);
    s.start(at);
    this.nextTime = at + buf.duration;
    this.sources.add(s);
    s.onended = () => {
      if (s._stopped) return;          // cut off by barge-in: not heard, not "done"
      this.sources.delete(s);
      this.onClipDone();
      if (this.sources.size === 0) this.onPlaybackDone();
    };
  }

  // raw PCM16 16 kHz chunk from the human agent
  playPcm(int16buf) {
    if (!this.ctx) return;
    const i16 = new Int16Array(int16buf);
    const f = new Float32Array(i16.length);
    for (let i = 0; i < i16.length; i++) f[i] = i16[i] / 32768;
    const b = this.ctx.createBuffer(1, f.length, 16000);
    b.copyToChannel(f, 0);
    const s = this.ctx.createBufferSource();
    s.buffer = b;
    s.connect(this.ctx.destination);
    const at = Math.max(this.ctx.currentTime + 0.08, this.streamTime);
    s.start(at);
    this.streamTime = at + b.duration;
  }

  stopAll() {
    this.gen = (this.gen || 0) + 1;      // clips still queued for decoding are dropped too
    for (const s of this.sources) { s._stopped = true; try { s.stop(); } catch (_) {} }
    this.sources.clear();
    this.nextTime = 0;
    if (window.speechSynthesis) { browserSpeechGen++; window.speechSynthesis.cancel(); }
  }

  get playing() { return this.sources.size > 0 || (window.speechSynthesis && window.speechSynthesis.speaking); }

  close() {
    this.stopAll();
    if (this.mic) this.mic.getTracks().forEach((t) => t.stop());
    if (this.ctx) this.ctx.close();
    this.ctx = null;
  }
}

// Browser speech (TTS_PROVIDER=browser): queue utterances, report each one and the end of the queue.
let browserSpeechGen = 0;   // bumped on cancel so cancelled utterances are not reported as heard
export function speakBrowser(text, lang, rate, done, clipDone = () => {}) {
  if (!window.speechSynthesis) { clipDone(); done(); return; }
  const gen = browserSpeechGen;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = lang === "hi" ? "hi-IN" : "en-IN";
  u.rate = rate || 1;
  const voices = speechSynthesis.getVoices();
  const v = voices.find((x) => x.lang === u.lang) || voices.find((x) => x.lang.startsWith(lang === "hi" ? "hi" : "en"));
  if (v) u.voice = v;
  u.onend = () => {
    if (gen !== browserSpeechGen) return;
    clipDone();
    if (!speechSynthesis.pending && !speechSynthesis.speaking) done();
  };
  speechSynthesis.speak(u);
}
