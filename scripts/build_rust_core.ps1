<#
.SYNOPSIS
    Build the jarvis_core_rs PyO3 Rust extension and stage src/jarvis/jarvis_core_rs.pyd.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$ManifestPath = Join-Path $RepoRoot "crates\jarvis_core_rs\Cargo.toml"
$DllPath = Join-Path $RepoRoot "crates\jarvis_core_rs\target\release\jarvis_core_rs.dll"
$PydPath = Join-Path $RepoRoot "src\jarvis\jarvis_core_rs.pyd"

Write-Host "[rust-core] Building release extension: $ManifestPath"
$BuildOutput = & cargo build --release --manifest-path $ManifestPath 2>&1
$BuildExit = $LASTEXITCODE
$BuildOutput | ForEach-Object { Write-Host $_ }
if ($BuildExit -ne 0) {
    $BuildText = ($BuildOutput | Out-String)
    if ($BuildText -match "Application Control|os error 4551|WDAC|AppLocker") {
        Write-Warning "[rust-core] Windows Application Control / WDAC blocked executing Cargo build scripts (os error 4551). No .pyd was produced; pure-Python fallback remains active."
        exit 2
    }
    Write-Error "[rust-core] cargo build failed with exit code $BuildExit"
    exit $BuildExit
}

if (-not (Test-Path $DllPath)) {
    Write-Error "[rust-core] Expected output DLL not found: $DllPath"
    exit 1
}

Copy-Item -Path $DllPath -Destination $PydPath -Force
$SizeKB = [math]::Round((Get-Item $PydPath).Length / 1KB, 1)
Write-Host "[rust-core] Copied $DllPath -> $PydPath ($SizeKB KB)"

Write-Host "[rust-core] Probing import via uv run python..."
$ProbeScript = @'
import sys
try:
    import jarvis.jarvis_core_rs as m
except (ImportError, OSError) as exc:
    print(f"IMPORT_BLOCKED_OR_FAILED: {type(exc).__name__}: {exc}")
    sys.exit(2)

expected = [
    "downmix_to_mono_int16_bytes",
    "compute_rms_bytes",
    "resample_pcm16_bytes",
    "apply_fade_out_bytes",
    "RustPCMByteRingBuffer",
    "get_system_status_fast",
    "list_running_windows_fast",
    "get_volume_fast",
    "set_volume_fast",
    "set_mute_fast",
    "lock_workstation_fast",
    "suspend_system_fast",
    "contains_tamil_fast",
    "tamil_to_tanglish_fast",
    "has_action_claim_fast",
    "has_failure_ack_fast",
    "chunk_text_fast",
]
missing = [name for name in expected if not hasattr(m, name)]
if missing:
    print(f"MISSING_EXPORTS: {missing}")
    sys.exit(3)
print(f"IMPORT_OK: {len(expected)}/{len(expected)} exports present from {m.__file__}")
'@

Push-Location $RepoRoot
try {
    $ProbeOutput = & uv run python -c $ProbeScript 2>&1
    $ProbeExit = $LASTEXITCODE
    $ProbeOutput | ForEach-Object { Write-Host "[rust-core] $_" }

    if ($ProbeExit -eq 0) {
        Write-Host "[rust-core] Success: native extension loaded and verified."
        exit 0
    }
    elseif ($ProbeExit -eq 2) {
        $Text = ($ProbeOutput | Out-String)
        if ($Text -match "Application Control|4551|blocked|DLL load failed|WDAC|AppLocker") {
            Write-Warning "[rust-core] Windows Application Control / WDAC blocked loading unsigned jarvis_core_rs.pyd; pure-Python fallback remains active."
        }
        else {
            Write-Warning "[rust-core] Python failed to import jarvis_core_rs.pyd (exit $ProbeExit)."
        }
        exit 2
    }
    else {
        Write-Error "[rust-core] Probe failed with exit code $ProbeExit"
        exit $ProbeExit
    }
}
finally {
    Pop-Location
}
