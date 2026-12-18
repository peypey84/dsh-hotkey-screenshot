import ctypes, ctypes.wintypes as wt
from PIL import ImageGrab
user32 = ctypes.windll.user32
user32.SetProcessDPIAware()
# find window of PID 3328
import subprocess
# enumerate top-level windows
EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
wins=[]
def cb(hwnd, lparam):
    if user32.IsWindowVisible(hwnd):
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length+1)
        user32.GetWindowTextW(hwnd, buf, length+1)
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        wins.append((hwnd, buf.value, (rect.left, rect.top, rect.right, rect.bottom)))
    return True
user32.EnumWindows(EnumWindowsProc(cb), 0)
for h, title, r in wins:
    if title.strip():
        print(h, repr(title), r)
