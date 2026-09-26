// NEXXA frontend entry point.
//
// Wires: microphone -> WebSocket -> backend STT -> brain -> streamed replies,
// and drives the UI from the NEXXA Claude Design (NEXXA.dc.html): three
// screens (chat / voice / settings), a welcome that becomes a message thread,
// and the orb as the primary control — click it to start/stop listening.
// The design's mock `Component` state and `renderVals()` map onto the real
// backend here; ws.js and mic.js are unchanged.

import { socket } from './ws.js';
import { Microphone, NoMicrophoneError, AmbiguousMicrophoneError } from './mic.js';
import { Orb } from './reactor/reactor.js';
import { tts } from './tts.js';

const $ = (id) => document.getElementById(id);
const ui = {
  navBtns: document.querySelectorAll('.nav-btn'),
  screens: { chat: $('screen-chat'), voice: $('screen-voice'), settings: $('screen-settings') },
  welcome: $('welcome'),
  thread: $('thread'),
  dots: $('dots'),
  hints: document.querySelectorAll('[data-hint]'),
  draft: $('draft'),
  typeLink: $('type-link'),
  voiceLine: $('voice-line'),
  device: $('mic-device'),
  userName: document.querySelector('[data-user-name]'),
};

// -- state (mirrors the design's Component.state) ---------------------------

const state = {
  screen: 'chat',
  assistant: 'idle',   // what the backend says: idle | listening | thinking | speaking
  messages: 0,         // count only; the DOM holds the thread
  typing: false,
  heard: '',           // latest transcript, shown on the voice screen while listening
  lastAi: '',
  replyText: '',       // text streamed so far for the reply in progress
  hintOverride: '',    // transient error text in the hint slot
  connected: false,
};

const SETTINGS_KEY = 'nexxa.settings';
const settings = Object.assign({
  voice: 'Aria', lang: 'English (US)', theme: 'Midnight', style: 'Balanced',
  rate: 55, sens: 70, glow: 100,
  voiceReplies: true, wake: true, memory: true, launch: true,
}, readJSON(SETTINGS_KEY));

const PREF_KEY = 'nexxa.micDeviceId';
const readPref = () => { try { return localStorage.getItem(PREF_KEY); } catch { return null; } };
const savePref = (id) => { try { localStorage.setItem(PREF_KEY, id); } catch { /* ignore */ } };
function readJSON(key) { try { return JSON.parse(localStorage.getItem(key)) ?? {}; } catch { return {}; } }
function writeJSON(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch { /* ignore */ } }

// -- orb ------------------------------------------------------------------

const orb = new Orb($('orb-tpl'), document.querySelectorAll('.orb-slot'));
orb.intensity = settings.glow / 100;

const mic = new Microphone(
  (pcm) => socket.sendAudio(pcm),
  (rms) => { orb.level = Math.min(1, rms * 4); },
);

/** The orb shows the backend state, except that an armed microphone reads
 *  as "listening" even while the VAD is quiet. */
function orbState() {
  // Speech runs in the browser, so the backend has already gone back to idle
  // by the time we are talking; real playback decides this one.
  if (tts.speaking) return 'speaking';
  return state.assistant === 'idle' && mic.active ? 'listening' : state.assistant;
}

// -- render (the design's renderVals) -----------------------------------------

function render() {
  const s = orbState();
  orb.state = s;

  for (const b of ui.navBtns) b.classList.toggle('is-active', b.dataset.screen === state.screen);
  for (const [name, el] of Object.entries(ui.screens)) el.hidden = name !== state.screen;

  const welcome = state.messages === 0;
  ui.welcome.hidden = !welcome;
  ui.thread.hidden = welcome;
  ui.dots.hidden = !(s === 'thinking' && !state.replyText);

  const hint = state.hintOverride
    || (!state.connected ? 'CONNECTING TO NEXXA'
      : mic.active ? 'LISTENING — CLICK TO STOP'
      : s === 'speaking' ? 'SPEAKING'
      : s === 'thinking' ? 'THINKING'
      : 'CLICK THE ORB TO SPEAK');
  const active = s !== 'idle' || !state.connected || !!state.hintOverride;
  for (const el of ui.hints) {
    el.textContent = hint;
    // On the welcome screen the hint only appears while something is happening.
    if (el.closest('.welcome')) el.hidden = !active;
  }

  // Voice line: what was heard until the reply lands, then the reply. The
  // mic stays armed between turns, so "listening" alone doesn't decide it.
  ui.voiceLine.textContent = s === 'thinking' ? 'Thinking…'
    : state.heard ? state.heard
    : state.lastAi ? state.lastAi
    : mic.active ? 'Listening…'
    : 'Tap the microphone and talk to NEXXA.';

  ui.draft.hidden = !state.typing;
  ui.typeLink.hidden = state.typing;
  ui.draft.disabled = !state.connected;
}

