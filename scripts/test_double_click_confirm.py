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

print("ALL PASSED (%d checks)" % checks)
