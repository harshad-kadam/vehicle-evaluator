from __future__ import annotations

import logging
import threading
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from app.core.config import get_settings

logger = logging.getLogger(__name__)

COCO_CLASSES: Tuple[str, ...] = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
    "boat", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench",
    "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra",
    "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove",
    "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup",
    "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
)
FOUR_WHEELER_COCO_IDS = {2, 5, 7}  # car, bus, truck
TWO_WHEELER_COCO_IDS = {1, 3}     # bicycle, motorcycle

_YOLOX_LOCK = threading.Lock()
_YOLOX_INSTANCE: Optional["YoloXVehicleDetector"] = None
_YOLOX_LOAD_TRIED = False


class YoloXVehicleDetector:
    """Lightweight OpenCV DNN YOLOX-COCO detector for vehicles and scene verification."""

    def __init__(self, model_path: Path, conf_threshold: float = 0.35, nms_threshold: float = 0.45) -> None:
        self.net = cv2.dnn.readNet(str(model_path))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        self.input_size = (640, 640)
        self.conf_threshold = conf_threshold
        self.nms_threshold = nms_threshold

        grids, exp_strides = [], []
        for stride in (8, 16, 32):
            xv, yv = np.meshgrid(
                np.arange(self.input_size[1] // stride),
                np.arange(self.input_size[0] // stride),
            )
            grid = np.stack((xv, yv), 2).reshape(1, -1, 2)
            grids.append(grid)
            exp_strides.append(np.full((*grid.shape[:2], 1), stride))
        self.grids = np.concatenate(grids, 1)[0]
        self.expanded_strides = np.concatenate(exp_strides, 1)[0]

    def infer(self, bgr_frame: np.ndarray) -> List[Dict[str, Any]]:
        """Run single-frame COCO detection returning bounding boxes in original coordinates."""
        ih, iw = bgr_frame.shape[:2]
        if ih <= 0 or iw <= 0:
            return []

        rgb = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB)
        ratio = min(self.input_size[0] / ih, self.input_size[1] / iw)
        new_w, new_h = max(1, int(iw * ratio)), max(1, int(ih * ratio))
        padded = np.ones((self.input_size[0], self.input_size[1], 3), dtype=np.float32) * 114.0
        padded[:new_h, :new_w] = cv2.resize(rgb, (new_w, new_h)).astype(np.float32)
        blob = np.transpose(padded, (2, 0, 1))[np.newaxis, :, :, :]

        with _YOLOX_LOCK:
            self.net.setInput(blob)
            outs = self.net.forward(self.net.getUnconnectedOutLayersNames())

        dets = outs[0][0].copy()
        dets[:, :2] = (dets[:, :2] + self.grids) * self.expanded_strides
        dets[:, 2:4] = np.exp(np.clip(dets[:, 2:4], -20, 20)) * self.expanded_strides
        boxes_xywh = np.column_stack(
            [dets[:, 0] - dets[:, 2] / 2.0, dets[:, 1] - dets[:, 3] / 2.0, dets[:, 2], dets[:, 3]]
        )
        scores = dets[:, 4:5] * dets[:, 5:]
        max_scores = np.amax(scores, axis=1)
        max_idx = np.argmax(scores, axis=1)

        keep = cv2.dnn.NMSBoxesBatched(
            boxes_xywh.tolist(),
            max_scores.tolist(),
            max_idx.tolist(),
            self.conf_threshold,
            self.nms_threshold,
        )
        results: List[Dict[str, Any]] = []
        for k in keep:
            cid = int(max_idx[k])
            sc = float(max_scores[k])
            x, y, bw, bh = (boxes_xywh[k] / ratio).astype(int).tolist()
            x1, y1 = max(0, x), max(0, y)
            x2, y2 = min(iw, x + bw), min(ih, y + bh)
            if x2 <= x1 or y2 <= y1:
                continue
            label = COCO_CLASSES[cid] if cid < len(COCO_CLASSES) else f"class_{cid}"
            if cid in FOUR_WHEELER_COCO_IDS:
                group = "four_wheeler"
            elif cid in TWO_WHEELER_COCO_IDS:
                group = "two_wheeler"
            elif cid == 0:
                group = "person"
            else:
                group = "other"
            results.append(
                {
                    "class_id": cid,
                    "label": label,
                    "score": sc,
                    "bbox": [x1, y1, x2 - x1, y2 - y1],
                    "group": group,
                }
            )
        return results


def get_yolox_detector() -> Optional[YoloXVehicleDetector]:
    """Return cached local COCO YOLOX detector, downloading once if permitted."""
    global _YOLOX_INSTANCE, _YOLOX_LOAD_TRIED
    if _YOLOX_INSTANCE is not None:
        return _YOLOX_INSTANCE
    if _YOLOX_LOAD_TRIED:
        return None

    settings = get_settings()
    with _YOLOX_LOCK:
        if _YOLOX_INSTANCE is not None:
            return _YOLOX_INSTANCE
        if _YOLOX_LOAD_TRIED:
            return None
        _YOLOX_LOAD_TRIED = True
        try:
            model_path = settings.yolox_model_path
            if not model_path.exists():
                if settings.offline_no_download:
                    return None
                model_path.parent.mkdir(parents=True, exist_ok=True)
                logger.info("Downloading YOLOX model to %s", model_path)
                urllib.request.urlretrieve(settings.yolox_model_url, str(model_path))
            if model_path.exists():
                _YOLOX_INSTANCE = YoloXVehicleDetector(model_path)
                logger.info("Loaded YOLOX COCO vehicle detector from %s", model_path)
        except Exception as exc:
            logger.warning("Could not load local YOLOX detector, falling back to pixel heuristics: %s", exc)
            _YOLOX_INSTANCE = None
    return _YOLOX_INSTANCE


def is_detector_loaded() -> bool:
    """Report whether the cached YOLOX ONNX model file is ready on disk or loaded."""
    return _YOLOX_INSTANCE is not None or get_settings().yolox_model_path.exists()
