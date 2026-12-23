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

if TYPE_CHECKING:
    from jarvis.config.settings import JarvisSettings
    from jarvis.memory.memory_manager import MemoryManager
    from jarvis.tools.registry import ToolRegistry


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
) -> ProductivityStore:
    """Register all built-in Inch 6, Inch 7, Inch 8, and Inch 9 tools if absent."""
    store = productivity_store or ProductivityStore(settings.db_path)
    sys_backend = system_backend or WindowsSystemBackend(workspace_root=settings.jarvis_home)
    launcher_backend = app_backend or WindowsAppLauncherBackend()
    fs_backend = file_backend or WindowsFileOpsBackend()
    clip_backend = clipboard_backend or WindowsClipboardBackend()
    ps_backend = shell_backend or WindowsPowerShellBackend()
    auto_backend = ui_backend or WindowsUIAutomationBackend()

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
    for tool in defaults:
        if registry.get(tool.name) is None:
            registry.register(tool)
    return store


__all__ = [
    "AddReminderTool",
    "AlertRecord",
    "AppLauncherBackend",
    "AudioVolumeTool",
    "CaptureOutcome",
    "ClipboardBackend",
    "ClipboardTool",
    "CloseAppTool",
    "DeleteFileTool",
    "EnterSleepModeArgs",
    "EnterSleepModeTool",
    "FetchWebpageTool",
    "FileOpsBackend",
    "FocusAppTool",
    "ForgetMemoryTool",
    "GetCurrentTimeTool",
    "GetSystemStatusTool",
    "GetUIInfoTool",
    "GetWeatherTool",
    "ListDirectoryTool",
    "ListRunningAppsTool",
    "LookAtScreenTool",
    "ManageAlertsTool",
    "ManageNotesTasksTool",
    "MouseClickTool",
    "MoveCopyFileTool",
    "NoteTaskRecord",
    "OpenAppTool",
    "OpenUrlTool",
    "OrganizeFolderTool",
    "PowerControlTool",
    "PressHotkeyTool",
    "ProductivityStore",
    "RawCapture",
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
    "SetAlarmTool",
    "SetIncognitoModeTool",
    "SetScreenVisionTool",
    "SetTimerTool",
    "ShellBackend",
    "ShellExecutionOutput",
    "SystemBackend",
    "TypeTextTool",
    "UIAutomationBackend",
    "UIInfo",
    "WebSearchTool",
    "WindowBounds",
    "WindowsAppLauncherBackend",
    "WindowsClipboardBackend",
    "WindowsFileOpsBackend",
    "WindowsPowerShellBackend",
    "WindowsScreenCaptureBackend",
    "WindowsSystemBackend",
    "WindowsUIAutomationBackend",
    "WriteTextFileTool",
    "register_default_tools",
    "validate_public_http_url_syntax",
]
