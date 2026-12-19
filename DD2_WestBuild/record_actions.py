"""录制工具：把自己的操作录成 build_western_festival 风格的宏函数。

用法：
    python record_actions.py                       # 自动命名为 build_recorded
    python record_actions.py build_element_forest  # 指定函数名

操作：
    F8   开始 / 结束录制（开始前请先切到DD2游戏窗口）
    F12  放弃本次录制并退出

说明：
    - 只监听按键与鼠标，不发送任何输入，不影响游戏
    - 只在DD2窗口为前台时记录，切到别的窗口期间的按键会被忽略
    - 键盘、左右键点击、鼠标移动轨迹都会记录
    - 鼠标移动默认读取 Raw Input 的真实设备位移（MOUSE_INPUT_MODE = "raw"），
      这样录到的距离和节奏与真人操作一致，也不会被游戏重置光标影响
    - 结束后在脚本同目录生成 recorded_<函数名>_<时间>.py
"""

import os
import sys
import time
import ctypes
from ctypes import wintypes
from datetime import datetime

import win32api
import win32con
import win32gui

GAME_TITLE = "Dungeon Defenders 2 [DX11]"
GAME_TITLE_PREFIX = "Dungeon Defenders 2"

POLL_INTERVAL_SECONDS = 0.008
MOUSE_CLICK_MAX_HOLD_SECONDS = 0.6

# 是否记录鼠标移动
RECORD_MOUSE_MOVE = True
# raw   = 读取Raw Input真实位移（推荐，3D游戏转视角准确）
# cursor = 读取光标坐标做差（光标被游戏锁定时会抖动，仅作备用）
MOUSE_INPUT_MODE = "raw"
# 位移合并间隔：仅 cursor 模式使用；raw 模式按设备原始事件逐个录制
MOUSE_MOVE_FLUSH_SECONDS = 0.02
# 输出的位移缩放：1.0 为原样，可按方向单独微调
MOUSE_OUTPUT_SCALE_X = 1.0
MOUSE_OUTPUT_SCALE_Y = 1.0   # 上下转动偏大时改成 0.95

OUTPUT_DIR = os.path.dirname(os.path.abspath(__file__))

VK_F8 = 0x77
VK_F12 = 0x7B
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02

HOTKEYS = {VK_F8, VK_F12}

WM_INPUT = 0x00FF
RIDEV_INPUTSINK = 0x00000100
RID_INPUT = 0x10000003
RIM_TYPEMOUSE = 0
MOUSE_MOVE_ABSOLUTE = 0x01
PM_REMOVE = 0x0001

RAW_MOUSE_CLASS_NAME = "DD2RawMouseRecorderWnd"

user32 = ctypes.windll.user32


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class RAWMOUSE_BUTTONS(ctypes.Structure):
    _fields_ = [
        ("usButtonFlags", wintypes.USHORT),
        ("usButtonData", wintypes.USHORT),
    ]


class RAWMOUSE_BUTTON_UNION(ctypes.Union):
    _fields_ = [
        ("ulButtons", wintypes.ULONG),
        ("buttons", RAWMOUSE_BUTTONS),
    ]


class RAWMOUSE(ctypes.Structure):
    _fields_ = [
        ("usFlags", wintypes.USHORT),
        ("button_union", RAWMOUSE_BUTTON_UNION),
        ("ulRawButtons", wintypes.ULONG),
        ("lLastX", wintypes.LONG),
        ("lLastY", wintypes.LONG),
        ("ulExtraInformation", wintypes.ULONG),
    ]


