use pyo3::exceptions::PyOSError;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use std::collections::HashMap;
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::sync::Mutex;
use windows::core::{BOOL, PCWSTR, PWSTR};
use windows::Win32::Foundation::{CloseHandle, FILETIME, HWND, LPARAM, RPC_E_CHANGED_MODE, S_FALSE, S_OK};
use windows::Win32::Media::Audio::Endpoints::IAudioEndpointVolume;
use windows::Win32::Media::Audio::{eConsole, eRender, IMMDeviceEnumerator, MMDeviceEnumerator};
use windows::Win32::Storage::FileSystem::GetDiskFreeSpaceExW;
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_ALL, COINIT_MULTITHREADED,
};
use windows::Win32::System::Power::{GetSystemPowerStatus, SetSuspendState, SYSTEM_POWER_STATUS};
use windows::Win32::System::Shutdown::LockWorkStation;
use windows::Win32::System::SystemInformation::{
    GetSystemInfo, GetTickCount64, GlobalMemoryStatusEx, MEMORYSTATUSEX, SYSTEM_INFO,
};
use windows::Win32::System::Threading::{
    GetSystemTimes, OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32,
    PROCESS_QUERY_LIMITED_INFORMATION,
};
use windows::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetWindowTextLengthW, GetWindowTextW, GetWindowThreadProcessId, IsWindowVisible,
};

const BYTES_PER_GIB: f64 = 1024.0 * 1024.0 * 1024.0;

static PREV_CPU_TIMES: Mutex<Option<(u64, u64, u64)>> = Mutex::new(None);

#[inline]
fn filetime_to_u64(ft: FILETIME) -> u64 {
    ((ft.dwHighDateTime as u64) << 32) | (ft.dwLowDateTime as u64)
}

#[inline]
fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

#[inline]
fn round2(v: f64) -> f64 {
    (v * 100.0).round() / 100.0
}

fn to_wide_null(s: &str) -> Vec<u16> {
    OsStr::new(s)
        .encode_wide()
        .chain(std::iter::once(0))
        .collect()
}

struct SystemStatusSnapshot {
    cpu_percent: f64,
    cpu_cores_logical: u32,
    ram_percent: f64,
    ram_used_gb: f64,
    ram_total_gb: f64,
    disk_percent: f64,
    disk_free_gb: f64,
    disk_total_gb: f64,
    disk_path: String,
    battery_percent: Option<i32>,
    battery_plugged: Option<bool>,
    uptime_seconds: f64,
}