// Playback start/end moves the orb between speaking and idle.
tts.onChange(render);

// -- backend connection ------------------------------------------------------

socket.onStatus((st) => {
  state.connected = st === 'open';
  if (!state.connected) {
    state.assistant = 'idle';
    tts.cancel();
    if (mic.active) stopListening();
  }
  render();
});

// The reply currently being streamed, if any.
let replyEl = null;

socket.onMessage((msg) => {
  switch (msg.type) {
    case 'ready':
      console.info('[NEXXA] brain:', msg.brain);
      break;
    case 'state':
      state.assistant = msg.state;
      // Barge-in on the user's voice. With the microphone open on speakers the
      // VAD also hears NEXXA itself, so its own playback must never count as an
      // interruption; clicking the orb and a real transcript still cut it off.
      if (msg.state === 'listening' && !tts.speaking) tts.cancel();
      render();
      break;
    case 'vad':
      // Loudness already animates the orb; nothing else to show.
      break;
    case 'transcript':
      tts.cancel();
      state.heard = msg.text;
      addMessage('user', msg.text);
      break;
    case 'reply_start':
      tts.cancel();
      state.replyText = '';
      replyEl = addMessage('ai', '');
      break;
    case 'reply_delta':
      if (!replyEl) replyEl = addMessage('ai', '');
      state.replyText += msg.text;
      replyEl.textContent = state.replyText;
      ui.thread.scrollTop = ui.thread.scrollHeight;
      render();
      break;
    case 'reply':
      if (!replyEl) replyEl = addMessage('ai', '');
      replyEl.textContent = msg.text;
      state.lastAi = msg.text;
      state.replyText = '';
      state.heard = '';
      replyEl = null;
      if (settings.voiceReplies && !msg.interrupted) speak(msg.text);
      render();
      break;
    case 'error':
      failTurn(msg.message);
      break;
  }
});

/**
 * A backend error ends the turn. A brain/provider failure (a Gemini 503, say)
 * means no reply is coming, so nothing may be left running: the empty bubble
 * `reply_start` opened is dropped, speech and the microphone are stopped, and
 * the orb falls back to idle. The error shows in the thread and, briefly, in
 * the hint slot; the next click on the orb starts a normal turn again.
 */
async function failTurn(message) {
  tts.cancel();
  state.assistant = 'idle';
  state.replyText = '';
  state.heard = '';
  if (replyEl && !replyEl.textContent) { replyEl.remove(); state.messages--; }
  replyEl = null;

  fail(shortError(message));
  if (mic.active) await stopListening();
  addMessage('error', message);   // renders
}

/** The hint slot is one short line, so keep the readable head of the error. */
function shortError(message) {
  const text = String(message ?? '').split('{')[0].replace(/\s+/g, ' ').replace(/[.:,\s]+$/, '').trim();
  if (!text) return 'SOMETHING WENT WRONG';
  return (text.length > 42 ? `${text.slice(0, 41)}…` : text).toUpperCase();
}

/** Append a line to the thread (before the thinking dots). Returns the element. */
function addMessage(role, text) {
  const el = document.createElement('div');
  el.className = `msg ${role}`;
  el.textContent = text;
  ui.thread.insertBefore(el, ui.dots);
  state.messages++;
  if (role === 'user') { state.replyText = ''; state.heard = text; }
  render();
  ui.thread.scrollTop = ui.thread.scrollHeight;
  return el;
}

// -- speech out ---------------------------------------------------------------

/** Say a reply aloud, at the rate chosen in Settings. */
function speak(text) {
  if (!tts.supported) return;
  tts.speak(text, { rate: settings.rate });
}

// -- typed input (bypasses the microphone) -----------------------------------

function send(text) {
  text = String(text ?? '').trim();
  if (!text || !socket.connected) return false;
  socket.sendJSON({ type: 'text', text });
  tts.cancel();
  clearFail();
  state.typing = false;
  ui.draft.value = '';
  addMessage('user', text);
  return true;
}

ui.typeLink.addEventListener('click', () => {
  state.typing = true;
  render();
  ui.draft.focus();
});
ui.draft.addEventListener('keydown', (ev) => {
  if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); send(ui.draft.value); }
  if (ev.key === 'Escape') { state.typing = false; render(); }
});
ui.draft.addEventListener('blur', () => {
  if (!ui.draft.value.trim()) { state.typing = false; render(); }
});
for (const b of document.querySelectorAll('.sugg')) {
  b.addEventListener('click', () => send(b.textContent));
}

// -- screens -----------------------------------------------------------------

for (const b of ui.navBtns) {
  b.addEventListener('click', () => { state.screen = b.dataset.screen; render(); });
}

