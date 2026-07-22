# -*- coding: utf-8 -*-
"""统一桌面截图（控制环优先稳定，低抖动）。

默认后端 **gdi**（BitBlt，与录制器001/002、旧项目手感一致）：
几乎总有图，适合寻路/录制控制环。

可选：
- mss：旧 legacy_delta 路径
- pil：最后兜底
- dxcam：仅建议校准/实验；Desktop Duplication 的 grab() 常返回 None，
  不适合在控制环里轮询。

接口：
- grab_region(left, top, right, bottom) → BGR | None
- grab_bbox_bgr(bbox) → (BGR, backend_name)
- grab_union_crop(regions) → {region: BGR}  一次截并集再裁
- set_backend / get_backend
"""
from __future__ import annotations

import os
import threading
from typing import Dict, Iterable, Optional, Sequence, Tuple

import numpy as np

BBox = Tuple[int, int, int, int]

_lock = threading.Lock()
_backend = (os.environ.get("DELTA_CAPTURE_BACKEND") or "gdi").strip().lower()
_last_backend_used = "none"
_mss_camera = None
_dx_camera = None
_dx_failed = False
_dx_is_bgr = False

_VALID = frozenset({"gdi", "mss", "pil", "dxcam", "auto"})


def set_backend(name: str) -> str:
    """设置默认截图后端：gdi | mss | pil | dxcam | auto。"""
    global _backend
    name = (name or "gdi").strip().lower()
    if name not in _VALID:
        raise ValueError(f"未知截图后端: {name}")
    with _lock:
        _backend = name
    return _backend


def get_backend() -> str:
    return _backend


def get_last_backend_used() -> str:
    return _last_backend_used


def grab_region(
    left: int,
    top: int,
    right: int,
    bottom: int,
    *,
    backend: Optional[str] = None,
) -> Optional[np.ndarray]:
    """截取 [left,top,right,bottom)，返回 BGR；失败返回 None。"""
    global _last_backend_used
    left, top, right, bottom = int(left), int(top), int(right), int(bottom)
    if right <= left or bottom <= top:
        return None
    bbox = (left, top, right, bottom)
    order = _backend_order(backend or _backend)
    for name in order:
        frame = _grab_by(name, bbox)
        if frame is not None and getattr(frame, "size", 0):
            _last_backend_used = name
            return frame
    _last_backend_used = "fail"
    return None


def grab_bbox_bgr(bbox: BBox, *, backend: Optional[str] = None) -> Tuple[np.ndarray, str]:
    """兼容旧接口：返回 (BGR, backend_name)。"""
    x1, y1, x2, y2 = [int(v) for v in bbox]
    if x2 <= x1 or y2 <= y1:
        raise ValueError(f"bbox 区域无效: {bbox}")
    frame = grab_region(x1, y1, x2, y2, backend=backend)
    if frame is None:
        raise RuntimeError(f"截图失败: {bbox}")
    return frame, _last_backend_used


def grab_union_crop(
    regions: Sequence[BBox],
    *,
    backend: Optional[str] = None,
) -> Dict[BBox, np.ndarray]:
    """一次截取多区域并集，再裁出各区域（减少系统调用、降低抖动）。

    regions 为 (left,top,right,bottom) 列表。
    返回 dict[region] = BGR 切片拷贝。
    """
    cleaned: list[BBox] = []
    for r in regions:
        x1, y1, x2, y2 = [int(v) for v in r]
        if x2 > x1 and y2 > y1:
            cleaned.append((x1, y1, x2, y2))
    if not cleaned:
        return {}
    if len(cleaned) == 1:
        img = grab_region(*cleaned[0], backend=backend)
        return {cleaned[0]: img} if img is not None else {}

    ul = min(r[0] for r in cleaned)
    ut = min(r[1] for r in cleaned)
    ur = max(r[2] for r in cleaned)
    ub = max(r[3] for r in cleaned)
    full = grab_region(ul, ut, ur, ub, backend=backend)
    if full is None:
        # 回退逐个截
        out: Dict[BBox, np.ndarray] = {}
        for r in cleaned:
            img = grab_region(*r, backend=backend)
            if img is not None:
                out[r] = img
        return out

    result: Dict[BBox, np.ndarray] = {}
    for x1, y1, x2, y2 in cleaned:
        rx1, ry1, rx2, ry2 = x1 - ul, y1 - ut, x2 - ul, y2 - ut
        crop = full[ry1:ry2, rx1:rx2]
        if crop.size:
            result[(x1, y1, x2, y2)] = crop.copy()
    return result


def grab_fullscreen(*, backend: Optional[str] = None) -> Optional[np.ndarray]:
    """全屏截图（诊断用）。"""
    try:
        import win32api

        w = int(win32api.GetSystemMetrics(0))
        h = int(win32api.GetSystemMetrics(1))
        if w > 0 and h > 0:
            return grab_region(0, 0, w, h, backend=backend)
    except Exception:
        pass
    return _grab_pil_full()