class RawMouseCapture:
    """用 Raw Input 读取真实鼠标位移（不受游戏重置光标影响）。"""

    def __init__(self):
        self.hwnd = None
        self.available = False
        self._create_window()
        self._register()

    def _create_window(self):
        try:
            message_map = {WM_INPUT: self._on_message}
            window_class = win32gui.WNDCLASS()
            window_class.hInstance = win32api.GetModuleHandle(None)
            window_class.lpszClassName = RAW_MOUSE_CLASS_NAME
            window_class.lpfnWndProc = message_map
            class_atom = win32gui.RegisterClass(window_class)
            self.hwnd = win32gui.CreateWindow(
                class_atom,
                RAW_MOUSE_CLASS_NAME,
                0,
                0,
                0,
                0,
                0,
                win32con.HWND_MESSAGE,
                0,
                window_class.hInstance,
                None,
            )
        except Exception as exc:
            print(f"[录制] 创建Raw Input窗口失败：{exc}")

    def _register(self):
        if not self.hwnd:
            return
        device = RAWINPUTDEVICE(1, 2, RIDEV_INPUTSINK, self.hwnd)
        result = user32.RegisterRawInputDevices(
            ctypes.byref(device),
            1,
            ctypes.sizeof(RAWINPUTDEVICE),
        )
        self.available = bool(result)
        if not result:
            print("[录制] Raw Input注册失败，将回退到光标坐标模式")

    def _on_message(self, hwnd, message, wparam, lparam):
        if message == WM_INPUT:
            self._read_raw_input(lparam)
        return 0

    def _read_raw_input(self, raw_handle):
        """读取一条WM_INPUT，返回设备原始位移 (dx, dy)。"""
        header_size = ctypes.sizeof(RAWINPUTHEADER)
        size = wintypes.UINT(0)
        user32.GetRawInputData(
            raw_handle,
            RID_INPUT,
            None,
            ctypes.byref(size),
            header_size,
        )
        if size.value < header_size + ctypes.sizeof(RAWMOUSE):
            return None
        buffer = ctypes.create_string_buffer(size.value)
        result = user32.GetRawInputData(
            raw_handle,
            RID_INPUT,
            buffer,
            ctypes.byref(size),
            header_size,
        )
        if result == 0xFFFFFFFF:
            return None
        header = RAWINPUTHEADER.from_buffer_copy(buffer.raw[:header_size])
        if header.dwType != RIM_TYPEMOUSE:
            return None
        mouse = RAWMOUSE.from_buffer_copy(
            buffer.raw[header_size:header_size + ctypes.sizeof(RAWMOUSE)]
        )
        if mouse.usFlags & MOUSE_MOVE_ABSOLUTE:
            return None
        return mouse.lLastX, mouse.lLastY

    def pump(self):
        """取出队列里的每一条原始位移，保持设备事件数量不变。"""
        packets = []
        if not self.hwnd:
            return packets
        message = wintypes.MSG()
        while user32.PeekMessageW(
            ctypes.byref(message), self.hwnd, 0, 0, PM_REMOVE
        ):
            if message.message == WM_INPUT:
                packet = self._read_raw_input(message.lParam)
                if packet is not None:
                    packets.append(packet)
        return packets


def _build_vk_names():
    """构造 虚拟键码 -> 主脚本 key_down() 支持的名字 的映射。"""
    names = {}

    for code in range(ord("A"), ord("Z") + 1):
        names[code] = chr(code)
    for code in range(ord("0"), ord("9") + 1):
        names[code] = chr(code)
    for index in range(1, 13):
        names[0x70 + index - 1] = f"F{index}"

    names.update(
        {
            0x20: "SPACE",
            0x0D: "ENTER",
            0x1B: "ESC",
            0x10: "SHIFT",
            0x11: "CTRL",
            0x12: "ALT",
            0x09: "TAB",
            0x14: "CAPSLOCK",
        }
    )
    return names


VK_NAMES = _build_vk_names()


def is_key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def is_game_foreground():
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return False
    title = win32gui.GetWindowText(hwnd)
    return title == GAME_TITLE or title.startswith(GAME_TITLE_PREFIX)


def to_milliseconds(seconds):
    return max(0, int(round(seconds * 1000)))


def sleep_line(gap_seconds):
    """生成等待上一动作到本动作间隔的代码行（间隔太小时省略）。"""
    milliseconds = to_milliseconds(gap_seconds)
    if milliseconds <= 0:
        return ""
    return f"time.sleep({milliseconds} / 1000.0)\n    "


def click_expression(button):
    if button == "right":
        return 'pyautogui.click(button="right", _pause=False)'
    return "pyautogui.click(_pause=False)"


