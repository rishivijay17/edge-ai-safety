"""FastAPI application entry point."""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.pipeline_runner import pipeline_runner
from src.api.routes import router as rest_router
from src.api.streaming import router as stream_router
from src.api.websocket import router as ws_router
from src.db.session import init_db

load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    loop = asyncio.get_running_loop()
    source = os.getenv("VIDEO_SOURCE", "0")
    pipeline_runner.start(loop, source=source)
    print("[api] pipeline runner started")
    yield
    pipeline_runner.stop()
    print("[api] pipeline runner stopped")


app = FastAPI(title="Edge-AI Industrial Safety API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(rest_router)
app.include_router(stream_router)
app.include_router(ws_router)


@app.get("/")
async def root():
    return {
        "service": "Edge-AI Industrial Safety API",
        "version": "0.1.0",
        "endpoints": {
            "stream": "/api/stream",
            "events": "/api/ws/events",
            "incidents": "/api/incidents",
            "stats": "/api/stats",
            "zones": "/api/zones",
            "health": "/api/health",
            "docs": "/docs",
        },
    }
