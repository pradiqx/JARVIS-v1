"""PySide6 QGui/QApplication bootstrapper and asyncio worker coordinator for JARVIS."""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import Callable
from pathlib import Path

from PySide6 import QtCore, QtQml, QtQuickControls2, QtWidgets

from jarvis.audio import AudioCapture, AudioPlayback, EchoGuardMode
from jarvis.brain import GeminiLiveEngine, SessionEngine, SessionManager
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core import AssistantState, EventBus
from jarvis.gui.bridge import JarvisBridge
from jarvis.gui.hotkeys import GlobalHotkeyFilter
from jarvis.gui.tray import TrayManager

logger = get_logger("jarvis.gui.app")

QML_DIR = Path(__file__).resolve().parent / "qml"

EngineFactory = Callable[[JarvisSettings, EventBus], SessionEngine]


def create_qml_engine(
    bridge: JarvisBridge,
    *,
    qml_dir: Path | None = None,
    warnings_sink: list[str] | None = None,
) -> QtQml.QQmlApplicationEngine:
    """Create a QQmlApplicationEngine wired to JarvisBridge and load Orb + MainHUD."""
    QtQuickControls2.QQuickStyle.setStyle("Basic")
    root_dir = qml_dir or QML_DIR

    engine = QtQml.QQmlApplicationEngine()
    engine.addImportPath(str(root_dir))
    captured_warnings: list[str] = []

    def _on_warnings(warns: list[object]) -> None:
        texts = [str(w.toString()) if hasattr(w, "toString") else str(w) for w in warns]
        captured_warnings.extend(texts)
        if warnings_sink is not None:
            warnings_sink.extend(texts)

    engine.warnings.connect(_on_warnings)

    ctx = engine.rootContext()
    ctx.setContextProperty("jarvisBridge", bridge)
    ctx.setContextProperty("transcriptModel", bridge.transcript_model)
    ctx.setContextProperty("memoryModel", bridge.memory_model)
    ctx.setContextProperty("memoryHistoryModel", bridge.memory_history_model)
    ctx.setContextProperty("auditModel", bridge.audit_model)
    ctx.setContextProperty("pluginModel", bridge.plugin_model)
    ctx.setContextProperty("mcpModel", bridge.mcp_model)
    ctx.setContextProperty("galleryModel", bridge.gallery_model)
    ctx.setContextProperty("restConnectorModel", bridge.rest_connector_model)
    ctx.setContextProperty("workflowModel", bridge.workflow_model)
    ctx.setContextProperty("workflowRunModel", bridge.workflow_run_model)
    ctx.setContextProperty("toolRiskModel", bridge.tool_risk_model)
    ctx.setContextProperty("ragDocModel", bridge.rag_doc_model)
    ctx.setContextProperty("ragMatchModel", bridge.rag_match_model)

    for qml_name in ("FloatingOrb.qml", "MainHUD.qml"):
        qml_path = root_dir / qml_name
        if not qml_path.exists():
            raise FileNotFoundError(f"Missing QML view: {qml_path}")
        before = len(engine.rootObjects())
        engine.load(QtCore.QUrl.fromLocalFile(str(qml_path)))
        if len(engine.rootObjects()) <= before:
            detail = "; ".join(captured_warnings)
            raise RuntimeError(
                f"Failed to load QML component '{qml_name}'" + (f": {detail}" if detail else ".")
            )

    return engine