fn collect_system_status(drive_root: &str) -> SystemStatusSnapshot {
    let mut idle_ft = FILETIME::default();
    let mut kernel_ft = FILETIME::default();
    let mut user_ft = FILETIME::default();
    let mut cpu_percent = 0.0_f64;

    if unsafe { GetSystemTimes(Some(&mut idle_ft), Some(&mut kernel_ft), Some(&mut user_ft)) }
        .is_ok()
    {
        let idle = filetime_to_u64(idle_ft);
        let kernel = filetime_to_u64(kernel_ft);
        let user = filetime_to_u64(user_ft);
        let mut prev = PREV_CPU_TIMES.lock().unwrap_or_else(|e| e.into_inner());
        if let Some((prev_idle, prev_kernel, prev_user)) = *prev {
            let idle_delta = idle.saturating_sub(prev_idle);
            let kernel_delta = kernel.saturating_sub(prev_kernel);
            let user_delta = user.saturating_sub(prev_user);
            let total = kernel_delta.saturating_add(user_delta);
            if total > 0 {
                let busy = total.saturating_sub(idle_delta);
                cpu_percent = round1(((busy as f64) / (total as f64) * 100.0).clamp(0.0, 100.0));
            }
        }
        *prev = Some((idle, kernel, user));
    }

    let mut sys_info = SYSTEM_INFO::default();
    unsafe { GetSystemInfo(&mut sys_info) };
    let cpu_cores_logical = sys_info.dwNumberOfProcessors.max(1);

    let mut mem = MEMORYSTATUSEX {
        dwLength: std::mem::size_of::<MEMORYSTATUSEX>() as u32,
        ..Default::default()
    };
    let (mut ram_percent, mut ram_used_gb, mut ram_total_gb) = (0.0, 0.0, 0.0);
    if unsafe { GlobalMemoryStatusEx(&mut mem) }.is_ok() && mem.ullTotalPhys > 0 {
        let total = mem.ullTotalPhys as f64;
        let avail = mem.ullAvailPhys as f64;
        let used = (total - avail).max(0.0);
        ram_total_gb = round2(total / BYTES_PER_GIB);
        ram_used_gb = round2(used / BYTES_PER_GIB);
        ram_percent = round1((used / total * 100.0).clamp(0.0, 100.0));
    }

    let disk_path = if drive_root.trim().is_empty() {
        "C:\\".to_owned()
    } else {
        drive_root.to_owned()
    };
    let wide_path = to_wide_null(&disk_path);
    let mut free_avail = 0u64;
    let mut total_bytes = 0u64;
    let mut total_free = 0u64;
    let (mut disk_percent, mut disk_free_gb, mut disk_total_gb) = (0.0, 0.0, 0.0);
    if unsafe {
        GetDiskFreeSpaceExW(
            PCWSTR(wide_path.as_ptr()),
            Some(&mut free_avail),
            Some(&mut total_bytes),
            Some(&mut total_free),
        )
    }
    .is_ok()
        && total_bytes > 0
    {
        let used = total_bytes.saturating_sub(total_free) as f64;
        disk_total_gb = round1((total_bytes as f64) / BYTES_PER_GIB);
        disk_free_gb = round1((total_free as f64) / BYTES_PER_GIB);
        disk_percent = round1((used / (total_bytes as f64) * 100.0).clamp(0.0, 100.0));
    }

    let mut sps = SYSTEM_POWER_STATUS::default();
    let (mut battery_percent, mut battery_plugged) = (None, None);
    if unsafe { GetSystemPowerStatus(&mut sps) }.is_ok()
        && sps.BatteryFlag != 128
        && sps.BatteryFlag != 255
        && sps.BatteryLifePercent <= 100
    {
        battery_percent = Some(sps.BatteryLifePercent as i32);
        battery_plugged = Some(sps.ACLineStatus == 1);
    }

    let uptime_seconds = unsafe { GetTickCount64() as f64 / 1000.0 };

    SystemStatusSnapshot {
        cpu_percent,
        cpu_cores_logical,
        ram_percent,
        ram_used_gb,
        ram_total_gb,
        disk_percent,
        disk_free_gb,
        disk_total_gb,
        disk_path,
        battery_percent,
        battery_plugged,
        uptime_seconds,
    }
}

#[pyfunction]
#[pyo3(signature = (drive_root="C:\\"))]
pub fn get_system_status_fast<'py>(
    py: Python<'py>,
    drive_root: &str,
) -> PyResult<Bound<'py, PyDict>> {
    let snap = py.detach(|| collect_system_status(drive_root));
    let dict = PyDict::new(py);
    dict.set_item("cpu_percent", snap.cpu_percent)?;
    dict.set_item("cpu_cores_logical", snap.cpu_cores_logical)?;
    dict.set_item("ram_percent", snap.ram_percent)?;
    dict.set_item("ram_used_gb", snap.ram_used_gb)?;
    dict.set_item("ram_total_gb", snap.ram_total_gb)?;
    dict.set_item("disk_percent", snap.disk_percent)?;
    dict.set_item("disk_free_gb", snap.disk_free_gb)?;
    dict.set_item("disk_total_gb", snap.disk_total_gb)?;
    dict.set_item("disk_path", snap.disk_path)?;
    dict.set_item("battery_percent", snap.battery_percent)?;
    dict.set_item("battery_plugged", snap.battery_plugged)?;
    dict.set_item("uptime_seconds", snap.uptime_seconds)?;
    Ok(dict)
}

struct WindowRow {
    hwnd: isize,
    pid: u32,
    title: String,
    process_name: String,
}

struct EnumCtx {
    raw: Vec<(isize, u32, String)>,
}

unsafe extern "system" fn enum_windows_proc(hwnd: HWND, lparam: LPARAM) -> BOOL {
    if !IsWindowVisible(hwnd).as_bool() {
        return BOOL(1);
    }
    let len = GetWindowTextLengthW(hwnd);
    if len <= 0 {
        return BOOL(1);
    }
    let mut buf = vec![0u16; (len as usize) + 1];
    let copied = GetWindowTextW(hwnd, &mut buf);
    if copied <= 0 {
        return BOOL(1);
    }
    let title = String::from_utf16_lossy(&buf[..copied as usize])
        .trim()
        .to_owned();
    if title.is_empty() {
        return BOOL(1);
    }
    let mut pid = 0u32;
    GetWindowThreadProcessId(hwnd, Some(&mut pid));
    if pid == 0 {
        return BOOL(1);
    }
    let ctx = &mut *(lparam.0 as *mut EnumCtx);
    ctx.raw.push((hwnd.0 as isize, pid, title));
    BOOL(1)
}

fn query_process_name(pid: u32) -> String {
    let handle = match unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) } {
        Ok(h) => h,
        Err(_) => return "unknown".to_owned(),
    };
    let mut buf = vec![0u16; 512];
    let mut size = buf.len() as u32;
    let res = unsafe {
        QueryFullProcessImageNameW(handle, PROCESS_NAME_WIN32, PWSTR(buf.as_mut_ptr()), &mut size)
    };
    let _ = unsafe { CloseHandle(handle) };
    if res.is_err() || size == 0 {
        return "unknown".to_owned();
    }
    let full = String::from_utf16_lossy(&buf[..size as usize]);
    full.rsplit(['\\', '/'])
        .next()
        .filter(|s| !s.is_empty())
        .unwrap_or("unknown")
        .to_owned()
}

fn collect_running_windows(query: &str) -> Vec<WindowRow> {
    let mut ctx = EnumCtx {
        raw: Vec::with_capacity(64),
    };
    let _ = unsafe { EnumWindows(Some(enum_windows_proc), LPARAM(&mut ctx as *mut EnumCtx as isize)) };

    let needle = query.trim().to_lowercase();
    let mut pid_cache: HashMap<u32, String> = HashMap::new();
    let mut rows = Vec::with_capacity(ctx.raw.len());

    for (hwnd, pid, title) in ctx.raw {
        let process_name = pid_cache
            .entry(pid)
            .or_insert_with(|| query_process_name(pid))
            .clone();
        if !needle.is_empty()
            && !title.to_lowercase().contains(&needle)
            && !process_name.to_lowercase().contains(&needle)
        {
            continue;
        }
        rows.push(WindowRow {
            hwnd,
            pid,
            title,
            process_name,
        });
    }
    rows
}

#[pyfunction]
#[pyo3(signature = (query=""))]
pub fn list_running_windows_fast<'py>(
    py: Python<'py>,
    query: &str,
) -> PyResult<Vec<Bound<'py, PyDict>>> {
    let rows = py.detach(|| collect_running_windows(query));
    let mut out = Vec::with_capacity(rows.len());
    for row in rows {
        let dict = PyDict::new(py);
        dict.set_item("hwnd", row.hwnd)?;
        dict.set_item("pid", row.pid)?;
        dict.set_item("title", row.title)?;
        dict.set_item("process_name", row.process_name)?;
        out.push(dict);
    }
    Ok(out)
}

struct ComGuard {
    should_uninit: bool,
}

