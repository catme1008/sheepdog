"""Desktop task controller: GUI app chat + bounded general desktop loop."""

from __future__ import annotations

import base64
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from typing import Any

from django.conf import settings

from chat.models import ChatSession
from desktop.backends import get_backend
from desktop.permissions import ensure_ready_or_raise

logger = logging.getLogger(__name__)

OnEvent = Callable[[dict[str, Any]], None]
ShouldStop = Callable[[], bool]

_pause_lock = threading.Lock()
_paused = False
_desktop_globally_enabled = False


def get_pause_state() -> bool:
    with _pause_lock:
        return _paused or not _desktop_globally_enabled


def set_paused(value: bool) -> None:
    with _pause_lock:
        global _paused
        _paused = value


def set_desktop_enabled(value: bool) -> None:
    with _pause_lock:
        global _desktop_globally_enabled
        _desktop_globally_enabled = value
        if not value:
            global _paused
            _paused = True


def is_desktop_enabled() -> bool:
    with _pause_lock:
        return _desktop_globally_enabled and not _paused


class DesktopController:
    def __init__(
        self,
        *,
        session: ChatSession,
        on_event: OnEvent,
        should_stop: ShouldStop,
        target_app: str | None = None,
    ) -> None:
        self.session = session
        self.on_event = on_event
        self.should_stop = should_stop
        self.target_app = target_app
        self.backend = get_backend()

    def _guard(self) -> None:
        if not self.session.desktop_enabled and self.session.agent_kind != "antigravity":
            # Antigravity CLI fallback may use desktop briefly; still require session flag
            # for general desktop tasks.
            if self.session.agent_kind == "desktop":
                raise PermissionError("请先在网页上开启桌面操控。")
        if get_pause_state() and self.session.agent_kind == "desktop":
            raise PermissionError("桌面操控已暂停。请在网页或本机菜单栏恢复。")
        ensure_ready_or_raise()

    def _emit_screenshot(self) -> str:
        png = self.backend.screenshot_png()
        data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        self.on_event({"type": "screenshot", "data_url": data_url})
        return data_url

    def _emit_action(self, action: dict[str, Any]) -> None:
        self.on_event({"type": "desktop_action", "action": action})

    def chat_with_gui_app(self, prompt: str) -> dict[str, Any]:
        """Focus a GUI agent app, type the prompt, and return a best-effort reply."""
        self._guard()
        app_name = self.target_app or "Antigravity"
        self.on_event({"type": "status", "message": f"正在聚焦 {app_name}…"})
        focused = self.backend.focus_app(app_name)
        if not focused:
            raise RuntimeError(f"未找到应用：{app_name}")

        self._emit_screenshot()
        # Focus chat input with common shortcut, then type.
        try:
            self.backend.key("l", modifiers=["cmd"])
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.2)
        self.backend.type_text(prompt)
        self._emit_action({"type": "type", "app": app_name, "length": len(prompt)})
        self.backend.key("return")
        self._emit_action({"type": "key", "key": "return"})
        self.on_event({"type": "status", "message": "已发送到 GUI，等待界面更新…"})
        time.sleep(2.0)
        self._emit_screenshot()
        tree = self.backend.read_ui_tree(max_depth=3)
        reply = _extract_text_from_tree(tree) or (
            f"已将消息发送到 {app_name}。"
            "若无法从辅助功能树读取回复，请查看截图确认。"
        )
        return {
            "content": reply,
            "external_session_id": self.session.external_session_id,
            "raw": {"ui_tree": tree},
        }

    def run_task(self, instruction: str) -> dict[str, Any]:
        """Bounded observe-act loop for general desktop control."""
        if not self.session.desktop_enabled:
            raise PermissionError("请先在网页上开启桌面操控。")
        set_desktop_enabled(True)
        set_paused(False)
        self._guard()

        max_steps = settings.DESKTOP_MAX_STEPS
        history: list[dict[str, Any]] = []
        self.on_event({"type": "status", "message": f"开始桌面任务（最多 {max_steps} 步）…"})

        for step in range(1, max_steps + 1):
            if self.should_stop() or get_pause_state():
                break

            self.on_event({"type": "status", "message": f"第 {step}/{max_steps} 步：观察界面…"})
            self._emit_screenshot()
            ui_tree = self.backend.read_ui_tree(max_depth=3)
            action = self._plan_next_action(instruction, ui_tree, history, step, max_steps)
            history.append(action)
            self._emit_action({"step": step, **action})

            kind = (action.get("type") or "").lower()
            if kind in {"done", "finish", "stop"}:
                return {
                    "content": action.get("message")
                    or action.get("reason")
                    or "桌面任务完成。",
                    "external_session_id": self.session.external_session_id,
                    "raw": {"steps": history},
                }
            if kind == "click":
                self.backend.click(float(action["x"]), float(action["y"]), action.get("button") or "left")
            elif kind == "type":
                self.backend.type_text(str(action.get("text") or ""))
            elif kind == "key":
                self.backend.key(str(action.get("key") or "return"), action.get("modifiers"))
            elif kind == "scroll":
                self.backend.scroll(
                    float(action.get("x") or 0),
                    float(action.get("y") or 0),
                    int(action.get("dy") or -3),
                )
            elif kind == "focus":
                self.backend.focus_app(str(action.get("app") or ""))
            elif kind == "wait":
                time.sleep(float(action.get("seconds") or 1))
            else:
                history.append({"type": "error", "message": f"未知动作: {kind}"})
                break
            time.sleep(0.4)

        return {
            "content": "已达到步数上限或任务被停止。",
            "external_session_id": self.session.external_session_id,
            "raw": {"steps": history},
        }

    def _plan_next_action(
        self,
        instruction: str,
        ui_tree: dict[str, Any],
        history: list[dict[str, Any]],
        step: int,
        max_steps: int,
    ) -> dict[str, Any]:
        """Ask Claude CLI for the next JSON action; fall back to a safe wait."""
        planner_prompt = (
            "你是桌面操控规划器。根据用户指令和当前 UI 树，只输出一个 JSON 对象，不要 Markdown。\n"
            '动作格式之一:\n'
            '{"type":"click","x":123,"y":456,"reason":"..."}\n'
            '{"type":"type","text":"...","reason":"..."}\n'
            '{"type":"key","key":"return","modifiers":[],"reason":"..."}\n'
            '{"type":"scroll","x":10,"y":10,"dy":-3,"reason":"..."}\n'
            '{"type":"focus","app":"Antigravity","reason":"..."}\n'
            '{"type":"wait","seconds":1,"reason":"..."}\n'
            '{"type":"done","message":"完成说明"}\n'
            f"步数: {step}/{max_steps}\n"
            f"用户指令: {instruction}\n"
            f"历史动作: {json.dumps(history[-8:], ensure_ascii=False)}\n"
            f"UI树: {json.dumps(ui_tree, ensure_ascii=False)[:6000]}\n"
        )

        try:
            from agents.runners import which

            binary = which("claude")
            if not binary:
                raise RuntimeError("no claude")
            import subprocess

            proc = subprocess.run(
                [
                    binary,
                    "--print",
                    "--output-format",
                    "text",
                    "--",
                    planner_prompt,
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            text = (proc.stdout or "").strip()
            action = _extract_json_object(text)
            if action:
                return action
        except Exception as exc:  # noqa: BLE001
            logger.warning("planner failed: %s", exc)

        # Safe fallback: wait then finish with guidance.
        if step >= min(3, max_steps):
            return {
                "type": "done",
                "message": "无法规划下一步（需要本机已登录的 Claude Code CLI）。请查看截图后手动继续。",
            }
        return {"type": "wait", "seconds": 1, "reason": "planner unavailable"}


def _extract_json_object(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if not text:
        return None
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        return None
    return None


def _extract_text_from_tree(tree: dict[str, Any]) -> str:
    chunks: list[str] = []

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        value = str(node.get("value") or "").strip()
        title = str(node.get("title") or "").strip()
        role = str(node.get("role") or "")
        if value and len(value) > 2:
            chunks.append(value)
        elif title and role.lower() in {"statictext", "text", "axstatictext"}:
            chunks.append(title)
        for child in node.get("children") or []:
            walk(child)

    for window in tree.get("windows") or []:
        walk(window)
    # Prefer longer late chunks as "reply"
    chunks = [c for c in chunks if c]
    if not chunks:
        return ""
    chunks.sort(key=len, reverse=True)
    return chunks[0][:4000]
