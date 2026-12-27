"""选区内双击确认的回归测试（不显示全屏蒙层，不写盘，不写剪贴板）。

运行：python scripts\test_double_click_confirm.py
用真实 Tk 画布创建 ShotApp（root 保持 withdraw），直接调用事件处理器模拟
拖拽选区、选区内单击、双击确认、双击选区外不确认、标注模式双击确认等流程。
"""
import importlib.util
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("hotkey_screenshot", ROOT / "python" / "hotkey_screenshot.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

saved = []
mod.set_clipboard_image = lambda img: True  # 不碰系统剪贴板


class Ev:
    def __init__(self, x, y):
        self.x = x
        self.y = y


def make_app():
    app = mod.ShotApp(preload=Image.new("RGB", (640, 480), (30, 60, 90)))

    def fake_save(img):
        saved.append(img)
        return "memory://test.png"

    app.save_image = fake_save
    return app


def drag(app, a, b):
    app.on_press(Ev(*a))
    app.on_drag(Ev(((a[0] + b[0]) // 2), ((a[1] + b[1]) // 2)))
    app.on_drag(Ev(*b))
    app.on_release(Ev(*b))


def click(app, p):
    app.on_press(Ev(*p))
    app.on_release(Ev(*p))


def double_click(app, p):
    # Tk 实测顺序：press → release → double(press) → release。
    click(app, p)
    app.on_double(Ev(*p))


checks = 0


def check(cond, label):
    global checks
    checks += 1
    if not cond:
        raise AssertionError("FAILED: " + label)
    print("ok -", label)


# 1. 拖拽建立选区 -----------------------------------------------------------
app = make_app()
drag(app, (100, 80), (420, 320))
check(app.sel == (100, 80, 420, 320), "拖拽后得到选区 (100,80)-(420,320)")
check(saved == [], "仅选区不会落盘")

# 2. 选区内单击：保留原选区（给双击留时间窗） -------------------------------
click(app, (200, 150))
check(app.sel == (100, 80, 420, 320), "选区内单击不清除选区")
check(saved == [], "选区内单击不触发确认")

# 3. 选区内双击：确认截图，裁剪尺寸与标注都正确 -----------------------------
app.set_mode("rect")
drag(app, (140, 110), (260, 190))
check(len(app.anns) == 1, "矩形标注已添加")
app.set_mode("select")
double_click(app, (300, 220))
check(len(saved) == 1, "选区内双击触发确认并保存")
check(saved[0].size == (320, 240), "确认结果按选区裁剪为 320x240")
check(app.result.get("ok") is True and app.result.get("width") == 320, "result 标记成功且尺寸正确")
r, g, b = saved[0].getpixel((40, 30))  # 原图 (140,110) 在裁剪图内 -> 红线框
check(r > 180 and g < 120, "标注后的内容被包含在最终截图里")
check(app.drag_start is None and app.drag_cur is None, "确认后清理拖拽状态")

# 4. 选区内双击确认在其余标注模式下也生效 -----------------------------------
for mode in ("rect", "ellipse", "arrow", "mosaic"):
    a = make_app()
    drag(a, (50, 40), (350, 300))
    a.set_mode(mode)
    # 先点一下建立第一次 press（未移动不产生标注），第二次 double 确认
    a.on_press(Ev(200, 150))
    a.on_release(Ev(200, 150))
    check(a.anns == [], f"{mode} 模式下单击空白处不产生标注")
    a.on_double(Ev(200, 150))
    check(len(saved) == 2 and a.result.get("ok") is True, f"{mode} 模式下选区内双击也能确认")
    check(a.result.get("width") == 300 and a.result.get("height") == 260, f"{mode} 模式裁剪尺寸不变")
    saved.pop()

# 5. 双击选区之外不确认 -----------------------------------------------------
a = make_app()
drag(a, (100, 100), (300, 300))
n = len(saved)
a.on_double(Ev(500, 50))
check(len(saved) == n, "选区外双击不触发确认")
check(a.sel == (100, 100, 300, 300), "选区外双击不破坏原选区")
a.on_double(Ev(100, 100))  # 边界上算选区内
check(len(saved) == n + 1, "选区边界上的双击也算选区内")
saved.pop()

# 6. text 模式双击不直接确认（单击会弹输入框） -------------------------------
a = make_app()
drag(a, (80, 80), (360, 300))
a.set_mode("text")
n = len(saved)
a.on_double(Ev(200, 180))
check(len(saved) == n and a.result.get("ok") is not True, "text 模式下双击不当作确认")
a.destroy()

# 7. 选区内开始拖拽超过阈值 → 重新框选新区域 --------------------------------
a = make_app()
drag(a, (100, 100), (340, 300))
prev = a.sel
drag(a, (150, 150), (500, 400))
check(a.sel == (150, 150, 500, 400), "从旧选区内拖拽可重新框选新区域")
check(a.sel != prev, "新选区替换旧选区")
a.destroy()

# 8. 选区内轻微手抖（<=3px）不算重新框选，也不清除选区 ----------------------
a = make_app()
drag(a, (100, 100), (340, 300))
a.on_press(Ev(200, 200))
a.on_drag(Ev(202, 201))
a.on_release(Ev(202, 201))
check(a.sel == (100, 100, 340, 300), "选区内 2px 手抖保留原选区")
a.destroy()

# 9. 拖拽期轻量预览：亮色选区、矢量框与释放后清理 --------------------------
a = make_app()
a.on_press(Ev(100, 100))
a.on_drag(Ev(300, 250))
check(a._drag_active is True, "拖拽期间启用轻量预览")
check(a.root.tk.call(a._drag_photo, "get", 200, 180) == (30, 60, 90), "拖拽框内保持原亮度")
check(a.root.tk.call(a._drag_photo, "get", 20, 20) != (30, 60, 90), "拖拽框外保持暗化")
check(a.canvas.coords(a._drag_overlay_items[0]) == [100.0, 100.0, 300.0, 250.0], "矢量框坐标跟随鼠标")
a.on_release(Ev(300, 250))
check(a._drag_active is False and a.canvas.itemcget(a._drag_overlay_items[0], "state") == "hidden",
      "释放后隐藏矢量预览")
check(a.sel == (100, 100, 300, 250), "释放后选区正确")
a.destroy()

# 10. 全部标注方式拖拽期轻量预览：不触发全屏 render，矢量预览跟随鼠标 ------
for mode in ("rect", "ellipse", "arrow", "mosaic"):
    a = make_app()
    drag(a, (50, 40), (350, 300))
    a.set_mode(mode)
    renders = []
    orig_render = a.render
    a.render = lambda *args, **kwargs: renders.append(1) or orig_render(*args, **kwargs)
    a.on_press(Ev(120, 100))
    a.on_drag(Ev(200, 160))
    a._last_ann_preview_ts = 0.0  # 跳过马赛克 16ms 节流窗口，验证最新坐标
    a.on_drag(Ev(280, 220))
    check(a._ann_preview_active is True, f"{mode} 拖拽期间启用轻量预览")
    check(len(renders) == 0, f"{mode} 拖拽期间不重建全屏画面")
    if mode == "mosaic":
        check(a.canvas.itemcget(a._ann_overlay_items["mosaic_img"], "state") == "normal",
              "mosaic 拖拽预览显示局部马赛克")
        check(a.canvas.coords(a._ann_overlay_items["mosaic_rect"]) == [120.0, 100.0, 280.0, 220.0],
              "mosaic 预览框跟随鼠标")
    else:
        check(a.canvas.coords(a._ann_overlay_items[mode]) == [120.0, 100.0, 280.0, 220.0],
              f"{mode} 矢量预览坐标跟随鼠标")
    a.on_release(Ev(280, 220))
    check(len(a.anns) == 1 and a.anns[0]["type"] == mode, f"{mode} 释放后写入最终标注")
    check(a._ann_preview_active is False, f"{mode} 释放后结束预览")
    a.destroy()

# 11. 自动粘贴到 DSH 输入框 ---------------------------------------------------
orig_paste = mod.paste_image_to_dsh
orig_find = mod.find_dsh_window

paste_calls = []
destroyed_before_paste = []
mod.paste_image_to_dsh = lambda: paste_calls.append(destroyed_before_paste[:]) or True

a = mod.ShotApp(preload=Image.new("RGB", (640, 480), (30, 60, 90)), auto_paste_to_dsh=True)
drag(a, (100, 80), (420, 320))
_orig_destroy = a.destroy


def _mark_destroy():
    destroyed_before_paste.append(True)
    _orig_destroy()


a.destroy = _mark_destroy
a.on_confirm()
check(len(paste_calls) == 1, "开启自动粘贴时确认后调用粘贴")
check(paste_calls == [[True]], "先关闭截图蒙层再粘贴到 DSH")
check(a.result.get("pastedToDsh") is True, "确认结果包含 pastedToDsh")
a.destroy()

paste_calls.clear()
a = mod.ShotApp(preload=Image.new("RGB", (640, 480), (30, 60, 90)))
drag(a, (100, 80), (420, 320))
a.on_confirm()
check(len(paste_calls) == 0, "默认关闭自动粘贴时不调用粘贴")
check(a.result.get("pastedToDsh") is False, "未粘贴时 pastedToDsh 为 False")
a.destroy()

paste_calls.clear()
a = mod.ShotApp(preload=Image.new("RGB", (640, 480), (30, 60, 90)))
drag(a, (100, 80), (420, 320))
a.on_confirm(paste_to_dsh=True)
check(len(paste_calls) == 1, "工具栏手动粘贴按钮独立于自动粘贴开关")
check(a.result.get("pastedToDsh") is True, "手动粘贴结果包含 pastedToDsh")
a.destroy()

mod.paste_image_to_dsh = orig_paste

# 无 DSH 窗口时安全降级，不发送任何按键
mod.find_dsh_window = lambda: 0
check(mod.paste_image_to_dsh() is False, "找不到 DSH 窗口时粘贴返回 False")
mod.find_dsh_window = orig_find

# 找到 DSH 窗口时聚焦并发送 Ctrl+V
key_events = []
focus_hwnd = [4321]
u32 = mod._user32
orig_fg = u32.GetForegroundWindow
orig_set_fg = u32.SetForegroundWindow
orig_top = u32.BringWindowToTop
orig_attach = u32.AttachThreadInput
orig_key = u32.keybd_event
try:
    mod.find_dsh_window = lambda: 4321
    u32.GetForegroundWindow = lambda: focus_hwnd[0]
    u32.SetForegroundWindow = lambda hwnd: True
    u32.BringWindowToTop = lambda hwnd: True
    u32.AttachThreadInput = lambda a, b, c: False
    u32.keybd_event = lambda vk, scan, flags, extra: key_events.append((vk, flags))
    check(mod.paste_image_to_dsh() is True, "聚焦 DSH 窗口后粘贴返回 True")
    check(key_events == [(0x11, 0), (ord('V'), 0), (ord('V'), 2), (0x11, 2)],
          "按 Ctrl+V 顺序发送并释放按键")
    focus_hwnd[0] = 9999
    key_events.clear()
    check(mod.paste_image_to_dsh() is False, "无法聚焦 DSH 窗口时不发送按键")
    check(key_events == [], "聚焦失败时按键序列为空")
finally:
    mod.find_dsh_window = orig_find
    u32.GetForegroundWindow = orig_fg
    u32.SetForegroundWindow = orig_set_fg
    u32.BringWindowToTop = orig_top
    u32.AttachThreadInput = orig_attach
    u32.keybd_event = orig_key

d = mod.Daemon()
check(d.auto_paste_to_dsh is False, "守护进程自动粘贴默认关闭")
check(d.set_auto_paste(True) is True and d.auto_paste_to_dsh is True, "守护进程可通过 IPC 开启自动粘贴")
check(d.set_auto_paste(False) is False and d.auto_paste_to_dsh is False, "守护进程可通过 IPC 关闭自动粘贴")

orig_shot_app = mod.ShotApp


class FakeShotApp:
    def __init__(self, preload=None, auto_paste_to_dsh=False):
        self.preload = preload
        self.auto_paste_to_dsh = auto_paste_to_dsh

    def run(self):
        return {"ok": True, "autoPaste": self.auto_paste_to_dsh}


try:
    mod.ShotApp = FakeShotApp
    d.set_auto_paste(True)
    triggered = d.trigger()
    check(triggered == {"ok": True, "autoPaste": True},
          "守护进程触发截图时把当前自动粘贴开关传给截图窗口")
finally:
    mod.ShotApp = orig_shot_app

print("ALL PASSED (%d checks)" % checks)
