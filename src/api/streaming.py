"""MJPEG video streaming endpoint."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from src.api.pipeline_runner import pipeline_runner

router = APIRouter(prefix="/api")


async def mjpeg_generator():
    boundary = b"--frame"
    while True:
        jpeg = pipeline_runner.get_latest_jpeg()
        if jpeg is None:
            await asyncio.sleep(0.05)
            continue
        chunk = (
            boundary + b"\r\n"
            b"Content-Type: image/jpeg\r\n"
            b"Content-Length: " + str(len(jpeg)).encode() + b"\r\n\r\n" +
            jpeg + b"\r\n"
        )
        yield chunk
        await asyncio.sleep(0.04)


@router.get("/stream")
async def stream():
    return StreamingResponse(
        mjpeg_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )
