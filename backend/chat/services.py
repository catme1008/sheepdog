"""Orchestrates agent runs and broadcasts events over Channels."""

from __future__ import annotations

import logging
import threading
from typing import Any

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import close_old_connections

from agents.runners import run_agent_turn
from chat.models import AgentKind, AuditLog, ChatMessage, ChatSession, MessageRole
from desktop.controller import DesktopController, get_pause_state, set_desktop_enabled

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_running: dict[int, threading.Event] = {}
_approvals: dict[str, threading.Event] = {}
_approval_results: dict[str, bool] = {}


def _broadcast(session_id: int, event: dict[str, Any]) -> None:
    channel_layer = get_channel_layer()
    async_to_sync(channel_layer.group_send)(
        f"session_{session_id}",
        {"type": "session.event", "event": event},
    )


def stop_session_run(session_id: int) -> None:
    with _lock:
        stop_event = _running.get(session_id)
        if stop_event is not None:
            stop_event.set()
    set_desktop_enabled(False)


def respond_approval(session_id: int, approval_id: str, approved: bool) -> bool:
    key = f"{session_id}:{approval_id}"
    with _lock:
        event = _approvals.get(key)
        if event is None:
            return False
        _approval_results[key] = approved
        event.set()
    _broadcast(
        session_id,
        {
            "type": "approval_resolved",
            "approval_id": approval_id,
            "approved": approved,
        },
    )
    return True


def wait_for_approval(session_id: int, approval_id: str, timeout: float = 600.0) -> bool:
    key = f"{session_id}:{approval_id}"
    event = threading.Event()
    with _lock:
        _approvals[key] = event
    try:
        _broadcast(
            session_id,
            {
                "type": "approval_required",
                "approval_id": approval_id,
                "session_id": session_id,
            },
        )
        finished = event.wait(timeout=timeout)
        if not finished:
            return False
        with _lock:
            return bool(_approval_results.pop(key, False))
    finally:
        with _lock:
            _approvals.pop(key, None)
            _approval_results.pop(key, None)


def enqueue_user_message(session_id: int, message_id: int) -> None:
    stop_event = threading.Event()
    with _lock:
        existing = _running.get(session_id)
        if existing is not None and not existing.is_set():
            # One active turn per session; queue by rejecting concurrent starts.
            _broadcast(
                session_id,
                {
                    "type": "error",
                    "message": "当前会话仍有任务在运行，请稍候或点击停止。",
                },
            )
            return
        _running[session_id] = stop_event

    thread = threading.Thread(
        target=_run_turn_worker,
        args=(session_id, message_id, stop_event),
        daemon=True,
        name=f"sheepdog-session-{session_id}",
    )
    thread.start()


def _run_turn_worker(session_id: int, message_id: int, stop_event: threading.Event) -> None:
    close_old_connections()
    try:
        session = ChatSession.objects.select_related("owner").get(pk=session_id)
        user_message = ChatMessage.objects.get(pk=message_id, session_id=session_id)
        _broadcast(
            session_id,
            {
                "type": "run_started",
                "message_id": message_id,
                "agent_kind": session.agent_kind,
            },
        )

        def on_event(event: dict[str, Any]) -> None:
            if stop_event.is_set() or get_pause_state():
                return
            event_type = event.get("type")
            if event_type == "assistant_delta":
                _broadcast(
                    session_id,
                    {
                        "type": "assistant_delta",
                        "content": event.get("content", ""),
                    },
                )
            elif event_type == "status":
                _broadcast(
                    session_id,
                    {
                        "type": "status",
                        "message": event.get("message", ""),
                    },
                )
            elif event_type == "screenshot":
                _broadcast(
                    session_id,
                    {
                        "type": "screenshot",
                        "data_url": event.get("data_url", ""),
                    },
                )
            elif event_type == "desktop_action":
                AuditLog.objects.create(
                    user=session.owner,
                    session=session,
                    action="desktop_action",
                    detail=event.get("action") or {},
                )
                _broadcast(
                    session_id,
                    {
                        "type": "desktop_action",
                        "action": event.get("action") or {},
                    },
                )
            elif event_type == "approval_required":
                approval_id = str(event.get("approval_id") or "")
                prompt = event.get("prompt") or "Agent 请求批准操作"
                _broadcast(
                    session_id,
                    {
                        "type": "approval_required",
                        "approval_id": approval_id,
                        "prompt": prompt,
                        "session_id": session_id,
                    },
                )
                approved = wait_for_approval(session_id, approval_id)
                event["resolved"] = approved

        def should_stop() -> bool:
            return stop_event.is_set() or get_pause_state()

        if session.agent_kind == AgentKind.DESKTOP:
            controller = DesktopController(
                session=session,
                on_event=on_event,
                should_stop=should_stop,
            )
            result = controller.run_task(user_message.content)
        else:
            result = run_agent_turn(
                session=session,
                prompt=user_message.content,
                on_event=on_event,
                should_stop=should_stop,
                wait_for_approval=lambda approval_id, prompt: wait_for_approval(
                    session_id, approval_id
                ),
            )

        if stop_event.is_set():
            assistant = ChatMessage.objects.create(
                session=session,
                role=MessageRole.SYSTEM,
                content="任务已停止。",
                metadata={"stopped": True},
            )
            _broadcast(
                session_id,
                {
                    "type": "message",
                    "message": {
                        "id": assistant.id,
                        "role": assistant.role,
                        "content": assistant.content,
                        "metadata": assistant.metadata,
                        "created_at": assistant.created_at.isoformat(),
                    },
                },
            )
        else:
            content = result.get("content") or ""
            metadata = {
                "external_session_id": result.get("external_session_id") or "",
                "raw": result.get("raw") or {},
            }
            assistant = ChatMessage.objects.create(
                session=session,
                role=MessageRole.ASSISTANT,
                content=content,
                metadata=metadata,
            )
            external_id = result.get("external_session_id") or ""
            update_fields = ["updated_at"]
            if external_id and external_id != session.external_session_id:
                session.external_session_id = external_id
                update_fields.append("external_session_id")
            session.save(update_fields=update_fields)
            _broadcast(
                session_id,
                {
                    "type": "message",
                    "message": {
                        "id": assistant.id,
                        "role": assistant.role,
                        "content": assistant.content,
                        "metadata": assistant.metadata,
                        "created_at": assistant.created_at.isoformat(),
                    },
                },
            )

        _broadcast(session_id, {"type": "run_finished"})
    except Exception as exc:  # noqa: BLE001
        logger.exception("session %s turn failed", session_id)
        close_old_connections()
        try:
            session = ChatSession.objects.get(pk=session_id)
            err = ChatMessage.objects.create(
                session=session,
                role=MessageRole.SYSTEM,
                content=f"运行出错：{exc}",
                metadata={"error": str(exc)},
            )
            _broadcast(
                session_id,
                {
                    "type": "message",
                    "message": {
                        "id": err.id,
                        "role": err.role,
                        "content": err.content,
                        "metadata": err.metadata,
                        "created_at": err.created_at.isoformat(),
                    },
                },
            )
        except Exception:  # noqa: BLE001
            logger.exception("failed to persist error message")
        _broadcast(
            session_id,
            {"type": "error", "message": str(exc)},
        )
        _broadcast(session_id, {"type": "run_finished"})
    finally:
        with _lock:
            current = _running.get(session_id)
            if current is stop_event:
                _running.pop(session_id, None)
        close_old_connections()
