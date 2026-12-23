"""Windows System Tray icon and dynamic context menu for JARVIS."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6 import QtCore, QtGui, QtWidgets

if TYPE_CHECKING:
    from jarvis.gui.bridge import JarvisBridge

_STATE_COLORS: dict[str, str] = {
    "listening": "#00E5FF",
    "thinking_speaking": "#FFB300",
    "waking": "#26FFE6",
    "warm_standby": "#4FC3F7",
    "sleeping": "#607D8B",
    "offline_mode": "#BA68C8",
    "error": "#FF5252",
}


def build_orb_icon(state_name: str, *, vision_enabled: bool = False) -> QtGui.QIcon:
    """Paint a crisp vector Arc-Reactor emblem as a QIcon (zero external assets)."""
    size = 64
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)

    accent = QtGui.QColor(_STATE_COLORS.get(state_name, "#607D8B"))
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

    # Dark obsidian base disc
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(QtGui.QColor("#080C14"))
    painter.drawEllipse(3, 3, size - 6, size - 6)

    # Outer Arc-Reactor ring
    outer_pen = QtGui.QPen(accent, 4.0)
    painter.setPen(outer_pen)
    painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    painter.drawEllipse(7, 7, size - 14, size - 14)

    # Inner segmented ring
    inner_pen = QtGui.QPen(accent, 2.2)
    inner_pen.setDashPattern([4.0, 2.5])
    painter.setPen(inner_pen)
    painter.drawEllipse(16, 16, size - 32, size - 32)

    # Glowing core
    core = QtGui.QColor(accent)
    core.setAlpha(210)
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(core)
    painter.drawEllipse(24, 24, size - 48, size - 48)

    # Emerald indicator dot when screen vision is active
    if vision_enabled:
        painter.setPen(QtGui.QPen(QtGui.QColor("#080C14"), 2.0))
        painter.setBrush(QtGui.QColor("#00E676"))
        painter.drawEllipse(size - 19, 5, 14, 14)

    painter.end()
    return QtGui.QIcon(pixmap)


class TrayManager(QtCore.QObject):
    """Manages QSystemTrayIcon state coloring and quick HUD/lifecycle actions."""

    def __init__(self, bridge: JarvisBridge, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._tray: QtWidgets.QSystemTrayIcon | None = None
        self._menu: QtWidgets.QMenu | None = None

        if not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            return

        tray = QtWidgets.QSystemTrayIcon(
            build_orb_icon(bridge.stateName, vision_enabled=bridge.visionEnabled),
            self,
        )
        menu = QtWidgets.QMenu()

        self._act_toggle = menu.addAction(f"Toggle HUD ({bridge.hotkeyText})")
        self._act_toggle.triggered.connect(bridge.onGlobalHotkey)

        self._act_orb = menu.addAction("Collapse to Floating Orb")
        self._act_orb.triggered.connect(lambda: bridge.setExpanded(False))

        menu.addSeparator()

        self._act_sleep = menu.addAction("Wake / Sleep")
        self._act_sleep.triggered.connect(bridge.toggleSleepWake)

        self._act_mute = menu.addAction("Mute Mic")
        self._act_mute.triggered.connect(bridge.toggleMute)

        self._act_vision = menu.addAction("Screen Vision: OFF")
        self._act_vision.triggered.connect(bridge.toggleVision)

        self._act_incognito = menu.addAction("Incognito Mode: OFF")
        self._act_incognito.triggered.connect(bridge.toggleIncognito)

        self._act_offline = menu.addAction("Switch to Offline Mode")
        self._act_offline.triggered.connect(bridge.toggleOfflineMode)

        menu.addSeparator()

        self._act_quit = menu.addAction("Quit JARVIS")
        self._act_quit.triggered.connect(bridge.requestQuit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_activated)

        bridge.stateChanged.connect(self._sync_ui)
        bridge.mutedChanged.connect(self._sync_ui)
        bridge.visionChanged.connect(self._sync_ui)
        bridge.incognitoChanged.connect(self._sync_ui)
        bridge.expandedChanged.connect(self._sync_ui)

        self._tray = tray
        self._menu = menu
        self._sync_ui()
        tray.show()

    @property
    def active(self) -> bool:
        """Return True when the OS system tray icon was created."""
        return self._tray is not None

    def hide(self) -> None:
        """Hide system tray icon cleanly on exit."""
        if self._tray is not None:
            self._tray.hide()

    def _on_activated(self, reason: QtWidgets.QSystemTrayIcon.ActivationReason) -> None:
        if reason in {
            QtWidgets.QSystemTrayIcon.ActivationReason.Trigger,
            QtWidgets.QSystemTrayIcon.ActivationReason.DoubleClick,
        }:
            self._bridge.onGlobalHotkey()

    def _sync_ui(self) -> None:
        if self._tray is None:
            return
        b = self._bridge
        self._tray.setIcon(build_orb_icon(b.stateName, vision_enabled=b.visionEnabled))
        vis_txt = "ON" if b.visionEnabled else "OFF"
        incog_txt = "ON" if b.incognito else "OFF"
        self._tray.setToolTip(
            f"JARVIS [{b.stateLabel}] | Vision: {vis_txt} | Incognito: {incog_txt}"
        )
        self._act_toggle.setText(
            f"{'Collapse HUD' if b.expanded else 'Expand HUD'} ({b.hotkeyText})"
        )
        self._act_sleep.setText("Wake JARVIS" if b.stateName == "sleeping" else "Go to Sleep")
        self._act_mute.setText("Unmute Mic" if b.muted else "Mute Mic")
        self._act_vision.setText(f"Screen Vision: {vis_txt}")
        self._act_incognito.setText(f"Incognito Mode: {incog_txt}")
        self._act_offline.setText(
            "Switch to Online Mode" if b.isOffline else "Switch to Offline Mode"
        )
