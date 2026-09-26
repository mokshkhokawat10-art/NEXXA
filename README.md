<a id="top"></a>

<a href="#system"><img src="assets/readme/nav.png" width="100%" alt="NEXXA — System · Architecture · Technology · Demo · Roadmap"></a>

<p align="center"><a href="#system">System</a> · <a href="#architecture">Architecture</a> · <a href="#technology">Technology</a> · <a href="#demo">Demo</a> · <a href="#installation">Install</a> · <a href="#roadmap">Roadmap</a></p>

<a href="#system"><img src="assets/readme/nexxa-hero.gif" width="100%" alt="NEXXA — Your Personal AI Assistant. A voice-first AI assistant built from scratch, designed to listen, think, respond and evolve."></a>

<a id="system"></a>
<img src="assets/readme/how-it-thinks.png" width="100%" alt="NEXXA // How it thinks — User → Voice input → Whisper → NEXXA core → Gemini → Response → Text-to-speech → User">

<details>
<summary><b>Trace a single turn, step by step</b></summary>

1. **Voice input** — the browser captures the microphone and streams 16 kHz mono PCM to `/ws` in 64 ms frames.
2. **Whisper** — an energy VAD segments each utterance; faster-whisper (`small.en`) transcribes it.
3. **NEXXA core** — `AssistantSession` adds the transcript to the session history and drives the state machine: idle → listening → thinking → speaking.
4. **Gemini** — the NEXXA persona prompt and history go to Gemini through the `google-genai` SDK; the reply streams back.
5. **Response** — the core pushes `reply_start` / `reply_delta` / `reply` to the browser as JSON.
6. **Text-to-speech** — the browser speaks the reply with the Web Speech API, picking the best available voice.
7. **User** — the orb follows real playback; speaking over NEXXA interrupts the reply (barge-in).

</details>

<a id="architecture"></a>
<img src="assets/readme/stack-header.png" width="100%" alt="NEXXA // Technology stack — Six layers. One conversation.">

<details>
<summary><img src="assets/readme/layer-01.png" width="96%" alt="L1 Presentation — HTML • CSS • JavaScript"></summary>

The browser-side interface. Served by the backend itself, it renders the orb, picks and captures the microphone (loopback devices are never selected) and speaks replies back.

| | |
|---|---|
| **Technology** | HTML, CSS, vanilla JavaScript, Canvas, AudioWorklet |
| **Role** | User-facing interface and audio I/O |
| **Input** | Microphone audio, typed text, backend JSON messages |
| **Output** | PCM audio frames and `stop` / `text` control messages |

</details>

<details>
<summary><img src="assets/readme/layer-02.png" width="96%" alt="L2 Communication — WebSockets"></summary>

One persistent connection to `/ws`, owned by `ws.js`, with automatic reconnect and backoff. Binary goes up; JSON comes down.

| | |
|---|---|
| **Technology** | WebSockets |
| **Role** | Real-time transport between client and server |
| **Input** | 16 kHz mono int16 LE PCM, 1024-sample frames (64 ms) |
| **Output** | `ready`, `state`, `vad`, `transcript`, `reply_*`, `error` |

</details>

<details>
<summary><img src="assets/readme/layer-03.png" width="96%" alt="L3 Backend — Python • FastAPI • Uvicorn"></summary>

FastAPI, served by Uvicorn, hosts `/ws` and the frontend. `core` is the only module that calls the others — subsystems never import each other.

| | |
|---|---|
| **Technology** | Python, FastAPI, Uvicorn |
| **Role** | Per-client pipeline, state machine and history (capped at 40 turns) |
| **Input** | WebSocket messages from the interface |
| **Output** | Calls to speech and AI services; replies to the client |

</details>

<details>
<summary><img src="assets/readme/layer-04.png" width="96%" alt="L4 AI Intelligence — Gemini"></summary>

Gemini is NEXXA's reasoning engine, behind a swappable `Brain` interface. Claude is also supported, and an offline `EchoBrain` keeps the pipeline running without a key.

| | |
|---|---|
| **Technology** | Gemini via `google-genai`, streamed |
| **Role** | Understanding and response generation |
| **Input** | NEXXA persona prompt + conversation history |
| **Output** | Streamed reply text |

</details>

<details>
<summary><img src="assets/readme/layer-05.png" width="96%" alt="L5 Speech — Whisper • TTS"></summary>

