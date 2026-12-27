#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dsh-hotkey-screenshot - DSH Host 插件的 GUI 后端。

功能：
  * 全局热键（默认 Ctrl+Shift+S）唤起截图
  * 全屏蒙层 + 区域框选（暗化未选区域）
  * 标注：矩形、椭圆、箭头、文字、马赛克、撤销/重做/清空
  * 完成后自动写入剪贴板并保存 PNG，也可另存到指定位置
  * 本地 TCP IPC（127.0.0.1:18765）供 DSH 插件调用
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import queue
import socket
import socketserver
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageGrab, ImageTk
except ImportError as exc:  # pragma: no cover
    print(json.dumps({"ok": False, "error": "Pillow 未安装: %s" % exc}), flush=True)
    sys.exit(2)

import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, simpledialog, filedialog

# ---------------------------------------------------------------------------
# 常量 / 配置
# ---------------------------------------------------------------------------
APP_NAME = "DSH 快捷键截图"
IPC_HOST = "127.0.0.1"
IPC_PORT = 18765
DEFAULT_SAVE_DIR = Path(os.environ.get("DSH_SHOT_SAVE_DIR", str(Path.home() / "Pictures" / "DSH截图")))
DEFAULT_HOTKEY = "Ctrl+Shift+S"
APP_VERSION = "1.4.4"
HOTKEY_MOD_ORDER = ("Ctrl", "Alt", "Shift", "Win")
HOTKEY_MOD_VK = {"Ctrl": 0x11, "Alt": 0x12, "Shift": 0x10, "Win": 0x5B}
HOTKEY_MAIN_VK: dict[str, int] = {chr(c): c for c in range(ord("A"), ord("Z") + 1)}
HOTKEY_MAIN_VK.update({str(d): 0x30 + d for d in range(10)})
HOTKEY_MAIN_VK.update({f"F{n}": 0x70 + n - 1 for n in range(1, 25)})
HOTKEY_MAIN_VK.update({"Space": 0x20, "Enter": 0x0D, "Tab": 0x09, "Backspace": 0x08})
HOTKEY_MOD_ALIASES = {
    "ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift",
    "win": "Win", "meta": "Win", "super": "Win", "cmd": "Win",
}
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79
SM_CXSCREEN, SM_CYSCREEN = 0, 1
MONITOR_DEFAULTTONEAREST = 2
DWMWA_EXTENDED_FRAME_BOUNDS = 9  # DWM 可见边框（去掉隐形调整边框）
VK_ESCAPE = 0x1B

COLORS = [
    ("#ff4d4f", "红"), ("#ff7a45", "橙"), ("#ffd700", "黄"),
    ("#52c41a", "绿"), ("#1677ff", "蓝"), ("#722ed1", "紫"),
    ("#ffffff", "白"), ("#000000", "黑"),
]

# ---------------------------------------------------------------------------
# Windows 辅助
# ---------------------------------------------------------------------------
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# 声明进程 DPI 感知：必须在任何窗口/截图 API 之前调用，
# 否则 GetSystemMetrics 返回 DPI 虚拟化后的逻辑
# 像素，而 ImageGrab 抓的是物理像素，两者错位 -> 框选位置偏移、截图发糊。
# 进程已设置过感知时返回 False，属正常情况，忽略即可。
try:
    _user32.SetProcessDpiAwarenessContext(-4)  # PER_MONITOR_AWARE_V2, Win10 1607+
except Exception:
    try:
        _user32.SetProcessDpiAware()
    except Exception:
        pass

# 在 64 位 Python 上，句柄/指针必须声明为指针宽度，否则 ctypes 默认按
# 32 位 int 截断 GlobalAlloc/GlobalLock 的返回值，导致剪贴板写入失败。
from ctypes import wintypes as _wt
_HGLOBAL = ctypes.c_void_p
_user32.OpenClipboard.argtypes = [_wt.HWND]
_user32.OpenClipboard.restype = _wt.BOOL
_user32.CloseClipboard.argtypes = []
_user32.CloseClipboard.restype = _wt.BOOL
_user32.EmptyClipboard.argtypes = []
_user32.EmptyClipboard.restype = _wt.BOOL
_user32.SetClipboardData.argtypes = [_wt.UINT, _HGLOBAL]
_user32.SetClipboardData.restype = _HGLOBAL
_kernel32.GlobalAlloc.argtypes = [_wt.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = _HGLOBAL
_kernel32.GlobalLock.argtypes = [_HGLOBAL]
_kernel32.GlobalLock.restype = _HGLOBAL
_kernel32.GlobalUnlock.argtypes = [_HGLOBAL]
_kernel32.GlobalUnlock.restype = _wt.BOOL


class _RECT(ctypes.Structure):
    _fields_ = [("left", _wt.LONG), ("top", _wt.LONG),
                ("right", _wt.LONG), ("bottom", _wt.LONG)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", _wt.LONG), ("y", _wt.LONG)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", _wt.DWORD), ("rcMonitor", _RECT),
                ("rcWork", _RECT), ("dwFlags", _wt.DWORD)]


_WNDENUMPROC = ctypes.WINFUNCTYPE(_wt.BOOL, _wt.HWND, _wt.LPARAM)
_user32.EnumWindows.argtypes = [_WNDENUMPROC, _wt.LPARAM]
_user32.EnumWindows.restype = _wt.BOOL
_user32.GetWindowRect.argtypes = [_wt.HWND, ctypes.POINTER(_RECT)]
_user32.GetWindowRect.restype = _wt.BOOL
_user32.IsWindowVisible.argtypes = [_wt.HWND]
_user32.IsWindowVisible.restype = _wt.BOOL
_user32.GetClassNameW.argtypes = [_wt.HWND, _wt.LPWSTR, ctypes.c_int]
_user32.GetClassNameW.restype = ctypes.c_int
_user32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
_user32.GetCursorPos.restype = _wt.BOOL
_user32.MonitorFromPoint.argtypes = [_POINT, _wt.DWORD]
_user32.MonitorFromPoint.restype = _wt.HMONITOR
_user32.GetMonitorInfoW.argtypes = [_wt.HMONITOR, ctypes.POINTER(_MONITORINFO)]
_user32.GetMonitorInfoW.restype = _wt.BOOL

# WindowFromPoint 能穿透 NVIDIA 等透明覆盖层；蒙层自身用临时隐藏绕过。
_user32.WindowFromPoint.argtypes = [_POINT]
_user32.WindowFromPoint.restype = _wt.HWND
_user32.GetAncestor.argtypes = [_wt.HWND, _wt.UINT]
_user32.GetAncestor.restype = _wt.HWND
_user32.ShowWindow.argtypes = [_wt.HWND, ctypes.c_int]
_user32.ShowWindow.restype = _wt.BOOL
_user32.PostMessageW.argtypes = [_wt.HWND, _wt.UINT, _wt.WPARAM, _wt.LPARAM]
_user32.PostMessageW.restype = _wt.BOOL
_user32.GetWindowTextW.argtypes = [_wt.HWND, _wt.LPWSTR, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.IsIconic.argtypes = [_wt.HWND]
_user32.IsIconic.restype = _wt.BOOL
_user32.SetForegroundWindow.argtypes = [_wt.HWND]
_user32.SetForegroundWindow.restype = _wt.BOOL
_user32.BringWindowToTop.argtypes = [_wt.HWND]
_user32.BringWindowToTop.restype = _wt.BOOL
_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = _wt.HWND
_user32.GetWindowThreadProcessId.argtypes = [_wt.HWND, ctypes.POINTER(_wt.DWORD)]
_user32.GetWindowThreadProcessId.restype = _wt.DWORD
_user32.AttachThreadInput.argtypes = [_wt.DWORD, _wt.DWORD, _wt.BOOL]
_user32.AttachThreadInput.restype = _wt.BOOL
_user32.keybd_event.argtypes = [_wt.BYTE, _wt.BYTE, _wt.DWORD, ctypes.c_size_t]
_user32.keybd_event.restype = None

try:
    _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    _dwmapi.DwmGetWindowAttribute.argtypes = [_wt.HWND, _wt.DWORD, ctypes.c_void_p, _wt.DWORD]
    _dwmapi.DwmGetWindowAttribute.restype = _wt.HRESULT
except Exception:  # pragma: no cover
    _dwmapi = None

GA_ROOT = 2
SW_HIDE = 0
SW_SHOW = 5
SW_RESTORE = 9
VK_CONTROL = 0x11
KEYEVENTF_KEYUP = 0x0002

# 桌面/任务栏/NVIDIA 覆盖层这类覆盖整屏的窗口不应被当作“鼠标下的窗口”。
# CEF-OSC-WIDGET 是 NVIDIA GeForce Experience 覆盖层（全屏透明），
# Windows.UI.Core.CoreWindow 是 Windows 输入体验等系统覆盖层（全屏）。
# 不跳过它们的话，鼠标下命中的永远是这些全屏窗口，看起来只识别到显示器边缘。
_SKIP_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "CEF-OSC-WIDGET", "Windows.UI.Core.CoreWindow", "EdgeUiInputTopWndClass",
    "ThumbnailDeviceHelperWnd",
}


