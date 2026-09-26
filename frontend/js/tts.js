// Browser speech synthesis — NEXXA's temporary voice.
//
// Zero cost and no key: everything happens in the browser via the Web Speech
// API, so no audio and no text leave the machine for a TTS vendor. A server
// engine can replace this later behind the same `speak` / `cancel` surface.
//
// The orb follows real playback, not the arrival of text, so `speaking`
// is driven by the utterance's own start/end/error events.
//
// Chrome's synthesiser has two failure modes that both sound like "NEXXA has
// no voice", and both are handled here rather than in the callers:
//   - an utterance queued in the same task as `cancel()` is often swallowed,
//     leaving `speaking === true` and no audio, so a cancel is always given a
//     tick to drain before the next utterance is handed over;
//   - a synth left paused (a backgrounded tab, or a `pause()` whose `resume()`
//     did not take) queues every later utterance silently, so `resume()` runs
//     before each speak and the keepalive never pauses.

/** Voice-name hints, best first. Windows and Chrome both ship a few good
 *  neural voices alongside the old robotic SAPI ones. */
const GOOD = [/natural/i, /neural/i, /premium/i, /enhanced/i, /google/i,
              /\b(aria|jenny|guy|sonia|ryan|libby|emma|brian)\b/i];
const DATED = [/\b(david|zira|mark|hazel|susan)\b/i];

/** Chrome stops a long utterance after ~15s unless it is nudged. */
const KEEPALIVE_MS = 10_000;
/** If nothing is playing this soon after `speak()`, it never will. */
const WATCHDOG_MS = 2_500;
/** Let Chrome's queue drain after a cancel before queueing the next one. */
const AFTER_CANCEL_MS = 150;

function score(v) {
  let n = 0;
  if (GOOD.some((re) => re.test(v.name))) n += 6;
  if (DATED.some((re) => re.test(v.name))) n -= 4;
  if (v.localService === false) n += 2;          // network voices sound better
  if (/^en[-_](US|GB|IN|AU)/i.test(v.lang)) n += 1;
  if (v.default) n += 1;
  return n;
}

class Speaker {
  #voice = null;
  #speaking = false;
  #seq = 0;            // invalidates the handlers of a superseded utterance
  #keepalive = 0;
  #watchdog = 0;
  #queued = 0;         // pending handover after a cancel
  #listeners = new Set();

