# -*- coding: utf-8 -*-
"""统一 dxcam 截图（最高画质，全局单例）。

bbox / region 统一为屏幕绝对坐标 (left, top, right, bottom)。
返回 OpenCV BGR ndarray。
"""
from __future__ import annotations

import threading
import time
from typing import Optional, Tuple

import numpy as np

_lock = threading.Lock()
_camera = None
_camera_failed = False
_camera_is_bgr = False


def _ensure_camera():
    global _camera, _camera_failed, _camera_is_bgr
    if _camera is not None:
        return _camera
    if _camera_failed:
        return None
    try:
        import dxcam

        # BGR 直接对接 OpenCV；失败则回退默认 RGB 再转换
        try:
            _camera = dxcam.create(output_color="BGR")
            _camera_is_bgr = True
        except TypeError:
            _camera = dxcam.create()
            _camera_is_bgr = False
        if _camera is None:
            _camera_failed = True
            return None
        return _camera
    except Exception:
        _camera_failed = True
        _camera = None
        return None


def grab_region(
    left: int,
    top: int,
    right: int,
    bottom: int,
    *,
    retries: int = 8,
    retry_delay: float = 0.002,
) -> Optional[np.ndarray]:
    """截取 [left,top,right,bottom)，返回 BGR；失败返回 None。"""
    left, top, right, bottom = int(left), int(top), int(right), int(bottom)
    if right <= left or bottom <= top:
        return None

    cam = _ensure_camera()
    if cam is None:
        return _grab_fallback(left, top, right, bottom)

    region = (left, top, right, bottom)
    for _ in range(max(1, retries)):
        with _lock:
            try:
                frame = cam.grab(region=region)
            except Exception:
                frame = None
        if frame is not None and getattr(frame, "size", 0):
            return _to_bgr(frame)
        time.sleep(retry_delay)
    return _grab_fallback(left, top, right, bottom)


def grab_bbox_bgr(bbox: Tuple[int, int, int, int]) -> Tuple[np.ndarray, str]:
    """兼容旧接口：返回 (BGR, backend_name)。"""
    x1, y1, x2, y2 = [int(v) for v in bbox]
    if x2 <= x1 or y2 <= y1:
        raise ValueError(f"bbox 区域无效: {bbox}")
    frame = grab_region(x1, y1, x2, y2)
    if frame is None:
        raise RuntimeError(f"dxcam 截图失败: {bbox}")
    return frame, "dxcam"


def grab_fullscreen() -> Optional[np.ndarray]:
    """全屏截图，用于诊断。"""
    cam = _ensure_camera()
    if cam is None:
        return _grab_fallback(0, 0, 0, 0, full=True)
    for _ in range(8):
        with _lock:
            try:
                frame = cam.grab()
            except Exception:
                frame = None
        if frame is not None and getattr(frame, "size", 0):
            return _to_bgr(frame)
        time.sleep(0.002)
    return _grab_fallback(0, 0, 0, 0, full=True)


def _to_bgr(frame: np.ndarray) -> np.ndarray:
    global _camera_is_bgr
    if frame.ndim != 3:
        return frame
    import cv2

    if frame.shape[2] == 4:
        # BGRA（output_color=BGR）或 RGBA（默认 RGB）
        if _camera_is_bgr:
            return frame[:, :, :3].copy()
        return cv2.cvtColor(frame, cv2.COLOR_RGBA2BGR)
    if frame.shape[2] == 3:
        if _camera_is_bgr:
            return frame.copy()
        return cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
    return frame


def _grab_fallback(
    left: int,
    top: int,
    right: int,
    bottom: int,
    full: bool = False,
) -> Optional[np.ndarray]:
    try:
        from PIL import ImageGrab
        import cv2

        if full:
            rgb = ImageGrab.grab().convert("RGB")
        else:
            rgb = ImageGrab.grab(bbox=(left, top, right, bottom)).convert("RGB")
        return cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2BGR)
    except Exception:
        return None


def release() -> None:
    global _camera, _camera_failed, _camera_is_bgr
    with _lock:
        if _camera is not None:
            try:
                _camera.release()
            except Exception:
                pass
        _camera = None
        _camera_failed = False
        _camera_is_bgr = False
