from __future__ import annotations

import sys

from .base import DesktopBackend


def get_backend() -> DesktopBackend:
    if sys.platform == "darwin":
        from .mac import MacBackend

        return MacBackend()
    if sys.platform == "win32":
        from .windows import WindowsBackend

        return WindowsBackend()
    raise RuntimeError(f"不支持的平台: {sys.platform}")
