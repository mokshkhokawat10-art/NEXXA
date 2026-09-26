# NEXXA

**Your Personal AI Assistant**

A clean-room build. Every subsystem lives in its own module so it can be
developed, tested and swapped independently.

## Architecture

```
Browser (frontend)                      Python (backend)
┌──────────────────────┐    WebSocket    ┌─────────────────────────────┐
│ reactor  (Canvas UI) │ ◄────────────► │ api/websocket               │
│ mic      (capture)   │                │        │                    │
│ ws       (transport) │                │      core  (orchestrator)   │
└──────────────────────┘                │   ┌────┼──────┬──────┬────┐ │
                                        │ voice brain tasks  tts   │ │
                                        │   (STT)  (AI) (tools)    │ │
                                        │        memory   config   │ │
                                        └─────────────────────────────┘
```

**Flow:** mic audio → `voice` (speech-to-text) → `brain` (AI, reads `memory`)
→ optionally `tasks` (tool execution) → `tts` → audio back to the browser.
`core` drives this pipeline and pushes state changes (idle / listening /
thinking / speaking) to the reactor. A typed message enters the same
pipeline after the `voice` step.

**Rule:** subsystems never import each other. Only `core` calls them.

## Layout

```
NEXXA/
├── frontend/                 Static site — HTML, CSS, vanilla JS, Canvas
│   ├── index.html            Screens from the NEXXA Claude Design: chat, voice, settings
│   ├── css/main.css          Design styles + the CSS orb (translated from NEXXA.dc.html)
│   └── js/
│       ├── app.js            Frontend entry point / wiring
│       ├── ws.js             WebSocket client (only place that touches the socket)
│       ├── mic.js            Microphone capture → streams audio to backend
│       └── reactor/
│           └── reactor.js    Orb controller: state/level → CSS custom properties
│
├── backend/                  Python — FastAPI + WebSocket
│   ├── requirements.txt      Minimal deps, grown per phase
│   └── app/
│       ├── main.py           FastAPI app factory / entry point
│       ├── api/              Transport layer: HTTP routes + /ws endpoint
│       ├── core/             Orchestrator + assistant state machine
│       │   └── assistant.py  AssistantSession: per-client pipeline + state + history
│       ├── voice/            Voice input
│       │   ├── vad.py        Energy VAD + utterance segmenter (adaptive noise floor)
│       │   ├── stt.py        SpeechToText interface + WhisperSTT (faster-whisper)
│       │   └── session.py    Per-client pipeline: PCM → VAD → STT → messages
│       ├── brain/            AI conversation / decision making
│       │   ├── base.py       Brain interface (async streamed replies)
│       │   ├── prompt.py     The NEXXA persona (system prompt), shared by providers
│       │   ├── claude.py     ClaudeBrain (Anthropic SDK, streaming)
│       │   ├── gemini.py     GeminiBrain (google-genai SDK, streaming)
│       │   └── echo.py       EchoBrain: offline fallback when no API key is set
│       ├── tts/              Text-to-speech
│       ├── tasks/            Task & tool/plugin execution
│       ├── memory/           Conversation history + long-term facts
│       └── config/           Settings loading & validation
│
├── config/
│   └── settings.example.json Template for persistent settings
├── .env.example              Template for secrets (API keys)
├── .gitignore
└── README.md
```

## Technology

| Layer    | Stack                                   |
|----------|-----------------------------------------|
| Frontend | HTML, CSS, vanilla JavaScript, Canvas   |
| Backend  | Python, FastAPI, WebSocket              |

## Running

```
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. The frontend is served by the backend so the
browser treats it as a secure origin for microphone access.

First start downloads the whisper `small.en` model (~250 MB, cached by
Hugging Face). Override with `NEXXA_STT_MODEL=tiny.en|base.en|small.en|medium.en`.

### AI brain

Copy `.env.example` to `.env` and set a key:

- `ANTHROPIC_API_KEY` → Claude (`claude-opus-5` by default, streamed)
- `GEMINI_API_KEY` → Gemini via the official `google-genai` SDK
  (`gemini-3.1-flash-lite` by default, streamed; `NEXXA_GEMINI_THINKING=minimal|low|medium|high|off` trades speed for reasoning, default `minimal`)

Override the model with `NEXXA_BRAIN_MODEL`. If both keys are set, Claude
wins; force a provider with `NEXXA_BRAIN=claude|gemini|echo`. Without any
key the backend logs a warning and uses an offline `EchoBrain` so the rest
of the pipeline still works. Keys are read by the backend only and never
sent to the browser — the frontend just receives the brain's name.

Conversation history is per WebSocket session and capped at 40 turns; a new
utterance while a reply is streaming interrupts it (barge-in), and the
partial reply stays in history. "or type instead" reveals a text input that
sends `{"type":"text"}` straight to the brain, bypassing the microphone.

### Microphone selection

Loopback / system-audio inputs (Stereo Mix, What U Hear, Loopback, Monitor,
Wave Out Mix, virtual cables) are **never** selected, even if the OS default.
Physical mics are ranked: Microphone Array > Internal Microphone > Built-in >
Microphone > Mic > Headset. Ties break alphabetically. Start flow:
`getUserMedia({audio:true})` (permission, unlocks labels) → `enumerateDevices()`
→ classify → open the chosen device by exact id. Empty/unknown labels are
never treated as loopback; they are listed but not auto-selected — the user
picks one under Settings → Microphone → Input device. Choice is remembered per browser. If only
loopback devices exist, an error is shown and nothing is opened.
Every device and its accept/reject verdict is logged under `[NEXXA mic]`.

### Audio contract

Browser → backend over `/ws`: **16 kHz, mono, int16 LE PCM**, binary frames
of 1024 samples (64 ms). JSON control messages: `{"type":"stop"}`,
`{"type":"text","text":"…"}`.
Backend → browser: JSON only — `ready`, `state`, `vad`, `transcript`,
`reply_start`, `reply_delta`, `reply`, `error`. Full shapes are documented in
`backend/app/api/websocket.py`.

## Build phases

1. ~~Architecture~~ — project skeleton ✔
2. ~~Microphone input + speech-to-text~~ — incl. minimal WebSocket transport ✔
3. ~~AI conversation~~ — brain + core orchestrator, streamed replies ✔
4. Text-to-speech
5. ~~Reactor interface~~ — orb UI over the working pipeline ✔
6. Task execution / tools
7. Memory
8. Persistent configuration

Each layer is built and tested before the next one begins.
