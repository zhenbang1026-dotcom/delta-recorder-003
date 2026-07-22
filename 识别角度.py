"""
角度识别工具 (完善版) — 来自 text 项目
- dxcam 截图雷达区域 (left, top, right, bottom) = (34, 78, 227, 271)
- 读取 lv.txt 校准数据 (SRC_CROP / PRECISE_CENTER / MAP)
- HSV绿色箭头识别: [[48,66,87], [78,166,255]]
- 连通域分析 + atan2 计算角度
- +90 地图角度修正
"""

import os
import math
import time
from pathlib import Path

import numpy as np
import cv2

try:
    import dx截图 as _dx截图
except ModuleNotFoundError:
    import importlib.util
    import sys

    _dx_path = Path(__file__).resolve().parent / "dx截图.py"
    _spec = importlib.util.spec_from_file_location("dx截图", _dx_path)
    _dx截图 = importlib.util.module_from_spec(_spec)
    sys.modules["dx截图"] = _dx截图
    _spec.loader.exec_module(_dx截图)


# 与 text/角度校准截图.py 一致：绝对屏幕坐标 left,top,right,bottom
DEFAULT_RADAR_LTRB = (34, 78, 227, 271)


class 角度识别器:
    """雷达角度识别器，可独立运行也可嵌入其他类"""

    def __init__(
        self,
        lv_txt路径: str,
        雷达范围=DEFAULT_RADAR_LTRB,  # (left, top, right, bottom)
        箭头绿色HSV=([48, 66, 87], [78, 166, 255]),
        当前地图="零号大坝",
        静默=False,
    ):
        self.lv_txt路径 = lv_txt路径
        self.雷达范围 = tuple(int(v) for v in 雷达范围)
        self.箭头绿色HSV = 箭头绿色HSV
        self.当前地图 = 当前地图
        self.静默 = bool(静默)
        self.角度映射数据缓存 = None
        self.最近详情 = None  # 供巡航诊断使用

    def _log(self, msg: str) -> None:
        if not self.静默:
            print(msg)

    # ==================== 校准数据读取 ====================
    def _读取校准数据(self):
        """读取 lv.txt: SRC_CROP / PRECISE_CENTER / MAP"""
        if self.角度映射数据缓存 is not None:
            return self.角度映射数据缓存
        try:
            data = {}
            # 兼容 gbk / utf-8
            raw = None
            for enc in ("utf-8", "gbk", "utf-8-sig"):
                try:
                    with open(self.lv_txt路径, "r", encoding=enc) as f:
                        raw = f.readlines()
                    break
                except UnicodeDecodeError:
                    continue
            if raw is None:
                with open(self.lv_txt路径, "r", encoding="gbk", errors="ignore") as f:
                    raw = f.readlines()
            for line in raw:
                line = line.strip()
                if line.startswith("SRC_CROP:"):
                    parts = line.split(":")[1].split(",")
                    data["crop"] = tuple(map(int, parts))
                elif line.startswith("PRECISE_CENTER:"):
                    parts = line.split(":")[1].split(",")
                    data["center_x"] = float(parts[0])
                    data["center_y"] = float(parts[1])
                elif line.startswith("MAP:"):
                    parts = line.split(":")[1].split(",")
                    if "map_list" not in data:
                        data["map_list"] = []
                    data["map_list"].append((float(parts[0]), int(parts[1])))
            self.角度映射数据缓存 = data
            self._log(
                f"[校准] 读取成功: crop={data['crop']}, "
                f"center=({data['center_x']:.1f},{data['center_y']:.1f}), "
                f"MAP条目={len(data.get('map_list', []))}"
            )
            return data
        except Exception as e:
            self._log(f"[错误] 读取校准数据失败: {e}")
            return None

    # ==================== 截图（默认 GDI 稳定路径） ====================
    def 截图(self):
        """截取雷达区域，返回 numpy BGR 数组"""
        left, top, right, bottom = self.雷达范围
        # 兼容误传 left,top,w,h（宽高通常 < 400）
        if right < 400 and bottom < 400 and right < left + 50:
            right = left + right
            bottom = top + bottom
        return _dx截图.grab_region(left, top, right, bottom)

    # ==================== 核心识别 ====================
    def 识别角度(self, 图像数据=None, 显示=False):
        """
        识别雷达角度。
        参数:
            图像数据: 传入截图(np.ndarray)，None 则自动截图
            显示: 是否 cv2.imshow 显示处理过程
        返回: [0, 360) 游戏角度(度)，失败返回 None
        """
        self.最近详情 = None
        # ---------- 截图 ----------
        if 图像数据 is None:
            图像数据 = self.截图()
        if 图像数据 is None or 图像数据.size == 0:
            self._log("[错误] 截图失败 (返回None)")
            return None

        # ---------- 读取校准 ----------
        cache = self._读取校准数据()
        if cache is None:
            return None

        裁剪_x1, 裁剪_y1, 裁剪_x2, 裁剪_y2 = cache["crop"]
        精准中心_x = cache["center_x"]
        精准中心_y = cache["center_y"]

        # ---------- 1. 裁剪 ----------
        裁剪图 = 图像数据[裁剪_y1:裁剪_y2, 裁剪_x1:裁剪_x2]
        if 裁剪图.size == 0:
            self._log(
                f"[错误] 裁剪区域为空: crop={cache['crop']}, 图像shape={图像数据.shape}"
            )
            return None

        # ---------- 2. 放大2倍 ----------
        高, 宽 = 裁剪图.shape[:2]
        放大图 = cv2.resize(裁剪图, (宽 * 2, 高 * 2), interpolation=cv2.INTER_CUBIC)

        # ---------- 3. 形态学 + HSV 掩码 ----------
        内核 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (1, 1))
        处理图 = cv2.morphologyEx(放大图, cv2.MORPH_OPEN, 内核, iterations=1)

        hsv = cv2.cvtColor(处理图, cv2.COLOR_BGR2HSV)
        lower = np.array(self.箭头绿色HSV[0], dtype=np.uint8)
        upper = np.array(self.箭头绿色HSV[1], dtype=np.uint8)
        掩码颜色 = cv2.inRange(hsv, lower, upper)

        掩码三通道 = cv2.cvtColor(掩码颜色, cv2.COLOR_GRAY2BGR)
        结果图 = cv2.bitwise_and(处理图, 掩码三通道)

        # ---------- 4. 连通域分析 ----------
        掩码_for_analysis = cv2.inRange(
            cv2.cvtColor(结果图, cv2.COLOR_BGR2HSV), lower, upper
        )

        标签数, 标签, 统计, 质心s = cv2.connectedComponentsWithStats(
            掩码_for_analysis, connectivity=8
        )

        if 标签数 < 3:
            self._log(f"[警告] 连通域不足: 只有{标签数-1}个 (需要≥2个非背景)")
            if 显示:
                self._显示(放大图, 掩码颜色, 结果图, None, None, None)
            return None

        # 按面积排序，最大=圆盘，第二大=箭头
        面积s = 统计[1:, cv2.CC_STAT_AREA]  # 去掉背景(label=0)
        排序索引 = np.argsort(面积s)[::-1] + 1

        if len(排序索引) < 2:
            self._log("[警告] 有效连通域不足2个")
            return None

        圆_label = 排序索引[0]
        箭头_label = 排序索引[1]

        圆心_x, 圆心_y = 质心s[圆_label]
        箭头_x, 箭头_y = 质心s[箭头_label]

        # ---------- 5. 计算原始 atan2 角度 ----------
        dx = 箭头_x - 精准中心_x
        dy = 箭头_y - 精准中心_y
        角度弧度 = math.atan2(dy, dx)
        原始实测角度 = math.degrees(角度弧度)
        if 原始实测角度 < 0:
            原始实测角度 += 360

        # ---------- 6. +90 地图修正 (简单修正) ----------
        if self.当前地图 == "零号大坝":
            简单角度 = (原始实测角度 + 90) % 360
        else:
            简单角度 = 原始实测角度

        self.最近详情 = {
            "angle": float(简单角度),
            "raw": float(原始实测角度),
            "origin": (float(精准中心_x), float(精准中心_y)),
            "target": (float(箭头_x), float(箭头_y)),
            "disk": (float(圆心_x), float(圆心_y)),
            "mask": 掩码颜色,
            "debug": 放大图,
        }

        # ---------- 打印结果 ----------
        if not self.静默:
            print(f"\n{'='*50}")
            print(f"[角度识别结果]")
            print(f"  截图尺寸:     {图像数据.shape}")
            print(
                f"  裁剪区域:     ({裁剪_x1},{裁剪_y1}) -> ({裁剪_x2},{裁剪_y2})  = "
                f"{裁剪_x2-裁剪_x1}x{裁剪_y2-裁剪_y1}"
            )
            print(f"  放大后尺寸:   {放大图.shape}")
            print(f"  连通域数量:    {标签数-1} 个")
            print(
                f"  圆盘质心:     ({圆心_x:.1f}, {圆心_y:.1f})  "
                f"面积={统计[圆_label, cv2.CC_STAT_AREA]}"
            )
            print(
                f"  箭头质心:     ({箭头_x:.1f}, {箭头_y:.1f})  "
                f"面积={统计[箭头_label, cv2.CC_STAT_AREA]}"
            )
            print(f"  校准中心:     ({精准中心_x:.1f}, {精准中心_y:.1f})")
            print(f"  dx={dx:.2f}, dy={dy:.2f}")
            print(f"  ────────────────────────────")
            print(f"  原始atan2角度: {原始实测角度:.2f}°")
            print(f"  最终游戏角度:  {简单角度:.2f}°  ← 结果")
            print(f"{'='*50}")

        # ---------- 显示 ----------
        if 显示:
            self._显示(
                放大图,
                掩码颜色,
                结果图,
                (精准中心_x, 精准中心_y),
                (箭头_x, 箭头_y),
                简单角度,
            )

        return 简单角度

    # ==================== 可视化 ====================
    def _显示(self, 原图, 掩码, 结果, 中心点, 箭头点, 角度):
        """拼接显示: 标注图 | 掩码 | 结果"""
        标注图 = 原图.copy()

        if 中心点 is not None:
            cx, cy = int(中心点[0]), int(中心点[1])
            cv2.circle(标注图, (cx, cy), 2, (0, 0, 255), -1)    # 红点=校准中心
            cv2.circle(标注图, (cx, cy), 25, (0, 0, 255), 1)    # 红圈=参考半径

        if 箭头点 is not None:
            ax, ay = int(箭头点[0]), int(箭头点[1])
            cv2.circle(标注图, (ax, ay), 2, (255, 0, 0), -1)    # 蓝点=箭头
            if 中心点 is not None:
                cv2.line(标注图, (cx, cy), (ax, ay), (0, 255, 0), 1)  # 绿线=方向

        # 文字标注
        if 角度 is not None:
            cv2.putText(标注图, f"Angle: {角度:.1f}", (5, 18),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)

        # 拼接三张图
        掩码bgr = cv2.cvtColor(掩码, cv2.COLOR_GRAY2BGR)
        拼接图 = np.hstack([标注图, 掩码bgr, 结果])

        # 缩放到合理大小显示
        h, w = 拼接图.shape[:2]
        scale = 1.0
        if w > 1200:
            scale = 1200 / w
            拼接图 = cv2.resize(拼接图, (int(w * scale), int(h * scale)))

        cv2.imshow("Angle Recognition (Annotated | Mask | Result)", 拼接图)
        print("\n[显示] 按任意键关闭窗口...")
        cv2.waitKey(0)
        cv2.destroyAllWindows()

    # ==================== 实时识别 ====================
    def 实时识别(self, 显示=True, 打印=True, 间隔=0.05):
        """DX实时截图 + 连续角度识别。按 q 退出。"""
        cache = self._读取校准数据()
        if cache is None:
            return

        print(f"\n[实时] 开始实时识别，按 q 退出...")
        帧计数 = 0
        上次角度 = None
        旧静默 = self.静默
        self.静默 = True

        try:
            while True:
                当前角度 = self.识别角度(显示=False)
                帧计数 += 1
                详情 = self.最近详情 or {}

                if 显示:
                    if 详情.get("debug") is not None:
                        标注图 = 详情["debug"].copy()
                        origin = 详情.get("origin")
                        target = 详情.get("target")
                        if origin is not None:
                            cx, cy = int(origin[0]), int(origin[1])
                            cv2.circle(标注图, (cx, cy), 2, (0, 0, 255), -1)
                            cv2.circle(标注图, (cx, cy), 25, (0, 0, 255), 1)
                        if target is not None and origin is not None:
                            ax, ay = int(target[0]), int(target[1])
                            cv2.circle(标注图, (ax, ay), 2, (255, 0, 0), -1)
                            cv2.line(标注图, (cx, cy), (ax, ay), (0, 255, 0), 1)
                        if 当前角度 is not None:
                            cv2.putText(
                                标注图, f"Angle: {当前角度:.1f}", (5, 18),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1,
                            )
                        else:
                            cv2.putText(
                                标注图, "Angle: ---", (5, 18),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1,
                            )
                        cv2.putText(
                            标注图, f"Frame: {帧计数}", (5, 36),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1,
                        )
                        mask = 详情.get("mask")
                        if mask is not None:
                            掩码bgr = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)
                            拼接图 = np.hstack([标注图, 掩码bgr])
                        else:
                            拼接图 = 标注图
                        cv2.imshow("Realtime Angle (q=quit)", 拼接图)
                    key = cv2.waitKey(1) & 0xFF
                    if key == ord("q"):
                        print(f"\n[实时] 用户退出，共处理 {帧计数} 帧")
                        break

                if 打印 and 当前角度 is not None:
                    if 上次角度 is None or abs(当前角度 - 上次角度) > 0.5:
                        print(f"[帧{帧计数:5d}] 角度: {当前角度:.1f}°")
                        上次角度 = 当前角度

                time.sleep(间隔)
        finally:
            self.静默 = 旧静默
            cv2.destroyAllWindows()

    # ==================== 释放资源 ====================
    def 释放(self):
        _dx截图.release()
        print("[释放] dxcam 资源已释放")


