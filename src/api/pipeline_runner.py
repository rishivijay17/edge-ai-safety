"""Background pipeline runner: runs SafetyPipeline on a video source in a thread,
keeps latest annotated frame for MJPEG, emits violation events to event_bus, and
persists incidents to SQLite."""
from __future__ import annotations

import asyncio
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import cv2
from dotenv import load_dotenv

from src.api.event_bus import event_bus
from src.db.models import Incident
from src.db.session import async_session_maker
from src.pipeline import SafetyPipeline

load_dotenv()


class PipelineRunner:
    """Runs the perception pipeline in a background thread, exposes the latest
    frame for MJPEG, dispatches incidents to DB + event bus."""

    def __init__(self):
        self.pipeline: Optional[SafetyPipeline] = None
        self.cap: Optional[cv2.VideoCapture] = None
        self._latest_jpeg: Optional[bytes] = None
        self._latest_frame_count = 0
        self._frame_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self.snapshot_dir = Path("snapshots")
        self.snapshot_dir.mkdir(exist_ok=True)
        import shutil
        if self.snapshot_dir.exists():
            for f in self.snapshot_dir.glob("*.jpg"):
                f.unlink()
        print("[PipelineRunner] Cleared old snapshots")
        self._last_logged: dict[tuple[int, str], float] = {}
        self.cooldown_seconds = 10.0

    def start(self, loop: asyncio.AbstractEventLoop, source: str | int = 0):
        if self._thread is not None:
            return
        self._loop = loop
        model_path = os.getenv("YOLO_MODEL_PATH", "models/best.pt")
        self.pipeline = SafetyPipeline(model_path=model_path, device="cpu")
        if isinstance(source, str) and source.isdigit():
            source = int(source)
        self.cap = cv2.VideoCapture(source)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.cap.set(cv2.CAP_PROP_FPS, 15)
        if not self.cap.isOpened():
            raise RuntimeError(f"Cannot open video source: {source}")
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        print(f"[PipelineRunner] started on source={source}")

    def stop(self):
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
        if self.cap is not None:
            self.cap.release()
        print("[PipelineRunner] stopped")

    def get_latest_jpeg(self) -> Optional[bytes]:
        with self._frame_lock:
            return self._latest_jpeg

    def _run_loop(self):
        assert self.pipeline is not None and self.cap is not None
        frame_count = 0
        last_annotated_jpeg: bytes | None = None

        while not self._stop_event.is_set():
            ret, frame = self.cap.read()
            if not ret:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue

            frame_count += 1

            if frame_count % 2 != 0:
                if last_annotated_jpeg is not None:
                    with self._frame_lock:
                        self._latest_jpeg = last_annotated_jpeg
                continue

            try:
                result = self.pipeline.process_frame(frame)
            except Exception as e:
                print(f"[PipelineRunner] frame error: {e}")
                continue

            ok, buf = cv2.imencode(".jpg", result.annotated_frame, [cv2.IMWRITE_JPEG_QUALITY, 60])
            if ok:
                last_annotated_jpeg = buf.tobytes()
                with self._frame_lock:
                    self._latest_jpeg = last_annotated_jpeg
                    self._latest_frame_count += 1

            for assessment in result.assessments:
                if not assessment.violation_types:
                    continue
                if not self.pipeline.decision_engine.is_alert(assessment.risk_score):
                    self._push_event({
                        "type": "risk_update",
                        "track_id": assessment.track_id,
                        "risk_score": assessment.risk_score,
                        "violations": assessment.violation_types,
                        "timestamp": datetime.utcnow().isoformat(),
                    })
                    continue
                self._maybe_log_incident(assessment, result.annotated_frame)

    def _maybe_log_incident(self, assessment, annotated_frame):
        now = time.time()
        tid = assessment.track_id if assessment.track_id is not None else -1
        key_types = ",".join(sorted(assessment.violation_types))
        key = (tid, key_types)
        last = self._last_logged.get(key, 0.0)
        if now - last < self.cooldown_seconds:
            return
        self._last_logged[key] = now

        ts = datetime.utcnow()
        ts_str = ts.strftime("%Y%m%d_%H%M%S_%f")
        snap_path = self.snapshot_dir / f"incident_{ts_str}.jpg"
        cv2.imwrite(str(snap_path), annotated_frame)

        if self._loop is not None:
            asyncio.run_coroutine_threadsafe(
                self._persist_incident(assessment, ts, str(snap_path)),
                self._loop,
            )

        self._push_event({
            "type": "incident",
            "track_id": assessment.track_id,
            "risk_score": assessment.risk_score,
            "violations": assessment.violation_types,
            "timestamp": ts.isoformat(),
            "frame_path": str(snap_path),
        })

    async def _persist_incident(self, assessment, ts, snap_path):
        try:
            llm_summary = None
            try:
                from src.alerts.llm_summarizer import generate_summary
                llm_summary = await generate_summary(
                    track_id=assessment.track_id,
                    violation_types=assessment.violation_types,
                    risk_score=assessment.risk_score,
                    timestamp=ts,
                )
            except Exception as e:
                print(f"[PipelineRunner] LLM summary skipped: {e}")

            async with async_session_maker() as session:
                incident = Incident(
                    timestamp=ts,
                    track_id=assessment.track_id,
                    violation_types=",".join(assessment.violation_types),
                    risk_score=assessment.risk_score,
                    confidence=1.0,
                    frame_path=snap_path,
                    llm_summary=llm_summary,
                )
                session.add(incident)
                await session.commit()

            print(f"[PipelineRunner] Incident logged: {assessment.violation_types} risk={assessment.risk_score:.0f}")

        except Exception as e:
            print(f"[PipelineRunner] DB persist error: {e}")

    def _push_event(self, event: dict):
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(event_bus.publish(event), self._loop)


pipeline_runner = PipelineRunner()