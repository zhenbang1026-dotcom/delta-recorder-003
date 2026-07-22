# -*- coding: utf-8 -*-
"""离线识别回归：全屏截图裁 ROI，禁止 numpy `or` 真值陷阱。"""
from __future__ import annotations

import importlib.util
import sys
import unicodedata
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(r"D:\Azhuomian\GitHub\三角洲项目相关文件\全屏截图数据")
sys.path.insert(0, str(ROOT))


def _load(stem: str):
    target = unicodedata.normalize("NFC", stem)
    for py in ROOT.glob("*.py"):
        if unicodedata.normalize("NFC", py.stem) == target:
            name = "testmod_" + str(abs(hash(stem)) % 99999)
            spec = importlib.util.spec_from_file_location(name, py)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            sys.modules[stem] = mod
            assert spec.loader is not None
            spec.loader.exec_module(mod)
            return mod
    raise ModuleNotFoundError(stem)


def _imread(path: Path):
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def _crop(img, box):
    x1, y1, x2, y2 = [int(v) for v in box]
    h, w = img.shape[:2]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)
    return img[y1:y2, x1:x2].copy()


def test_numpy_array_or_is_forbidden():
    arr = np.zeros((4, 4, 3), dtype=np.uint8)
    with pytest.raises(ValueError, match="ambiguous"):
        bool(arr or None)  # type: ignore[arg-type]


def test_读取状态_safe_get_with_ndarray_crops():
    combined = _load("A记录坐标和角度版本")
    combined.设置角度模式("legacy")
    map_box = tuple(int(v) for v in combined.小地图区域)
    ang_box = tuple(int(v) for v in combined.当前角度区域())
    crops = {
        map_box: np.zeros((119, 143, 3), dtype=np.uint8),
        ang_box: np.zeros((27, 27, 3), dtype=np.uint8),
    }
    # 与线上相同的安全取值方式
    small = crops.get(map_box)
    if small is None:
        small = crops.get(combined.小地图区域)
    ang = crops.get(ang_box)
    if ang is None:
        ang = crops.get(ang_box)
    assert small is not None and ang is not None
    assert small.shape[0] > 0 and ang.shape[0] > 0


@pytest.mark.skipif(not DATA.is_dir(), reason="无全屏截图数据目录")
def test_legacy_offline_sample_success_rate():
    combined = _load("A记录坐标和角度版本")
    combined.设置角度模式("legacy")
    matcher = combined.单独坐标识别器(str(ROOT / "maps" / "DB.png"))
    rec = combined.实时坐标角度识别器(地图匹配器=matcher, 角度模式="legacy")
    map_box = tuple(int(v) for v in combined.小地图区域)
    ang_box = tuple(int(v) for v in combined.当前角度区域())

    samples = []
    for d in sorted(DATA.iterdir()):
        if not d.is_dir():
            continue
        files = sorted(list(d.rglob("*.jpg")) + list(d.rglob("*.png")))[:5]
        samples.extend(files)
    assert samples, "截图样本为空"

    ok = 0
    for path in samples:
        img = _imread(path)
        if img is None:
            continue
        try:
            rec.从截图识别(_crop(img, map_box), _crop(img, ang_box))
            ok += 1
        except Exception as exc:
            assert "ambiguous" not in str(exc), path
    assert ok / max(1, len(samples)) >= 0.9


@pytest.mark.skipif(not DATA.is_dir(), reason="无全屏截图数据目录")
def test_读取状态_with_offline_grab_regions():
    combined = _load("A记录坐标和角度版本")
    combined.设置角度模式("legacy")
    matcher = combined.单独坐标识别器(str(ROOT / "maps" / "DB.png"))

    sample = None
    for d in DATA.iterdir():
        if d.is_dir():
            files = list(d.rglob("*.jpg"))
            if files:
                sample = files[0]
                break
    assert sample is not None
    full = _imread(sample)
    assert full is not None

    def fake_regions(*regions):
        out = {}
        for r in regions:
            r = tuple(int(v) for v in r)
            out[r] = _crop(full, r)
        return out

    def fake_bbox(bbox):
        return _crop(full, bbox), "offline"

    combined.角度模块.grab_regions_bgr = fake_regions  # type: ignore[attr-defined]
    combined.角度模块.grab_bbox_bgr = fake_bbox  # type: ignore[attr-defined]
    rec = combined.实时坐标角度识别器(地图匹配器=matcher, 角度模式="legacy")
    state = rec.读取状态()
    assert state.x is not None and state.y is not None
    assert 0.0 <= float(state.angle) < 360.0
