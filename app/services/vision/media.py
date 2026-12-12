from __future__ import annotations

import base64
import os
import tempfile
from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np


def decode_image_bytes(image_bytes: bytes) -> Optional[np.ndarray]:
    """Decode JPEG/PNG/WebP image bytes into an OpenCV BGR array."""
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def encode_thumbnail(bgr_frame: np.ndarray, max_width: int = 260) -> str:
    """Encode a compact JPEG data URI thumbnail for mobile preview."""
    h, w = bgr_frame.shape[:2]
    if w > max_width and w > 0:
        scale = max_width / float(w)
        bgr_frame = cv2.resize(bgr_frame, (max_width, max(1, int(h * scale))))
    ok, buf = cv2.imencode(".jpg", bgr_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
    if not ok:
        return ""
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def extract_frames_from_video_bytes(
    video_bytes: bytes,
    filename: str = "upload.mp4",
    max_frames: int = 8,
) -> List[np.ndarray]:
    """Decode up to `max_frames` evenly spaced BGR frames from uploaded video bytes."""
    suffix = Path(filename).suffix or ".mp4"
    frames: List[np.ndarray] = []
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(video_bytes)
            tmp_path = tmp.name

        cap = cv2.VideoCapture(tmp_path)
        if not cap.isOpened():
            return frames

        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total > 0:
            step = max(1, total // max_frames)
            indices = list(range(0, total, step))[:max_frames]
            for idx in indices:
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                ok, frame = cap.read()
                if ok and frame is not None:
                    frames.append(frame)
        else:
            count = 0
            while len(frames) < max_frames and count < 240:
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                if count % 10 == 0:
                    frames.append(frame)
                count += 1
        cap.release()
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return frames