def flush_moves(events, state, now, start_time):
    """把累积的鼠标位移合成一条相对移动事件。"""
    if state["since"] is None:
        return
    if state["dx"] or state["dy"]:
        events.append((now - start_time, "move", (state["dx"], state["dy"])))
    state["dx"] = 0
    state["dy"] = 0
    state["since"] = None


def build_code(events, func_name, duration_seconds):
    """把事件序列转成与 build_western_festival 相同风格的函数。"""
    lines = []
    previous_time = 0.0
    index = 0

    while index < len(events):
        current_time, kind, name = events[index]
        gap = current_time - previous_time

        if kind == "down":
            release = None
            if index + 1 < len(events):
                next_event = events[index + 1]
                if next_event[1] == "up" and next_event[2] == name:
                    release = next_event
            if release is not None:
                hold = release[0] - current_time
                lines.append(
                    sleep_line(gap)
                    + f'key_down("{name}"); '
                    f"time.sleep({to_milliseconds(hold)} / 1000.0); "
                    f'key_up("{name}")'
                )
                previous_time = release[0]
                index += 2
                continue
            lines.append(sleep_line(gap) + f'key_down("{name}")')
            previous_time = current_time
            index += 1
            continue

        if kind == "up":
            lines.append(sleep_line(gap) + f'key_up("{name}")')
            previous_time = current_time
            index += 1
            continue

        if kind == "mouse_down":
            release = None
            if index + 1 < len(events):
                next_event = events[index + 1]
                if next_event[1] == "mouse_up" and next_event[2] == name:
                    if next_event[0] - current_time <= MOUSE_CLICK_MAX_HOLD_SECONDS:
                        release = next_event
            if release is not None:
                lines.append(sleep_line(gap) + click_expression(name))
                previous_time = release[0]
                index += 2
                continue
            lines.append(
                sleep_line(gap)
                + f'pyautogui.mouseDown(button="{name}", _pause=False)'
            )
            previous_time = current_time
            index += 1
            continue

        if kind == "mouse_up":
            lines.append(
                sleep_line(gap)
                + f'pyautogui.mouseUp(button="{name}", _pause=False)'
            )
            previous_time = current_time
            index += 1
            continue

        if kind == "move":
            delta_x, delta_y = name
            if MOUSE_OUTPUT_SCALE_X != 1.0:
                delta_x = int(round(delta_x * MOUSE_OUTPUT_SCALE_X))
            if MOUSE_OUTPUT_SCALE_Y != 1.0:
                delta_y = int(round(delta_y * MOUSE_OUTPUT_SCALE_Y))
            if delta_x or delta_y:
                lines.append(
                    sleep_line(gap)
                    + f"move_mouse_relative({delta_x}, {delta_y})"
                )
            previous_time = current_time
            index += 1
            continue

        index += 1

    header = [
        f'def {func_name}():',
        f'    """录制生成：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}，'
        f"时长 {duration_seconds:.1f} 秒，共 {len(events)} 个动作。"
        f'"""',
        '    print("🚜 开始建造（录制动作）...")',
        "",
    ]
    body = [f"    {line}" for line in lines]
    if not body:
        body = ["    pass"]
    return "\n".join(header + body) + "\n"


def write_output(func_name, code, duration_seconds):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_name = f"recorded_{func_name}_{timestamp}.py"
    file_path = os.path.join(OUTPUT_DIR, file_name)
    note = (
        "# 由 record_actions.py 生成\n"
        f"# 时长 {duration_seconds:.1f} 秒\n"
        "# 用法：把下面的函数整体复制到 dd2_west_build.py 的元素模式区域，\n"
        "#       然后在 MAP_PROFILES[\"element\"] 里把 build 指向它。\n"
        "# 依赖 dd2_west_build.py 中的 move_mouse_relative()。\n\n"
    )
    with open(file_path, "w", encoding="utf-8") as handle:
        handle.write(note + code)
    return file_path


def sanitize_name(raw_name):
    cleaned = "".join(
        char if char.isalnum() or char == "_" else "_" for char in raw_name
    )
    if not cleaned:
        cleaned = "build_recorded"
    if cleaned[0].isdigit():
        cleaned = f"build_{cleaned}"
    return cleaned