class JarvisGuiApp:
    """Coordinates Qt 6 UI main thread alongside asyncio SessionManager worker thread."""

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        half_duplex: bool = False,
        text_only: bool = False,
        start_sleeping: bool | None = None,
        start_offline: bool = False,
        enable_vision: bool = False,
        echo_guard_mode: EchoGuardMode | None = None,
        engine_factory: EngineFactory | None = None,
        enable_tray: bool = True,
        enable_hotkey: bool = True,
        open_onboarding_on_first_run: bool = False,
    ) -> None:
        self._settings = settings
        if echo_guard_mode is not None:
            self._settings.audio.echo_guard_mode = echo_guard_mode
        elif half_duplex:
            self._settings.audio.echo_guard_mode = "half_duplex"

        self._text_only = text_only
        self._start_sleeping = start_sleeping
        self._start_offline = start_offline
        self._enable_vision = enable_vision
        self._engine_factory = engine_factory or (
            lambda cfg, bus: GeminiLiveEngine(cfg, event_bus=bus)
        )
        self._enable_tray = enable_tray
        self._enable_hotkey = enable_hotkey
        self._open_onboarding_on_first_run = open_onboarding_on_first_run

        self._qt_app: QtWidgets.QApplication | None = None
        self._bridge: JarvisBridge | None = None
        self._qml_engine: QtQml.QQmlApplicationEngine | None = None
        self._tray: TrayManager | None = None
        self._hotkey_filter: GlobalHotkeyFilter | None = None

        self._worker_thread: threading.Thread | None = None
        self._worker_loop: asyncio.AbstractEventLoop | None = None
        self._worker_stop_event: asyncio.Event | None = None
        self._worker_ready = threading.Event()
        self._worker_error: BaseException | None = None
        self._stopped = False

    @property
    def bridge(self) -> JarvisBridge | None:
        """Expose JarvisBridge once started."""
        return self._bridge

    @property
    def qml_engine(self) -> QtQml.QQmlApplicationEngine | None:
        """Expose active QQmlApplicationEngine once started."""
        return self._qml_engine

    def _run_worker(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._worker_loop = loop
        try:
            loop.run_until_complete(self._worker_main(loop))
        except BaseException as exc:
            self._worker_error = exc
            logger.exception("gui_worker_crashed")
            self._worker_ready.set()
        finally:
            with contextlib.suppress(Exception):
                loop.close()
            self._worker_loop = None

    async def _worker_main(self, loop: asyncio.AbstractEventLoop) -> None:
        assert self._bridge is not None
        stop_event = asyncio.Event()
        self._worker_stop_event = stop_event

        bus = EventBus()
        engine = self._engine_factory(self._settings, bus)
        capture = AudioCapture(self._settings.audio, event_bus=bus)
        playback = AudioPlayback(self._settings.audio, event_bus=bus)

        manager = SessionManager(
            settings=self._settings,
            event_bus=bus,
            engine=engine,
            capture=capture,
            playback=playback,
            start_offline=self._start_offline,
            text_only=self._text_only,
            metrics_callback=self._bridge.notify_turn_metrics,
        )

        self._bridge.attach(event_bus=bus, session_manager=manager, loop=loop)
        try:
            await manager.start(start_sleeping=self._start_sleeping)
            if self._enable_vision and manager.state != AssistantState.SLEEPING:
                await manager.vision_controller.enable(
                    target=self._settings.vision.default_target,
                    streaming=True,
                    reason="cli_flag",
                )
            self._worker_ready.set()
            await stop_event.wait()
        except BaseException as exc:
            self._worker_error = exc
            self._worker_ready.set()
            raise
        finally:
            with contextlib.suppress(Exception):
                await manager.stop()
            self._bridge.detach()

    def start(self) -> None:
        """Initialize QApplication, QML HUD/Orb, tray/hotkey, and worker thread."""
        existing = QtWidgets.QApplication.instance()
        qt_app = (
            existing
            if isinstance(existing, QtWidgets.QApplication)
            else QtWidgets.QApplication(["jarvis"])
        )
        qt_app.setApplicationName("JARVIS")
        qt_app.setQuitOnLastWindowClosed(False)
        self._qt_app = qt_app

        bridge = JarvisBridge(self._settings, on_quit=self.shutdown)
        self._bridge = bridge

        self._qml_engine = create_qml_engine(bridge)

        if self._enable_tray:
            self._tray = TrayManager(bridge, parent=qt_app)

        if self._enable_hotkey:
            try:
                hk = GlobalHotkeyFilter(
                    self._settings.gui.hotkey,
                    bridge.onGlobalHotkey,
                )
                hk.register(qt_app)
                self._hotkey_filter = hk
            except ValueError as exc:
                logger.warning(
                    "invalid_gui_hotkey", hotkey=self._settings.gui.hotkey, error=str(exc)
                )

        self._worker_ready.clear()
        self._worker_error = None
        self._worker_thread = threading.Thread(
            target=self._run_worker,
            name="jarvis-asyncio-worker",
            daemon=True,
        )
        self._worker_thread.start()
        self._worker_ready.wait(timeout=15.0)
        if self._worker_error is not None:
            err = self._worker_error
            self.shutdown()
            raise RuntimeError(f"Failed to start JARVIS worker: {err}") from err
        if self._open_onboarding_on_first_run:
            bridge.maybeOpenOnboardingOnFirstRun()

    def shutdown(self) -> None:
        """Cleanly unregister hotkeys, stop asyncio SessionManager, and exit Qt loop."""
        if self._stopped:
            return
        self._stopped = True

        if self._hotkey_filter is not None:
            self._hotkey_filter.unregister()
            self._hotkey_filter = None

        if self._tray is not None:
            self._tray.hide()
            self._tray = None

        if self._worker_loop is not None and self._worker_stop_event is not None:
            with contextlib.suppress(Exception):
                self._worker_loop.call_soon_threadsafe(self._worker_stop_event.set)

        if self._worker_thread is not None and self._worker_thread.is_alive():
            join_timeout = max(
                12.0, float(self._settings.memory.consolidation_timeout_seconds) + 15.0
            )
            self._worker_thread.join(timeout=join_timeout)
            self._worker_thread = None

        if self._bridge is not None:
            with contextlib.suppress(Exception):
                self._bridge.detach()

        if self._qt_app is not None:
            self._qt_app.quit()

    def run(self) -> int:
        """Start GUI and block in Qt main loop until Quit."""
        self.start()
        assert self._qt_app is not None
        try:
            return int(self._qt_app.exec())
        finally:
            self.shutdown()
            logger.info("gui_exited")


def run_gui_app(
    settings: JarvisSettings,
    *,
    half_duplex: bool = False,
    text_only: bool = False,
    start_sleeping: bool | None = None,
    start_offline: bool = False,
    enable_vision: bool = False,
    echo_guard_mode: EchoGuardMode | None = None,
) -> int:
    """Convenience entry point launching JarvisGuiApp and returning process exit code."""
    gui = JarvisGuiApp(
        settings=settings,
        half_duplex=half_duplex,
        text_only=text_only,
        start_sleeping=start_sleeping,
        start_offline=start_offline,
        enable_vision=enable_vision,
        echo_guard_mode=echo_guard_mode,
        open_onboarding_on_first_run=True,
    )
    return gui.run()
