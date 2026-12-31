<#
.SYNOPSIS
    Install or remove WinError-4551-safe Windows shortcuts and HKCU Run autostart for JARVIS v1.
.DESCRIPTION
    Creates native .lnk shortcuts launching ".venv\Scripts\pythonw.exe -m jarvis.main --app"
    (or --gui when -Mode gui is passed)
    so JARVIS opens cleanly without unsigned PyInstaller .exe Application Control blocks.
#>
param(
    [switch]$Desktop = $true,
    [switch]$StartMenu = $true,
    [switch]$Autostart = $false,
    [switch]$Uninstall = $false,
    [ValidateSet("app", "gui")]
    [string]$Mode = "app"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonW = Join-Path $ProjectRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $PythonW)) {
    $PythonW = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
}
if (-not (Test-Path $PythonW)) {
    throw "Could not find .venv Python inside '$ProjectRoot'."
}

$DesktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "JARVIS.lnk"
$StartMenuLnk = Join-Path ([Environment]::GetFolderPath("Programs")) "JARVIS.lnk"
$RunKeyPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"

if ($Uninstall) {
    foreach ($lnk in @($DesktopLnk, $StartMenuLnk)) {
        if (Test-Path $lnk) {
            Remove-Item $lnk -Force
            Write-Host "Removed shortcut: $lnk"
        }
    }
    if (Test-Path $RunKeyPath) {
        Remove-ItemProperty -Path $RunKeyPath -Name "JARVIS" -ErrorAction SilentlyContinue
        Write-Host "Removed HKCU Run autostart entry 'JARVIS'."
    }
    exit 0
}

$IconPath = Join-Path $ProjectRoot "data\jarvis_orb.ico"
Push-Location $ProjectRoot
try {
    & $PythonW -c "from pathlib import Path; from jarvis.onboarding import ensure_orb_icon; ensure_orb_icon(Path(r'$IconPath'))"
} finally {
    Pop-Location
}

$Shell = New-Object -ComObject WScript.Shell
if ($Desktop) {
    $Sc = $Shell.CreateShortcut($DesktopLnk)
    $Sc.TargetPath = $PythonW
    $Sc.Arguments = "-m jarvis.main --$Mode"
    $Sc.WorkingDirectory = $ProjectRoot
    if (Test-Path $IconPath) { $Sc.IconLocation = "$IconPath,0" }
    $Sc.Description = "JARVIS Personal Voice & Desktop Assistant"
    $Sc.Save()
    Write-Host "Created Desktop shortcut: $DesktopLnk"
}

if ($StartMenu) {
    $StartDir = Split-Path -Parent $StartMenuLnk
    if (-not (Test-Path $StartDir)) { New-Item -ItemType Directory -Path $StartDir -Force | Out-Null }
    $Sc = $Shell.CreateShortcut($StartMenuLnk)
    $Sc.TargetPath = $PythonW
    $Sc.Arguments = "-m jarvis.main --$Mode"
    $Sc.WorkingDirectory = $ProjectRoot
    if (Test-Path $IconPath) { $Sc.IconLocation = "$IconPath,0" }
    $Sc.Description = "JARVIS Personal Voice & Desktop Assistant"
    $Sc.Save()
    Write-Host "Created Start Menu shortcut: $StartMenuLnk"
}

if ($Autostart) {
    New-Item -Path $RunKeyPath -Force | Out-Null
    Set-ItemProperty -Path $RunKeyPath -Name "JARVIS" -Value "`"$PythonW`" -m jarvis.main --$Mode --start-sleeping"
    Write-Host "Enabled HKCU Run autostart for JARVIS (--$Mode --start-sleeping)."
}