impl ComGuard {
    fn init() -> Result<Self, String> {
        let hr = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
        if hr == S_OK || hr == S_FALSE {
            Ok(Self {
                should_uninit: true,
            })
        } else if hr == RPC_E_CHANGED_MODE {
            Ok(Self {
                should_uninit: false,
            })
        } else {
            Err(format!("CoInitializeEx failed: {hr:?}"))
        }
    }
}

impl Drop for ComGuard {
    fn drop(&mut self) {
        if self.should_uninit {
            unsafe { CoUninitialize() };
        }
    }
}

fn with_endpoint_volume<T, F>(f: F) -> Result<T, String>
where
    F: FnOnce(&IAudioEndpointVolume) -> Result<T, String>,
{
    let _com = ComGuard::init()?;
    let enumerator: IMMDeviceEnumerator =
        unsafe { CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL) }
            .map_err(|e| format!("CoCreateInstance(MMDeviceEnumerator) failed: {e}"))?;
    let device = unsafe { enumerator.GetDefaultAudioEndpoint(eRender, eConsole) }
        .map_err(|e| format!("No default audio output device: {e}"))?;
    let endpoint: IAudioEndpointVolume = unsafe { device.Activate(CLSCTX_ALL, None) }
        .map_err(|e| format!("Failed to activate IAudioEndpointVolume: {e}"))?;
    f(&endpoint)
}

#[inline]
fn scalar_to_percent(scalar: f32) -> i32 {
    (scalar * 100.0).round().clamp(0.0, 100.0) as i32
}

#[pyfunction]
pub fn get_volume_fast(py: Python<'_>) -> PyResult<(i32, bool)> {
    py.detach(|| {
        with_endpoint_volume(|ep| {
            let scalar = unsafe { ep.GetMasterVolumeLevelScalar() }
                .map_err(|e| format!("GetMasterVolumeLevelScalar failed: {e}"))?;
            let muted = unsafe { ep.GetMute() }
                .map_err(|e| format!("GetMute failed: {e}"))?
                .as_bool();
            Ok((scalar_to_percent(scalar), muted))
        })
    })
    .map_err(PyOSError::new_err)
}

#[pyfunction]
#[pyo3(signature = (level))]
pub fn set_volume_fast(py: Python<'_>, level: i32) -> PyResult<(i32, bool)> {
    let clamped = level.clamp(0, 100);
    py.detach(|| {
        with_endpoint_volume(|ep| {
            unsafe { ep.SetMasterVolumeLevelScalar(clamped as f32 / 100.0, std::ptr::null()) }
                .map_err(|e| format!("SetMasterVolumeLevelScalar failed: {e}"))?;
            let muted = unsafe { ep.GetMute() }
                .map_err(|e| format!("GetMute failed: {e}"))?
                .as_bool();
            Ok((clamped, muted))
        })
    })
    .map_err(PyOSError::new_err)
}

#[pyfunction]
#[pyo3(signature = (muted))]
pub fn set_mute_fast(py: Python<'_>, muted: bool) -> PyResult<(i32, bool)> {
    py.detach(|| {
        with_endpoint_volume(|ep| {
            unsafe { ep.SetMute(muted, std::ptr::null()) }
                .map_err(|e| format!("SetMute failed: {e}"))?;
            let scalar = unsafe { ep.GetMasterVolumeLevelScalar() }
                .map_err(|e| format!("GetMasterVolumeLevelScalar failed: {e}"))?;
            Ok((scalar_to_percent(scalar), muted))
        })
    })
    .map_err(PyOSError::new_err)
}

#[pyfunction]
pub fn lock_workstation_fast(py: Python<'_>) -> bool {
    py.detach(|| unsafe { LockWorkStation().is_ok() })
}

#[pyfunction]
pub fn suspend_system_fast(py: Python<'_>) -> bool {
    py.detach(|| unsafe { SetSuspendState(0, 1, 0) != 0 })
}
