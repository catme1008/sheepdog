"""OS permission checks for desktop control. Never bypasses system prompts."""

from __future__ import annotations

import platform
import subprocess
import sys
from typing import Any


def get_permission_status() -> dict[str, Any]:
    system = platform.system()
    if system == "Darwin":
        return _mac_status()
    if system == "Windows":
        return _windows_status()
    return {
        "platform": system,
        "supported": False,
        "accessibility": {"ok": False, "label": "辅助功能", "detail": "当前系统不支持桌面驱动"},
        "screen": {"ok": False, "label": "屏幕捕获", "detail": "当前系统不支持"},
        "input": {"ok": False, "label": "键鼠输入", "detail": "当前系统不支持"},
        "elevation": {"needed": False, "detail": ""},
        "ready": False,
    }


def prompt_permission(kind: str) -> dict[str, Any]:
    system = platform.system()
    if system == "Darwin":
        return _mac_prompt(kind)
    if system == "Windows":
        return _windows_prompt(kind)
    return {"ok": False, "detail": "当前系统不支持权限引导"}


def _mac_status() -> dict[str, Any]:
    accessibility_ok = False
    screen_ok = False
    detail_ax = "需要在「系统设置 → 隐私与安全性 → 辅助功能」中允许本程序"
    detail_screen = "需要在「系统设置 → 隐私与安全性 → 屏幕录制」中允许本程序"

    try:
        from ApplicationServices import AXIsProcessTrusted

        accessibility_ok = bool(AXIsProcessTrusted())
        if accessibility_ok:
            detail_ax = "已授权"
    except Exception as exc:  # noqa: BLE001
        detail_ax = f"检测失败: {exc}"

    try:
        from Quartz import CGPreflightScreenCaptureAccess

        screen_ok = bool(CGPreflightScreenCaptureAccess())
        if screen_ok:
            detail_screen = "已授权"
    except Exception as exc:  # noqa: BLE001
        detail_screen = f"检测失败: {exc}"

    input_ok = accessibility_ok  # click/type need AX trust
    ready = accessibility_ok and screen_ok
    return {
        "platform": "darwin",
        "supported": True,
        "accessibility": {
            "ok": accessibility_ok,
            "label": "辅助功能",
            "detail": detail_ax,
        },
        "screen": {
            "ok": screen_ok,
            "label": "屏幕录制",
            "detail": detail_screen,
        },
        "input": {
            "ok": input_ok,
            "label": "键鼠输入",
            "detail": "依赖辅助功能授权" if input_ok else "需先授予辅助功能",
        },
        "elevation": {"needed": False, "detail": ""},
        "ready": ready,
    }


def _mac_prompt(kind: str) -> dict[str, Any]:
    kind = (kind or "").strip().lower()
    if kind in {"accessibility", "ax", "辅助功能"}:
        try:
            from ApplicationServices import AXIsProcessTrustedWithOptions
            from Foundation import NSDictionary

            options = NSDictionary.dictionaryWithDictionary_(
                {"AXTrustedCheckOptionPrompt": True}
            )
            trusted = bool(AXIsProcessTrustedWithOptions(options))
            _open_mac_settings(
                "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
            )
            return {
                "ok": True,
                "trusted": trusted,
                "detail": "已请求系统将本程序列入辅助功能列表，请在系统设置中打开开关。",
            }
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "detail": str(exc)}

    if kind in {"screen", "screen_capture", "屏幕录制"}:
        try:
            from Quartz import CGRequestScreenCaptureAccess

            CGRequestScreenCaptureAccess()
            _open_mac_settings(
                "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
            )
            return {
                "ok": True,
                "detail": "已触发屏幕录制授权弹窗，请在系统设置中确认。",
            }
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "detail": str(exc)}

    return {"ok": False, "detail": f"未知权限类型: {kind}"}


def _open_mac_settings(url: str) -> None:
    try:
        subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001
        pass


def _windows_status() -> dict[str, Any]:
    accessibility_ok = False
    elevation_needed = False
    detail = "未能读取前台窗口"
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if hwnd:
            accessibility_ok = True
            detail = "可读取前台窗口"
            # Heuristic: if we cannot query process id, treat as blocked.
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == 0:
                elevation_needed = True
                accessibility_ok = False
                detail = "可能被 UIPI 拦截，请以当前用户提升权限后重启 SheepDog"
    except Exception as exc:  # noqa: BLE001
        detail = f"检测失败: {exc}"

    return {
        "platform": "win32",
        "supported": True,
        "accessibility": {
            "ok": accessibility_ok,
            "label": "UI Automation",
            "detail": detail,
        },
        "screen": {
            "ok": True,
            "label": "屏幕捕获",
            "detail": "普通窗口截图通常不需要额外隐私开关",
        },
        "input": {
            "ok": accessibility_ok and not elevation_needed,
            "label": "键鼠输入",
            "detail": "SendInput（需交互式用户会话）",
        },
        "elevation": {
            "needed": elevation_needed,
            "detail": "若无法控制更高完整性级别窗口，请点击 UAC 以当前用户重启本程序",
        },
        "ready": accessibility_ok and not elevation_needed,
    }


def _windows_prompt(kind: str) -> dict[str, Any]:
    kind = (kind or "").strip().lower()
    if kind in {"elevation", "uac", "提升"}:
        return {
            "ok": True,
            "detail": "请右键以管理员身份重新运行本程序（当前用户会话），不要安装为 Windows 服务。",
        }
    return {
        "ok": True,
        "detail": "Windows 无单独的辅助功能开关；请确保 SheepDog 运行在已登录的交互桌面会话中。",
    }


def ensure_ready_or_raise() -> None:
    status = get_permission_status()
    if not status.get("ready"):
        raise PermissionError(
            "桌面操控权限未就绪。"
            f" platform={status.get('platform')}"
            f" accessibility={status.get('accessibility')}"
            f" screen={status.get('screen')}"
        )
