"""Windows Bluetooth Hands-Free (HFP) diagnostics, service activation, and settings helpers."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any, Literal

from jarvis.config.logging_setup import get_logger

logger = get_logger("jarvis.audio.bt_hfp")

HfpEndpointState = Literal["active", "disabled", "not_present", "unplugged", "unknown"]

_DEVICE_STATE_MAP: dict[int, HfpEndpointState] = {
    1: "active",
    2: "disabled",
    4: "not_present",
    8: "unplugged",
}
_BLUETOOTH_SERVICE_DISABLE = 0
_BLUETOOTH_SERVICE_ENABLE = 1
_ERROR_NO_MORE_ITEMS = 259
_ERROR_SUCCESS = 0
_HFP_SERVICE_GUID_STR = "{0000111E-0000-1000-8000-00805F9B34FB}"
_MMDEVICES_ROOT = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio"
_PROP_ENDPOINT_DESC = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"
_PROP_DEVICE_NAME = "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"
_PROP_FRIENDLY_NAME = "{a45c254e-df1c-4efd-8020-67d146a850e0},14"
_PROP_BT_CONTAINER_NAME = "{026e516e-b814-414b-83cd-856d6fef4822},2"
_PROP_SST_BT_NAME = "{b3f8fa53-0004-438e-9003-51a46e139bfc},26"


@dataclass(frozen=True)
class HfpDiagnosis:
    """Snapshot of Windows Bluetooth Hands-Free (HFP) endpoint state for a target headset."""

    target_name: str
    capture_state: HfpEndpointState
    capture_state_code: int
    hfp_render_state: HfpEndpointState = "unknown"
    a2dp_render_state: HfpEndpointState = "unknown"
    btag_service_status: str = "unknown"
    bt_address: str = ""
    capture_label: str = ""
    sco_support_type: int | None = None
    summary: str = ""
    hint: str = ""

    @property
    def mic_active(self) -> bool:
        """Return True when the Bluetooth Hands-Free microphone endpoint is active."""
        return self.capture_state == "active"

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_name": self.target_name,
            "capture_state": self.capture_state,
            "capture_state_code": self.capture_state_code,
            "hfp_render_state": self.hfp_render_state,
            "a2dp_render_state": self.a2dp_render_state,
            "btag_service_status": self.btag_service_status,
            "bt_address": self.bt_address,
            "capture_label": self.capture_label,
            "sco_support_type": self.sco_support_type,
            "summary": self.summary,
            "hint": self.hint,
            "mic_active": self.mic_active,
        }


def _state_from_code(code: int) -> HfpEndpointState:
    if code <= 0:
        return "unknown"
    # MMDevice DeviceState is a bitmask; active=1 takes precedence if present.
    for bit in (1, 2, 4, 8):
        if code == bit or (code & bit and bit == 1):
            return _DEVICE_STATE_MAP[bit]
    return "unknown"


def _summarize_hfp(
    target_name: str,
    capture_state: HfpEndpointState,
    a2dp_state: HfpEndpointState,
    sco_support_type: int | None = None,
) -> tuple[str, str]:
    if capture_state == "active":
        return (
            f"Earbuds microphone ready ({target_name}).",
            "Windows Hands-Free mic is active and ready for voice capture.",
        )
    if capture_state == "disabled":
        return (
            f"Earbuds microphone is disabled in Windows ({target_name}).",
            "Open Sound Recording settings, right-click Headset, and click Enable.",
        )
    if capture_state == "not_present":
        if a2dp_state == "active" and sco_support_type == 2:
            return (
                f"Connected for stereo audio only ({target_name}); "
                "Intel SST SCO offload is blocking the mic.",
                "Intel Bluetooth SCO offload is enabled (Sco Support Type=2), which blocks "
                "Hands-Free mics on mismatched Intel SST drivers. Run "
                "scripts/fix_bt_sco_offload.ps1 as Administrator and Restart your PC.",
            )
        if a2dp_state == "active":
            return (
                f"Connected for stereo audio only ({target_name}); Hands-Free mic is inactive.",
                "Click Connect Earbuds Mic (HFP). If it stays inactive, disconnect the earbuds "
                "from your phone or toggle Hands-Free Telephony in Bluetooth Settings.",
            )
        return (
            f"Earbuds microphone is not connected ({target_name}).",
            "Turn on or reconnect your earbuds in Windows Bluetooth Settings, then rescan.",
        )
    if capture_state == "unplugged":
        return (
            f"Earbuds microphone is unplugged/disconnected ({target_name}).",
            "Keep the earbuds out of the case and connected to this PC.",
        )
    return (
        f"Earbuds microphone endpoint not detected ({target_name}).",
        "Pair your earbuds in Windows Bluetooth Settings and click Refresh Devices.",
    )


def _scan_mmdevices_branch(
    branch: Literal["Capture", "Render"],
    target_name: str,
) -> list[tuple[int, str, str]]:
    """Read (DeviceState, endpoint_desc, device_name) tuples matching target_name from winreg."""
    if sys.platform != "win32":
        return []
    import winreg

    needle = target_name.strip().lower()
    if not needle:
        return []

    matches: list[tuple[int, str, str]] = []
    root_path = rf"{_MMDEVICES_ROOT}\{branch}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root_path) as branch_key:
            sub_count = winreg.QueryInfoKey(branch_key)[0]
            for idx in range(sub_count):
                try:
                    sub_name = winreg.EnumKey(branch_key, idx)
                    with winreg.OpenKey(branch_key, sub_name) as dev_key:
                        try:
                            state_val, _ = winreg.QueryValueEx(dev_key, "DeviceState")
                            state_code = int(state_val)
                        except OSError:
                            state_code = 0
                        with winreg.OpenKey(dev_key, "Properties") as props_key:
                            desc = _read_reg_str(props_key, _PROP_ENDPOINT_DESC)
                            dev_name = _read_reg_str(props_key, _PROP_DEVICE_NAME)
                            friendly = _read_reg_str(props_key, _PROP_FRIENDLY_NAME)
                            bt_name = _read_reg_str(props_key, _PROP_BT_CONTAINER_NAME)
                            sst_name = _read_reg_str(props_key, _PROP_SST_BT_NAME)
                        combined = f"{desc} {dev_name} {friendly} {bt_name} {sst_name}".lower()
                        if needle in combined:
                            display_dev = bt_name or sst_name or dev_name
                            label = friendly or (
                                f"{desc} ({display_dev})" if desc and display_dev else display_dev
                            )
                            matches.append((state_code, desc, label.strip()))
                except OSError:
                    continue
    except OSError as exc:
        logger.debug("mmdevices_reg_scan_failed", branch=branch, error=str(exc))
    return matches


def _read_reg_str(key: Any, value_name: str) -> str:
    import winreg

    try:
        raw, _ = winreg.QueryValueEx(key, value_name)
        return str(raw or "").strip()
    except OSError:
        return ""


def _query_btag_service_status() -> str:
    if sys.platform != "win32":
        return "unsupported"
    try:
        import win32serviceutil

        status = win32serviceutil.QueryServiceStatus("BTAGService")[1]
        return "running" if status == 4 else f"state_{status}"
    except Exception:
        return "unknown"


def _read_intel_bt_sco_support_type() -> int | None:
    """Read Intel Wireless Bluetooth (VID_8087*) Sco Support Type without modifying HKLM."""
    if sys.platform != "win32":
        return None
    import winreg

    usb_root = r"SYSTEM\CurrentControlSet\Enum\USB"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, usb_root) as root_key:
            vid_count = winreg.QueryInfoKey(root_key)[0]
            for i in range(vid_count):
                try:
                    vid_name = winreg.EnumKey(root_key, i)
                except OSError:
                    continue
                if not vid_name.upper().startswith("VID_8087"):
                    continue
                try:
                    with winreg.OpenKey(root_key, vid_name) as vid_key:
                        inst_count = winreg.QueryInfoKey(vid_key)[0]
                        for j in range(inst_count):
                            try:
                                inst_name = winreg.EnumKey(vid_key, j)
                                params_sub = rf"{inst_name}\Device Parameters"
                                with winreg.OpenKey(vid_key, params_sub) as params_key:
                                    val, _ = winreg.QueryValueEx(params_key, "Sco Support Type")
                                    return int(val)
                            except OSError:
                                continue
                except OSError:
                    continue
    except OSError as exc:
        logger.debug("intel_sco_support_type_read_failed", error=str(exc))
    return None


def diagnose_hfp_endpoint(
    target_name: str,
    *,
    capture_rows: list[tuple[int, str, str]] | None = None,
    render_rows: list[tuple[int, str, str]] | None = None,
    btag_status: str | None = None,
    sco_support_type: int | None = None,
) -> HfpDiagnosis:
    """Fast registry-based diagnosis of Windows Bluetooth Hands-Free endpoints."""
    clean_target = (target_name or "OnePlus Nord Buds 4 Pro").strip()
    cap_matches = (
        capture_rows
        if capture_rows is not None
        else _scan_mmdevices_branch("Capture", clean_target)
    )
    ren_matches = (
        render_rows
        if render_rows is not None
        else _scan_mmdevices_branch("Render", clean_target)
    )
    svc_status = btag_status if btag_status is not None else _query_btag_service_status()
    sco_type = (
        sco_support_type
        if sco_support_type is not None or capture_rows is not None
        else _read_intel_bt_sco_support_type()
    )

    # Prefer active capture row if multiple exist.
    cap_state_code = 0
    cap_label = ""
    if cap_matches:
        ranked_cap = sorted(
            cap_matches,
            key=lambda r: (0 if r[0] == 1 else (1 if r[0] == 2 else 2)),
        )
        cap_state_code = int(ranked_cap[0][0])
        cap_label = ranked_cap[0][2]
    cap_state = _state_from_code(cap_state_code)

    a2dp_state: HfpEndpointState = "unknown"
    hfp_ren_state: HfpEndpointState = "unknown"
    for code, desc, label in ren_matches:
        low = f"{desc} {label}".lower()
        st = _state_from_code(int(code))
        if "hands-free" in low or "headset" in low:
            if hfp_ren_state != "active":
                hfp_ren_state = st
        elif ("headphones" in low or a2dp_state == "unknown") and a2dp_state != "active":
            a2dp_state = st

    summary, hint = _summarize_hfp(clean_target, cap_state, a2dp_state, sco_type)
    return HfpDiagnosis(
        target_name=clean_target,
        capture_state=cap_state,
        capture_state_code=cap_state_code,
        hfp_render_state=hfp_ren_state,
        a2dp_render_state=a2dp_state,
        btag_service_status=svc_status,
        capture_label=cap_label,
        sco_support_type=sco_type,
        summary=summary,
        hint=hint,
    )


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.wintypes.DWORD),
        ("Data2", ctypes.wintypes.WORD),
        ("Data3", ctypes.wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _SYSTEMTIME(ctypes.Structure):
    _fields_ = [
        ("wYear", ctypes.wintypes.WORD),
        ("wMonth", ctypes.wintypes.WORD),
        ("wDayOfWeek", ctypes.wintypes.WORD),
        ("wDay", ctypes.wintypes.WORD),
        ("wHour", ctypes.wintypes.WORD),
        ("wMinute", ctypes.wintypes.WORD),
        ("wSecond", ctypes.wintypes.WORD),
        ("wMilliseconds", ctypes.wintypes.WORD),
    ]


class _BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.wintypes.DWORD),
        ("fReturnAuthenticated", ctypes.wintypes.BOOL),
        ("fReturnRemembered", ctypes.wintypes.BOOL),
        ("fReturnUnknown", ctypes.wintypes.BOOL),
        ("fReturnConnected", ctypes.wintypes.BOOL),
        ("fIssueInquiry", ctypes.wintypes.BOOL),
        ("cTimeoutMultiplier", ctypes.c_ubyte),
        ("hRadio", ctypes.wintypes.HANDLE),
    ]


class _BLUETOOTH_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.wintypes.DWORD),
        ("Address", ctypes.c_uint64),
        ("ulClassofDevice", ctypes.wintypes.ULONG),
        ("fConnected", ctypes.wintypes.BOOL),
        ("fRemembered", ctypes.wintypes.BOOL),
        ("fAuthenticated", ctypes.wintypes.BOOL),
        ("stLastSeen", _SYSTEMTIME),
        ("stLastUsed", _SYSTEMTIME),
        ("szName", ctypes.c_wchar * 248),
    ]


def _handsfree_service_guid() -> _GUID:
    return _GUID(
        0x0000111E,
        0x0000,
        0x1000,
        (ctypes.c_ubyte * 8)(0x80, 0x00, 0x00, 0x80, 0x5F, 0x9B, 0x34, 0xFB),
    )


def _toggle_bt_hfp_service_win32(target_name: str) -> tuple[bool, str, str]:
    """Best-effort cycle of Hands-Free AG via bthprops.cpl; returns (ok, bt_addr, detail)."""
    if sys.platform != "win32":
        return False, "", "Hands-Free activation is Windows-only."

    needle = target_name.strip().lower()
    if not needle:
        return False, "", "Target Bluetooth device name is empty."

    try:
        bth = ctypes.WinDLL("bthprops.cpl")
    except OSError as exc:
        return False, "", f"bthprops.cpl unavailable: {exc}"

    bth.BluetoothFindFirstDevice.argtypes = [
        ctypes.POINTER(_BLUETOOTH_DEVICE_SEARCH_PARAMS),
        ctypes.POINTER(_BLUETOOTH_DEVICE_INFO),
    ]
    bth.BluetoothFindFirstDevice.restype = ctypes.wintypes.HANDLE
    bth.BluetoothFindNextDevice.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(_BLUETOOTH_DEVICE_INFO),
    ]
    bth.BluetoothFindNextDevice.restype = ctypes.wintypes.BOOL
    bth.BluetoothFindDeviceClose.argtypes = [ctypes.wintypes.HANDLE]
    bth.BluetoothFindDeviceClose.restype = ctypes.wintypes.BOOL
    bth.BluetoothSetServiceState.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(_BLUETOOTH_DEVICE_INFO),
        ctypes.POINTER(_GUID),
        ctypes.wintypes.DWORD,
    ]
    bth.BluetoothSetServiceState.restype = ctypes.wintypes.DWORD

    params = _BLUETOOTH_DEVICE_SEARCH_PARAMS()
    params.dwSize = ctypes.sizeof(params)
    params.fReturnAuthenticated = True
    params.fReturnRemembered = True
    params.fReturnUnknown = False
    params.fReturnConnected = True
    params.fIssueInquiry = False
    params.cTimeoutMultiplier = 0
    params.hRadio = None

    info = _BLUETOOTH_DEVICE_INFO()
    info.dwSize = ctypes.sizeof(info)

    handle = bth.BluetoothFindFirstDevice(ctypes.byref(params), ctypes.byref(info))
    if not handle:
        return False, "", f"Paired Bluetooth device '{target_name}' was not found."

    matched_info: _BLUETOOTH_DEVICE_INFO | None = None
    try:
        while True:
            name_low = str(info.szName or "").strip().lower()
            if name_low == needle or needle in name_low or (
                len(name_low) >= 8 and name_low in needle
            ):
                matched_info = _BLUETOOTH_DEVICE_INFO()
                ctypes.memmove(ctypes.byref(matched_info), ctypes.byref(info), ctypes.sizeof(info))
                break
            if not bth.BluetoothFindNextDevice(handle, ctypes.byref(info)):
                break
    finally:
        bth.BluetoothFindDeviceClose(handle)

    if matched_info is None:
        return False, "", f"Paired Bluetooth device '{target_name}' was not found."

    bt_addr = f"{int(matched_info.Address):012X}"
    guid = _handsfree_service_guid()
    err_off = int(
        bth.BluetoothSetServiceState(
            None,
            ctypes.byref(matched_info),
            ctypes.byref(guid),
            _BLUETOOTH_SERVICE_DISABLE,
        )
    )
    time.sleep(0.35)
    err_on = int(
        bth.BluetoothSetServiceState(
            None,
            ctypes.byref(matched_info),
            ctypes.byref(guid),
            _BLUETOOTH_SERVICE_ENABLE,
        )
    )
    logger.info(
        "bt_hfp_service_cycled",
        target=target_name,
        bt_addr=bt_addr,
        err_off=err_off,
        err_on=err_on,
    )
    if err_on != _ERROR_SUCCESS:
        return (
            False,
            bt_addr,
            f"Windows rejected Hands-Free activation (Win32 error {err_on}).",
        )
    return True, bt_addr, f"Cycled Hands-Free AG service ({_HFP_SERVICE_GUID_STR})."


def activate_handsfree_service(
    target_name: str,
    *,
    poll_timeout_s: float = 6.0,
    poll_interval_s: float = 0.5,
) -> tuple[bool, HfpDiagnosis]:
    """Attempt to activate the Bluetooth Hands-Free mic endpoint and poll until active."""
    initial = diagnose_hfp_endpoint(target_name)
    if initial.mic_active:
        return True, initial

    ok_toggle, bt_addr, detail = _toggle_bt_hfp_service_win32(target_name)
    if not ok_toggle:
        updated = HfpDiagnosis(
            target_name=initial.target_name,
            capture_state=initial.capture_state,
            capture_state_code=initial.capture_state_code,
            hfp_render_state=initial.hfp_render_state,
            a2dp_render_state=initial.a2dp_render_state,
            btag_service_status=initial.btag_service_status,
            bt_address=bt_addr,
            capture_label=initial.capture_label,
            sco_support_type=initial.sco_support_type,
            summary=initial.summary,
            hint=f"{detail} {initial.hint}".strip(),
        )
        return False, updated

    deadline = time.monotonic() + max(0.5, poll_timeout_s)
    latest = initial
    while time.monotonic() < deadline:
        time.sleep(max(0.1, poll_interval_s))
        latest = diagnose_hfp_endpoint(target_name)
        if latest.mic_active:
            return True, HfpDiagnosis(
                target_name=latest.target_name,
                capture_state=latest.capture_state,
                capture_state_code=latest.capture_state_code,
                hfp_render_state=latest.hfp_render_state,
                a2dp_render_state=latest.a2dp_render_state,
                btag_service_status=latest.btag_service_status,
                bt_address=bt_addr,
                capture_label=latest.capture_label,
                sco_support_type=latest.sco_support_type,
                summary=latest.summary,
                hint=latest.hint,
            )

    post_hint = (
        latest.hint
        if (latest.sco_support_type == 2 and latest.capture_state == "not_present")
        else (
            f"Windows accepted the Hands-Free service cycle, but '{latest.capture_state}' "
            "persists (common on Intel SST Bluetooth offload). Open Bluetooth Settings, "
            "Remove device and Re-pair your earbuds (or toggle Handsfree Telephony in "
            "Device Properties)."
        )
    )
    return False, HfpDiagnosis(
        target_name=latest.target_name,
        capture_state=latest.capture_state,
        capture_state_code=latest.capture_state_code,
        hfp_render_state=latest.hfp_render_state,
        a2dp_render_state=latest.a2dp_render_state,
        btag_service_status=latest.btag_service_status,
        bt_address=bt_addr,
        capture_label=latest.capture_label,
        sco_support_type=latest.sco_support_type,
        summary=latest.summary,
        hint=post_hint,
    )


def open_windows_bluetooth_settings() -> bool:
    """Open Windows Bluetooth settings page safely."""
    if sys.platform != "win32":
        return False
    try:
        subprocess.Popen(["cmd.exe", "/c", "start", "", "ms-settings:bluetooth"])  # noqa: S607
        return True
    except Exception as exc:
        logger.warning("open_bt_settings_failed", error=str(exc))
        return False


def open_windows_sound_recording() -> bool:
    """Open Windows Sound Control Panel directly on the Recording tab."""
    if sys.platform != "win32":
        return False
    try:
        subprocess.Popen(["control.exe", "mmsys.cpl,,1"])  # noqa: S607
        return True
    except Exception as exc:
        logger.warning("open_sound_recording_failed", error=str(exc))
        return False


__all__ = [
    "HfpDiagnosis",
    "HfpEndpointState",
    "activate_handsfree_service",
    "diagnose_hfp_endpoint",
    "open_windows_bluetooth_settings",
    "open_windows_sound_recording",
]