  constructor() {
    if (!this.supported) return;
    const pick = () => { this.#voice = this.#bestVoice(); };
    pick();
    // Voices load asynchronously, and can change when a device is added.
    speechSynthesis.addEventListener?.('voiceschanged', pick);
  }

  get supported() {
    return typeof speechSynthesis !== 'undefined' && typeof SpeechSynthesisUtterance !== 'undefined';
  }

  /** True from the moment we ask for speech until playback actually ends. */
  get speaking() { return this.#speaking; }

  get voiceName() { return this.#voice?.name ?? null; }

  /** Subscribe to playback start/stop. Returns an unsubscribe fn. */
  onChange(fn) {
    this.#listeners.add(fn);
    return () => this.#listeners.delete(fn);
  }

  /**
   * Speak `text`, replacing anything already in progress.
   * `rate` is the 0..100 "Speaking rate" setting; the default reads a little
   * livelier than the flat synthesiser default.
   */
  speak(text, { rate = 55 } = {}) {
    if (!this.supported) return false;
    text = String(text ?? '').trim();
    if (!text) return false;

    const mine = ++this.#seq;
    clearTimeout(this.#queued);
    this.#queued = 0;

    // Only touch the queue when something is actually in it: a cancel on an
    // idle synth is itself enough to make Chrome swallow the next utterance.
    const busy = speechSynthesis.speaking || speechSynthesis.pending;
    if (busy) { try { speechSynthesis.cancel(); } catch { /* ignore */ } }

    // The orb should react the moment the reply lands, not one event later.
    this.#set(true);

    if (busy) this.#queued = setTimeout(() => this.#start(text, rate, mine, true), AFTER_CANCEL_MS);
    else this.#start(text, rate, mine, true);
    return true;
  }

  /** Stop immediately. Safe to call when nothing is speaking. */
  cancel() {
    if (!this.supported) return;
    this.#seq++;                       // orphan the in-flight utterance's events
    clearTimeout(this.#queued);
    this.#queued = 0;
    this.#set(false);
    try {
      if (speechSynthesis.speaking || speechSynthesis.pending) speechSynthesis.cancel();
    } catch { /* ignore */ }
  }

  /** Hand one utterance to the synthesiser and watch that it really plays. */
  #start(text, rate, mine, mayRetry) {
    if (mine !== this.#seq) return;    // superseded while the queue drained

    const u = new SpeechSynthesisUtterance(text);
    this.#voice ??= this.#bestVoice();
    if (this.#voice) { u.voice = this.#voice; u.lang = this.#voice.lang; }
    u.rate = 0.7 + (Math.min(100, Math.max(0, Number(rate) || 0)) / 100) * 0.7;  // 55 -> ~1.09
    u.pitch = 1;
    u.volume = 1;

    // `live` separates "the engine is rendering audio" from "the queue says
    // it is busy" — only the events below prove anything is being heard.
    let live = false;
    u.onstart = () => { live = true; if (mine === this.#seq) this.#set(true); };
    u.onboundary = () => { live = true; };
    u.onend = () => { if (mine === this.#seq) this.#set(false); };
    u.onerror = (ev) => {
      live = true;                     // an error is an answer; don't retry over it
      // `cancel()` reports itself as an error; that is not worth logging.
      if (!['interrupted', 'canceled'].includes(ev.error)) console.warn('[NEXXA tts]', ev.error);
      if (mine === this.#seq) this.#set(false);
    };

    try {
      speechSynthesis.resume();        // clear a stuck paused queue
      speechSynthesis.speak(u);
    } catch (err) {
      console.warn('[NEXXA tts] speak failed', err);
      this.#set(false);
      return;
    }

    clearTimeout(this.#watchdog);
    this.#watchdog = setTimeout(() => {
      if (live || mine !== this.#seq) return;
      if (mayRetry) {
        // Queued but mute, or never queued at all: one clean retry.
        try { speechSynthesis.cancel(); } catch { /* ignore */ }
        this.#queued = setTimeout(() => this.#start(text, rate, mine, false), AFTER_CANCEL_MS);
        return;
      }
      // Nothing ever played (blocked, or no usable voice) — don't strand the orb.
      console.warn('[NEXXA tts] speech never started');
      this.#set(false);
    }, WATCHDOG_MS);
  }

  #bestVoice() {
    let voices = [];
    try { voices = speechSynthesis.getVoices() ?? []; } catch { return null; }
    const english = voices.filter((v) => /^en\b|^en[-_]/i.test(v.lang));
    const pool = english.length ? english : voices;
    if (!pool.length) return null;
    return pool.reduce((best, v) => (score(v) > score(best) ? v : best));
  }

  #set(on) {
    if (on) this.#startKeepalive(); else this.#stopKeepalive();
    if (on === this.#speaking) return;
    this.#speaking = on;
    for (const fn of this.#listeners) fn(on);
  }

  #startKeepalive() {
    if (this.#keepalive) return;
    // `resume()` alone resets Chrome's ~15s cutoff. The usual `pause()` first
    // is what can leave the synth paused for good, and silent from then on.
    this.#keepalive = setInterval(() => {
      if (speechSynthesis.speaking || speechSynthesis.pending) speechSynthesis.resume();
    }, KEEPALIVE_MS);
  }

  #stopKeepalive() {
    clearInterval(this.#keepalive);
    this.#keepalive = 0;
    clearTimeout(this.#watchdog);
    this.#watchdog = 0;
  }
}

export const tts = new Speaker();
