"""Download YOLOv8 model weights for the safety pipeline."""
from __future__ import annotations

import sys
from pathlib import Path

import httpx

MODELS_DIR = Path(__file__).parent.parent / "models"
PPE_MODEL_URL = (
    "https://huggingface.co/keremberke/yolov8n-hard-hat-detection"
    "/resolve/main/best.pt"
)
PPE_MODEL_PATH = MODELS_DIR / "ppe_yolov8.pt"
FALLBACK_MODEL_PATH = MODELS_DIR / "yolov8n.pt"


def download_ppe_model() -> bool:
    print(f"Downloading PPE model from {PPE_MODEL_URL} ...")
    try:
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            response = client.get(PPE_MODEL_URL)
            response.raise_for_status()
            PPE_MODEL_PATH.write_bytes(response.content)
        print(f"  Saved to {PPE_MODEL_PATH}")
        return True
    except Exception as exc:
        print(f"  WARNING: PPE model download failed — {exc}", file=sys.stderr)
        return False


def download_fallback_model() -> None:
    print("Downloading fallback yolov8n.pt via ultralytics ...")
    from ultralytics import YOLO

    model = YOLO("yolov8n.pt")
    src = Path("yolov8n.pt")
    if src.exists() and src.resolve() != FALLBACK_MODEL_PATH.resolve():
        FALLBACK_MODEL_PATH.write_bytes(src.read_bytes())
        src.unlink(missing_ok=True)
    elif not FALLBACK_MODEL_PATH.exists():
        import shutil
        cache_candidates = list(Path.home().rglob("yolov8n.pt"))
        if cache_candidates:
            shutil.copy(cache_candidates[0], FALLBACK_MODEL_PATH)
    print(f"  Fallback model ready at {FALLBACK_MODEL_PATH}")


def print_status() -> None:
    print("\n--- Model status ---")
    for pt in sorted(MODELS_DIR.glob("*.pt")):
        size_mb = pt.stat().st_size / 1_048_576
        print(f"  {pt.name}: {size_mb:.1f} MB")


def main() -> None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    success = download_ppe_model()
    if not success:
        print("Falling back to stock YOLOv8n weights.")
        download_fallback_model()
    print_status()


if __name__ == "__main__":
    main()
