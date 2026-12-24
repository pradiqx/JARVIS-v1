<#
.SYNOPSIS
    Optional PyInstaller onedir build helper for JARVIS v1.
.NOTES
    Windows Application Control (WinError 4551) blocks unsigned executables on locked machines.
    Only use PyInstaller builds when code-signing is available or WDAC is permissive; otherwise
    use `scripts\install_desktop_shortcut.ps1`.
#>
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot

Push-Location $ProjectRoot
try {
    uv run python -c "import PyInstaller" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "PyInstaller is not installed in .venv. Install manually (`uv add --dev pyinstaller`) only if unsigned .exe execution is permitted on this PC."
        exit 1
    }
    uv run python -c "from pathlib import Path; from jarvis.onboarding import ensure_orb_icon; ensure_orb_icon(Path('data/jarvis_orb.ico'))"
    uv run python -m PyInstaller --noconfirm --clean scripts/jarvis.spec
    Write-Host "PyInstaller bundle created at dist\JARVIS\JARVIS.exe"
} finally {
    Pop-Location
}