def 默认识别器(静默=True) -> 角度识别器:
    """供巡航/录制嵌入：使用 text 校准参数。"""
    当前目录 = Path(__file__).resolve().parent
    lv = 当前目录 / "校准截图" / "lv.txt"
    if not lv.is_file():
        lv = 当前目录 / "lv.txt"
    return 角度识别器(
        lv_txt路径=str(lv),
        雷达范围=DEFAULT_RADAR_LTRB,
        箭头绿色HSV=([48, 66, 87], [78, 166, 255]),
        当前地图="零号大坝",
        静默=静默,
    )


# ==================== 主入口 ====================
def main():
    当前目录 = os.path.dirname(os.path.abspath(__file__))
    lv_txt路径 = os.path.join(当前目录, "校准截图", "lv.txt")

    print("=" * 50)
    print("  角度识别工具 (dxcam + HSV / text)")
    print("=" * 50)

    识别器 = 角度识别器(
        lv_txt路径=lv_txt路径,
        雷达范围=DEFAULT_RADAR_LTRB,
        箭头绿色HSV=([48, 66, 87], [78, 166, 255]),
        当前地图="零号大坝",
    )

    print(f"[配置] 雷达范围 left,top,right,bottom: {识别器.雷达范围}")
    print(f"[配置] HSV 下界: {识别器.箭头绿色HSV[0]}")
    print(f"[配置] HSV 上界: {识别器.箭头绿色HSV[1]}")
    print(f"[配置] lv.txt: {lv_txt路径}")
    print(f"[配置] 地图修正: {识别器.当前地图} (+90)")
    print(f"\n[等待] 3秒后开始实时识别，请确保游戏窗口在最前...")
    for i in range(3, 0, -1):
        print(f"  {i}...")
        time.sleep(1)

    识别器.实时识别(显示=True, 打印=True, 间隔=0.05)
    识别器.释放()


if __name__ == "__main__":
    main()