def main():
    func_name = sanitize_name(sys.argv[1] if len(sys.argv) > 1 else "build_recorded")

    print("=" * 60)
    print("  DD2 动作录制工具")
    print("=" * 60)
    print(f"- 输出函数名：{func_name}")
    print(f"- 鼠标移动模式：{MOUSE_INPUT_MODE}")
    print("- 先切到 DD2 游戏窗口，按 F8 开始录制")
    print("- 再按 F8 结束并保存，F12 放弃本次录制")
    print("- 只在 DD2 为前台窗口时记录")

    raw_capture = None
    if RECORD_MOUSE_MOVE and MOUSE_INPUT_MODE == "raw":
        raw_capture = RawMouseCapture()
        if not raw_capture.available:
            raw_capture = None
    print(
        f"- 鼠标位移来源：{'Raw Input' if raw_capture else '光标坐标'}"
    )

    pressed = {}
    recording = False
    start_time = 0.0
    events = []
    move_state = {"dx": 0, "dy": 0, "since": None}
    cursor_prev = None

    while True:
        now = time.monotonic()
        game_focused = is_game_foreground()

        for vk, name in VK_NAMES.items():
            down = is_key_down(vk)
            was_down = pressed.get(vk, False)
            pressed[vk] = down
            if down and not was_down:
                if vk == VK_F8:
                    if not recording:
                        recording = True
                        start_time = now
                        events = []
                        move_state = {"dx": 0, "dy": 0, "since": None}
                        cursor_prev = win32gui.GetCursorPos()
                        if raw_capture:
                            raw_capture.pump()
                        print("\n[录制] 已开始，请开始你的操作（F8 结束）")
                    else:
                        flush_moves(events, move_state, now, start_time)
                        recording = False
                        duration = now - start_time
                        code = build_code(events, func_name, duration)
                        saved_path = write_output(func_name, code, duration)
                        print(
                            f"\n[录制] 已结束，时长 {duration:.1f} 秒，"
                            f"动作 {len(events)} 个"
                        )
                        print(f"[录制] 已保存：{saved_path}")
                    continue
                if vk == VK_F12:
                    print("\n[录制] F12 放弃本次录制")
                    return
                if recording:
                    if game_focused:
                        flush_moves(events, move_state, now, start_time)
                        events.append((now - start_time, "down", name))
                    else:
                        print(f"[录制] 忽略按键 {name}（DD2 不在前台）")
            elif not down and was_down:
                if recording and game_focused and vk not in HOTKEYS:
                    flush_moves(events, move_state, now, start_time)
                    events.append((now - start_time, "up", name))

        for vk, button in ((VK_LBUTTON, "left"), (VK_RBUTTON, "right")):
            down = is_key_down(vk)
            was_down = pressed.get(vk, False)
            pressed[vk] = down
            if down and not was_down and recording and game_focused:
                flush_moves(events, move_state, now, start_time)
                events.append((now - start_time, "mouse_down", button))
            elif not down and was_down and recording and game_focused:
                flush_moves(events, move_state, now, start_time)
                events.append((now - start_time, "mouse_up", button))

        if recording and game_focused and RECORD_MOUSE_MOVE:
            if raw_capture is not None:
                for delta_x, delta_y in raw_capture.pump():
                    if delta_x or delta_y:
                        events.append(
                            (now - start_time, "move", (delta_x, delta_y))
                        )
            else:
                cursor_x, cursor_y = win32gui.GetCursorPos()
                if cursor_prev is None:
                    delta_x, delta_y = 0, 0
                else:
                    delta_x = cursor_x - cursor_prev[0]
                    delta_y = cursor_y - cursor_prev[1]
                cursor_prev = (cursor_x, cursor_y)

                if delta_x or delta_y:
                    move_state["dx"] += delta_x
                    move_state["dy"] += delta_y
                    if move_state["since"] is None:
                        move_state["since"] = now
                if (
                    move_state["since"] is not None
                    and now - move_state["since"] >= MOUSE_MOVE_FLUSH_SECONDS
                ):
                    flush_moves(events, move_state, now, start_time)
        else:
            cursor_prev = None

        time.sleep(POLL_INTERVAL_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[录制] 已中止")
