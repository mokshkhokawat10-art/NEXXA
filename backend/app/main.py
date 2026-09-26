"""NEXXA backend entry point.

Run from the `backend/` directory:
    uvicorn app.main:app --reload

Then open http://127.0.0.1:8000 — the frontend is served from here so the
browser gets a secure-enough origin (localhost) for microphone access.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.websocket import router as ws_router
from app.brain import create_brain
from app.voice import create_stt

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
# Model download chatter is not useful at INFO.
for noisy in ("httpx", "httpx2", "huggingface_hub", "faster_whisper"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

PROJECT_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIR = PROJECT_DIR / "frontend"

# Secrets (API keys) live in the git-ignored project-root .env.
load_dotenv(PROJECT_DIR / ".env")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load the STT model once, before accepting connections.
    stt = create_stt()
    stt.load()
    app.state.stt = stt
    app.state.brain = create_brain()
    yield


app = FastAPI(title="NEXXA", lifespan=lifespan)
app.include_router(ws_router)
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
