from __future__ import annotations

import logging
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)


def compute_normalized_gaze(
    face_box: tuple[int, int, int, int],
    frame_width: int,
    frame_height: int,
) -> tuple[float, float]:
    """Map face center to normalized (-1..1) yaw and pitch for 3D eye tracking."""
    x, y, w, h = face_box
    cx = x + w / 2.0
    cy = y + h / 2.0
    yaw = ((cx / max(1.0, float(frame_width))) - 0.5) * 2.0
    pitch = ((cy / max(1.0, float(frame_height))) - 0.5) * 2.0
    return (round(max(-1.0, min(1.0, yaw)), 3), round(max(-1.0, min(1.0, pitch)), 3))


class PrivacyGazeTracker:
    """Hardware-off by default; releases cv2.VideoCapture immediately on stop()."""

    def __init__(self) -> None:
        self._running = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._yaw: float = 0.0
        self._pitch: float = 0.0
        self._face_detected: bool = False

    @property
    def is_running(self) -> bool:
        return self._running.is_set()

    def get_gaze(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._running.is_set(),
                "face_detected": self._face_detected,
                "yaw": self._yaw,
                "pitch": self._pitch,
            }

    def start(self) -> bool:
        if self._running.is_set():
            return True
        self._running.set()
        self._thread = threading.Thread(target=self._loop, name="tycho-gaze-tracker", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._running.clear()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        with self._lock:
            self._yaw = 0.0
            self._pitch = 0.0
            self._face_detected = False

    def _loop(self) -> None:
        try:
            import cv2
        except ImportError:
            logger.warning("opencv-python not installed; gaze tracking unavailable.")
            self._running.clear()
            return

        cascade_path = f"{cv2.data.haarcascades}haarcascade_frontalface_default.xml"  # type: ignore[attr-defined]
        cascade = cv2.CascadeClassifier(cascade_path)
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            logger.warning("Webcam could not be opened.")
            self._running.clear()
            return

        try:
            while self._running.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.1)
                    continue
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                faces = cascade.detectMultiScale(
                    gray, scaleFactor=1.2, minNeighbors=5, minSize=(60, 60)
                )
                if len(faces) > 0:
                    x, y, w, h = max(faces, key=lambda f: int(f[2]) * int(f[3]))
                    yaw, pitch = compute_normalized_gaze(
                        (int(x), int(y), int(w), int(h)),
                        int(frame.shape[1]),
                        int(frame.shape[0]),
                    )
                    with self._lock:
                        # Mirror yaw so moving right turns the eye right from the user's perspective
                        self._yaw = -yaw
                        self._pitch = pitch
                        self._face_detected = True
                else:
                    with self._lock:
                        self._face_detected = False
                time.sleep(0.08)
        finally:
            cap.release()
