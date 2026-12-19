"""后台向DD2定时发送按键：3 → 左键 → 0 → Y。

全部通过 PostMessage 发送到游戏窗口，不切前台。
左键点击前会把光标短暂移入游戏画面中心，点完立即还原。
用法：python dd2_background_press_zero.py
退出：F12
"""

import ctypes
import random
import time
from ctypes import wintypes

GAME_WINDOW_CLASS = "LaunchUnrealUWindowsClient"
GAME_WINDOW_TITLE = "Dungeon Defenders 2 [DX11]"

# 每 15-16 秒按一次 3
THREE_INTERVAL_MIN_SECONDS = 15.0
THREE_INTERVAL_MAX_SECONDS = 16.0
# 按完 3 后 2-3 秒点左键
CLICK_DELAY_MIN_SECONDS = 2.0
CLICK_DELAY_MAX_SECONDS = 3.0
# 左键后 1 秒按 0，0 后 1 秒按 Y
CLICK_TO_ZERO_SECONDS = 1.0
ZERO_TO_Y_SECONDS = 1.0

KEY_HOLD_SECONDS = 0.05
# 左键双击：每次按下后极短时间立刻抬起
MOUSE_CLICK_HOLD_SECONDS = 0.01
# 双击两次按下之间的间隔
MOUSE_DOUBLE_CLICK_GAP_SECONDS = 0.08
POLL_SECONDS = 0.05

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001
VK_0 = 0x30
VK_3 = 0x33
VK_Y = 0x59
VK_F12 = 0x7B
MAPVK_VK_TO_VSC = 0

user32 = ctypes.WinDLL("user32", use_last_error=True)
WNDENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL,
    wintypes.HWND,
    wintypes.LPARAM,
)

user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
user32.FindWindowW.restype = wintypes.HWND
user32.EnumWindows.argtypes = (WNDENUMPROC, wintypes.LPARAM)
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindow.argtypes = (wintypes.HWND,)
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = (
    wintypes.HWND,
    wintypes.LPWSTR,
    ctypes.c_int,
)
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = (
    wintypes.HWND,
    wintypes.LPWSTR,
    ctypes.c_int,
)
user32.GetWindowTextW.restype = ctypes.c_int
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.PostMessageW.argtypes = (
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
)
user32.PostMessageW.restype = wintypes.BOOL
user32.GetClientRect.argtypes = (
    wintypes.HWND,
    ctypes.POINTER(wintypes.RECT),
)
user32.GetClientRect.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short


def get_window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value


def get_window_class(hwnd):
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buffer, len(buffer))
    return buffer.value


def find_dd2_window():
    """按类名+标题精确查找，失败后按类名+标题前缀兜底。"""
    hwnd = user32.FindWindowW(GAME_WINDOW_CLASS, GAME_WINDOW_TITLE)
    if hwnd:
        return hwnd

    matches = []

    @WNDENUMPROC
    def enum_callback(current_hwnd, _):
        if not user32.IsWindowVisible(current_hwnd):
            return True
        if get_window_class(current_hwnd) != GAME_WINDOW_CLASS:
            return True
        if get_window_title(current_hwnd).startswith("Dungeon Defenders 2"):
            matches.append(current_hwnd)
            return False
        return True

    user32.EnumWindows(enum_callback, 0)
    return matches[0] if matches else None


def send_key_to_window(hwnd, virtual_key):
    """向目标窗口投递一次按键（后台，不抢焦点）。"""
    if not hwnd or not user32.IsWindow(hwnd):
        return False

    scan_code = user32.MapVirtualKeyW(virtual_key, MAPVK_VK_TO_VSC)
    key_down_lparam = 1 | (scan_code << 16)
    key_up_lparam = key_down_lparam | (1 << 30) | (1 << 31)

    ctypes.set_last_error(0)
    if not user32.PostMessageW(hwnd, WM_KEYDOWN, virtual_key, key_down_lparam):
        return False
    time.sleep(KEY_HOLD_SECONDS)
    if not user32.PostMessageW(hwnd, WM_KEYUP, virtual_key, key_up_lparam):
        return False
    return True


