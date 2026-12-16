"""macOS desktop backend via Quartz + Accessibility."""

from __future__ import annotations

import time
from typing import Any

from .base import UINode


class MacBackend:
    def screenshot_png(self) -> bytes:
        from Quartz import (
            CGWindowListCreateImage,
            CGRectInfinite,
            kCGWindowListOptionOnScreenOnly,
            kCGNullWindowID,
            CGImageDestinationCreateWithData,
            CGImageDestinationAddImage,
            CGImageDestinationFinalize,
        )
        from Foundation import NSMutableData

        image = CGWindowListCreateImage(
            CGRectInfinite,
            kCGWindowListOptionOnScreenOnly,
            kCGNullWindowID,
            0,
        )
        if image is None:
            raise RuntimeError("截图失败：请确认已授予屏幕录制权限。")

        data = NSMutableData.data()
        dest = CGImageDestinationCreateWithData(data, "public.png", 1, None)
        CGImageDestinationAddImage(dest, image, None)
        if not CGImageDestinationFinalize(dest):
            raise RuntimeError("截图编码失败。")
        return bytes(data)

    def click(self, x: float, y: float, button: str = "left") -> None:
        from Quartz import (
            CGEventCreateMouseEvent,
            CGEventPost,
            kCGHIDEventTap,
            kCGEventLeftMouseDown,
            kCGEventLeftMouseUp,
            kCGEventRightMouseDown,
            kCGEventRightMouseUp,
            kCGMouseButtonLeft,
            kCGMouseButtonRight,
        )

        if button == "right":
            down, up, btn = kCGEventRightMouseDown, kCGEventRightMouseUp, kCGMouseButtonRight
        else:
            down, up, btn = kCGEventLeftMouseDown, kCGEventLeftMouseUp, kCGMouseButtonLeft

        point = (float(x), float(y))
        event_down = CGEventCreateMouseEvent(None, down, point, btn)
        event_up = CGEventCreateMouseEvent(None, up, point, btn)
        CGEventPost(kCGHIDEventTap, event_down)
        time.sleep(0.02)
        CGEventPost(kCGHIDEventTap, event_up)

    def type_text(self, text: str) -> None:
        from Quartz import (
            CGEventCreateKeyboardEvent,
            CGEventKeyboardSetUnicodeString,
            CGEventPost,
            kCGHIDEventTap,
        )

        for char in text:
            event = CGEventCreateKeyboardEvent(None, 0, True)
            CGEventKeyboardSetUnicodeString(event, len(char), char)
            CGEventPost(kCGHIDEventTap, event)
            event_up = CGEventCreateKeyboardEvent(None, 0, False)
            CGEventKeyboardSetUnicodeString(event_up, len(char), char)
            CGEventPost(kCGHIDEventTap, event_up)
            time.sleep(0.005)

    def key(self, key: str, modifiers: list[str] | None = None) -> None:
        from Quartz import (
            CGEventCreateKeyboardEvent,
            CGEventSetFlags,
            CGEventPost,
            kCGHIDEventTap,
            kCGEventFlagMaskCommand,
            kCGEventFlagMaskShift,
            kCGEventFlagMaskAlternate,
            kCGEventFlagMaskControl,
        )

        keycodes = {
            "return": 36,
            "enter": 36,
            "tab": 48,
            "escape": 53,
            "delete": 51,
            "backspace": 51,
            "space": 49,
            "left": 123,
            "right": 124,
            "down": 125,
            "up": 126,
        }
        code = keycodes.get(key.lower())
        if code is None and len(key) == 1:
            # Best-effort via unicode typing.
            self.type_text(key)
            return
        if code is None:
            raise ValueError(f"未知按键: {key}")

        flags = 0
        for mod in modifiers or []:
            m = mod.lower()
            if m in {"cmd", "command", "meta"}:
                flags |= kCGEventFlagMaskCommand
            elif m == "shift":
                flags |= kCGEventFlagMaskShift
            elif m in {"alt", "option"}:
                flags |= kCGEventFlagMaskAlternate
            elif m in {"ctrl", "control"}:
                flags |= kCGEventFlagMaskControl

        down = CGEventCreateKeyboardEvent(None, code, True)
        up = CGEventCreateKeyboardEvent(None, code, False)
        if flags:
            CGEventSetFlags(down, flags)
            CGEventSetFlags(up, flags)
        CGEventPost(kCGHIDEventTap, down)
        CGEventPost(kCGHIDEventTap, up)

    def scroll(self, x: float, y: float, dy: int) -> None:
        from Quartz import (
            CGEventCreateScrollWheelEvent,
            CGEventPost,
            kCGHIDEventTap,
            kCGScrollEventUnitLine,
        )

        event = CGEventCreateScrollWheelEvent(None, kCGScrollEventUnitLine, 1, int(dy))
        CGEventPost(kCGHIDEventTap, event)

    def focus_app(self, app_name: str) -> bool:
        from AppKit import NSWorkspace

        workspace = NSWorkspace.sharedWorkspace()
        for app in workspace.runningApplications():
            name = app.localizedName() or ""
            if name.lower() == app_name.lower() or app_name.lower() in name.lower():
                app.activateWithOptions_(1 << 1)  # NSApplicationActivateIgnoringOtherApps
                time.sleep(0.3)
                return True
        # Try launching from /Applications
        path = f"/Applications/{app_name}.app"
        ok = workspace.launchApplication_(path)
        if ok:
            time.sleep(1.0)
        return bool(ok)

    def read_ui_tree(self, max_depth: int = 4) -> dict[str, Any]:
        from ApplicationServices import (
            AXUIElementCreateSystemWide,
            AXUIElementCopyAttributeValue,
            kAXFocusedApplicationAttribute,
            kAXWindowsAttribute,
            kAXTitleAttribute,
            kAXRoleAttribute,
            kAXValueAttribute,
            kAXChildrenAttribute,
            kAXPositionAttribute,
            kAXSizeAttribute,
        )

        system = AXUIElementCreateSystemWide()
        err, focused = AXUIElementCopyAttributeValue(
            system, kAXFocusedApplicationAttribute, None
        )
        if err or focused is None:
            return {"error": "无法读取焦点应用，请确认辅助功能已授权。"}

        def read_attr(element, attr):
            e, value = AXUIElementCopyAttributeValue(element, attr, None)
            if e:
                return None
            return value

        def point_value(value) -> tuple[float, float]:
            if value is None:
                return 0.0, 0.0
            try:
                # AXValue bridging often exposes as dict-like or has getValue_
                return float(value["x"]), float(value["y"])  # type: ignore[index]
            except Exception:  # noqa: BLE001
                try:
                    return float(value.x), float(value.y)  # type: ignore[attr-defined]
                except Exception:  # noqa: BLE001
                    return 0.0, 0.0

        def walk(element, depth: int) -> UINode:
            role = str(read_attr(element, kAXRoleAttribute) or "")
            title = str(read_attr(element, kAXTitleAttribute) or "")
            value = str(read_attr(element, kAXValueAttribute) or "")
            x, y = point_value(read_attr(element, kAXPositionAttribute))
            w, h = point_value(read_attr(element, kAXSizeAttribute))
            children_nodes: list[UINode] = []
            if depth < max_depth:
                children = read_attr(element, kAXChildrenAttribute) or []
                for child in list(children)[:40]:
                    try:
                        children_nodes.append(walk(child, depth + 1))
                    except Exception:  # noqa: BLE001
                        continue
            return UINode(
                role=role,
                title=title,
                value=value,
                x=x,
                y=y,
                width=w,
                height=h,
                children=children_nodes,
            )

        app_title = str(read_attr(focused, kAXTitleAttribute) or "")
        windows = read_attr(focused, kAXWindowsAttribute) or []
        window_trees = []
        for window in list(windows)[:5]:
            try:
                window_trees.append(walk(window, 0).to_dict(max_depth=max_depth))
            except Exception:  # noqa: BLE001
                continue
        return {"app": app_title, "windows": window_trees}
