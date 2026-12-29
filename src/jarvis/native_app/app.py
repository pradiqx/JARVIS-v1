"""Qt 6 desktop application shell running QML on main thread and SessionManager on daemon loop."""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6 import QtCore, QtQml, QtQuickControls2, QtWidgets

from jarvis.audio import AudioCapture, AudioPlayback
from jarvis.brain.gemini_live import GeminiLiveEngine
from jarvis.brain.session_manager import SessionManager
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.event_bus import EventBus
from jarvis.native_app.bridge import NativeBridge
from jarvis.native_app.hotkeys import GlobalHotkeyFilter
from jarvis.native_app.tray import NativeTrayManager, build_studio_tray_icon

if TYPE_CHECKING:
    from collections.abc import Sequence

logger = get_logger("jarvis.native_app.app")

SessionFactory = Callable[[JarvisSettings], tuple[SessionManager, EventBus]]


def resolve_native_qml_dir(qml_dir: Path | None = None) -> Path:
    """Resolve QML directory across source tree and PyInstaller frozen bundles."""
    if qml_dir is not None:
        return qml_dir
    local = Path(__file__).resolve().parent / "qml"
    if local.exists():
        return local
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(str(meipass)) / "jarvis" / "native_app" / "qml"
        if bundled.exists():
            return bundled
    return local


def ensure_qt_application(argv: Sequence[str] | None = None) -> QtWidgets.QApplication:
    """Return existing QApplication or create a properly configured Studio instance."""
    existing = QtWidgets.QApplication.instance()
    if isinstance(existing, QtWidgets.QApplication):
        return existing
    app = QtWidgets.QApplication(list(argv) if argv is not None else [sys.argv[0]])
    app.setApplicationName("JARVIS")
    app.setOrganizationName("JARVIS Studio")
    app.setApplicationDisplayName("JARVIS Control Panel")
    return app


def create_native_engine(
    bridge: NativeBridge,
    *,
    qml_dir: Path | None = None,
    warnings_sink: list[str] | None = None,
) -> tuple[QtQml.QQmlApplicationEngine, QtCore.QObject]:
    """Compile and load MainApp.qml using Qt 6 Basic style and NativeBridge context."""
    QtQuickControls2.QQuickStyle.setStyle("Basic")
    resolved_dir = resolve_native_qml_dir(qml_dir)
    main_qml = resolved_dir / "MainApp.qml"
    if not main_qml.exists():
        raise FileNotFoundError(f"Native QML entrypoint missing: {main_qml}")

    engine = QtQml.QQmlApplicationEngine()
    engine.addImportPath(str(resolved_dir))
    captured: list[str] = []

    def _on_warnings(warns: list[QtQml.QQmlError]) -> None:
        for err in warns:
            text = err.toString()
            captured.append(text)
            if warnings_sink is not None:
                warnings_sink.append(text)
            logger.warning("native_qml_warning", detail=text)

    engine.warnings.connect(_on_warnings)
    engine.rootContext().setContextProperty("jarvisBridge", bridge)
    engine.load(QtCore.QUrl.fromLocalFile(str(main_qml)))

    roots = engine.rootObjects()
    if not roots:
        detail = "; ".join(captured) or "Unknown QML load error."
        raise RuntimeError(f"Failed loading JARVIS Native Studio QML: {detail}")

    return engine, roots[0]


def _default_session_factory(
    settings: JarvisSettings,
    *,
    serve_web: bool = False,
    text_only: bool = False,
    start_offline: bool = False,
) -> tuple[SessionManager, EventBus]:
    settings.web.enabled = bool(serve_web)
    bus = EventBus()
    engine = GeminiLiveEngine(settings, event_bus=bus)
    capture = AudioCapture(settings.audio, event_bus=bus)
    playback = AudioPlayback(settings.audio, event_bus=bus)
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=capture,
        playback=playback,
        text_only=text_only,
        start_offline=start_offline,
        enable_web_panel=bool(serve_web),
    )
    return mgr, bus


