<#
.SYNOPSIS
    Zero-budget, WDAC-safe automated Windows bootstrapper for JARVIS v1.
.DESCRIPTION
    Verifies or installs uv + Python 3.11, syncs locked dependencies from uv.lock,
    checks runtime readiness (`python -m jarvis.main --check-env`), and creates
    native `pythonw.exe -m jarvis.main --app` shortcuts without unsigned PyInstaller EXEs.
#>
param(
    [switch]$IncludeNeuralTts = $false,
    [switch]$IncludeOfflineStt = $false,
    [switch]$Autostart = $false,
    [ValidateSet("app", "gui")]
    [string]$Mode = "app"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host "=== JARVIS v1 Windows Bootstrapper ==="

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Installing uv package manager via official PowerShell installer..."
    Invoke-RestMethod "https://astral.sh/uv/install.ps1" | Invoke-Expression
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv could not be found after installation. Open a new terminal or install uv manually."
}

$syncArgs = @("sync", "--locked", "--python", "3.11")
if ($IncludeNeuralTts) {
    $syncArgs += @("--extra", "neural-tts")
}
if ($IncludeOfflineStt) {
    $syncArgs += @("--extra", "offline-stt")
}

Write-Host "Syncing locked dependencies (uv $($syncArgs -join ' '))..."
& uv @syncArgs
if ($LASTEXITCODE -ne 0) {
    throw "uv sync failed with exit code $LASTEXITCODE."
}

$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    throw "Expected virtual environment interpreter missing at $PythonExe"
}

Write-Host "Running JARVIS preflight environment check..."
& $PythonExe -m jarvis.main --check-env

Write-Host "Installing Desktop & Start Menu launchers (--$Mode)..."
$shortcutParams = @{
    Mode = $Mode
}
if ($Autostart) {
    $shortcutParams.Autostart = $true
}
& (Join-Path $PSScriptRoot "install_desktop_shortcut.ps1") @shortcutParams

Write-Host "JARVIS bootstrap complete. Launch anytime from your Desktop icon ('JARVIS')."