socket.connect();

// -- microphone device list ----------------------------------------------------

/**
 * Fill the dropdown with every usable audio input (best first), then the
 * rejected loopbacks as disabled entries so it's clear why they're unavailable.
 * Returns the list of usable devices.
 */
async function refreshDeviceList(selectId = null) {
  const { usable, rejected } = await Microphone.listDevices();
  const pref = selectId ?? readPref();
  ui.device.replaceChildren();

  if (usable.length === 0) {
    ui.device.append(new Option('— no audio input devices found —', ''));
  }
  for (const d of usable) {
    const name = d.label || 'Microphone (allow access to see its name)';
    ui.device.append(new Option(name, d.deviceId));
  }
  for (const d of rejected) {
    const o = new Option(`✕ ${d.label} — loopback, not allowed`, d.deviceId);
    o.disabled = true;
    ui.device.append(o);
  }
  ui.device.disabled = usable.length === 0 || mic.active;

  // Deterministic default: the top-ranked device, unless the user chose one.
  if (usable.length) {
    ui.device.value = usable.some((d) => d.deviceId === pref) ? pref : usable[0].deviceId;
  }
  return usable;
}

ui.device.addEventListener('change', () => savePref(ui.device.value));
navigator.mediaDevices.addEventListener('devicechange', () => refreshDeviceList());
refreshDeviceList();

// -- microphone start/stop -----------------------------------------------------

async function stopListening() {
  await mic.stop();
  socket.sendJSON({ type: 'stop' });
  ui.device.disabled = false;
  orb.level = 0;
  render();
}

async function toggleListening() {
  if (mic.active) {
    await stopListening();
    return;
  }
  if (!socket.connected) return;

  // Arming the mic is an interruption: stop talking before we listen.
  tts.cancel();
  clearFail();

  // Only pass an explicit preference if the user actually changed the dropdown
  // (or one was saved). Otherwise let the policy choose deterministically.
  const preferredId = readPref() || null;
  state.heard = '';

  try {
    await mic.start(preferredId);
    await refreshDeviceList(mic.device.deviceId);   // labels are unlocked now
    ui.device.disabled = true;                       // no hot-swapping while capturing
    console.info('[NEXXA] listening on', mic.device.label, '@', mic.sampleRate, 'Hz');
  } catch (err) {
    if (err instanceof NoMicrophoneError) {
      fail('NO MICROPHONE FOUND');
    } else if (err instanceof AmbiguousMicrophoneError) {
      fail('CHOOSE A MICROPHONE IN SETTINGS');
      state.screen = 'settings';
    } else if (err.name === 'NotAllowedError') {
      fail('MICROPHONE ACCESS DENIED');
    } else {
      fail(`MICROPHONE ERROR — ${err.name}`);
    }
    console.error('[NEXXA mic]', err);
    await refreshDeviceList();                       // show whatever we now know
  }
  render();
}

for (const b of document.querySelectorAll('.orb-btn')) b.addEventListener('click', toggleListening);

let hintTimer = 0;
function fail(text) {
  state.hintOverride = text;
  clearTimeout(hintTimer);
  hintTimer = setTimeout(() => { state.hintOverride = ''; render(); }, 6000);
}

/** Drop a transient error hint early: a new turn describes itself. */
function clearFail() {
  clearTimeout(hintTimer);
  state.hintOverride = '';
}

// -- settings ------------------------------------------------------------------
// Input device and Core intensity are live; the rest are remembered
// preferences awaiting their backend phases (TTS, wake word, memory…).

function applySettings() {
  for (const el of document.querySelectorAll('[data-setting]')) {
    const key = el.dataset.setting;
    if (el.classList.contains('sw')) el.setAttribute('aria-checked', String(!!settings[key]));
    else if (el.classList.contains('segs')) {
      for (const seg of el.querySelectorAll('.seg')) seg.classList.toggle('is-active', seg.dataset.value === settings[key]);
    } else el.value = settings[key];
  }
  orb.intensity = settings.glow / 100;
  document.documentElement.dataset.theme = settings.theme;
}

function setSetting(key, value) {
  settings[key] = value;
  writeJSON(SETTINGS_KEY, settings);
  applySettings();
}

for (const el of document.querySelectorAll('[data-setting]')) {
  const key = el.dataset.setting;
  if (el.classList.contains('sw')) el.addEventListener('click', () => setSetting(key, !settings[key]));
  else if (el.classList.contains('segs')) {
    for (const seg of el.querySelectorAll('.seg')) seg.addEventListener('click', () => setSetting(key, seg.dataset.value));
  } else if (el.type === 'range') el.addEventListener('input', () => setSetting(key, Number(el.value)));
  else el.addEventListener('change', () => setSetting(key, el.value));
}

applySettings();
render();
