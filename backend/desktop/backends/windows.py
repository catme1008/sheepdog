"""Windows desktop backend via UI Automation + SendInput."""

from __future__ import annotations

import ctypes
import io
import time
from typing import Any

from .base import UINode


class WindowsBackend:
    def screenshot_png(self) -> bytes:
        try:
            from PIL import ImageGrab
        except ImportError as exc:
            raise RuntimeError("需要 Pillow 才能截图") from exc
        image = ImageGrab.grab(all_screens=True)
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        return buf.getvalue()

    def click(self, x: float, y: float, button: str = "left") -> None:
        user32 = ctypes.windll.user32
        user32.SetCursorPos(int(x), int(y))
        if button == "right":
            down, up = 0x0008, 0x0010  # RIGHTDOWN / RIGHTUP
        else:
            down, up = 0x0002, 0x0004  # LEFTDOWN / LEFTUP
        user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(0.02)
        user32.mouse_event(up, 0, 0, 0, 0)

    def type_text(self, text: str) -> None:
        # Use Unicode keybd_event / SendInput for each character.
        for char in text:
            self._send_unicode(char)

    def _send_unicode(self, char: str) -> None:
        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.c_ushort),
                ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_uint),
                ("time", ctypes.c_uint),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        class INPUT(ctypes.Structure):
            class _I(ctypes.Union):
                _fields_ = [("ki", KEYBDINPUT)]

            _anonymous_ = ("i",)
            _fields_ = [("type", ctypes.c_uint), ("i", _I)]

        KEYEVENTF_UNICODE = 0x0004
        KEYEVENTF_KEYUP = 0x0002
        inputs = (INPUT * 2)()
        for i, flags in enumerate((KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)):
            inputs[i].type = 1  # INPUT_KEYBOARD
            inputs[i].ki = KEYBDINPUT(0, ord(char), flags, 0, None)
        ctypes.windll.user32.SendInput(2, ctypes.byref(inputs), ctypes.sizeof(INPUT))
        time.sleep(0.005)

    def key(self, key: str, modifiers: list[str] | None = None) -> None:
        vk_map = {
            "return": 0x0D,
            "enter": 0x0D,
            "tab": 0x09,
            "escape": 0x1B,
            "backspace": 0x08,
            "delete": 0x2E,
            "space": 0x20,
            "left": 0x25,
            "up": 0x26,
            "right": 0x27,
            "down": 0x28,
        }
        mod_vk = {
            "ctrl": 0x11,
            "control": 0x11,
            "shift": 0x10,
            "alt": 0x12,
            "cmd": 0x5B,
            "command": 0x5B,
            "meta": 0x5B,
            "win": 0x5B,
        }
        user32 = ctypes.windll.user32
        for mod in modifiers or []:
            code = mod_vk.get(mod.lower())
            if code:
                user32.keybd_event(code, 0, 0, 0)
        code = vk_map.get(key.lower())
        if code is None and len(key) == 1:
            self.type_text(key)
        elif code is not None:
            user32.keybd_event(code, 0, 0, 0)
            user32.keybd_event(code, 0, 2, 0)
        for mod in reversed(modifiers or []):
            code = mod_vk.get(mod.lower())
            if code:
                user32.keybd_event(code, 0, 2, 0)

    def scroll(self, x: float, y: float, dy: int) -> None:
        user32 = ctypes.windll.user32
        user32.SetCursorPos(int(x), int(y))
        # wheel delta: 120 per notch; invert so positive dy scrolls up content
        user32.mouse_event(0x0800, 0, 0, int(dy) * 120, 0)

    def focus_app(self, app_name: str) -> bool:
        user32 = ctypes.windll.user32
        found = ctypes.c_void_p()

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def enum_proc(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value or ""
            if app_name.lower() in title.lower():
                found.value = hwnd
                return False
            return True

        user32.EnumWindows(enum_proc, 0)
        if not found.value:
            return False
        user32.ShowWindow(found.value, 9)  # SW_RESTORE
        user32.SetForegroundWindow(found.value)
        time.sleep(0.3)
        return True

    def read_ui_tree(self, max_depth: int = 4) -> dict[str, Any]:
        """Best-effort UI tree using UI Automation if available."""
        try:
            import comtypes  # noqa: F401
            from comtypes.client import CreateObject
        except Exception:  # noqa: BLE001
            return self._fallback_foreground_info()

        try:
            # CUIAutomation CLSID
            uia = CreateObject(
                "{ff48dba4-60ef-4201-aa87-54103eef594e}",
                interface=None,
            )
            root = uia.GetRootElement()
            foreground = uia.GetFocusedElement()
            element = foreground or root

            def walk(el, depth: int) -> UINode:
                name = ""
                control_type = ""
                try:
                    name = str(el.CurrentName or "")
                    control_type = str(el.CurrentControlType)
                except Exception:  # noqa: BLE001
                    pass
                children_nodes: list[UINode] = []
                if depth < max_depth:
                    try:
                        walker = uia.ControlViewWalker
                        child = walker.GetFirstChildElement(el)
                        count = 0
                        while child is not None and count < 40:
                            children_nodes.append(walk(child, depth + 1))
                            child = walker.GetNextSiblingElement(child)
                            count += 1
                    except Exception:  # noqa: BLE001
                        pass
                return UINode(
                    role=control_type or "element",
                    title=name,
                    children=children_nodes,
                )

            tree = walk(element, 0).to_dict(max_depth=max_depth)
            return {"app": tree.get("title") or "", "windows": [tree]}
        except Exception as exc:  # noqa: BLE001
            data = self._fallback_foreground_info()
            data["error"] = str(exc)
            return data

    def _fallback_foreground_info(self) -> dict[str, Any]:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return {
            "app": buf.value,
            "windows": [
                {
                    "role": "window",
                    "title": buf.value,
                    "children": [],
                }
            ],
        }
