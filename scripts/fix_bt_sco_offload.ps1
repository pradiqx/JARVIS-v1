#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Switch Intel Wireless Bluetooth Hands-Free voice routing from Intel SST DSP offload
    (Sco Support Type = 2) to standard Windows USB in-band SCO (Sco Support Type = 0).

.DESCRIPTION
    On Windows 11 systems where Intel Wireless Bluetooth is newer than Intel Smart Sound
    Technology (SST) for Bluetooth Audio, Sco Support Type = 2 can leave all Bluetooth
    Headset microphone endpoints stuck in DeviceState = 4 (NOTPRESENT).

    This script:
      1. Auto-discovers the Intel Bluetooth (USB\VID_8087*) Device Parameters key.
      2. Exports a full .reg backup to data\bt_sco_backup.reg before making changes.
      3. Sets Sco Support Type = 0 (or restores 2 with -Revert).
      4. Optionally adds HfpOffloadDisable = 1 when -DisableOffload is passed.

    Perform a full Restart (not Shutdown/Fast Startup) after running this script.
#>
[CmdletBinding()]
param(
    [switch]$DisableOffload,
    [switch]$Revert
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$dataDir = Join-Path $repoRoot "data"
$backupFile = Join-Path $dataDir "bt_sco_backup.reg"

$usbRoot = "HKLM:\SYSTEM\CurrentControlSet\Enum\USB"
$candidates = @(
    Get-ChildItem -Path $usbRoot -ErrorAction Stop |
        Where-Object { $_.PSChildName -like "VID_8087*" } |
        ForEach-Object {
            Get-ChildItem -Path $_.PSPath -ErrorAction SilentlyContinue |
                ForEach-Object {
                    $paramsPath = Join-Path $_.PSPath "Device Parameters"
                    if (Test-Path $paramsPath) {
                        $props = Get-ItemProperty -Path $paramsPath -ErrorAction SilentlyContinue
                        if ($null -ne $props -and $null -ne $props.'Sco Support Type') {
                            [PSCustomObject]@{
                                ParamsPath = $paramsPath
                                RegPath    = ($paramsPath -replace '^Microsoft\.PowerShell\.Core\\Registry::', '') -replace '^HKLM:\\', 'HKLM\'
                                ScoType    = [int]$props.'Sco Support Type'
                                OffloadDis = $props.HfpOffloadDisable
                            }
                        }
                    }
                }
        }
)

if (-not $candidates -or $candidates.Count -eq 0) {
    throw "No Intel Wireless Bluetooth (VID_8087*) Device Parameters key with 'Sco Support Type' was found."
}

$target = $candidates[0]
Write-Host "Found Intel Bluetooth key: $($target.RegPath)" -ForegroundColor Cyan
Write-Host "Current Sco Support Type : $($target.ScoType)"
if ($null -ne $target.OffloadDis) {
    Write-Host "Current HfpOffloadDisable: $($target.OffloadDis)"
}

if (-not (Test-Path $dataDir)) {
    New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
}

if ($Revert) {
    Write-Host "`nReverting Intel Bluetooth SCO offload settings..." -ForegroundColor Yellow
    Set-ItemProperty -Path $target.ParamsPath -Name "Sco Support Type" -Type DWord -Value 2
    if (Get-ItemProperty -Path $target.ParamsPath -Name "HfpOffloadDisable" -ErrorAction SilentlyContinue) {
        Remove-ItemProperty -Path $target.ParamsPath -Name "HfpOffloadDisable"
    }
    $after = Get-ItemProperty -Path $target.ParamsPath
    Write-Host "Restored Sco Support Type: $($after.'Sco Support Type')" -ForegroundColor Green
    if (Test-Path $backupFile) {
        Write-Host "Original backup preserved at: $backupFile"
    }
    Write-Host "`nIMPORTANT: Perform a full RESTART (Start -> Power -> Restart, not Shutdown)." -ForegroundColor Yellow
    exit 0
}

if (-not (Test-Path $backupFile)) {
    Write-Host "`nExporting backup to: $backupFile" -ForegroundColor Cyan
    & reg.exe export $target.RegPath $backupFile /y | Out-Host
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $backupFile)) {
        throw "Registry backup failed (exit code $LASTEXITCODE); aborting without changes."
    }
} else {
    Write-Host "`nExisting backup kept at: $backupFile" -ForegroundColor DarkGray
}

Set-ItemProperty -Path $target.ParamsPath -Name "Sco Support Type" -Type DWord -Value 0
if ($DisableOffload) {
    Set-ItemProperty -Path $target.ParamsPath -Name "HfpOffloadDisable" -Type DWord -Value 1
}

$updated = Get-ItemProperty -Path $target.ParamsPath
Write-Host "`nUpdated Sco Support Type : $($updated.'Sco Support Type')" -ForegroundColor Green
if ($DisableOffload) {
    Write-Host "Updated HfpOffloadDisable: $($updated.HfpOffloadDisable)" -ForegroundColor Green
}
Write-Host "`nIMPORTANT: Perform a full RESTART (Start -> Power -> Restart, not Shutdown)." -ForegroundColor Yellow
Write-Host "After reboot, connect OnePlus Nord Buds 4 Pro and run:" -ForegroundColor Cyan
Write-Host "  uv run python -m jarvis.main audio status"
Write-Host "  uv run python -m jarvis.main audio test-mic"
Write-Host "`nTo undo anytime, run this script with -Revert as Administrator and Restart." -ForegroundColor DarkGray
