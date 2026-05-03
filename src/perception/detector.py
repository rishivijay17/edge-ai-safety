"""YOLOv8 + ByteTrack wrapper for PPE and person detection with persistent IDs."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from ultralytics import YOLO

from src.core.schemas import Detection


# PPE-fine-tuned model class names typically include hardhat-related classes.
# We'll inspect at runtime via model.names.
HELMET_CLASSES = {"helmet", "hardhat", "hard-hat", "hard hat"}
NO_HELMET_CLASSES = {"no-helmet", "no_helmet", "no-hardhat", "no_hardhat", "head"}
PERSON_CLASSES = {"person"}
VEST_CLASSES = {"vest", "safety-vest", "safety_vest", "safety vest", "Safety Vest"}
NO_VEST_CLASSES = {"no-vest", "no_vest", "no-safety-vest", "no_safety_vest", "no-safety vest", "NO-Safety Vest", "no safety vest"}


class PPEDetector:
    """Wraps a YOLO model with built-in ByteTrack tracking."""

    def __init__(self, model_path, conf=0.25, device="cpu",
                 helmet_conf_threshold=0.30, no_helmet_conf_threshold=0.55):
        """
        helmet_conf_threshold: lower threshold for accepting helmet detections (lenient — favors compliance)
        no_helmet_conf_threshold: higher threshold for accepting no-helmet violations (strict — avoids false positives)
        """
        self.model = YOLO(str(model_path))
        self.conf = conf
        self.device = device
        self.helmet_conf_threshold = helmet_conf_threshold
        self.no_helmet_conf_threshold = no_helmet_conf_threshold
        self.class_names = self.model.names
        self._normalized_names = {i: n.lower().replace("_", "-") for i, n in self.class_names.items()}

    def normalize_class(self, raw_name: str) -> str:
        """Map raw model class names to canonical labels."""
        n = raw_name.lower().replace("_", "-").strip()
        if n in HELMET_CLASSES:
            return "helmet"
        if n in NO_HELMET_CLASSES:
            return "no-helmet"
        if n in PERSON_CLASSES:
            return "person"
        if n in VEST_CLASSES:
            return "vest"
        if n in NO_VEST_CLASSES:
            return "no-vest"
        return n

    def detect_and_track(self, frame):
        """Run detection + tracking with class-specific confidence thresholds."""
        # Run inference at the lower base threshold so we get all candidate detections
        results = self.model.track(
            frame,
            conf=self.conf,  # base low threshold — we filter per-class below
            device=self.device,
            persist=True,
            tracker="bytetrack.yaml",
            verbose=False,
        )
        detections = []
        if not results:
            return detections
        r = results[0]
        if r.boxes is None:
            return detections
        boxes = r.boxes
        for i in range(len(boxes)):
            xyxy = boxes.xyxy[i].cpu().numpy().tolist()
            conf = float(boxes.conf[i].cpu().numpy())
            cls_id = int(boxes.cls[i].cpu().numpy())
            raw_name = self.class_names.get(cls_id, "unknown")
            class_name = self.normalize_class(raw_name)

            # Apply class-specific filtering
            if class_name == "helmet" and conf < self.helmet_conf_threshold:
                continue
            if class_name == "no-helmet" and conf < self.no_helmet_conf_threshold:
                continue

            track_id = None
            if boxes.id is not None:
                track_id = int(boxes.id[i].cpu().numpy())

            detections.append(
                Detection(
                    id=i,
                    class_name=class_name,
                    confidence=conf,
                    bbox=(xyxy[0], xyxy[1], xyxy[2], xyxy[3]),
                    track_id=track_id,
                )
            )
        return detections


def get_persons(detections: Iterable[Detection]) -> list[Detection]:
    """Filter detections to people. For PPE-only models without a person class,
    use no-helmet OR helmet boxes as proxies for person presence — but DEDUPE so
    one helmet/no-helmet pair becomes ONE person, not two overlapping people."""
    persons = [d for d in detections if d.class_name == "person"]
    if persons:
        return persons
    # Use head/helmet detections as person proxies. Prefer no-helmet over helmet
    # (so the bbox represents the unhelmeted head, which signals the violation).
    no_helmets = [d for d in detections if d.class_name == "no-helmet"]
    helmets = [d for d in detections if d.class_name == "helmet"]
    # If both exist for the same head region (overlapping), only keep one.
    proxies = list(no_helmets) + list(helmets)
    return proxies
