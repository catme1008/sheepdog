"""CLI runners for Codex, Claude Code, and Antigravity."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from django.conf import settings

from chat.models import AgentKind, ChatSession

logger = logging.getLogger(__name__)

OnEvent = Callable[[dict[str, Any]], None]
ShouldStop = Callable[[], bool]
WaitApproval = Callable[[str, str], bool]


def which(cmd: str) -> str | None:
    return shutil.which(cmd)


def run_agent_turn(
    *,
    session: ChatSession,
    prompt: str,
    on_event: OnEvent,
    should_stop: ShouldStop,
    wait_for_approval: WaitApproval,
) -> dict[str, Any]:
    kind = session.agent_kind
    if kind == AgentKind.CODEX:
        return _run_codex(session, prompt, on_event, should_stop, wait_for_approval)
    if kind == AgentKind.CLAUDE:
        return _run_claude(session, prompt, on_event, should_stop, wait_for_approval)
    if kind == AgentKind.ANTIGRAVITY:
        return _run_antigravity(session, prompt, on_event, should_stop, wait_for_approval)
    raise ValueError(f"不支持的 agent: {kind}")


def _cwd(session: ChatSession) -> str:
    cwd = (session.working_directory or "").strip()
    if cwd and Path(cwd).is_dir():
        return cwd
    return str(Path.home())


def _run_subprocess_lines(
    cmd: list[str],
    *,
    cwd: str,
    on_line: Callable[[str], None],
    should_stop: ShouldStop,
    idle_timeout: float | None = None,
) -> tuple[int, str]:
    idle_timeout = idle_timeout or float(settings.AGENT_IDLE_TIMEOUT_SECONDS)
    env = os.environ.copy()
    # Keep CLI non-interactive where possible.
    env.setdefault("CI", "1")
    env.setdefault("TERM", "dumb")

    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
    )
    assert proc.stdout is not None
    collected: list[str] = []
    last_output = time.monotonic()

    def reader() -> None:
        nonlocal last_output
        for line in proc.stdout:
            last_output = time.monotonic()
            collected.append(line)
            on_line(line.rstrip("\n"))

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()

    while thread.is_alive():
        if should_stop():
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            break
        if time.monotonic() - last_output > idle_timeout:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            raise TimeoutError(f"Agent 空闲超时（{int(idle_timeout)}s），已终止进程。")
        time.sleep(0.1)

    thread.join(timeout=2)
    code = proc.poll()
    if code is None:
        proc.kill()
        code = proc.wait()
    return code or 0, "".join(collected)


def _run_codex(
    session: ChatSession,
    prompt: str,
    on_event: OnEvent,
    should_stop: ShouldStop,
    wait_for_approval: WaitApproval,
) -> dict[str, Any]:
    binary = which("codex")
    if not binary:
        raise RuntimeError("未找到 codex 命令。请先安装 OpenAI Codex CLI。")

    cwd = _cwd(session)
    if session.external_session_id:
        cmd = [
            binary,
            "exec",
            "--json",
            "resume",
            session.external_session_id,
            prompt,
        ]
    else:
        cmd = [binary, "exec", "--json", prompt]

    on_event({"type": "status", "message": "正在调用 Codex…"})
    external_id = session.external_session_id
    final_text_parts: list[str] = []
    raw_events: list[dict[str, Any]] = []

    def on_line(line: str) -> None:
        nonlocal external_id
        if not line.strip():
            return
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            on_event({"type": "assistant_delta", "content": line + "\n"})
            final_text_parts.append(line)
            return

        raw_events.append(payload)
        event_type = str(payload.get("type") or payload.get("event") or "")
        if "session" in payload and isinstance(payload["session"], dict):
            sid = payload["session"].get("id") or payload["session"].get("session_id")
            if sid:
                external_id = str(sid)
        for key in ("session_id", "thread_id", "id"):
            if key in payload and payload[key]:
                if event_type.lower().endswith("session") or key == "session_id":
                    external_id = str(payload[key])

        text = (
            payload.get("text")
            or payload.get("message")
            or payload.get("content")
            or ""
        )
        if isinstance(text, list):
            text = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in text
            )
        if event_type in {"item.completed", "agent_message", "message"} and text:
            on_event({"type": "assistant_delta", "content": str(text)})
            final_text_parts.append(str(text))
        elif text and event_type.endswith("delta"):
            on_event({"type": "assistant_delta", "content": str(text)})
            final_text_parts.append(str(text))

        if "approval" in event_type.lower() or payload.get("needs_approval"):
            approval_id = str(payload.get("id") or uuid.uuid4())
            approved = wait_for_approval(
                approval_id,
                str(payload.get("prompt") or payload.get("reason") or "Codex 请求批准"),
            )
            if not approved:
                raise RuntimeError("用户拒绝了 Codex 的批准请求。")

    code, output = _run_subprocess_lines(cmd, cwd=cwd, on_line=on_line, should_stop=should_stop)
    if not final_text_parts:
        # Non-JSON final message often printed last.
        final_text_parts.append(output.strip())
    if code != 0 and not should_stop():
        raise RuntimeError(f"Codex 退出码 {code}: {output[-2000:]}")
    return {
        "content": "\n".join(final_text_parts).strip() or output.strip(),
        "external_session_id": external_id,
        "raw": {"events": raw_events[-50:], "exit_code": code},
    }


def _run_claude(
    session: ChatSession,
    prompt: str,
    on_event: OnEvent,
    should_stop: ShouldStop,
    wait_for_approval: WaitApproval,
) -> dict[str, Any]:
    binary = which("claude")
    if not binary:
        raise RuntimeError("未找到 claude 命令。请先安装 Claude Code CLI。")

    cwd = _cwd(session)
    cmd = [
        binary,
        "--print",
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    if session.external_session_id:
        cmd.extend(["--resume", session.external_session_id])
    cmd.extend(["--", prompt])

    on_event({"type": "status", "message": "正在调用 Claude Code…"})
    external_id = session.external_session_id
    final_text_parts: list[str] = []
    raw_events: list[dict[str, Any]] = []

    def on_line(line: str) -> None:
        nonlocal external_id
        if not line.strip():
            return
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            on_event({"type": "assistant_delta", "content": line + "\n"})
            final_text_parts.append(line)
            return

        raw_events.append(payload)
        if payload.get("session_id"):
            external_id = str(payload["session_id"])

        msg_type = payload.get("type")
        if msg_type == "assistant":
            message = payload.get("message") or {}
            content = message.get("content") or []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    text = block.get("text") or ""
                    if text:
                        on_event({"type": "assistant_delta", "content": text})
                        final_text_parts.append(text)
        elif msg_type == "result":
            result_text = payload.get("result")
            if result_text:
                on_event({"type": "assistant_delta", "content": str(result_text)})
                final_text_parts.append(str(result_text))
            if payload.get("session_id"):
                external_id = str(payload["session_id"])
        elif msg_type in {"user", "system"}:
            return

        if payload.get("permission_denials") or msg_type == "permission_request":
            approval_id = str(payload.get("uuid") or uuid.uuid4())
            approved = wait_for_approval(
                approval_id,
                "Claude Code 请求工具权限批准",
            )
            if not approved:
                raise RuntimeError("用户拒绝了 Claude Code 的批准请求。")

    code, output = _run_subprocess_lines(cmd, cwd=cwd, on_line=on_line, should_stop=should_stop)
    if not final_text_parts:
        final_text_parts.append(output.strip())
    if code != 0 and not should_stop():
        raise RuntimeError(f"Claude Code 退出码 {code}: {output[-2000:]}")
    return {
        "content": "\n".join(final_text_parts).strip() or output.strip(),
        "external_session_id": external_id,
        "raw": {"events": raw_events[-50:], "exit_code": code},
    }


def _run_antigravity(
    session: ChatSession,
    prompt: str,
    on_event: OnEvent,
    should_stop: ShouldStop,
    wait_for_approval: WaitApproval,
) -> dict[str, Any]:
    binary = which("agy")
    if not binary:
        # Fall back to desktop driver for GUI Antigravity.
        from desktop.controller import DesktopController

        on_event(
            {
                "type": "status",
                "message": "未找到 agy CLI，改用桌面驱动操作 Antigravity…",
            }
        )
        controller = DesktopController(
            session=session,
            on_event=on_event,
            should_stop=should_stop,
            target_app="Antigravity",
        )
        return controller.chat_with_gui_app(prompt)

    cwd = _cwd(session)
    cmd = [binary, "-p", prompt]
    on_event({"type": "status", "message": "正在调用 Antigravity CLI…"})
    chunks: list[str] = []

    def on_line(line: str) -> None:
        if line:
            on_event({"type": "assistant_delta", "content": line + "\n"})
            chunks.append(line)

    code, output = _run_subprocess_lines(cmd, cwd=cwd, on_line=on_line, should_stop=should_stop)
    if code != 0 and not should_stop():
        raise RuntimeError(f"Antigravity 退出码 {code}: {output[-2000:]}")
    return {
        "content": "\n".join(chunks).strip() or output.strip(),
        "external_session_id": session.external_session_id,
        "raw": {"exit_code": code},
    }
