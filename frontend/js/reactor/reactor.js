// Reactor — the NEXXA orb (NexxaOrb.dc.html from the Claude Design).
//
// The orb itself is pure CSS (see css/main.css, "the orb"). This module is
// the design's `renderVals()`: it turns state / mic level / intensity into
// the custom properties and data attribute the CSS reads. One set of values
// on <html> drives every orb instance on the page, so the chat, thread and
// voice orbs are always in sync.
// Pure presentation: no network, no audio, no business logic.

const STATES = new Set(['idle', 'listening', 'thinking', 'speaking']);
const clamp01 = (v) => Math.max(0, Math.min(1, v));

export class Orb {
  #root = document.documentElement;
  #state = 'idle';
  #level = 0;       // mic loudness 0..1
  #intensity = 1;   // "Core intensity" setting, 0.5..1.4

  /**
   * @param {HTMLTemplateElement} template  the orb markup
   * @param {Iterable<Element>} slots       elements to fill with a clone each
   */
  constructor(template, slots) {
    for (const slot of slots) slot.replaceChildren(template.content.cloneNode(true));
    this.#apply();
  }

  get state() { return this.#state; }

  /** @param {'idle'|'listening'|'thinking'|'speaking'} s */
  set state(s) {
    if (!STATES.has(s) || s === this.#state) return;
    this.#state = s;
    this.#apply();
  }

  /** Microphone loudness 0..1. Swells the orb while listening / speaking. */
  set level(v) {
    const lvl = clamp01(Number(v) || 0);
    if (Math.abs(lvl - this.#level) < 0.01) return;
    this.#level = lvl;
    this.#apply();
  }

  set intensity(k) {
    this.#intensity = Number(k) || 1;
    this.#apply();
  }

  #apply() {
    const s = this.#state;
    const lvl = this.#level;
    const k = this.#intensity;
    const listening = s === 'listening';
    const speaking = s === 'speaking';
    const thinking = s === 'thinking';
    const scale = 1 + (listening ? 0.055 * lvl : speaking ? 0.028 * lvl : 0);

    const vars = {
      '--orb-slow': (thinking ? 24 : 58) + 's',
      '--orb-mid': (thinking ? 18 : 44) + 's',
      '--orb-fast': (thinking ? 12 : speaking ? 26 : 38) + 's',
      '--orb-bloom': clamp01((s === 'idle' ? 0.7 : listening ? 0.85 + 0.15 * lvl : speaking ? 0.9 + 0.1 * lvl : 1) * k),
      '--orb-glow': clamp01((s === 'idle' ? 0.55 : listening ? 0.68 + 0.3 * lvl : speaking ? 0.74 + 0.2 * lvl : 0.85) * k),
      '--orb-midop': clamp01((s === 'idle' ? 0.72 : 0.95) * k),
      '--orb-rim': clamp01((s === 'idle' ? 0.92 : speaking ? 0.85 + 0.15 * lvl : 1) * k),
      '--orb-scale': scale.toFixed(3),
    };
    for (const [name, value] of Object.entries(vars)) this.#root.style.setProperty(name, String(value));
    if (this.#root.dataset.orbState !== s) this.#root.dataset.orbState = s;
  }
}