faster-whisper transcribes on the backend after an adaptive energy VAD segments each utterance. Replies are spoken in the browser through the Web Speech API — no audio or text leaves the machine for a TTS vendor.

| | |
|---|---|
| **Technology** | faster-whisper (`small.en` by default), Web Speech API |
| **Role** | Speech recognition and synthesis |
| **Input** | Raw audio (Whisper) · response text (TTS) |
| **Output** | Transcript · synthesized audio |

</details>

<details>
<summary><img src="assets/readme/layer-06.png" width="96%" alt="L6 Runtime — Python / Environment"></summary>

The Python runtime and configuration. Secrets live in a git-ignored `.env` at the project root and are read by the backend only — never sent to the browser.

| | |
|---|---|
| **Technology** | Python, virtual environment, `.env` |
| **Role** | Execution environment |
| **Input** | `requirements.txt`, `.env`, `NEXXA_*` overrides |
| **Output** | A running NEXXA server |

</details>

<a id="technology"></a>
<img src="assets/readme/modules.png" width="100%" alt="NEXXA // Modules — Voice, Intelligence, Real-time, Voice output, Interface, Architecture">

<a id="demo"></a>
<img src="assets/readme/demo-header.png" width="100%" alt="NEXXA // In motion — See it listen.">

<!-- Add screenshots to docs/screenshots/ and uncomment:
<a href="docs/screenshots/01-idle.png"><img src="docs/screenshots/01-idle.png" width="100%" alt="The orb, idle"></a>
<p align="center"><sub>01 — THE ORB, IDLE</sub></p>

<table>
  <tr>
    <td width="50%"><a href="docs/screenshots/02-listening.png"><img src="docs/screenshots/02-listening.png" width="100%" alt="Listening"></a><p align="center"><sub>02 — LISTENING</sub></p></td>
    <td width="50%"><a href="docs/screenshots/03-responding.png"><img src="docs/screenshots/03-responding.png" width="100%" alt="Responding"></a><p align="center"><sub>03 — RESPONDING</sub></p></td>
  </tr>
</table>
-->

<p align="center"><sub>Screenshots coming soon — run it locally via <a href="#installation">Installation</a>.</sub></p>

<img src="assets/readme/status.png" width="100%" alt="System monitor — NEXXA core online, Voice online, AI online, WebSocket connected, TTS online">

<a id="installation"></a>
<img src="assets/readme/install-header.png" width="100%" alt="NEXXA // Installation — Run NEXXA locally.">

Requires Python, a Gemini API key and a Chromium-based browser with microphone access. The first start downloads the Whisper `small.en` model (~250 MB).

### 1 · Clone

```bash
git clone https://github.com/mokshkhokawat10-art/NEXXA.git
cd NEXXA
```

### 2 · Install dependencies

```bash
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt   # macOS/Linux: .venv/bin/pip
```

### 3 · Configure

```bash
# copy .env.example → .env (project root)
GEMINI_API_KEY=your_key_here
```

### 4 · Launch

```bash
.venv\Scripts\python -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` and start talking — or choose “or type instead”.

<details>
<summary><b>Configuration</b></summary>

| Variable | Effect |
|---|---|
| `GEMINI_API_KEY` | Gemini brain (`google-genai`, streamed) |
| `ANTHROPIC_API_KEY` | Claude brain — wins if both keys are set |
| `NEXXA_BRAIN` | Force `claude` \| `gemini` \| `echo` |
| `NEXXA_BRAIN_MODEL` | Override the model |
| `NEXXA_GEMINI_THINKING` | `minimal` (default) \| `low` \| `medium` \| `high` \| `off` |
| `NEXXA_STT_MODEL` | `tiny.en` \| `base.en` \| `small.en` \| `medium.en` |

</details>

<a id="roadmap"></a>
<img src="assets/readme/roadmap.png" width="100%" alt="Roadmap — Completed: voice interaction, Gemini, Whisper, WebSockets, orb interface. In development: memory, system integration. Future: vision, computer control, automation, tool ecosystem.">

<img src="assets/readme/footer.png" width="100%" alt="NEXXA — Designed to listen, think, respond and evolve.">

<p align="center"><a href="#top">Back to top ↑</a> · <a href="#architecture">Documentation</a> · <a href="https://github.com/mokshkhokawat10-art/NEXXA/issues">Report an issue</a></p>