def release() -> None:
    """释放可选资源（mss/dxcam）。"""
    global _mss_camera, _dx_camera, _dx_failed, _dx_is_bgr
    with _lock:
        _mss_camera = None
        if _dx_camera is not None:
            try:
                _dx_camera.release()
            except Exception:
                pass
        _dx_camera = None
        _dx_failed = False
        _dx_is_bgr = False


# ---------------------------------------------------------------------------
# internals
# ---------------------------------------------------------------------------

def _backend_order(preferred: str) -> list[str]:
    preferred = (preferred or "gdi").strip().lower()
    if preferred == "auto":
        return ["gdi", "mss", "pil"]
    if preferred == "gdi":
        return ["gdi", "mss", "pil"]
    if preferred == "mss":
        return ["mss", "gdi", "pil"]
    if preferred == "pil":
        return ["pil", "gdi"]
    if preferred == "dxcam":
        # 控制环不推荐；仍提供，但失败立刻回落稳定后端
        return ["dxcam", "gdi", "mss", "pil"]
    return ["gdi", "mss", "pil"]


def _grab_by(name: str, bbox: BBox) -> Optional[np.ndarray]:
    if name == "gdi":
        return _grab_gdi(bbox)
    if name == "mss":
        return _grab_mss(bbox)
    if name == "pil":
        return _grab_pil(bbox)
    if name == "dxcam":
        return _grab_dxcam(bbox)
    return None


def _grab_gdi(bbox: BBox) -> Optional[np.ndarray]:
    x1, y1, x2, y2 = bbox
    w, h = x2 - x1, y2 - y1
    try:
        import cv2
        import win32con
        import win32gui
        import win32ui

        hwnd = win32gui.GetDesktopWindow()
        hwnd_dc = win32gui.GetWindowDC(hwnd)
        mfc = win32ui.CreateDCFromHandle(hwnd_dc)
        save = mfc.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(mfc, w, h)
        save.SelectObject(bmp)
        save.BitBlt((0, 0), (w, h), mfc, (x1, y1), win32con.SRCCOPY)
        bits = bmp.GetBitmapBits(True)
        img = np.frombuffer(bits, dtype=np.uint8).reshape(h, w, 4)
        win32gui.DeleteObject(bmp.GetHandle())
        save.DeleteDC()
        mfc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hwnd_dc)
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    except Exception:
        return None


def _grab_mss(bbox: BBox) -> Optional[np.ndarray]:
    global _mss_camera
    x1, y1, x2, y2 = bbox
    w, h = x2 - x1, y2 - y1
    try:
        import mss

        with _lock:
            if _mss_camera is None:
                _mss_camera = mss.mss()
            sct = _mss_camera
            shot = sct.grab({"left": x1, "top": y1, "width": w, "height": h})
        raw = np.frombuffer(shot.raw, dtype=np.uint8).reshape(shot.height, shot.width, 4)
        # mss is BGRA
        return raw[:, :, :3].copy()
    except Exception:
        return None


def _grab_pil(bbox: BBox) -> Optional[np.ndarray]:
    x1, y1, x2, y2 = bbox
    try:
        from PIL import ImageGrab
        import cv2

        rgb = ImageGrab.grab(bbox=(x1, y1, x2, y2)).convert("RGB")
        return cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2BGR)
    except Exception:
        return None


def _grab_pil_full() -> Optional[np.ndarray]:
    try:
        from PIL import ImageGrab
        import cv2

        rgb = ImageGrab.grab().convert("RGB")
        return cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2BGR)
    except Exception:
        return None


def _grab_dxcam(bbox: BBox) -> Optional[np.ndarray]:
    """dxcam 单次 grab：无新帧时返回 None（不重试 sleep，避免控制环抖动）。"""
    global _dx_camera, _dx_failed, _dx_is_bgr
    if _dx_failed:
        return None
    x1, y1, x2, y2 = bbox
    try:
        import cv2
        import dxcam

        with _lock:
            if _dx_camera is None:
                try:
                    _dx_camera = dxcam.create(output_color="BGR")
                    _dx_is_bgr = True
                except TypeError:
                    _dx_camera = dxcam.create()
                    _dx_is_bgr = False
                if _dx_camera is None:
                    _dx_failed = True
                    return None
            frame = _dx_camera.grab(region=(x1, y1, x2, y2))
        if frame is None or not getattr(frame, "size", 0):
            return None
        if frame.ndim == 3 and frame.shape[2] == 4:
            frame = frame[:, :, :3]
        if frame.ndim == 3 and frame.shape[2] == 3 and not _dx_is_bgr:
            return cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
        return frame.copy() if hasattr(frame, "copy") else frame
    except Exception:
        _dx_failed = True
        _dx_camera = None
        return None
