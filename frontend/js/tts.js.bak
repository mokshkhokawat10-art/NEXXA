// Browser speech synthesis — NEXXA's temporary voice.
//
// Zero cost and no key: everything happens in the browser via the Web Speech
// API, so no audio and no text leave the machine for a TTS vendor. A server
// engine can replace this later behind the same `speak` / `cancel` surface.
//
// The orb follows real playback, not the arrival of text, so `speaking`
// is driven by the utterance's own start/end/error events.

/** Voice-name hints, best first. Windows and Chrome both ship a few good
 *  neural voices alongside the old robotic SAPI ones. */
const GOOD = [/natural/i, /neural/i, /premium/i, /enhanced/i, /google/i,
              /\b(aria|jenny|guy|sonia|ryan|libby|emma|brian)\b/i];
const DATED = [/\b(david|zira|mark|hazel|susan)\b/i];

/** Chrome stops a long utterance after ~15s unless it is nudged. */
const KEEPALIVE_MS = 10_000;
/** If nothing starts playing this soon, assume it never will. */
const WATCHDOG_MS = 2_000;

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

    this.cancel();
    const mine = ++this.#seq;
    const mineStill = () => mine === this.#seq;

    const u = new SpeechSynthesisUtterance(text);
    this.#voice ??= this.#bestVoice();
    if (this.#voice) { u.voice = this.#voice; u.lang = this.#voice.lang; }
    u.rate = 0.7 + (Math.min(100, Math.max(0, Number(rate) || 0)) / 100) * 0.7;  // 55 -> ~1.09
    u.pitch = 1;
    u.volume = 1;

    u.onstart = () => { if (mineStill()) this.#set(true); };
    u.onend = () => { if (mineStill()) this.#set(false); };
    u.onerror = (ev) => {
      // `cancel()` reports itself as an error; that is not worth logging.
      if (!['interrupted', 'canceled'].includes(ev.error)) console.warn('[NEXXA tts]', ev.error);
      if (mineStill()) this.#set(false);
    };

    // The orb should react the moment the reply lands, not one event later.
    this.#set(true);
    try {
      speechSynthesis.speak(u);
    } catch (err) {
      console.warn('[NEXXA tts] speak failed', err);
      this.#set(false);
      return false;
    }

    clearTimeout(this.#watchdog);
    this.#watchdog = setTimeout(() => {
      // Nothing ever played (blocked, or no usable voice) — don't strand the orb.
      if (mineStill() && !speechSynthesis.speaking && !speechSynthesis.pending) this.#set(false);
    }, WATCHDOG_MS);
    return true;
  }

  /** Stop immediately. Safe to call when nothing is speaking. */
  cancel() {
    if (!this.supported) return;
    this.#seq++;                       // orphan the in-flight utterance's events
    this.#set(false);
    try { speechSynthesis.cancel(); } catch { /* ignore */ }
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
    this.#keepalive = setInterval(() => {
      if (!speechSynthesis.speaking) return;
      speechSynthesis.pause();
      speechSynthesis.resume();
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