def send_left_click_to_window(hwnd):
    """在客户区中心投递一次左键双击，全程不移动真实光标。"""
    if not hwnd or not user32.IsWindow(hwnd):
        print("[后台按键] 左键失败：窗口句柄无效")
        return False

    client_rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
        print("[后台按键] 左键失败：读取客户区失败")
        return False
    width = client_rect.right - client_rect.left
    height = client_rect.bottom - client_rect.top
    if width <= 0 or height <= 0:
        print("[后台按键] 左键失败：客户区为0（窗口可能已最小化）")
        return False

    mouse_lparam = ((height // 2) << 16) | (width // 2)

    if not user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, mouse_lparam):
        print("[后台按键] 左键失败：鼠标移动消息投递失败")
        return False
    for click_index in range(2):
        if not user32.PostMessageW(
            hwnd, WM_LBUTTONDOWN, MK_LBUTTON, mouse_lparam
        ):
            print("[后台按键] 左键失败：按下消息投递失败")
            return False
        time.sleep(MOUSE_CLICK_HOLD_SECONDS)
        if not user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, mouse_lparam):
            print("[后台按键] 左键失败：抬起消息投递失败")
            return False
        if click_index == 0:
            time.sleep(MOUSE_DOUBLE_CLICK_GAP_SECONDS)
    return True


def is_f12_down():
    """F12 按下时返回 True。"""
    return bool(user32.GetAsyncKeyState(VK_F12) & 0x8000)


def sleep_with_hotkey(seconds):
    """等待指定秒数，期间持续检测 F12；F12 按下时返回 False。"""
    deadline = time.monotonic() + seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return True
        if is_f12_down():
            return False
        time.sleep(min(POLL_SECONDS, remaining))


def main():
    print("=" * 56)
    print("  DD2 后台定时按键")
    print(
        f"  每 {THREE_INTERVAL_MIN_SECONDS:g}-"
        f"{THREE_INTERVAL_MAX_SECONDS:g} 秒：3 → "
        f"{CLICK_DELAY_MIN_SECONDS:g}-"
        f"{CLICK_DELAY_MAX_SECONDS:g} 秒 → 左键 → "
        f"{CLICK_TO_ZERO_SECONDS:g} 秒 → 0 → "
        f"{ZERO_TO_Y_SECONDS:g} 秒 → Y"
    )
    print("  F12 停止")
    print("=" * 56)

    cycle = 0
    while True:
        if is_f12_down():
            break

        hwnd = find_dd2_window()
        if not hwnd:
            print("[后台按键] 未找到DD2窗口，1秒后重试")
            time.sleep(1.0)
            continue

        cycle += 1
        cycle_started = time.monotonic()

        if not send_key_to_window(hwnd, VK_3):
            print(f"[后台按键] 第{cycle}轮：数字3发送失败")
            time.sleep(1.0)
            continue

        click_delay = random.uniform(
            CLICK_DELAY_MIN_SECONDS,
            CLICK_DELAY_MAX_SECONDS,
        )
        if not sleep_with_hotkey(click_delay):
            break

        click_ok = send_left_click_to_window(hwnd)
        if not sleep_with_hotkey(CLICK_TO_ZERO_SECONDS):
            break

        zero_ok = send_key_to_window(hwnd, VK_0)
        if not sleep_with_hotkey(ZERO_TO_Y_SECONDS):
            break

        y_ok = send_key_to_window(hwnd, VK_Y)

        print(
            f"[后台按键] 第{cycle}轮：3 → {click_delay:.2f}秒 → "
            f"左键{'成功' if click_ok else '失败'} → "
            f"0{'成功' if zero_ok else '失败'} → "
            f"Y{'成功' if y_ok else '失败'}"
        )

        interval = random.uniform(
            THREE_INTERVAL_MIN_SECONDS,
            THREE_INTERVAL_MAX_SECONDS,
        )
        remaining = cycle_started + interval - time.monotonic()
        if remaining > 0 and not sleep_with_hotkey(remaining):
            break

    print("[后台按键] 已停止")


if __name__ == "__main__":
    main()
