"""Built-in JARVIS tool implementations and default catalog registration."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from jarvis.tools.builtin.apps_launcher import (
    AppLauncherBackend,
    CloseAppTool,
    FocusAppTool,
    ListRunningAppsTool,
    OpenAppTool,
    OpenUrlTool,
    RunningWindow,
    WindowsAppLauncherBackend,
)
from jarvis.tools.builtin.assistant_meta import (
    EnterSleepModeArgs,
    EnterSleepModeTool,
    ForgetMemoryTool,
    GetCurrentTimeTool,
    RecallMemoryTool,
    RememberFactTool,
    SetIncognitoModeTool,
)
from jarvis.tools.builtin.browser_cdp import (
    BrowserActTool,
    BrowserBackend,
    BrowserInspectDomTool,
    BrowserNavigateTool,
    BrowserSessionManager,
    BrowserTab,
    BrowserTabsTool,
    CDPSessionClient,
    build_browser_tools,
    find_chromium_executable,
    is_playwright_available,
)
from jarvis.tools.builtin.desktop_bridges import (
    ExplorerBackend,
    ExplorerBridgeTool,
    ExplorerWindowInfo,
    MediaBackend,
    MediaControlTool,
    MediaSessionStatus,
    OfficeBackend,
    OfficeBridgeTool,
    OfficeStatus,
    WindowsExplorerBackend,
    WindowsMediaBackend,
    WindowsOfficeBackend,
)
from jarvis.tools.builtin.files_clipboard import (
    ClipboardBackend,
    ClipboardTool,
    DeleteFileTool,
    FileOpsBackend,
    ListDirectoryTool,
    MoveCopyFileTool,
    OrganizeFolderTool,
    ReadTextFileTool,
    SearchFilesTool,
    WindowsClipboardBackend,
    WindowsFileOpsBackend,
    WriteTextFileTool,
)
from jarvis.tools.builtin.gui_control import GuiControlAction, GuiControlArgs, GuiControlTool
from jarvis.tools.builtin.productivity import (
    AddReminderTool,
    AlertRecord,
    ManageAlertsTool,
    ManageNotesTasksTool,
    NoteTaskRecord,
    ProductivityStore,
    SetAlarmTool,
    SetTimerTool,
)
from jarvis.tools.builtin.rag_tools import ManageDocumentsTool, RagSearchTool
from jarvis.tools.builtin.screen_vision import (
    CaptureOutcome,
    LookAtScreenTool,
    RawCapture,
    ScreenCaptureBackend,
    ScreenVisionController,
    SetScreenVisionTool,
    WindowBounds,
    WindowsScreenCaptureBackend,
)
from jarvis.tools.builtin.semantic_uia import (
    ControlUIElementTool,
    InspectUIControlsTool,
    SemanticUIABackend,
    UIActionOutcome,
    UIControlNode,
    UIInspectionResult,
    WindowsSemanticUIABackend,
)
from jarvis.tools.builtin.shell_runner import (
    RunPowerShellTool,
    ShellBackend,
    ShellExecutionOutput,
    WindowsPowerShellBackend,
)
from jarvis.tools.builtin.system_control import (
    AudioVolumeTool,
    GetSystemStatusTool,
    PowerControlTool,
    ScreenBrightnessTool,
    SystemBackend,
    WindowsSystemBackend,
)
from jarvis.tools.builtin.ui_automation import (
    GetUIInfoTool,
    MouseClickTool,
    PressHotkeyTool,
    ScrollScreenTool,
    TypeTextTool,
    UIAutomationBackend,
    UIInfo,
    WindowsUIAutomationBackend,
)
from jarvis.tools.builtin.web_tools import (
    FetchWebpageTool,
    GetWeatherTool,
    WebSearchTool,
    validate_public_http_url_syntax,
)
from jarvis.tools.builtin.winrt_ocr import ReadScreenTextTool, WinRtOcrBackend
from jarvis.tools.builtin.workflows_tool import ManageWorkflowsArgs, ManageWorkflowsTool

if TYPE_CHECKING:
    from jarvis.config.settings import JarvisSettings
    from jarvis.memory.memory_manager import MemoryManager
    from jarvis.rag.workspace import RagWorkspaceManager
    from jarvis.tools.registry import ToolRegistry
    from jarvis.web.gui_controller import GuiAutonomousController
    from jarvis.workflows.engine import WorkflowEngine


def register_default_tools(
    registry: ToolRegistry,
    settings: JarvisSettings,
    on_sleep_requested: Callable[[str], None],
    *,
    productivity_store: ProductivityStore | None = None,
    memory_manager: MemoryManager | None = None,
    screen_vision_controller: ScreenVisionController | None = None,
    system_backend: SystemBackend | None = None,
    app_backend: AppLauncherBackend | None = None,
    file_backend: FileOpsBackend | None = None,
    clipboard_backend: ClipboardBackend | None = None,
    shell_backend: ShellBackend | None = None,
    ui_backend: UIAutomationBackend | None = None,
    semantic_uia_backend: SemanticUIABackend | None = None,
    explorer_backend: ExplorerBackend | None = None,
    media_backend: MediaBackend | None = None,
    office_backend: OfficeBackend | None = None,
    browser_backend: BrowserBackend | None = None,
    ocr_backend: WinRtOcrBackend | None = None,
    workflow_engine: WorkflowEngine | None = None,
    rag_manager: RagWorkspaceManager | None = None,
    gui_controller: GuiAutonomousController | None = None,
) -> ProductivityStore:
    """Register all built-in Inch 6-20 tools if absent."""
    store = productivity_store or ProductivityStore(settings.db_path)
    sys_backend = system_backend or WindowsSystemBackend(workspace_root=settings.jarvis_home)
    launcher_backend = app_backend or WindowsAppLauncherBackend()
    fs_backend = file_backend or WindowsFileOpsBackend()
    clip_backend = clipboard_backend or WindowsClipboardBackend()
    ps_backend = shell_backend or WindowsPowerShellBackend()
    auto_backend = ui_backend or WindowsUIAutomationBackend()
    sem_uia = semantic_uia_backend or WindowsSemanticUIABackend(
        blocked_patterns=settings.vision.blocked_window_patterns,
        app_backend=launcher_backend
        if isinstance(launcher_backend, WindowsAppLauncherBackend)
        else None,
        input_backend=auto_backend,
    )
    exp_backend = explorer_backend or WindowsExplorerBackend()
    med_backend = media_backend or WindowsMediaBackend()
    off_backend = office_backend or WindowsOfficeBackend(
        blocked_patterns=settings.vision.blocked_window_patterns
    )
    cdp_backend = browser_backend or BrowserSessionManager(settings)
    screen_ocr_backend = ocr_backend or WinRtOcrBackend()
    screen_cap_backend = (
        screen_vision_controller._backend
        if screen_vision_controller is not None
        else WindowsScreenCaptureBackend()
    )

    defaults = [
        EnterSleepModeTool(on_sleep_requested=on_sleep_requested),
        GetCurrentTimeTool(),
        GetSystemStatusTool(backend=sys_backend),
        AudioVolumeTool(backend=sys_backend),
        ScreenBrightnessTool(backend=sys_backend),
        PowerControlTool(backend=sys_backend),
        OpenAppTool(tools_config=settings.tools, backend=launcher_backend),
        OpenUrlTool(backend=launcher_backend),
        ListRunningAppsTool(backend=launcher_backend),
        FocusAppTool(backend=launcher_backend),
        CloseAppTool(backend=launcher_backend),
        GetWeatherTool(tools_config=settings.tools),
        FetchWebpageTool(tools_config=settings.tools),
        WebSearchTool(tools_config=settings.tools),
        SetTimerTool(store=store),
        SetAlarmTool(store=store),
        AddReminderTool(store=store),
        ManageAlertsTool(store=store),
        ManageNotesTasksTool(store=store),
        SearchFilesTool(tools_config=settings.tools),
        ListDirectoryTool(tools_config=settings.tools),
        ReadTextFileTool(tools_config=settings.tools),
        WriteTextFileTool(),
        MoveCopyFileTool(),
        DeleteFileTool(policy=settings.security, backend=fs_backend),
        OrganizeFolderTool(jarvis_home=settings.jarvis_home),
        ClipboardTool(tools_config=settings.tools, backend=clip_backend),
        RunPowerShellTool(
            jarvis_home=settings.jarvis_home,
            tools_config=settings.tools,
            backend=ps_backend,
        ),
        GetUIInfoTool(backend=auto_backend),
        MouseClickTool(backend=auto_backend),
        TypeTextTool(backend=auto_backend),
        PressHotkeyTool(backend=auto_backend),
        ScrollScreenTool(backend=auto_backend),
        InspectUIControlsTool(backend=sem_uia),
        ControlUIElementTool(backend=sem_uia),
        ExplorerBridgeTool(backend=exp_backend),
        MediaControlTool(backend=med_backend),
        OfficeBridgeTool(backend=off_backend),
        ReadScreenTextTool(
            capture_backend=screen_cap_backend,
            ocr_backend=screen_ocr_backend,
            vision_config=settings.vision,
        ),
        *build_browser_tools(cdp_backend),
    ]
    if memory_manager is not None:
        defaults.extend(
            [
                RecallMemoryTool(memory_manager=memory_manager),
                RememberFactTool(memory_manager=memory_manager),
                ForgetMemoryTool(memory_manager=memory_manager),
                SetIncognitoModeTool(memory_manager=memory_manager),
            ]
        )
    if screen_vision_controller is not None:
        defaults.extend(
            [
                SetScreenVisionTool(controller=screen_vision_controller),
                LookAtScreenTool(controller=screen_vision_controller),
            ]
        )
    if workflow_engine is not None:
        defaults.append(ManageWorkflowsTool(engine=workflow_engine))
    if rag_manager is not None:
        defaults.extend(
            [
                RagSearchTool(rag_manager=rag_manager),
                ManageDocumentsTool(rag_manager=rag_manager),
            ]
        )
    if gui_controller is not None:
        defaults.append(GuiControlTool(controller=gui_controller))
    for tool in defaults:
        if registry.get(tool.name) is None:
            registry.register(tool)
    return store


__all__ = [
    "AddReminderTool",
    "AlertRecord",
    "AppLauncherBackend",
    "AudioVolumeTool",
    "BrowserActTool",
    "BrowserBackend",
    "BrowserInspectDomTool",
    "BrowserNavigateTool",
    "BrowserSessionManager",
    "BrowserTab",
    "BrowserTabsTool",
    "CDPSessionClient",
    "CaptureOutcome",
    "ClipboardBackend",
    "ClipboardTool",
    "CloseAppTool",
    "ControlUIElementTool",
    "DeleteFileTool",
    "EnterSleepModeArgs",
    "EnterSleepModeTool",
    "ExplorerBackend",
    "ExplorerBridgeTool",
    "ExplorerWindowInfo",
    "FetchWebpageTool",
    "FileOpsBackend",
    "FocusAppTool",
    "ForgetMemoryTool",
    "GetCurrentTimeTool",
    "GetSystemStatusTool",
    "GetUIInfoTool",
    "GetWeatherTool",
    "GuiControlAction",
    "GuiControlArgs",
    "GuiControlTool",
    "InspectUIControlsTool",
    "ListDirectoryTool",
    "ListRunningAppsTool",
    "LookAtScreenTool",
    "ManageAlertsTool",
    "ManageDocumentsTool",
    "ManageNotesTasksTool",
    "ManageWorkflowsArgs",
    "ManageWorkflowsTool",
    "MediaBackend",
    "MediaControlTool",
    "MediaSessionStatus",
    "MouseClickTool",
    "MoveCopyFileTool",
    "NoteTaskRecord",
    "OfficeBackend",
    "OfficeBridgeTool",
    "OfficeStatus",
    "OpenAppTool",
    "OpenUrlTool",
    "OrganizeFolderTool",
    "PowerControlTool",
    "PressHotkeyTool",
    "ProductivityStore",
    "RagSearchTool",
    "RawCapture",
    "ReadScreenTextTool",
    "ReadTextFileTool",
    "RecallMemoryTool",
    "RememberFactTool",
    "RunPowerShellTool",
    "RunningWindow",
    "ScreenBrightnessTool",
    "ScreenCaptureBackend",
    "ScreenVisionController",
    "ScrollScreenTool",
    "SearchFilesTool",
    "SemanticUIABackend",
    "SetAlarmTool",
    "SetIncognitoModeTool",
    "SetScreenVisionTool",
    "SetTimerTool",
    "ShellBackend",
    "ShellExecutionOutput",
    "SystemBackend",
    "TypeTextTool",
    "UIActionOutcome",
    "UIAutomationBackend",
    "UIControlNode",
    "UIInfo",
    "UIInspectionResult",
    "WebSearchTool",
    "WinRtOcrBackend",
    "WindowBounds",
    "WindowsAppLauncherBackend",
    "WindowsClipboardBackend",
    "WindowsExplorerBackend",
    "WindowsFileOpsBackend",
    "WindowsMediaBackend",
    "WindowsOfficeBackend",
    "WindowsPowerShellBackend",
    "WindowsScreenCaptureBackend",
    "WindowsSemanticUIABackend",
    "WindowsSystemBackend",
    "WindowsUIAutomationBackend",
    "WriteTextFileTool",
    "build_browser_tools",
    "find_chromium_executable",
    "is_playwright_available",
    "register_default_tools",
    "validate_public_http_url_syntax",
]
