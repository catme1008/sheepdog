"""Optional local pause control via macOS menu bar / Windows tray.

Starts a tiny daemon thread. Failures are non-fatal: web pause still works.
"""

from __future__ import annotations

import logging
import sys
import threading

from desktop import controller

logger = logging.getLogger(__name__)


def start_tray_if_possible() -> None:
    thread = threading.Thread(target=_run_tray, name="sheepdog-tray", daemon=True)
    thread.start()


def _run_tray() -> None:
    try:
        if sys.platform == "darwin":
            _run_mac_menu()
        elif sys.platform == "win32":
            _run_windows_tray()
    except Exception:  # noqa: BLE001
        logger.exception("tray failed to start")


def _run_mac_menu() -> None:
    # Lightweight status item using PyObjC; keeps menu bar visible while controlling.
    from AppKit import (
        NSApplication,
        NSMenu,
        NSMenuItem,
        NSStatusBar,
        NSVariableStatusItemLength,
    )
    from Foundation import NSObject
    import objc

    class TrayDelegate(NSObject):
        def togglePause_(self, _sender):
            currently = controller.get_pause_state()
            controller.set_paused(not currently)
            if currently:
                controller.set_desktop_enabled(True)
            self.refreshTitle()

        def refreshTitle(self):
            paused = controller.get_pause_state()
            self.status_item.setTitle_("SD‖" if paused else "SD▶")

    app = NSApplication.sharedApplication()
    delegate = TrayDelegate.alloc().init()
    status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(
        NSVariableStatusItemLength
    )
    delegate.status_item = status_item
    menu = NSMenu.alloc().init()
    item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
        "暂停/恢复桌面操控",
        "togglePause:",
        "",
    )
    item.setTarget_(delegate)
    menu.addItem_(item)
    status_item.setMenu_(menu)
    delegate.refreshTitle()
    # Do not call app.run() — Daphne owns the main loop. Title refresh is lazy on click.
    logger.info("macOS menu bar pause control ready")
    _ = app
    _ = objc


def _run_windows_tray() -> None:
    # Avoid hard dependency on pystray; log guidance instead if unavailable.
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        logger.info("Windows tray skipped (optional pystray not installed); use web pause.")
        return

    image = Image.new("RGB", (64, 64), color=(30, 30, 30))
    draw = ImageDraw.Draw(image)
    draw.rectangle((16, 16, 48, 48), fill=(80, 180, 120))

    def on_toggle(icon, _item):
        currently = controller.get_pause_state()
        controller.set_paused(not currently)
        if currently:
            controller.set_desktop_enabled(True)

    menu = pystray.Menu(pystray.MenuItem("暂停/恢复桌面操控", on_toggle))
    icon = pystray.Icon("SheepDog", image, "SheepDog", menu)
    icon.run_detached()
