"""测试录制动作：切换到 DD2 窗口后执行一个录制文件。

用法：
    python test_recorded_actions.py                          # 执行最新的 recorded_*.py
    python test_recorded_actions.py recorded_xxx.py          # 指定文件
    python test_recorded_actions.py recorded_xxx.py --repeat 3
    python test_recorded_actions.py recorded_xxx.py --delay 8

说明：
    - 会先把 DD2 窗口切到前台，倒计时结束才开始执行；倒计时内按 ESC 取消
    - 执行环境与主脚本一致（同一套 key_down / key_up / pyautogui）
    - 每次执行完都会释放所有按键，避免卡键
"""

import argparse
import ast
import glob
import os
import sys
import time

import pyautogui
import win32api
import win32con
import win32gui

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import dd2_west_build as west

GAME_CLASS = "LaunchUnrealUWindowsClient"
GAME_TITLE = "Dungeon Defenders 2 [DX11]"
GAME_TITLE_PREFIX = "Dungeon Defenders 2"
RECORDED_PATTERN = "recorded_*.py"


def find_game_window():
    """按 类名+标题 查找DD2窗口，找不到时按标题前缀兜底。"""
    hwnd = win32gui.FindWindow(GAME_CLASS, GAME_TITLE)
    if hwnd:
        return hwnd

    found = []

    def collect(window, _):
        if win32gui.GetClassName(window) != GAME_CLASS:
            return True
        if win32gui.GetWindowText(window).startswith(GAME_TITLE_PREFIX):
            found.append(window)
        return True

    win32gui.EnumWindows(collect, None)
    return found[0] if found else None


def focus_window(hwnd):
    """把游戏窗口切到前台。"""
    if win32gui.GetForegroundWindow() == hwnd:
        return True
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        time.sleep(0.5)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception as exc:
        print(f"[测试] 窗口置前失败：{exc}")
        return False
    time.sleep(0.6)
    return win32gui.GetForegroundWindow() == hwnd


def newest_recording():
    files = glob.glob(os.path.join(HERE, RECORDED_PATTERN))
    if not files:
        return None
    return max(files, key=os.path.getmtime)


def load_recording(path):
    """把录制文件加载成可执行函数，环境变量与主脚本一致。"""
    with open(path, "r", encoding="utf-8") as handle:
        source = handle.read()

    tree = ast.parse(source)
    function_names = [
        node.name for node in tree.body if isinstance(node, ast.FunctionDef)
    ]
    if not function_names:
        raise SystemExit(f"[测试] {path} 中没有找到函数")

    namespace = {
        "__name__": "recorded_actions",
        "time": time,
        "pyautogui": pyautogui,
        "key_down": west.key_down,
        "key_up": west.key_up,
        "move_mouse_relative": west.move_mouse_relative,
    }
    exec(compile(source, path, "exec"), namespace)
    name = function_names[0]
    return name, namespace[name]


def wait_countdown(seconds):
    """倒计时，期间按 ESC 可取消。"""
    print(f"[测试] {seconds:.0f} 秒后开始执行，倒计时内按 ESC 取消")
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if win32api.GetAsyncKeyState(win32con.VK_ESCAPE) & 0x8000:
            print("[测试] 已取消")
            return False
        remaining = deadline - time.monotonic()
        print(f"\r[测试] {max(0.0, remaining):.1f} 秒", end="", flush=True)
        time.sleep(0.1)
    print()
    return True


def main():
    parser = argparse.ArgumentParser(description="执行录制动作，检查录制质量")
    parser.add_argument(
        "file",
        nargs="?",
        help="录制文件路径，缺省使用最新的 recorded_*.py",
    )
    parser.add_argument("--repeat", type=int, default=1, help="重复执行次数")
    parser.add_argument(
        "--delay", type=float, default=1.0, help="开始前倒计时秒数"
    )
    args = parser.parse_args()

    path = args.file or newest_recording()
    if not path:
        print(f"[测试] 目录下没有 {RECORDED_PATTERN}，请先运行 record_actions.py")
        return
    if not os.path.isabs(path):
        path = os.path.join(HERE, path)
    if not os.path.exists(path):
        print(f"[测试] 文件不存在：{path}")
        return

    hwnd = find_game_window()
    if not hwnd:
        print("[测试] 未找到DD2窗口，请先启动游戏")
        return

    function_name, function = load_recording(path)
    print("=" * 60)
    print("  录制动作测试")
    print("=" * 60)
    print(f"- 文件：{os.path.basename(path)}")
    print(f"- 函数：{function_name}")
    if function.__doc__:
        print(f"- 信息：{function.__doc__}")
    print(f"- 游戏窗口：{hwnd}")

    if not focus_window(hwnd):
        print("[测试] 无法把游戏窗口切到前台")
        return

    if not wait_countdown(args.delay):
        return

    if not win32gui.GetForegroundWindow() == hwnd:
        print("[测试] 倒计时结束时DD2不在前台，已中止")
        return

    total_start = time.monotonic()
    try:
        for index in range(1, max(1, args.repeat) + 1):
            started = time.monotonic()
            function()
            print(
                f"[测试] 第 {index} 次执行完成，"
                f"用时 {time.monotonic() - started:.2f} 秒"
            )
    except KeyboardInterrupt:
        print("\n[测试] 收到 Ctrl+C，已中止")
    finally:
        west.release_all_inputs()
        print(f"[测试] 总用时 {time.monotonic() - total_start:.2f} 秒")


if __name__ == "__main__":
    main()
