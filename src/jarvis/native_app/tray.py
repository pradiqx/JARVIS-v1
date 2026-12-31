"""Calm everyday Windows System Tray icon & menu for the JARVIS Native Desktop App."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6 import QtCore, QtGui, QtWidgets

if TYPE_CHECKING:
    from jarvis.native_app.bridge import NativeBridge

_STATE_DOT_COLORS: dict[str, str] = {
    "listening": "#0D9488",
    "waking": "#2563EB",
    "thinking_speaking": "#0F766E",
    "warm_standby": "#64748B",
    "sleeping": "#94A3B8",
    "offline_mode": "#D97706",
    "error": "#DC2626",
}


def build_studio_tray_icon(
    state: str = "listening", *, vision_enabled: bool = False, size: int = 64
) -> QtGui.QIcon:
    """Render a crisp calm porcelain/teal app mark with status dot (non-sci-fi)."""
    dot_color = QtGui.QColor(_STATE_DOT_COLORS.get(str(state).lower(), "#64748B"))
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)

    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

    # Clean rounded paper tile with subtle slate border
    tile_rect = QtCore.QRectF(4, 4, size - 8, size - 8)
    painter.setPen(QtGui.QPen(QtGui.QColor("#D4D4D0"), 2.0))
    painter.setBrush(QtGui.QColor("#FAFAF8"))
    painter.drawRoundedRect(tile_rect, 14.0, 14.0)

    # Bold clean geometric 'J' monogram in ink charcoal
    font = QtGui.QFont("Segoe UI", int(size * 0.44))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QtGui.QColor("#18181B"))
    painter.drawText(tile_rect.adjusted(0, -1, 0, -1), QtCore.Qt.AlignmentFlag.AlignCenter, "J")

    # Small calm live-state dot in bottom-right corner
    dot_d = 16.0
    painter.setPen(QtGui.QPen(QtGui.QColor("#FAFAF8"), 2.5))
    painter.setBrush(dot_color)
    painter.drawEllipse(QtCore.QRectF(size - dot_d - 3, size - dot_d - 3, dot_d, dot_d))

    # Optional green screen-sharing indicator at top-right when Vision is active
    if vision_enabled:
        vis_d = 13.0
        painter.setPen(QtGui.QPen(QtGui.QColor("#FAFAF8"), 2.0))
        painter.setBrush(QtGui.QColor("#16A34A"))
        painter.drawEllipse(QtCore.QRectF(size - vis_d - 3, 3.0, vis_d, vis_d))

    painter.end()
    return QtGui.QIcon(pixmap)


class NativeTrayManager(QtCore.QObject):
    """Manages QSystemTrayIcon state badge and plain-language quick controls."""

    def __init__(self, bridge: NativeBridge, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._tray: QtWidgets.QSystemTrayIcon | None = None
        self._menu: QtWidgets.QMenu | None = None

        if not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            return

        tray = QtWidgets.QSystemTrayIcon(
            build_studio_tray_icon(bridge.stateName, vision_enabled=bridge.visionEnabled),
            self,
        )
        menu = QtWidgets.QMenu()

        self._act_toggle = menu.addAction(f"Show / Hide Control Panel ({bridge.hotkeyText})")
        self._act_toggle.triggered.connect(bridge.toggleWindowVisibility)

        self._act_orb = menu.addAction("Show Floating Mini-Orb")
        self._act_orb.triggered.connect(bridge.toggleMiniOrb)

        menu.addSeparator()

        self._act_sleep = menu.addAction("Wake / Pause")
        self._act_sleep.triggered.connect(bridge.toggleSleepWake)

        self._act_mute = menu.addAction("Mute Microphone")
        self._act_mute.triggered.connect(bridge.toggleMute)

        self._act_private = menu.addAction("Private Mode: OFF")
        self._act_private.triggered.connect(
            lambda: bridge.togglePrivateMode(not bridge.privateMode)
        )

        self._act_vision = menu.addAction("Screen Sharing: OFF")
        self._act_vision.triggered.connect(bridge.toggleVision)

        self._act_offline = menu.addAction("Use Offline AI Mode")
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
        bridge.windowVisibleChanged.connect(self._sync_ui)
        bridge.miniOrbChanged.connect(self._sync_ui)

        self._tray = tray
        self._menu = menu
        self._sync_ui()
        tray.show()

    @property
    def active(self) -> bool:
        """Return True when the OS system tray icon was created."""
        return self._tray is not None

    def hide(self) -> None:
        """Hide system tray icon cleanly on shutdown."""
        if self._tray is not None:
            self._tray.hide()

    def _on_activated(self, reason: QtWidgets.QSystemTrayIcon.ActivationReason) -> None:
        if reason in {
            QtWidgets.QSystemTrayIcon.ActivationReason.Trigger,
            QtWidgets.QSystemTrayIcon.ActivationReason.DoubleClick,
        }:
            self._bridge.toggleWindowVisibility()

    def _sync_ui(self) -> None:
        if self._tray is None:
            return
        b = self._bridge
        self._tray.setIcon(build_studio_tray_icon(b.stateName, vision_enabled=b.visionEnabled))
        vis_txt = "ON" if b.visionEnabled else "OFF"
        priv_txt = "ON" if b.privateMode else "OFF"
        self._tray.setToolTip(
            f"JARVIS ({b.stateLabel}) | Private: {priv_txt} | Screen Share: {vis_txt}"
        )
        self._act_toggle.setText(
            f"{'Hide Window' if b.windowVisible else 'Open Control Panel'} ({b.hotkeyText})"
        )
        self._act_orb.setText(
            "Hide Floating Mini-Orb" if b.miniOrbVisible else "Show Floating Mini-Orb"
        )
        self._act_sleep.setText(
            "Wake JARVIS" if b.stateName.lower() == "sleeping" else "Pause / Sleep"
        )
        self._act_mute.setText("Unmute Microphone" if b.muted else "Mute Microphone")
        self._act_private.setText(f"Private Mode: {priv_txt}")
        self._act_vision.setText(f"Screen Sharing: {vis_txt}")
        self._act_offline.setText("Switch to Cloud AI" if b.isOffline else "Use Offline AI Mode")