class JarvisNativeApp:
    """Runs the Qt 6 Native Studio UI together with SessionManager's daemon asyncio loop."""

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        serve_web: bool = False,
        text_only: bool = False,
        start_sleeping: bool | None = None,
        start_offline: bool = False,
        enable_vision: bool = False,
        no_tray: bool = False,
        session_factory: SessionFactory | None = None,
    ) -> None:
        self._settings = settings
        self._serve_web = bool(serve_web)
        self._text_only = bool(text_only)
        self._start_sleeping = start_sleeping
        self._start_offline = bool(start_offline)
        self._enable_vision = bool(enable_vision)
        self._no_tray = bool(no_tray)
        self._session_factory = session_factory

        self._loop: asyncio.AbstractEventLoop | None = None
        self._manager: SessionManager | None = None
        self._bus: EventBus | None = None
        self._worker_thread: threading.Thread | None = None
        self._startup_error: BaseException | None = None
        self._ready = threading.Event()
        self._shutting_down = False

    def _run_worker(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            if self._session_factory is not None:
                mgr, bus = self._session_factory(self._settings)
            else:
                mgr, bus = _default_session_factory(
                    self._settings,
                    serve_web=self._serve_web,
                    text_only=self._text_only,
                    start_offline=self._start_offline,
                )
            self._manager = mgr
            self._bus = bus

            async def _boot() -> None:
                await mgr.start(start_sleeping=self._start_sleeping)
                if self._enable_vision:
                    await mgr.vision_controller.enable(reason="cli_startup")

            loop.run_until_complete(_boot())
        except BaseException as exc:
            self._startup_error = exc
            self._ready.set()
            loop.close()
            return

        self._ready.set()
        with contextlib.suppress(Exception):
            loop.run_forever()

        with contextlib.suppress(Exception):
            if self._manager is not None:
                loop.run_until_complete(self._manager.stop())
        pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            with contextlib.suppress(Exception):
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        with contextlib.suppress(Exception):
            loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()

    def _stop_worker(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        loop = self._loop
        if loop is not None and not loop.is_closed():
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(loop.stop)
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=6.0)

    def run(self, argv: Sequence[str] | None = None) -> int:
        """Start SessionManager background loop, load QML HUD, and enter Qt event loop."""
        app = ensure_qt_application(argv)
        app.setWindowIcon(build_studio_tray_icon())
        has_tray = (not self._no_tray) and QtWidgets.QSystemTrayIcon.isSystemTrayAvailable()
        app.setQuitOnLastWindowClosed(not has_tray)

        self._worker_thread = threading.Thread(
            target=self._run_worker,
            name="jarvis-session-worker",
            daemon=True,
        )
        self._worker_thread.start()
        if not self._ready.wait(timeout=30.0):
            self._stop_worker()
            raise TimeoutError("Timed out starting JARVIS backend worker.")
        if self._startup_error is not None:
            err = self._startup_error
            self._stop_worker()
            raise err

        if self._manager is None or self._bus is None or self._loop is None:
            raise RuntimeError("JARVIS backend worker did not initialize cleanly.")

        bridge = NativeBridge(self._settings)
        bridge.attach(self._manager, self._bus, self._loop)

        warnings: list[str] = []
        engine, root = create_native_engine(bridge, warnings_sink=warnings)
        root.setProperty("trayActive", has_tray)
        bridge.set_main_window(root)

        def _show_window() -> None:
            if hasattr(root, "showWindow"):
                root.showWindow()
            else:
                root.setProperty("visible", True)
            bridge.notifyWindowVisible(True)

        def _hide_window() -> None:
            if hasattr(root, "hide"):
                root.hide()
            else:
                root.setProperty("visible", False)
            bridge.notifyWindowVisible(False)

        def _toggle_window() -> None:
            if bool(root.property("visible")):
                _hide_window()
            else:
                _show_window()

        bridge.showRequested.connect(_show_window)
        bridge.hideRequested.connect(_hide_window)
        bridge.toggleRequested.connect(_toggle_window)
        bridge.quitRequested.connect(app.quit)

        hotkey_filter: GlobalHotkeyFilter | None = None
        if sys.platform == "win32":
            try:
                hotkey_filter = GlobalHotkeyFilter(
                    self._settings.gui.hotkey,
                    on_triggered=bridge.toggleWindowVisibility,
                )
                if not hotkey_filter.register(app):
                    logger.warning(
                        "native_hotkey_unavailable",
                        hotkey=self._settings.gui.hotkey,
                    )
            except Exception as exc:
                logger.warning(
                    "native_hotkey_init_failed",
                    hotkey=self._settings.gui.hotkey,
                    error=str(exc),
                )
                hotkey_filter = None

        tray_mgr: NativeTrayManager | None = None
        if has_tray:
            tray_mgr = NativeTrayManager(bridge, parent=app)

        def _cleanup() -> None:
            if hotkey_filter is not None:
                with contextlib.suppress(Exception):
                    app.removeNativeEventFilter(hotkey_filter)
                    hotkey_filter.unregister()
            if tray_mgr is not None:
                tray_mgr.hide()
            bridge.detach()
            self._stop_worker()
            engine.deleteLater()

        app.aboutToQuit.connect(_cleanup)

        # Hydrate initial real data right after first paint (<50ms perceived startup)
        QtCore.QTimer.singleShot(40, bridge.initial_hydrate)

        ffmpeg_note = "ready" if shutil.which("ffmpeg") else "missing"
        logger.info(
            "native_studio_started",
            serve_web=self._serve_web,
            tray=has_tray,
            qml_warnings=len(warnings),
            ffmpeg=ffmpeg_note,
        )
        return int(app.exec())