def virtual_screen_rect() -> tuple[int, int, int, int]:
    """返回 (left, top, width, height)，可为负坐标（多显示器）。"""
    return (
        _user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
        _user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
        _user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
        _user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
    )


def grab_screen() -> Image.Image:
    # 直接抓整块虚拟屏，1:1 物理像素，不做 bbox 重采样（bbox + all_screens
    # 在部分 Pillow 版本上会内部缩放，导致画面发糊、不是原生画质）。
    # DPI 感知已在进程启动时声明，返回尺寸与 GetSystemMetrics 一致。
    return ImageGrab.grab(all_screens=True)


def cursor_pos() -> tuple[int, int]:
    pt = _POINT()
    _user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def monitor_at(x: int, y: int) -> tuple[int, int, int, int]:
    """返回包含 (x,y) 的显示器屏幕矩形 (left, top, right, bottom)。"""
    mi = _MONITORINFO()
    mi.cbSize = ctypes.sizeof(_MONITORINFO)
    hm = _user32.MonitorFromPoint(_POINT(x, y), MONITOR_DEFAULTTONEAREST)
    if hm and _user32.GetMonitorInfoW(hm, ctypes.byref(mi)):
        r = mi.rcMonitor
        return r.left, r.top, r.right, r.bottom
    cx = _user32.GetSystemMetrics(SM_CXSCREEN)
    cy = _user32.GetSystemMetrics(SM_CYSCREEN)
    return 0, 0, cx, cy


def window_rect_at(x: int, y: int, overlay_hwnd: int = 0) -> Optional[tuple[int, int, int, int]]:
    """返回屏幕坐标 (x,y) 处最上层可见窗口的矩形；找不到返回 None。

    用 EnumWindows 按 Z 序（自顶向下）枚举顶级窗口，跳过桌面/任务栏和我们
    自己的蒙层，命中第一个包含该点的窗口。全程不隐藏/恢复蒙层，杜绝闪烁
    （此前每次 Motion 都 ShowWindow(HIDE/SHOW) 全屏蒙层，导致画面与窗口线
    随鼠标移动不停闪烁）。
    """
    found: list[tuple[int, int, int, int]] = []

    def visit(hwnd: int, _lparam: int) -> bool:
        if hwnd == overlay_hwnd or not _user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(64)
        _user32.GetClassNameW(hwnd, buf, 64)
        if buf.value in _SKIP_CLASSES:
            return True
        rect = _visible_window_rect(hwnd)
        if not rect:
            return True
        r_left, r_top, r_right, r_bottom = rect
        if r_right - r_left < 8 or r_bottom - r_top < 8:
            return True
        if r_left <= x < r_right and r_top <= y < r_bottom:
            found.append((r_left, r_top, r_right, r_bottom))
            return False  # 已命中顶层窗口，停止枚举
        return True

    _user32.EnumWindows(_WNDENUMPROC(visit), 0)
    return found[0] if found else None


def _visible_window_rect(hwnd: int) -> Optional[tuple[int, int, int, int]]:
    """返回窗口『肉眼可见』边框矩形，严格贴合窗口边缘。

    GetWindowRect 返回的是含隐形调整边框（每侧约 7px）的扩展框架，画出的
    识别线会比窗口实际可见边缘大一圈。DWM 的 DWMWA_EXTENDED_FRAME_BOUNDS
    给出可见矩形，优先使用；失败时回退 GetWindowRect。
    """
    if _dwmapi is not None:
        r = _RECT()
        try:
            hr = _dwmapi.DwmGetWindowAttribute(
                hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r))
            if hr == 0 and r.right > r.left and r.bottom > r.top:
                return r.left, r.top, r.right, r.bottom
        except Exception:
            pass
    r = _RECT()
    if _user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return r.left, r.top, r.right, r.bottom
    return None


def key_down(vk: int) -> bool:
    return (_user32.GetAsyncKeyState(vk) & 0x8000) != 0


def parse_hotkey(text: Any) -> Optional[tuple[str, list[int]]]:
    """把 “Ctrl+Shift+S” 解析成规范化字符串和虚拟键列表；非法返回 None。"""
    if not isinstance(text, str):
        return None
    parts = [p.strip() for p in text.split("+")]
    if len(parts) < 2 or any(not p for p in parts):
        return None
    mods: set[str] = set()
    main: Optional[str] = None
    for part in parts:
        low = part.lower()
        if low in HOTKEY_MOD_ALIASES:
            mods.add(HOTKEY_MOD_ALIASES[low])
            continue
        if main is not None:
            return None
        if len(part) == 1 and part.isalpha():
            key = part.upper()
        elif len(part) == 1 and part.isdigit():
            key = part
        elif len(part) > 1 and part.isalpha():
            key = part[0].upper() + part[1:].lower()
        else:
            key = part
        if key not in HOTKEY_MAIN_VK:
            return None
        main = key
    if main is None or not mods:
        return None
    ordered = [m for m in HOTKEY_MOD_ORDER if m in mods]
    return "+".join(ordered + [main]), [HOTKEY_MOD_VK[m] for m in ordered] + [HOTKEY_MAIN_VK[main]]


