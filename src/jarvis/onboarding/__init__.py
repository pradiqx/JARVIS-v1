"""Desktop onboarding diagnostics, Windows shortcut installer, and autostart registry controls."""

from jarvis.onboarding.desktop import (
    AutostartRegistryBackend,
    DesktopOnboardingService,
    OnboardingCheckItem,
    ShortcutInstallResult,
    WindowsRegistryAutostartBackend,
    ensure_orb_icon,
)

__all__ = [
    "AutostartRegistryBackend",
    "DesktopOnboardingService",
    "OnboardingCheckItem",
    "ShortcutInstallResult",
    "WindowsRegistryAutostartBackend",
    "ensure_orb_icon",
]
