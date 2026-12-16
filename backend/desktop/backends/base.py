"""Shared desktop backend interface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class UINode:
    role: str
    title: str
    value: str = ""
    x: float = 0
    y: float = 0
    width: float = 0
    height: float = 0
    children: list[UINode] | None = None

    def to_dict(self, depth: int = 0, max_depth: int = 4) -> dict[str, Any]:
        data: dict[str, Any] = {
            "role": self.role,
            "title": self.title,
            "value": self.value,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
        }
        if self.children and depth < max_depth:
            data["children"] = [
                child.to_dict(depth + 1, max_depth) for child in self.children[:40]
            ]
        return data


class DesktopBackend(Protocol):
    def screenshot_png(self) -> bytes: ...

    def click(self, x: float, y: float, button: str = "left") -> None: ...

    def type_text(self, text: str) -> None: ...

    def key(self, key: str, modifiers: list[str] | None = None) -> None: ...

    def scroll(self, x: float, y: float, dy: int) -> None: ...

    def focus_app(self, app_name: str) -> bool: ...

    def read_ui_tree(self, max_depth: int = 4) -> dict[str, Any]: ...
