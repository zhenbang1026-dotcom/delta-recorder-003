# 三角洲录制器003

从 `changhe/services/navigation/legacy_delta` 完整复制的独立项目。

## 相对原版的改动

1. **角度识别可切换（UI 单选）**
   - **旧算法（legacy，默认）**：原颜色轮廓算法，ROI `119,161,146,188`，手感更丝滑
   - **新算法加稳（text）**：`识别角度.py` 箭头 + EMA/跳变确认，雷达区 `34,78,227,271`
2. **截图全部改为 dxcam**（`dx截图.py` 全局单例，最高画质）
   - 小地图 / 角度 / 诊断全屏均走 DX 截图

巡航启动器、自动录制工具 UI 顶部均可切换角度模式；寻路进行中锁定模式。

其余寻路、录制、键鼠逻辑保持 legacy_delta 原样。

## 运行

```powershell
cd "D:\Azhuomian\GitHub\三角洲项目相关文件\三角洲录制器003"
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
# 录制
.\.venv\Scripts\python 自动录制坐标工具.py
# 巡航
.\.venv\Scripts\python 巡航脚本.py
# 单独测角度
.\.venv\Scripts\python 识别角度.py
```

## 主要文件

| 文件 | 说明 |
|------|------|
| `巡航脚本.py` | 寻路主程序 |
| `自动录制坐标工具.py` | 坐标录制 |
| `A记录坐标和角度版本.py` | 坐标+角度合并识别 |
| `A测试模版匹配.py` | 小地图 SIFT 定位 |
| `识别角度.py` | text 角度算法 |
| `dx截图.py` | 统一 dxcam 截图 |
| `校准截图/lv.txt` | 角度校准数据 |
| `maps/DB.png` | 大坝大地图 |

## 依赖

- Python 3.8+（64 位，dxcam 需要）
- `dxcam` `opencv-python` `numpy` `Pillow` `comtypes` `pywin32`
