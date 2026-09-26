// WebSocket client for the NEXXA backend.
//
// Owns the single connection to `/ws`. Reconnects automatically with
// backoff. Nothing else in the frontend touches the socket directly.

// Port the backend (uvicorn) listens on.
const BACKEND_PORT = '8000';

/**
 * Where the backend lives.
 *
 * The backend serves this page itself, so same-origin is the normal case.
 * But when the page comes from a separate static dev server (Live Server on
 * :5500, say) `location.host` points at that server, which has no `/ws` --
 * so address the backend explicitly. `?backend=host:port` overrides both.
 */
function backendHost() {
  const override = new URLSearchParams(location.search).get('backend');
  if (override) return override;
  // Served by the backend: uvicorn on :8000, or behind a proxy on 80/443.
  if (location.hostname && (!location.port || location.port === BACKEND_PORT)) return location.host;
  return `${location.hostname || '127.0.0.1'}:${BACKEND_PORT}`;
}

const WS_URL = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${backendHost()}/ws`;

class BackendSocket {
  #ws = null;
  #listeners = new Set();
  #statusListeners = new Set();
  #retryMs = 500;
  #closedByUser = false;

  connect() {
    this.#closedByUser = false;
    this.#open();
  }

  disconnect() {
    this.#closedByUser = true;
    this.#ws?.close();
  }

  get connected() {
    return this.#ws?.readyState === WebSocket.OPEN;
  }

  /** Send raw PCM audio (ArrayBuffer). Dropped silently if not connected. */
  sendAudio(buffer) {
    if (this.connected) this.#ws.send(buffer);
  }

  /** Send a JSON control message. */
  sendJSON(obj) {
    if (this.connected) this.#ws.send(JSON.stringify(obj));
  }

  /** Subscribe to parsed JSON messages from the backend. Returns unsubscribe fn. */
  onMessage(fn) {
    this.#listeners.add(fn);
    return () => this.#listeners.delete(fn);
  }

  /** Subscribe to 'connecting' | 'open' | 'closed'. */
  onStatus(fn) {
    this.#statusListeners.add(fn);
    return () => this.#statusListeners.delete(fn);
  }

  #open() {
    this.#emitStatus('connecting');
    const ws = new WebSocket(WS_URL);
    ws.binaryType = 'arraybuffer';
    this.#ws = ws;

    ws.onopen = () => {
      this.#retryMs = 500;
      this.#emitStatus('open');
    };

    ws.onmessage = (ev) => {
      if (typeof ev.data !== 'string') return; // no binary from backend yet
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      for (const fn of this.#listeners) fn(msg);
    };

    ws.onclose = () => {
      this.#emitStatus('closed');
      if (this.#closedByUser) return;
      setTimeout(() => this.#open(), this.#retryMs);
      this.#retryMs = Math.min(this.#retryMs * 2, 8000);
    };

    ws.onerror = () => ws.close();
  }

  #emitStatus(s) {
    for (const fn of this.#statusListeners) fn(s);
  }
}

export const socket = new BackendSocket();