def _set_clipboard_image_once(img: Image.Image) -> bool:
    """把 RGB 图片写入系统剪贴板（CF_DIB），无需 pywin32。"""
    img = img.convert("RGB")
    width, height = img.size
    row_bytes = ((width * 3 + 3) // 4) * 4
    pixels = img.tobytes("raw", "BGR")
    # 构造自底向上的 DIB 像素数据
    padded = bytearray(height * row_bytes)
    for y in range(height):
        src = pixels[y * width * 3:(y + 1) * width * 3]
        padded[(height - 1 - y) * row_bytes:(height - 1 - y) * row_bytes + width * 3] = src
    header = (
        (40).to_bytes(4, "little") +          # biSize
        width.to_bytes(4, "little", signed=True) +
        height.to_bytes(4, "little", signed=True) +
        (1).to_bytes(2, "little") +           # planes
        (24).to_bytes(2, "little") +          # bpp
        (0).to_bytes(4, "little") +           # compression BI_RGB
        len(padded).to_bytes(4, "little") +
        (0).to_bytes(4, "little") * 4
    )
    data = header + bytes(padded)
    try:
        if not _user32.OpenClipboard(0):
            return False
        _user32.EmptyClipboard()
        GMEM_MOVEABLE = 0x0002
        handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            _user32.CloseClipboard()
            return False
        ptr = _kernel32.GlobalLock(handle)
        ctypes.memmove(ptr, data, len(data))
        _kernel32.GlobalUnlock(handle)
        _user32.SetClipboardData(8, handle)  # CF_DIB
        _user32.CloseClipboard()
        return True
    except Exception:
        try:
            _user32.CloseClipboard()
        except Exception:
            pass
        return False


def set_clipboard_image(img: Image.Image) -> bool:
    """写剪贴板，失败时重试（剪贴板是全机独占资源，可能被别的程序短暂占用）。"""
    for attempt in range(4):
        if _set_clipboard_image_once(img):
            return True
        time.sleep(0.15)
    return False


def find_dsh_window() -> int:
    """查找可见的 DSH 桌面主窗口句柄；找不到返回 0。

    DSH 桌面版是 Electron 窗口，标题以「DeepSeek Harness」结尾（可能带会话名前缀）。
    只匹配可见且非最小化的顶层窗口，避免把截图贴到别的程序。
    """
    found: list[int] = []

    @_WNDENUMPROC
    def enum_cb(hwnd, _lparam):
        if not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(512)
        _user32.GetWindowTextW(hwnd, buf, len(buf))
        title = buf.value
        if "DeepSeek Harness" in title:
            found.append(int(hwnd))
        return True

    try:
        _user32.EnumWindows(enum_cb, 0)
    except Exception:
        return 0
    if not found:
        return 0
    fg = _user32.GetForegroundWindow()
    # 若 DSH 已是前台窗口，优先选它，避免多窗口时选错。
    for hwnd in found:
        if fg and hwnd == int(fg):
            return hwnd
    return found[0]


def paste_image_to_dsh() -> bool:
    """把当前系统剪贴板中的图片粘贴到 DSH 输入框附件轨；找不到 DSH 窗口返回 False。

    DSH 前端在 document 和编辑器上都监听 paste，并从 clipboardData 读取图片文件
    上传到会话草稿；因此聚焦 DSH 窗口并发送 Ctrl+V 即可把图片放进输入框附件位。
    """
    hwnd = find_dsh_window()
    if not hwnd:
        return False
    try:
        cur_tid = _kernel32.GetCurrentThreadId()
        fg = _user32.GetForegroundWindow()
        fg_tid = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
        tgt_tid = _user32.GetWindowThreadProcessId(hwnd, None)
        attached_fg = False
        attached_tgt = False
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(_user32.AttachThreadInput(cur_tid, fg_tid, True))
        if tgt_tid and tgt_tid != cur_tid:
            attached_tgt = bool(_user32.AttachThreadInput(cur_tid, tgt_tid, True))
        try:
            _user32.BringWindowToTop(hwnd)
            _user32.SetForegroundWindow(hwnd)
        finally:
            if attached_tgt:
                _user32.AttachThreadInput(cur_tid, tgt_tid, False)
            if attached_fg:
                _user32.AttachThreadInput(cur_tid, fg_tid, False)
        time.sleep(0.08)
        if _user32.GetForegroundWindow() != hwnd:
            return False
        _user32.keybd_event(VK_CONTROL, 0, 0, 0)
        try:
            _user32.keybd_event(ord("V"), 0, 0, 0)
            _user32.keybd_event(ord("V"), 0, KEYEVENTF_KEYUP, 0)
        finally:
            _user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 标注绘制
# ---------------------------------------------------------------------------
def draw_arrow(draw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int,
               color: str, width: int) -> None:
    draw.line([x0, y0, x1, y1], fill=color, width=width)
    import math
    angle = math.atan2(y1 - y0, x1 - x0)
    head = max(10, width * 4)
    a = (x1 - head * math.cos(angle - math.pi / 7), y1 - head * math.sin(angle - math.pi / 7))
    b = (x1 - head * math.cos(angle + math.pi / 7), y1 - head * math.sin(angle + math.pi / 7))
    draw.polygon([(x1, y1), a, b], fill=color)


def default_font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in (
        "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(candidate):
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                pass
    return ImageFont.load_default()


def apply_annotations(base: Image.Image, anns: list[dict[str, Any]]) -> Image.Image:
    """把标注画到图片副本上（base 为屏幕坐标原图）。"""
    if not anns:
        return base
    out = base.copy()
    draw = ImageDraw.Draw(out)
    for ann in anns:
        kind = ann.get("type")
        color = ann.get("color", "#ff4d4f")
        width = int(ann.get("width", 3))
        x0, y0, x1, y1 = ann.get("x0", 0), ann.get("y0", 0), ann.get("x1", 0), ann.get("y1", 0)
        if kind == "rect":
            draw.rectangle([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)], outline=color, width=width)
        elif kind == "ellipse":
            draw.ellipse([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)], outline=color, width=width)
        elif kind == "arrow":
            draw_arrow(draw, x0, y0, x1, y1, color, width)
        elif kind == "text":
            draw.text((x0, y0), ann.get("text", ""), fill=color, font=default_font(int(ann.get("size", 24))))
        elif kind == "mosaic":
            box = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
            if box[2] > box[0] and box[3] > box[1]:
                block = int(ann.get("block", 10))
                small = out.crop(box).resize((max(1, (box[2] - box[0]) // block), max(1, (box[3] - box[1]) // block)))
                mosaic = small.resize((box[2] - box[0], box[3] - box[1]), Image.Resampling.NEAREST)
                out.paste(mosaic, box[:2])
    return out


def _make_stroke_icon(kind: str, size: int, color: str) -> Image.Image:
    """撤销 / 重做 / 保存 的重绘图标。

    在 24 格栅格上按矢量思路描述，再放大 SS 倍绘制、LANCZOS 缩回目标尺寸，
    得到抗锯齿的圆头描边，避免原来 30px 直接画弧线的锯齿与难辨识的轮廓。
    """
    SS = 4                       # 超采样倍率
    S = size * SS
    margin = size * 0.10         # 画布四周留白（30px 时约 3px，与其他图标一致）
    u = (S - 2 * margin) / 24.0  # 一个栅格单位对应的像素
    lw = max(2, int(round(2.0 * u)))  # 2 格描边宽
    mask = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(mask)

    def P(pts):
        return [(margin + x * u, margin + y * u) for x, y in pts]

    def stroke(pts, closed_caps=True):
        pts = P(pts)
        d.line(pts, fill=255, width=lw, joint="curve")
        if closed_caps:
            r = lw / 2.0
            for (px, py) in (pts[0], pts[-1]):
                d.ellipse([px - r, py - r, px + r, py + r], fill=255)

    def dot(x, y):
        px, py = P([(x, y)])[0]
        r = lw / 2.0
        d.ellipse([px - r, py - r, px + r, py + r], fill=255)

    if kind in ("undo", "redo"):
        # 经典“回退”弯箭头：箭头朝左（撤销）/ 朝右（重做），尾部回卷成 U 形。
        # 以撤销为基准描述，重做时把 x 镜像（24 - x）。
        def M(pts):
            return pts if kind == "undo" else [(24 - x, y) for x, y in pts]

        # 顶部横线：从箭头尖延伸到右侧，再沿半圆回到底部。
        stroke(M([(4.2, 8.5), (13.6, 8.5)]), closed_caps=False)
        stroke(M([(13.6, 19.5), (10.2, 19.5)]), closed_caps=False)
        # 半圆弧：圆心 (13.6, 14)，半径 5.5；从正上方 270° 顺时针到正下方 90°。
        cx, cy, r = 13.6, 14.0, 5.5
        if kind == "undo":
            box = [margin + (cx - r) * u, margin + (cy - r) * u,
                   margin + (cx + r) * u, margin + (cy + r) * u]
            d.arc(box, start=270, end=90, fill=255, width=lw)
        else:
            mcx = 24 - cx
            box = [margin + (mcx - r) * u, margin + (cy - r) * u,
                   margin + (mcx + r) * u, margin + (cy + r) * u]
            # 镜像后弧的方向相反：从正上方逆时针到正下方，即 90° → 270°。
            d.arc(box, start=90, end=270, fill=255, width=lw)
        # 箭头：尖端 (4.2, 8.5)，两翼斜向后张开。
        stroke(M([(9.4, 3.4), (4.2, 8.5), (9.4, 13.6)]))
    elif kind == "save":
        # 下载/另存到托盘：向下的箭头 + 开口托盘。
        stroke([(12, 3.4), (12, 14.2)], closed_caps=False)
        stroke([(6.9, 9.3), (12, 14.2), (17.1, 9.3)])
        stroke([(4.2, 14.6), (4.2, 20.6), (19.8, 20.6), (19.8, 14.6)])
    elif kind == "paste":
        # 剪贴板 + 向下的粘贴箭头（贴到 DSH 输入框）。
        stroke([(7.4, 3.4), (16.6, 3.4), (16.6, 6.0), (7.4, 6.0), (7.4, 3.4)], closed_caps=False)
        stroke([(4.2, 6.0), (4.2, 20.6), (19.8, 20.6), (19.8, 6.0)], closed_caps=False)
        stroke([(12, 9.5), (12, 16.5)], closed_caps=False)
        stroke([(9.2, 13.8), (12, 16.5), (14.8, 13.8)], closed_caps=False)
    # 灰度遮罩先轻微平滑再重设对比度，缩回目标尺寸时边缘更干净。
    mask = mask.filter(ImageFilter.SMOOTH)
    mask = mask.point(lambda v: 0 if v < 40 else (255 if v > 215 else int((v - 40) * 255 / 175)))
    mask = mask.resize((size, size), Image.Resampling.LANCZOS)
    color_rgba = Image.new("RGB", (size, size), color).convert("RGBA")
    color_rgba.putalpha(mask)
    return color_rgba


def make_toolbar_icon(kind: str, size: int = 24, color: str = "#333333") -> Image.Image:
    """用 PIL 绘制统一风格的矢量工具图标，返回透明底 RGBA 图片。

    相比 Unicode 字符（▭○↗✎…），自绘线条图标在不同字体/系统下表现一致、
    质感统一，配合按钮悬浮重绘即可实现精致工具栏。
    """
    if kind in ("undo", "redo", "save", "paste"):
        return _make_stroke_icon(kind, size, color)
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = color
    w = 2
    m = 3
    box = [m, m, s - m - 1, s - m - 1]
    half = s // 2
    if kind == "rect":
        d.rectangle(box, outline=c, width=w)
    elif kind == "ellipse":
        d.ellipse(box, outline=c, width=w)
    elif kind == "arrow":
        d.line([m, s - m - 1, s - m - 3, m + 2], fill=c, width=w)
        d.polygon([(s - m - 1, m), (s - m - 1 - 8, m + 1), (s - m - 2, m + 9)], fill=c)
    elif kind == "pen":
        d.line([m, s - m - 1, s - m - 3, m + 2], fill=c, width=w)
        d.polygon([(s - m - 2, m + 1), (s - m - 2 - 7, m + 2), (s - m - 3, m + 8)], fill=c)
    elif kind == "mosaic":
        cell = (s - 2 * m) // 4
        for i in range(4):
            for j in range(4):
                if (i + j) % 2 == 0:
                    d.rectangle([m + i * cell, m + j * cell,
                                 m + (i + 1) * cell - 1, m + (j + 1) * cell - 1], fill=c)
        d.rectangle(box, outline=c, width=1)
    elif kind == "text":
        d.text((half, m - 2), "T", fill=c, font=default_font(s - 8), anchor="ma")
    elif kind == "ok":
        d.line([m + 1, half, half - 2, s - m - 3, s - m - 2, m + 3],
               fill=c, width=w + 1, joint="curve")
    elif kind == "cancel":
        d.line([m + 2, m + 2, s - m - 2, s - m - 2], fill=c, width=w + 1)
        d.line([s - m - 2, m + 2, m + 2, s - m - 2], fill=c, width=w + 1)
    return img


# ---------------------------------------------------------------------------
# 截图 GUI
# ---------------------------------------------------------------------------
class ToolTip:
    """给 Tk 控件附加悬浮提示：鼠标停留 350ms 后在控件下方弹出小提示，移开即消失。"""

    def __init__(self, widget: "tk.Misc", text: str, delay: int = 350) -> None:
        self.widget = widget
        self.text = text
        self.delay = delay
        self.tip: Optional[tk.Toplevel] = None
        self._job: Optional[str] = None
        # add="+" 追加绑定：不能用 bind 的默认行为覆盖控件自己的悬浮变色回调。
        widget.bind("<Enter>", self._on_enter, add="+")
        widget.bind("<Leave>", self._on_leave, add="+")

    def _cancel(self) -> None:
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def _on_enter(self, _event=None) -> None:
        self._cancel()
        self._job = self.widget.after(self.delay, self._show)

    def _on_leave(self, _event=None) -> None:
        self._cancel()
        self._hide()

    def _show(self) -> None:
        self._job = None
        if self.tip is not None or not self.widget.winfo_exists():
            return
        try:
            x = self.widget.winfo_rootx() + 8
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            tip = tk.Toplevel(self.widget)
            tip.wm_overrideredirect(True)
            tip.attributes("-topmost", True)
            tip.geometry("+%d+%d" % (x, y))
            tk.Label(tip, text=self.text, bg="#fffbe6", fg="#222",
                     font=("Microsoft YaHei UI", 9), relief="solid", bd=1,
                     padx=6, pady=3, justify="left").pack()
            self.tip = tip
        except Exception:
            pass

    def _hide(self) -> None:
        if self.tip is not None:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None


class _NoopStatus:
    """状态提示行已按用户要求移除；保留 no-op 兼容原有调用点。"""

    def configure(self, **kwargs) -> None:
        pass


class _IconButton:
    """工具栏图标按钮：统一尺寸、手型光标，悬浮/激活状态互不覆盖。

    之前 ToolTip 用 widget.bind 覆盖了按钮的 <Enter>/<Leave>，导致悬浮只剩
    提示气泡而不变色；激活态又会被闭包里的初始颜色覆盖。这里把状态收进
    对象，_apply() 总是按 accent/active/hovered 计算最终配色。
    """

    def __init__(self, app: "ShotApp", parent: tk.Misc, kind: str, command, accent: bool = False):
        self.app = app
        self.kind = kind
        self.accent = accent
        self.active = False
        self.hovered = False
        self.normal_bg = "#1677ff" if accent else "#ffffff"
        size = getattr(app, "_btn_size", 36)
        self.frame = tk.Frame(parent, bg=self.normal_bg, width=size, height=size, cursor="hand2")
        self.frame.pack_propagate(False)
        self.frame.pack(side="left", padx=0, pady=0)
        self.label = tk.Label(self.frame, bg=self.normal_bg, cursor="hand2", bd=0, highlightthickness=0)
        self.label.pack(expand=True, fill="both")
        self._apply()
        for w in (self.frame, self.label):
            w.bind("<Enter>", self._on_enter, add="+")
            w.bind("<Leave>", self._on_leave, add="+")
            w.bind("<ButtonPress-1>", lambda _e: command(), add="+")

    def _colors(self) -> tuple[str, str]:
        if self.accent:
            # 蓝色主按钮（完成）：底色常蓝，悬浮更亮，始终白图标。
            return ("#4096ff" if self.hovered else "#1677ff"), "#ffffff"
        if self.active:
            return ("#4096ff" if self.hovered else "#1677ff"), "#ffffff"
        if self.hovered:
            return "#e8f0ff", "#1677ff"
        return "#ffffff", "#444444"

    def _apply(self) -> None:
        bg, fg = self._colors()
        self.frame.configure(bg=bg)
        img = self.app._icon_img(self.kind, fg)
        self.label.configure(bg=bg, image=img)
        self.label.image = img

    def _on_enter(self, _event=None) -> None:
        self.hovered = True
        self._apply()

    def _on_leave(self, _event=None) -> None:
        self.hovered = False
        self._apply()

    def set_active(self, active: bool) -> None:
        self.active = bool(active)
        self._apply()


class ShotApp:
    """全屏覆盖式截图编辑器。触发后通过 self.result 返回结果。"""

    def __init__(self, preload: Optional[Image.Image] = None, callback=None,
                 auto_paste_to_dsh: bool = False):
        self.root = tk.Tk()
        self.root.withdraw()
        self.left, self.top, self.vw, self.vh = virtual_screen_rect()
        self.root.geometry(f"{self.vw}x{self.vh}+{self.left}+{self.top}")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 1.0)
        self.root.configure(cursor="crosshair")

        self.base: Image.Image = preload or grab_screen()
        self.display = self.base.copy()
        self.auto_paste_to_dsh = bool(auto_paste_to_dsh)
        self.mode = "select"
        self.color = COLORS[0][0]
        self.width = 3
        self.anns: list[dict[str, Any]] = []
        self.redo_stack: list[dict[str, Any]] = []
        self.sel: Optional[tuple[int, int, int, int]] = None
        self.drag_start: Optional[tuple[int, int]] = None
        self.drag_cur: Optional[tuple[int, int]] = None
        self.result: dict[str, Any] = {"ok": False, "cancelled": True}
        self.callback = callback
        self.hover_sel: Optional[tuple[int, int, int, int]] = None  # 悬停窗口高亮（屏幕→原图坐标）
        self._hover_running = True
        # 在已有选区内按下时的状态：单击不清选区，留给双击确认；拖动超过阈值才重新框选。
        self._press_inside_sel = False
        self._press_old_sel: Optional[tuple[int, int, int, int]] = None
        # 拖拽期轻量预览缓存：Motion 只做 Tk 局部图像拷贝 + Canvas 矢量框，
        # 不再每帧重建全屏 PhotoImage（4480x1440 约 20ms/帧会导致事件积压）。
        self._drag_active = False
        self._drag_cache_ready = False
        self._drag_photo: Optional[ImageTk.PhotoImage] = None
        self._drag_clean_photo: Optional[ImageTk.PhotoImage] = None
        self._drag_bright_photo: Optional[ImageTk.PhotoImage] = None
        self._drag_prev_box: Optional[tuple[int, int, int, int]] = None
        self._drag_overlay_items: list[int] = []
        self._flush_job: Optional[str] = None
        self._drag_cache_sig: Any = None
        # 标注拖拽预览：与框选共用静态底图缓存，预览形状由 Canvas 矢量项绘制，
        # 不再对每个 Motion 重建全屏 PhotoImage（红框/椭圆/箭头/马赛克同样卡顿）。
        self._ann_preview_active = False
        self._ann_overlay_items: dict[str, int] = {}
        self._ann_mosaic_photo: Optional[ImageTk.PhotoImage] = None
        self._drag_static_img: Optional[Image.Image] = None
        self._last_ann_preview_ts = 0.0

        self.canvas = tk.Canvas(self.root, width=self.vw, height=self.vh, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<Double-Button-1>", self.on_double)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<ButtonPress-3>", self.on_right_press)
        self.canvas.bind("<Motion>", self.on_hover)
        self.root.bind("<Escape>", self.on_escape)
        self.root.bind("<Return>", self.on_confirm_key)
        self.root.bind("<Control-z>", self.on_undo)
        self.root.bind("<Control-y>", self.on_redo)
        for key, mode in (("1", "select"), ("2", "rect"), ("3", "ellipse"), ("4", "arrow"), ("5", "text"), ("6", "mosaic")):
            self.root.bind(key, lambda e, m=mode: self.set_mode(m))

        self._build_toolbar()
        self._rebuild_shade_cache()
        self.render()
        self._build_drag_cache()

    # -- shading cache -----------------------------------------------------
    # 遮罩前先算好"整屏暗化底图"并缓存。原实现每帧对全屏做 alpha_composite
    # (4480x1440 约 44ms) + PhotoImage(19ms)，鼠标移动时主线程被占满，
    # 事件积压 → 画面/窗口线闪烁，并触发 "Python 无响应"。改为缓存后每帧
    # 只 copy + 把选区/悬停区贴回原图（约 6ms），彻底消除全图合成。
    _DARK_ALPHA = 70    # 暗化强度：原为 110(≈43%)，降到 70(≈27%)，画面更接近原色
    _HOVER_ALPHA = 0    # 悬停窗口恢复原亮度，明确表示"将被选中"

    def _rebuild_shade_cache(self) -> None:
        """根据当前 base 重建暗化底图与悬停底图（base 变化后必须调用）。"""
        d = 1.0 - self._DARK_ALPHA / 255.0
        h = 1.0 - self._HOVER_ALPHA / 255.0
        self._dark_base = self.base.point(lambda p: int(p * d))
        self._hover_base = self.base.point(lambda p: int(p * h)) if h != d else self.base
        self._last_render_ts = 0.0
        self._render_pending = False

    # -- hover window detection -------------------------------------------
    def on_hover(self, event) -> None:
        """鼠标悬停时自动识别窗口：仅 select 模式且未拖拽时高亮窗口边界。"""
        if self.mode != "select" or self.drag_start is not None:
            return
        if self.sel:
            # 已有选区时不再做窗口命中，避免无谓高亮；工具栏保持可见即可。
            self.hover_sel = None
            return
        hwnd = int(self.root.frame(), 16) if self.root.frame() else 0
        sx, sy = cursor_pos()
        rect = window_rect_at(sx, sy, overlay_hwnd=hwnd)
        if rect is None:
            new = None
        else:
            x0, y0, x1, y1 = rect
            # 屏幕坐标 → 原图像素坐标（虚拟屏原点为 self.left/top）
            new = (x0 - self.left, y0 - self.top, x1 - self.left, y1 - self.top)
        if new != self.hover_sel:
            self.hover_sel = new
            self.render(throttle=True)

    # -- toolbar ----------------------------------------------------------
    def _icon_img(self, kind: str, color: str = "#333333") -> Image.Image:
        """返回带缓存的图标 PhotoImage（tk.Label 需要 PhotoImage 而非 PIL Image）。"""
        key = (kind, color)
        if key not in self._icon_cache:
            self._icon_cache[key] = ImageTk.PhotoImage(
                make_toolbar_icon(kind, getattr(self, "_icon_size", 30), color))
        return self._icon_cache[key]

    def _build_toolbar(self) -> None:
        """浮动标注工具栏：纯图标单行、无文字标签、无状态行、宽度随内容自适应。

        框选完成后出现在选区旁。图标为简洁矢量线条，悬浮整格变色，
        ToolTip 承担功能说明。工具栏宽度由内容决定（不再固定 1000px），
        因此取消/末尾区域不会留下大片空白。
        """
        bar = tk.Frame(self.root, bg="#ffffff", bd=1, relief="solid",
                       highlightbackground="#d0d0d0", highlightthickness=1)
        # 工具栏及其容器显式用箭头光标：画布 root 上的 crosshair 会继承给子控件，
        # 之前鼠标移到工具栏空白/按钮边缘就会出现截图坐标十字。
        bar.configure(cursor="arrow")
        self.toolbar = bar
        self.status = _NoopStatus()  # 状态行已移除，兼容旧 configure 调用
        self._icon_size = 30    # 工具栏图标像素（原 22 太小）
        self._btn_size = 36     # 按钮占据的方格边长

        # 标注工具：(图标kind, mode, 提示)
        tools = [
            ("rect", "rect", "矩形"),
            ("ellipse", "ellipse", "椭圆"),
            ("arrow", "arrow", "箭头"),
            ("mosaic", "mosaic", "马赛克"),
            ("text", "text", "文字"),
        ]
        self.mode_buttons: dict[str, list] = {}
        self._tool_buttons: list = []
        self._icon_cache: dict[tuple[str, str], Image.Image] = {}

        def icon_btn(parent, kind, command, tip, accent=False):
            """单个纯图标按钮：悬浮/激活变色由 _IconButton 统一管理。"""
            btn = _IconButton(self, parent, kind, command, accent=accent)
            ToolTip(btn.label, tip)
            return btn

        # 单行：标注工具 + 颜色 + 撤销/重做 + 截图后操作（纯图标，无文字）
        row = tk.Frame(bar, bg="#ffffff", cursor="arrow")
        row.pack(side="top", padx=3, pady=3)
        for kind, mode, tip in tools:
            btn = icon_btn(row, kind, lambda m=mode: self.set_mode(m), tip)
            self.mode_buttons.setdefault(mode, []).append(btn)
            self._tool_buttons.append(btn)

        color_frame = tk.Frame(row, bg="#ffffff", cursor="arrow")
        color_frame.pack(side="left", padx=4)
        self.color_swatches: list[tk.Button] = []
        for hex_color, name in COLORS:
            sw = tk.Button(color_frame, width=2, bg=hex_color, activebackground=hex_color,
                           # solid 边框：白色色块在白色工具栏上也能看见边界
                           relief="solid", bd=1, cursor="hand2", highlightthickness=0,
                           command=lambda c=hex_color: self.set_color(c))
            sw.pack(side="left", padx=1)
            ToolTip(sw, "颜色：%s" % name)
            self.color_swatches.append(sw)

        icon_btn(row, "undo", self.on_undo, "撤销 (Ctrl+Z)")
        icon_btn(row, "redo", self.on_redo, "重做 (Ctrl+Y)")

        sep = tk.Frame(row, bg="#d0d0d0", width=1, cursor="arrow")
        sep.pack(side="left", fill="y", padx=3, pady=6)

        icon_btn(row, "save", self.save_selection, "另存为 PNG")
        icon_btn(row, "paste", lambda: self.on_confirm(paste_to_dsh=True), "完成并贴到 DSH 输入框")
        icon_btn(row, "ok", self.on_confirm, "完成 (Enter / 选区内双击)", accent=True)
        icon_btn(row, "cancel", self.cancel, "取消 (Esc)")

        # 宽度随内容自适应：update_idletasks 后量取实际所需尺寸
        bar.update_idletasks()
        self._bar_w = bar.winfo_reqwidth()
        self._bar_h = bar.winfo_reqheight()
        bar.place_forget()  # 初始隐藏，框选后显示

    # -- floating action bar ----------------------------------------------
    def _show_action_bar(self) -> None:
        """把唯一工具栏显示到选区下方（空间不足则上方），限制在当前显示器内。"""
        if not self.sel:
            self._hide_action_bar()
            return
        x0, y0, x1, y1 = self.sel
        bar_w, bar_h = self._bar_w, self._bar_h
        bx = x0 + (x1 - x0 - bar_w) // 2
        by = y1 + 8
        ml, mt, mr, mb = monitor_at(self.left + (x0 + x1) // 2, self.top + (y0 + y1) // 2)
        if by + bar_h > mb - self.top:
            by = y0 - bar_h - 8
        bx = max(ml - self.left + 4, min(bx, mr - self.left - bar_w - 4))
        by = max(mt - self.top + 4, by)
        self.toolbar.place(x=bx, y=by, width=bar_w, height=bar_h)
        self.toolbar.lift()

    def _hide_action_bar(self) -> None:
        try:
            self.toolbar.place_forget()
        except Exception:
            pass

    def _selection_crop(self) -> Optional[Image.Image]:
        if not self.sel:
            return None
        x0, y0, x1, y1 = self.sel
        annotated = apply_annotations(self.base, self.anns)
        return annotated.crop((x0, y0, x1, y1))

    def save_selection(self) -> None:
        crop = self._selection_crop()
        if crop is not None:
            path = filedialog.asksaveasfilename(
                parent=self.root, title="保存截图", defaultextension=".png",
                filetypes=[("PNG 图片", "*.png"), ("所有文件", "*.*")],
                initialfile=datetime.now().strftime("DSH截图_%Y%m%d_%H%M%S.png"),
                initialdir=str(DEFAULT_SAVE_DIR))
            if not path:
                return
            try:
                crop.save(path, format="PNG")
                self.status.configure(text=f"已保存: {path}")
            except Exception as exc:
                messagebox.showerror("保存失败", str(exc), parent=self.root)

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        for key, entries in self.mode_buttons.items():
            for btn in entries:
                btn.set_active(key == mode)
        self.render()

    def set_color(self, color: str) -> None:
        self.color = color
        self.render()

    # -- events -----------------------------------------------------------
    def screen_xy(self, event) -> tuple[int, int]:
        # event.x/y 是画布（= 全屏截图）的局部坐标，直接就是原图像素坐标。
        # 不要再叠加 left/top：虚拟屏 left 可能为负（副屏在左），叠加后
        # 会把选区整体平移到错误的显示器上。
        return int(event.x), int(event.y)

    def on_press(self, event) -> None:
        x, y = self.screen_xy(event)
        self.drag_start = (x, y)
        self.drag_cur = (x, y)
        self._press_inside_sel = False
        self._press_old_sel = None
        # 记住按下瞬间悬停命中的窗口，真正的“单击选窗”留到 on_release 判定；
        # 这样拖拽时 sel 保持 None，render 才能画出正在扩大的拖拽框，
        # 而不是错误地显示之前那块全屏窗口矩形。
        self._press_hover = self.hover_sel
        if self.mode == "text":
            self.add_text(x, y)
            self.drag_start = None
        elif self.mode == "select":
            if self.sel and self.point_in_box(x, y, self.sel):
                # 选区内按下：先保留选区。若紧接着第二次按下会触发
                # <Double-Button-1> → on_double → on_confirm；若是单击则
                # on_release 保留原选区；只有拖动超过阈值才在 on_drag 里重选。
                self._press_inside_sel = True
                self._press_old_sel = self.sel
            else:
                self.sel = None
                self._hide_action_bar()

    def on_drag(self, event) -> None:
        if self.drag_start is None:
            return
        x, y = self.screen_xy(event)
        self.drag_cur = (x, y)
        self.hover_sel = None  # 开始拖拽即取消悬停高亮
        if self.mode == "select" and self.sel is not None:
            sx, sy = self.drag_start
            if abs(x - sx) <= 3 and abs(y - sy) <= 3:
                return  # 还在点击抖动范围内，保留原选区等待双击确认
            # 从旧选区内部按下并真正拖动 → 放弃旧选区，开始新的框选
            self.sel = None
            self._hide_action_bar()
        if self.mode == "select":
            self._update_drag_preview(self.norm_box(self.drag_start, (x, y)))
        else:
            x0, y0, x1, y1 = self.norm_box(self.drag_start, (x, y))
            self._update_ann_preview(x0, y0, x1, y1)

    def on_release(self, event) -> None:
        if self.drag_start is None:
            return
        x, y = self.screen_xy(event)
        if self.mode == "select":
            box = self.norm_box(self.drag_start, (x, y))
            # 真正拖拽出一块区域（宽高都 >3）→ 用拖拽框；
            # 否则视为单击 → 若命中窗口则锁定该窗口，否则清空选区。
            if box[2] - box[0] > 3 and box[3] - box[1] > 3:
                self.sel = box
            elif self._press_inside_sel:
                # 选区内单击/轻微手抖：保留原选区，等待可能到来的双击。
                self.sel = self._press_old_sel
            elif self._press_hover:
                self.sel = self._press_hover
            else:
                self.sel = None
            self._press_inside_sel = False
            self._press_old_sel = None
            self.hover_sel = None
            # 选区确定后显示浮动工具栏（标注工具 + 另存为/完成/取消）
            self._show_action_bar()
        else:
            x0, y0 = self.drag_start
            if abs(x - x0) > 2 or abs(y - y0) > 2:
                ann = {"type": self.mode, "x0": x0, "y0": y0, "x1": x, "y1": y,
                       "color": self.color, "width": self.width, "size": 24}
                self.anns.append(ann)
                self.redo_stack.clear()
        self.drag_start = None
        self.drag_cur = None
        self.render()

    @staticmethod
    def point_in_box(x: int, y: int, box: Optional[tuple[int, int, int, int]]) -> bool:
        if not box:
            return False
        x0, y0, x1, y1 = box
        return x0 <= x <= x1 and y0 <= y <= y1

    def on_double(self, event) -> Optional[str]:
        """在已选区域内双击左键 = 确认截图（与 Enter / 完成按钮等价）。"""
        x, y = self.screen_xy(event)
        # 文字工具单击会立即弹出输入框，双击不当作完成。
        if self.mode == "text":
            return None
        if self.sel and self.point_in_box(x, y, self.sel):
            # 丢弃双击第一下留下的拖拽状态，避免第二个 release 再生成标注。
            self.drag_start = None
            self.drag_cur = None
            self.on_confirm()
            return "break"
        return None

    def on_right_press(self, event) -> None:
        self.cancel()

    def on_escape(self, _event=None) -> None:
        self.cancel()

    def on_confirm_key(self, _event=None) -> None:
        self.on_confirm()

    def on_undo(self, _event=None) -> None:
        if self.anns:
            self.redo_stack.append(self.anns.pop())
        elif self.sel:
            self.sel = None
            self._hide_action_bar()
        self.render()

    def on_redo(self, _event=None) -> None:
        if self.redo_stack:
            self.anns.append(self.redo_stack.pop())
        self.render()

    def clear_anns(self) -> None:
        self.anns.clear()
        self.redo_stack.clear()
        self.render()

    @staticmethod
    def norm_box(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int, int, int]:
        return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])

    def add_text(self, x: int, y: int) -> None:
        text = simpledialog.askstring("输入文字", "要标注的文字：", parent=self.root)
        if text:
            self.anns.append({"type": "text", "x0": x, "y0": y, "x1": x, "y1": y,
                              "text": text, "color": self.color, "size": 24, "width": self.width})
            self.redo_stack.clear()
        self.render()

    # -- rendering --------------------------------------------------------
    def _clamp_box(self, box: tuple[int, int, int, int], pad: int = 0) -> tuple[int, int, int, int]:
        """把框裁到原图范围内，供 Tk photo copy -from/-to 使用。"""
        w, h = self.base.width, self.base.height
        x0 = max(0, min(w, box[0] - pad))
        y0 = max(0, min(h, box[1] - pad))
        x1 = max(0, min(w, box[2] + pad))
        y1 = max(0, min(h, box[3] + pad))
        return x0, y0, x1, y1

    def _static_sig(self) -> Any:
        """静态底图内容签名：选区、悬停高亮或标注变化时必须重建缓存。"""
        return self.sel, self.hover_sel, repr(self.anns)

    def _build_drag_cache(self) -> None:
        """构建静态暗色/亮色 Tk 图像与矢量框（蒙层打开时预热一次）。"""
        job = getattr(self, "_flush_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
            self._flush_job = None
        self._render_pending = False

        static = self._dark_base.copy()
        if self.sel:
            x0, y0, x1, y1 = self.sel
            static.paste(self.base.crop((x0, y0, x1, y1)), (x0, y0))
        static = apply_annotations(static, self.anns)
        bright = apply_annotations(self.base, self.anns)
        self._drag_clean_photo = ImageTk.PhotoImage(static)
        self._drag_bright_photo = ImageTk.PhotoImage(bright)
        self._drag_photo = ImageTk.PhotoImage(static)
        self._drag_static_img = static
        self._drag_prev_box = None
        self._drag_cache_ready = True
        self._drag_cache_sig = self._static_sig()

        if not self._drag_overlay_items:
            self._drag_overlay_items = [
                self.canvas.create_rectangle(0, 0, 0, 0, outline="#1677ff", width=2, state="hidden"),
                *(self.canvas.create_rectangle(0, 0, 0, 0, fill="#fff", outline="#1677ff",
                                               width=2, state="hidden") for _ in range(4)),
                self.canvas.create_text(0, 0, text="", anchor="nw", fill="#fff", state="hidden"),
            ]

        if not self._ann_overlay_items:
            self._ann_overlay_items = {
                "rect": self.canvas.create_rectangle(0, 0, 0, 0, state="hidden"),
                "ellipse": self.canvas.create_oval(0, 0, 0, 0, state="hidden"),
                "arrow": self.canvas.create_line(0, 0, 0, 0, arrow="last", state="hidden"),
                "mosaic_img": self.canvas.create_image(0, 0, anchor="nw", state="hidden"),
                "mosaic_rect": self.canvas.create_rectangle(0, 0, 0, 0, state="hidden"),
            }

    def _prepare_ann_preview(self) -> None:
        """开始标注拖拽：取消待执行的全屏重绘，切换到底图缓存 + 矢量预览。"""
        job = getattr(self, "_flush_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
            self._flush_job = None
        self._render_pending = False
        self._finish_drag_preview()
        if not self._drag_cache_ready or self._drag_cache_sig != self._static_sig():
            self._build_drag_cache()
        self.root.tk.call(self._drag_photo, "copy", self._drag_clean_photo)
        self.canvas.itemconfig(self._img_item, image=self._drag_photo)
        self._ann_preview_active = True

    def _update_ann_preview(self, x0: int, y0: int, x1: int, y1: int) -> None:
        """标注拖拽每帧只更新 Canvas 矢量项（马赛克只处理局部裁剪），实现低延迟跟随。"""
        if not self._ann_preview_active:
            self._prepare_ann_preview()
        mode = self.mode
        canvas = self.canvas
        if mode == "mosaic":
            now = time.perf_counter()
            if now - self._last_ann_preview_ts < 0.016:
                return
            self._last_ann_preview_ts = now
            cx0, cy0, cx1, cy1 = self._clamp_box((x0, y0, x1, y1))
            img_item = self._ann_overlay_items["mosaic_img"]
            rect_item = self._ann_overlay_items["mosaic_rect"]
            canvas.itemconfig(rect_item, outline=self.color, width=2, state="normal")
            canvas.coords(rect_item, x0, y0, x1, y1)
            if cx1 > cx0 and cy1 > cy0 and self._drag_static_img is not None:
                block = 10
                crop = self._drag_static_img.crop((cx0, cy0, cx1, cy1))
                small = crop.resize((max(1, (cx1 - cx0) // block), max(1, (cy1 - cy0) // block)))
                self._ann_mosaic_photo = ImageTk.PhotoImage(
                    small.resize((cx1 - cx0, cy1 - cy0), Image.Resampling.NEAREST)
                )
                canvas.itemconfig(img_item, image=self._ann_mosaic_photo, state="normal")
                canvas.coords(img_item, cx0, cy0)
            else:
                canvas.itemconfig(img_item, state="hidden")
            return
        item = self._ann_overlay_items.get(mode)
        if item is None:
            return
        if mode == "arrow":
            head = max(10, self.width * 4)
            import math
            length = max(4, int(round(head * math.cos(math.pi / 7))))
            half = max(2, int(round(head * math.sin(math.pi / 7))))
            canvas.itemconfig(item, fill=self.color, width=self.width,
                              arrowshape=(length, length, half), state="normal")
        else:
            canvas.itemconfig(item, outline=self.color, width=self.width, state="normal")
        canvas.coords(item, x0, y0, x1, y1)

    def _finish_ann_preview(self) -> None:
        """结束标注拖拽预览，交回完整 render() 把最终标注烘焙进底图。"""
        self._ann_preview_active = False
        self._ann_mosaic_photo = None
        for item in self._ann_overlay_items.values():
            try:
                self.canvas.itemconfig(item, state="hidden")
            except Exception:
                pass

    def _prepare_drag_preview(self) -> None:
        """开始拖拽：恢复干净底图并接管画布，无需重建全屏 PhotoImage。"""
        if self._flush_job is not None:
            try:
                self.root.after_cancel(self._flush_job)
            except Exception:
                pass
            self._flush_job = None
        self._render_pending = False
        if not self._drag_cache_ready or self._drag_cache_sig != self._static_sig():
            self._build_drag_cache()
        self.root.tk.call(self._drag_photo, "copy", self._drag_clean_photo)
        self._drag_prev_box = None
        self._drag_active = True
        self.canvas.itemconfig(self._img_item, image=self._drag_photo)

    def _update_drag_preview(self, box: tuple[int, int, int, int]) -> None:
        """每帧只恢复上一框区域并贴回当前框区域，随后移动矢量框和尺寸文字。"""
        if not self._drag_active:
            self._prepare_drag_preview()
        tk = self.root.tk
        # 恢复上一帧的高亮区域（含框线/手柄外扩 6px），避免残影。
        if self._drag_prev_box is not None:
            px0, py0, px1, py1 = self._clamp_box(self._drag_prev_box, pad=6)
            if px1 > px0 and py1 > py0:
                tk.call(self._drag_photo, "copy", self._drag_clean_photo,
                        "-from", px0, py0, px1, py1, "-to", px0, py0)
        x0, y0, x1, y1 = box
        cx0, cy0, cx1, cy1 = self._clamp_box(box)
        if cx1 > cx0 and cy1 > cy0:
            tk.call(self._drag_photo, "copy", self._drag_bright_photo,
                    "-from", cx0, cy0, cx1, cy1, "-to", cx0, cy0)
        self._drag_prev_box = box
        self.canvas.itemconfig(self._img_item, image=self._drag_photo)

        rect, *handles, label = self._drag_overlay_items
        self.canvas.coords(rect, x0, y0, x1, y1)
        self.canvas.itemconfig(rect, state="normal")
        for item, (hx, hy) in zip(handles, ((x0, y0), (x1, y0), (x0, y1), (x1, y1))):
            self.canvas.coords(item, hx - 4, hy - 4, hx + 4, hy + 4)
            self.canvas.itemconfig(item, state="normal")
        self.canvas.coords(label, x0, max(0, y0 - 22))
        self.canvas.itemconfig(label, text=f"{x1 - x0} × {y1 - y0}", state="normal")

    def _finish_drag_preview(self) -> None:
        """结束拖拽预览，交回完整 render() 绘制确认后的选区。"""
        self._drag_active = False
        self._drag_prev_box = None
        for item in self._drag_overlay_items:
            try:
                self.canvas.itemconfig(item, state="hidden")
            except Exception:
                pass
        # 缓存按 _static_sig() 在下次拖拽时按需重建，避免无谓的全屏图像转换。

    def render(self, throttle: bool = False) -> None:
        self._finish_drag_preview()
        self._finish_ann_preview()
        # Motion 事件可能每秒触发上百次，节流到 ~60fps，避免事件积压导致卡顿/假死。
        if throttle:
            now = time.perf_counter()
            if now - getattr(self, "_last_render_ts", 0.0) < 0.016:
                if not getattr(self, "_render_pending", False):
                    self._render_pending = True
                    self._flush_job = self.root.after(16, self._flush_render)
                return
            self._last_render_ts = now

        self._render_pending = False
        self._flush_job = None
        # 用缓存的暗化底图，仅把选区/悬停区贴回原图，避免全图 alpha_composite。
        frame = self._dark_base.copy()
        sel = self.sel or (self.norm_box(self.drag_start, self.drag_cur) if self.drag_start and self.mode == "select" else None)
        if sel:
            x0, y0, x1, y1 = sel
            frame.paste(self.base.crop((x0, y0, x1, y1)), (x0, y0))
        # 悬停窗口：贴回较亮的底图以高亮窗口（不透明选区优先）
        if self.hover_sel and not self.sel and not (self.drag_start and self.mode == "select"):
            hx0, hy0, hx1, hy1 = self.hover_sel
            frame.paste(self._hover_base.crop((hx0, hy0, hx1, hy1)), (hx0, hy0))
        # 画标注
        frame = apply_annotations(frame, self.anns)
        if self.drag_start and self.drag_cur and self.mode in ("rect", "ellipse", "arrow", "mosaic"):
            preview = apply_annotations(frame, [{
                "type": self.mode, "x0": self.drag_start[0], "y0": self.drag_start[1],
                "x1": self.drag_cur[0], "y1": self.drag_cur[1], "color": self.color,
                "width": self.width, "size": 24,
            }])
            frame = preview
            if self.mode == "mosaic":
                # 马赛克拖拽时叠加线框标识正在框选的区域；线框只用于预览，
                # 完成后写入 anns 的仍是纯马赛克，不会保留线框。
                bx0 = min(self.drag_start[0], self.drag_cur[0])
                by0 = min(self.drag_start[1], self.drag_cur[1])
                bx1 = max(self.drag_start[0], self.drag_cur[0])
                by1 = max(self.drag_start[1], self.drag_cur[1])
                ImageDraw.Draw(frame).rectangle(
                    [bx0, by0, bx1, by1], outline=self.color, width=2
                )
        draw = ImageDraw.Draw(frame)
        if sel:
            x0, y0, x1, y1 = sel
            draw.rectangle([x0, y0, x1, y1], outline="#1677ff", width=2)
            for hx, hy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
                draw.rectangle([hx - 4, hy - 4, hx + 4, hy + 4], fill="#fff", outline="#1677ff", width=2)
            draw.text((x0, max(0, y0 - 22)), f"{x1 - x0} × {y1 - y0}",
                      fill="#fff", font=default_font(15))
        elif self.hover_sel:
            # 悬停窗口用绿色虚线框 + 尺寸提示，区别于已确认选区
            x0, y0, x1, y1 = self.hover_sel
            for i in range(x0, x1, 12):
                draw.line([(i, y0), (min(i + 6, x1), y0)], fill="#52c41a", width=2)
                draw.line([(i, y1), (min(i + 6, x1), y1)], fill="#52c41a", width=2)
            for i in range(y0, y1, 12):
                draw.line([(x0, i), (x0, min(i + 6, y1))], fill="#52c41a", width=2)
                draw.line([(x1, i), (x1, min(i + 6, y1))], fill="#52c41a", width=2)
            draw.text((x0, max(0, y0 - 22)), "单击选中窗口",
                      fill="#52c41a", font=default_font(15))
        self.photo = ImageTk.PhotoImage(frame)
        # 关键：不要每次 delete("all") + create_image。删除到重建之间会出现
        # 一帧空白，鼠标移动/拖拽时逐事件触发就会看到画面与窗口线不停闪烁。
        # 改为只创建一次图像 item，之后仅 itemconfig 换图；图像 item 全程存在，
        # 没有空白帧，画面稳定。
        if getattr(self, "_img_item", None) is None:
            self._img_item = self.canvas.create_image(0, 0, anchor="nw", image=self.photo)
        else:
            self.canvas.itemconfig(self._img_item, image=self.photo)

    def _flush_render(self) -> None:
        self._render_pending = False
        self._flush_job = None
        if self._drag_active:
            return
        self._last_render_ts = time.perf_counter()
        self.render()

    # -- finish -----------------------------------------------------------
    def on_confirm(self, paste_to_dsh: Optional[bool] = None) -> None:
        box = self.sel or (0, 0, self.base.width, self.base.height)
        x0, y0, x1, y1 = box
        if x1 - x0 < 5 or y1 - y0 < 5:
            messagebox.showinfo("截图", "选区太小，请重新框选。", parent=self.root)
            return
        annotated = apply_annotations(self.base, self.anns)
        crop = annotated.crop((x0, y0, x1, y1))
        try:
            saved = self.save_image(crop)
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            return
        copied = set_clipboard_image(crop)
        should_paste = self.auto_paste_to_dsh if paste_to_dsh is None else bool(paste_to_dsh)
        # 确认即完成：先把标注结果落盘、写入系统剪贴板，然后立即关闭截图窗口。
        self.result = {"ok": True, "cancelled": False, "path": saved,
                       "copied": copied, "pastedToDsh": False,
                       "width": crop.width, "height": crop.height}
        self.destroy()
        # 蒙层必须彻底关闭后再切换焦点，否则 topmost 的截图窗口会挡住 DSH，
        # SetForegroundWindow 可能失败，Ctrl+V 也会发给截图窗口自己。
        if should_paste and copied:
            time.sleep(0.06)
            self.result["pastedToDsh"] = paste_image_to_dsh()

    @staticmethod
    def save_image(img: Image.Image) -> str:
        DEFAULT_SAVE_DIR.mkdir(parents=True, exist_ok=True)
        name = datetime.now().strftime("DSH截图_%Y%m%d_%H%M%S") + ".png"
        path = DEFAULT_SAVE_DIR / name
        img.save(path)
        return str(path)

    def cancel(self) -> None:
        self.result = {"ok": False, "cancelled": True}
        self.destroy()

    def destroy(self) -> None:
        self._esc_poll_running = False
        # 取消挂起的 poll_esc 定时器：否则 destroy 之后 Tcl 还会调用已销毁解释器里的
        # poll_esc / 渲染回调，报 invalid command name "...poll_esc"。
        job = getattr(self, "_poll_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
            self._poll_job = None
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> dict[str, Any]:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        # 全局轮询 Esc：overrideredirect + topmost 且 Tk 跑在非主线程时，
        # root.bind("<Escape>") 收不到键盘事件（蒙层抢占焦点）。用 Win32
        # GetAsyncKeyState 以 60ms 间隔轮询，确保任何时候按 Esc 都能退出。
        self._esc_poll_running = True

        def poll_esc():
            if not self._esc_poll_running:
                return
            try:
                if key_down(VK_ESCAPE):
                    self.on_escape()
                    return
            except Exception:
                pass
            try:
                self._poll_job = self.root.after(60, poll_esc)
            except Exception:
                pass

        self._poll_job = self.root.after(60, poll_esc)
        self.root.mainloop()
        return self.result


# ---------------------------------------------------------------------------
# IPC 服务 + 热键监听
# ---------------------------------------------------------------------------
class Daemon:
    def __init__(self):
        self.requests: queue.Queue = queue.Queue()
        self.responses: dict[str, queue.Queue] = {}
        self.lock = threading.Lock()
        self.hotkey_enabled = True
        # 设置页录制新快捷键时临时挂起监听了，避免按下旧组合键立刻弹出截图。
        self.hotkey_suspended = False
        self.running = True
        self.hotkey = DEFAULT_HOTKEY
        self.auto_paste_to_dsh = os.environ.get("DSH_AUTO_PASTE_TO_DSH", "").strip().lower() in ("1", "true", "yes")
        parsed = parse_hotkey(DEFAULT_HOTKEY)
        self.hotkey_vks = parsed[1] if parsed else []

    def set_hotkey(self, text: Any) -> bool:
        """切换全局快捷键；解析失败时保持原值并返回 False。"""
        parsed = parse_hotkey(text)
        if not parsed:
            return False
        self.hotkey, self.hotkey_vks = parsed
        return True

    def set_auto_paste(self, enabled: Any) -> bool:
        self.auto_paste_to_dsh = bool(enabled)
        return self.auto_paste_to_dsh

    def hotkey_pressed(self) -> bool:
        vks = self.hotkey_vks
        return bool(vks) and all(key_down(vk) for vk in vks)

    def trigger(self, preload: Optional[Image.Image] = None) -> dict[str, Any]:
        result_box: queue.Queue = queue.Queue(maxsize=1)

        def worker():
            try:
                app = ShotApp(preload=preload, auto_paste_to_dsh=daemon.auto_paste_to_dsh)
                result = app.run()
            except Exception as exc:
                result = {"ok": False, "error": str(exc), "trace": traceback.format_exc()}
            result_box.put(result)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join()
        try:
            return result_box.get_nowait()
        except queue.Empty:
            return {"ok": False, "error": "截图窗口未返回结果"}

    def hotkey_loop(self) -> None:
        pressed = False
        while self.running:
            if self.hotkey_pressed():
                if not pressed:
                    pressed = True
                    # 挂起期间仍记录 pressed 状态，这样恢复时若按键还没松开也不会误触发。
                    if self.hotkey_suspended:
                        pass
                    elif self.hotkey_enabled:
                        time.sleep(0.15)
                        self.hotkey_enabled = False
                        self.trigger()
                        time.sleep(0.3)
                        self.hotkey_enabled = True
            else:
                pressed = False
            time.sleep(0.05)

    def serve(self) -> None:
        daemon = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    line = self.rfile.readline().decode("utf-8", "replace").strip()
                    if not line:
                        return
                    req = json.loads(line)
                    cmd = req.get("cmd", "capture")
                    if cmd == "ping":
                        resp = {"ok": True, "pong": True, "version": APP_VERSION,
                                "hotkey": daemon.hotkey, "suspended": daemon.hotkey_suspended,
                                "autoPasteToDsh": daemon.auto_paste_to_dsh}
                    elif cmd == "set_hotkey":
                        if daemon.set_hotkey(req.get("hotkey")):
                            resp = {"ok": True, "hotkey": daemon.hotkey}
                        else:
                            resp = {"ok": False, "error": "无效的快捷键（需要至少一个修饰键和一个主键）"}
                    elif cmd == "set_auto_paste":
                        resp = {"ok": True, "autoPasteToDsh": daemon.set_auto_paste(req.get("enabled"))}
                    elif cmd == "suspend_hotkey":
                        daemon.hotkey_suspended = bool(req.get("suspended", True))
                        resp = {"ok": True, "suspended": daemon.hotkey_suspended}
                    elif cmd == "stop":
                        resp = {"ok": True, "stopping": True}
                        threading.Thread(target=lambda: (time.sleep(0.2), daemon.server.shutdown()), daemon=True).start()
                    elif cmd == "capture":
                        resp = daemon.trigger()
                    elif cmd == "capture_path":
                        # 由 DSH 提供图片路径（例如附件），在该图片上标注
                        path = req.get("path")
                        img = Image.open(path).convert("RGB") if path and os.path.exists(path) else None
                        resp = daemon.trigger(preload=img)
                    else:
                        resp = {"ok": False, "error": "未知命令: %s" % cmd}
                except Exception as exc:
                    resp = {"ok": False, "error": str(exc), "trace": traceback.format_exc()}
                self.wfile.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self.server = Server((IPC_HOST, IPC_PORT), Handler)
        threading.Thread(target=self.hotkey_loop, daemon=True).start()
        print(json.dumps({"ok": True, "listening": f"{IPC_HOST}:{IPC_PORT}", "hotkey": self.hotkey,
                          "autoPasteToDsh": self.auto_paste_to_dsh, "version": APP_VERSION}), flush=True)
        try:
            self.server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self.running = False
            self.server.server_close()


def send_command(req: dict[str, Any], timeout: float = 300) -> dict[str, Any]:
    with socket.create_connection((IPC_HOST, IPC_PORT), timeout=5) as sock:
        sock.settimeout(timeout)
        sock.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
        buf = b""
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            buf += chunk
            if b"\n" in buf:
                break
        return json.loads(buf.decode("utf-8", "replace").split("\n")[0])


def main() -> None:
    parser = argparse.ArgumentParser(description="dsh-hotkey-screenshot 截图后端")
    parser.add_argument("action", nargs="?", default="daemon", choices=["daemon", "capture", "ping", "stop"])
    parser.add_argument("--path", help="capture_path 时使用的图片路径")
    parser.add_argument("--hotkey", help="守护进程启动时使用的全局快捷键，例如 Ctrl+Alt+A")
    args = parser.parse_args()
    if args.action == "daemon":
        daemon = Daemon()
        if args.hotkey and not daemon.set_hotkey(args.hotkey):
            print(json.dumps({"ok": False, "error": "无效的快捷键: %s" % args.hotkey}, ensure_ascii=False), flush=True)
        daemon.serve()
    elif args.action == "ping":
        print(json.dumps(send_command({"cmd": "ping"}), ensure_ascii=False))
    elif args.action == "stop":
        print(json.dumps(send_command({"cmd": "stop"}), ensure_ascii=False))
    elif args.action == "capture":
        req = {"cmd": "capture_path" if args.path else "capture"}
        if args.path:
            req["path"] = args.path
        result = send_command(req, timeout=600)
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(0 if result.get("ok") else 1)


if __name__ == "__main__":
    main()
