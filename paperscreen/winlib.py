"""Raw Win32 API bindings for PaperScreen (ctypes only, no dependencies).

All kernel32/user32/gdi32/dxva2/Magnification interop lives here. Import this
module only on Windows. Functions raise PaperAPIError with GetLastError info.
"""

from __future__ import annotations

import contextlib
import ctypes
import sys
from ctypes import wintypes
from typing import Iterator, List, Optional, Tuple

IS_WINDOWS = sys.platform == "win32"


class PaperAPIError(RuntimeError):
    """Raised when a Win32 call fails; message includes GetLastError."""


def _last_error(msg: str) -> PaperAPIError:
    code = ctypes.GetLastError()
    return PaperAPIError(f"{msg} (Win32 error {code})")


# ---------------------------------------------------------------------------
# Structures
# ---------------------------------------------------------------------------

class MAGCOLOREFFECT(ctypes.Structure):
    _fields_ = [("transform", (ctypes.c_float * 5) * 5)]


class PHYSICAL_MONITOR(ctypes.Structure):
    _fields_ = [
        ("hPhysicalMonitor", wintypes.HANDLE),
        ("szPhysicalMonitorDescription", wintypes.WCHAR * 128),
    ]


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", wintypes.WCHAR * 32),
        ("DeviceString", wintypes.WCHAR * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", wintypes.WCHAR * 128),
        ("DeviceKey", wintypes.WCHAR * 128),
    ]

# Backwards compatibility alias
DISPLAY_DEVICE = DISPLAY_DEVICEW


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


class PhysicalMonitorHandle(tuple):
    """Tuple subclass (handle, description) with optional .device_id attribute for stable identity."""

    _device_id: str

    def __new__(cls, handle: int, description: str, device_id: str = ""):
        return super().__new__(cls, (handle, description))

    def __init__(self, handle: int, description: str, device_id: str = ""):
        self._device_id = str(device_id or "")

    @property
    def handle(self) -> int:
        return self[0]

    @property
    def description(self) -> str:
        return self[1]

    @property
    def device_id(self) -> str:
        return self._device_id


# ---------------------------------------------------------------------------
# DLL loading (lazy so import on non-Windows doesn't explode)
# ---------------------------------------------------------------------------

_kernel32: Optional[ctypes.WinDLL] = None
_user32: Optional[ctypes.WinDLL] = None
_dxva2: Optional[ctypes.WinDLL] = None
_mag: Optional[ctypes.WinDLL] = None
_gdi32: Optional[ctypes.WinDLL] = None
_shell32: Optional[ctypes.WinDLL] = None
_dwmapi: Optional[ctypes.WinDLL] = None


def _require_windows(api_name: str = "Win32 API") -> None:
    if not IS_WINDOWS or not hasattr(ctypes, "WinDLL"):
        raise PaperAPIError(f"{api_name} is only available on Windows")


def kernel32() -> ctypes.WinDLL:
    global _kernel32
    _require_windows("kernel32")
    if _kernel32 is None:
        _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        _kernel32.CreateMutexW.restype = wintypes.HANDLE
        _kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        _kernel32.OpenMutexW.restype = wintypes.HANDLE
        _kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
        _kernel32.ReleaseMutex.restype = wintypes.BOOL
        _kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        _kernel32.WaitForSingleObject.restype = wintypes.DWORD
        _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        _kernel32.CloseHandle.restype = wintypes.BOOL
        _kernel32.GetLastError.argtypes = []
        _kernel32.GetLastError.restype = wintypes.DWORD
        _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        _kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        if hasattr(_kernel32, "GetTickCount64"):
            _kernel32.GetTickCount64.argtypes = []
            _kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        _kernel32.OpenProcess.restype = wintypes.HANDLE
        _kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        _kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        if hasattr(_kernel32, "QueryFullProcessImageNameW"):
            _kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
            _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    return _kernel32


def user32() -> ctypes.WinDLL:
    global _user32
    _require_windows("user32")
    if _user32 is None:
        _user32 = ctypes.WinDLL("user32", use_last_error=True)
        _user32.GetDC.argtypes = [wintypes.HWND]
        _user32.GetDC.restype = wintypes.HDC
        _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        _user32.ReleaseDC.restype = ctypes.c_int
        _user32.GetLastInputInfo.argtypes = [ctypes.c_void_p]
        _user32.GetLastInputInfo.restype = wintypes.BOOL
        _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        _user32.GetCursorPos.restype = wintypes.BOOL
        _user32.CreateIconIndirect.argtypes = [ctypes.c_void_p]
        _user32.CreateIconIndirect.restype = wintypes.HICON
        _user32.DestroyIcon.argtypes = [wintypes.HICON]
        _user32.DestroyIcon.restype = wintypes.BOOL
        _user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        _user32.RegisterHotKey.restype = wintypes.BOOL
        _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        _user32.UnregisterHotKey.restype = wintypes.BOOL
        _user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        _user32.FindWindowW.restype = wintypes.HWND
        _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        _user32.PostMessageW.restype = wintypes.BOOL
        _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        _user32.SetForegroundWindow.restype = wintypes.BOOL
        _user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
        _user32.TrackPopupMenu.restype = wintypes.BOOL
        _user32.CreatePopupMenu.argtypes = []
        _user32.CreatePopupMenu.restype = wintypes.HMENU
        _user32.DestroyMenu.argtypes = [wintypes.HMENU]
        _user32.DestroyMenu.restype = wintypes.BOOL
        _user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        _user32.AppendMenuW.restype = wintypes.BOOL
        _user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        _user32.DefWindowProcW.restype = ctypes.c_ssize_t
        _user32.PostQuitMessage.argtypes = [ctypes.c_int]
        _user32.PostQuitMessage.restype = None
        _user32.DestroyWindow.argtypes = [wintypes.HWND]
        _user32.DestroyWindow.restype = wintypes.BOOL
        _user32.RegisterClassExW.argtypes = [ctypes.c_void_p]
        _user32.RegisterClassExW.restype = wintypes.ATOM
        _user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        _user32.CreateWindowExW.restype = wintypes.HWND
    return _user32


def gdi32() -> ctypes.WinDLL:
    global _gdi32
    _require_windows("gdi32")
    if _gdi32 is None:
        _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        _gdi32.CreateCompatibleDC.restype = wintypes.HDC
        _gdi32.DeleteDC.argtypes = [wintypes.HDC]
        _gdi32.DeleteDC.restype = wintypes.BOOL
        _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        _gdi32.DeleteObject.restype = wintypes.BOOL
        _gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
        _gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        _gdi32.CreateDCW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p]
        _gdi32.CreateDCW.restype = wintypes.HDC
        _gdi32.GetDeviceGammaRamp.argtypes = [wintypes.HDC, ctypes.c_void_p]
        _gdi32.GetDeviceGammaRamp.restype = wintypes.BOOL
        _gdi32.SetDeviceGammaRamp.argtypes = [wintypes.HDC, ctypes.c_void_p]
        _gdi32.SetDeviceGammaRamp.restype = wintypes.BOOL
    return _gdi32


def dxva2() -> ctypes.WinDLL:
    global _dxva2
    _require_windows("dxva2")
    if _dxva2 is None:
        _dxva2 = ctypes.WinDLL("dxva2", use_last_error=True)
    return _dxva2


def magnification() -> ctypes.WinDLL:
    global _mag
    _require_windows("Magnification")
    if _mag is None:
        _mag = ctypes.WinDLL("Magnification", use_last_error=True)
    return _mag


def shell32() -> ctypes.WinDLL:
    global _shell32
    _require_windows("shell32")
    if _shell32 is None:
        _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    return _shell32


def dwmapi() -> ctypes.WinDLL:
    global _dwmapi
    _require_windows("dwmapi")
    if _dwmapi is None:
        _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    return _dwmapi


# ---------------------------------------------------------------------------
# Magnification API (color engine)
# ---------------------------------------------------------------------------

_mag_initialized = False


def mag_initialize() -> bool:
    """MagInitialize(); idempotent."""
    global _mag_initialized
    dll = magnification()
    dll.MagInitialize.restype = wintypes.BOOL
    ok = bool(dll.MagInitialize())
    if ok:
        _mag_initialized = True
    return ok


def mag_uninitialize() -> bool:
    """MagUninitialize(); idempotent."""
    global _mag_initialized
    if not _mag_initialized:
        return True
    dll = magnification()
    dll.MagUninitialize.restype = wintypes.BOOL
    ok = bool(dll.MagUninitialize())
    _mag_initialized = not ok
    return ok


def _matrix_to_struct(matrix) -> MAGCOLOREFFECT:
    if len(matrix) != 5 or any(len(row) != 5 for row in matrix):
        raise PaperAPIError("matrix must be 5x5")
    eff = MAGCOLOREFFECT()
    for r in range(5):
        for c in range(5):
            eff.transform[r][c] = matrix[r][c]
    return eff


def mag_set_color_effect(matrix) -> bool:
    """MagSetFullscreenColorEffect with a 5x5 python matrix."""
    dll = magnification()
    dll.MagSetFullscreenColorEffect.restype = wintypes.BOOL
    dll.MagSetFullscreenColorEffect.argtypes = [ctypes.POINTER(MAGCOLOREFFECT)]
    if not _mag_initialized and not mag_initialize():
        raise _last_error("MagInitialize failed")
    eff = _matrix_to_struct(matrix)
    ok = bool(dll.MagSetFullscreenColorEffect(ctypes.byref(eff)))
    if not ok:
        raise _last_error("MagSetFullscreenColorEffect failed")
    return True


def mag_get_color_effect():
    """MagGetFullscreenColorEffect -> 5x5 python matrix (or None if fail)."""
    dll = magnification()
    try:
        dll.MagGetFullscreenColorEffect.argtypes = [ctypes.POINTER(MAGCOLOREFFECT)]
        dll.MagGetFullscreenColorEffect.restype = wintypes.BOOL
    except AttributeError:
        return None
    if not _mag_initialized and not mag_initialize():
        return None
    eff = MAGCOLOREFFECT()
    ok = bool(dll.MagGetFullscreenColorEffect(ctypes.byref(eff)))
    if not ok:
        return None
    return [[eff.transform[r][c] for c in range(5)] for r in range(5)]


# ---------------------------------------------------------------------------
# Physical monitors / DDC-CI (dxva2)
# ---------------------------------------------------------------------------

MONITOR_DEFAULTTOPRIMARY = 1
MONITOR_DEFAULTTONEAREST = 2


def enum_monitor_handles() -> List[Tuple[wintypes.HMONITOR, wintypes.HDC, wintypes.LPRECT]]:
    """Return list of (hMonitor, hdcMonitor, lprect) for all monitors."""
    _require_windows("EnumDisplayMonitors")
    result: List[Tuple[wintypes.HMONITOR, wintypes.HDC, wintypes.LPRECT]] = []
    EnumProc = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, wintypes.LPRECT, wintypes.LPARAM
    )

    def _cb(hMonitor, hdcMonitor, lprect, lParam):
        result.append((hMonitor, hdcMonitor, lprect))
        return True

    cb = EnumProc(_cb)
    if not user32().EnumDisplayMonitors(0, None, cb, 0):
        raise _last_error("EnumDisplayMonitors failed")
    return result


def get_physical_monitors() -> List[PhysicalMonitorHandle]:
    """Open physical monitors via DDC. Returns [PhysicalMonitorHandle(handle, description, device_id)].

    Handles must be released via destroy_physical_monitors().
    Guarantees that already-opened handles are destroyed if enumeration fails.
    """
    out: List[PhysicalMonitorHandle] = []
    try:
        u32 = user32()
        for hmon, _hdc, _rect in enum_monitor_handles():
            device_id = ""
            try:
                mi = MONITORINFOEXW()
                mi.cbSize = ctypes.sizeof(mi)
                u32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
                u32.GetMonitorInfoW.restype = wintypes.BOOL
                if u32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    dd = DISPLAY_DEVICEW()
                    dd.cb = ctypes.sizeof(dd)
                    u32.EnumDisplayDevicesW.argtypes = [
                        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD
                    ]
                    u32.EnumDisplayDevicesW.restype = wintypes.BOOL
                    if u32.EnumDisplayDevicesW(mi.szDevice, 0, ctypes.byref(dd), 0):
                        device_id = str(dd.DeviceID or "")
            except Exception:
                device_id = ""

            count = wintypes.DWORD()
            dll = dxva2()
            dll.GetNumberOfPhysicalMonitorsFromHMONITOR.restype = wintypes.BOOL
            dll.GetNumberOfPhysicalMonitorsFromHMONITOR.argtypes = [
                wintypes.HMONITOR, ctypes.POINTER(wintypes.DWORD)
            ]
            if not dll.GetNumberOfPhysicalMonitorsFromHMONITOR(hmon, ctypes.byref(count)):
                continue
            if count.value == 0:
                continue
            arr = (PHYSICAL_MONITOR * count.value)()
            dll.GetPhysicalMonitorsFromHMONITOR.restype = wintypes.BOOL
            dll.GetPhysicalMonitorsFromHMONITOR.argtypes = [
                wintypes.HMONITOR, wintypes.DWORD, ctypes.POINTER(PHYSICAL_MONITOR)
            ]
            if not dll.GetPhysicalMonitorsFromHMONITOR(hmon, count.value, arr):
                continue
            for i in range(count.value):
                desc = arr[i].szPhysicalMonitorDescription or "?"
                out.append(PhysicalMonitorHandle(arr[i].hPhysicalMonitor, desc, device_id))
        return out
    except Exception:
        if out:
            destroy_physical_monitors([h for h, _ in out])
        raise


def destroy_physical_monitors(handles: List[int]) -> bool:
    """Safely destroy physical monitor handles. Returns True if successful."""
    if not handles:
        return True
    try:
        dll = dxva2()
        arr = (PHYSICAL_MONITOR * len(handles))()
        for i, h in enumerate(handles):
            arr[i].hPhysicalMonitor = h
        dll.DestroyPhysicalMonitors.restype = wintypes.BOOL
        dll.DestroyPhysicalMonitors.argtypes = [wintypes.DWORD, ctypes.POINTER(PHYSICAL_MONITOR)]
        return bool(dll.DestroyPhysicalMonitors(len(handles), arr))
    except Exception:
        return False


@contextlib.contextmanager
def open_physical_monitors() -> Iterator[List[Tuple[int, str]]]:
    """Context manager for opened physical monitors ensuring handles are destroyed on exit."""
    monitors: List[Tuple[int, str]] = []
    try:
        monitors = get_physical_monitors()
        yield monitors
    finally:
        if monitors:
            destroy_physical_monitors([h for h, _ in monitors])


def ddc_get_raw_brightness(handle: int) -> Optional[Tuple[int, int, int]]:
    """GetMonitorBrightness(handle) -> (minimum, current, maximum) or None on failure."""
    dll = dxva2()
    dll.GetMonitorBrightness.restype = wintypes.BOOL
    dll.GetMonitorBrightness.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
    ]
    minimum = wintypes.DWORD()
    current = wintypes.DWORD()
    maximum = wintypes.DWORD()
    if not dll.GetMonitorBrightness(handle, ctypes.byref(minimum), ctypes.byref(current), ctypes.byref(maximum)):
        return None
    return (minimum.value, current.value, maximum.value)


def ddc_get_brightness(handle: int) -> Optional[int]:
    """GetMonitorBrightness(handle) -> current percentage (0..100) or None on failure."""
    raw = ddc_get_raw_brightness(handle)
    if raw is None:
        return None
    lo, cur, hi = raw
    if hi <= lo:
        return max(0, min(100, cur))
    return int(round((cur - lo) * 100.0 / (hi - lo)))


def ddc_set_brightness(handle: int, level: int) -> bool:
    """SetMonitorBrightness(handle, level 0..100) mapped onto the monitor's native range."""
    level = max(0, min(100, int(level)))
    raw = ddc_get_raw_brightness(handle)
    if raw is not None:
        lo, _cur, hi = raw
        if hi > lo:
            target = int(round(lo + (level / 100.0) * (hi - lo)))
            device_val = max(lo, min(hi, target))
        else:
            device_val = level
    else:
        device_val = level

    dll = dxva2()
    dll.SetMonitorBrightness.restype = wintypes.BOOL
    dll.SetMonitorBrightness.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    ok = bool(dll.SetMonitorBrightness(handle, wintypes.DWORD(device_val)))
    return ok


VCP_BRIGHTNESS = 0x10
VCP_CONTRAST = 0x12
VCP_COLOR_PRESET = 0x14
VCP_RED_GAIN = 0x16
VCP_GREEN_GAIN = 0x18
VCP_BLUE_GAIN = 0x1A


def ddc_get_contrast(handle: int) -> Optional[int]:
    dll = dxva2()
    try:
        dll.GetMonitorContrast.restype = wintypes.BOOL
        dll.GetMonitorContrast.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
        ]
    except AttributeError:
        return None
    minimum = wintypes.DWORD()
    current = wintypes.DWORD()
    maximum = wintypes.DWORD()
    if not dll.GetMonitorContrast(handle, ctypes.byref(minimum), ctypes.byref(current), ctypes.byref(maximum)):
        return None
    lo, hi, cur = minimum.value, maximum.value, current.value
    if hi <= lo:
        return cur
    return int(round((cur - lo) * 100.0 / (hi - lo)))


def ddc_get_vcp(handle: int, vcp_code: int) -> Optional[Tuple[int, int]]:
    """Query VESA MCCS VCP feature via GetVCPFeatureAndVCPFeatureReply -> (current, max) or None."""
    try:
        dll = dxva2()
        dll.GetVCPFeatureAndVCPFeatureReply.restype = wintypes.BOOL
        dll.GetVCPFeatureAndVCPFeatureReply.argtypes = [
            wintypes.HANDLE,
            wintypes.BYTE,
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
        ]
        cur = wintypes.DWORD()
        mx = wintypes.DWORD()
        if not dll.GetVCPFeatureAndVCPFeatureReply(
            handle, wintypes.BYTE(int(vcp_code) & 0xFF), None, ctypes.byref(cur), ctypes.byref(mx)
        ):
            return None
        return (int(cur.value), int(mx.value))
    except Exception:
        return None


def ddc_set_vcp(handle: int, vcp_code: int, new_value: int) -> bool:
    """Set VESA MCCS VCP feature via dxva2 SetVCPFeature."""
    try:
        dll = dxva2()
        dll.SetVCPFeature.restype = wintypes.BOOL
        dll.SetVCPFeature.argtypes = [wintypes.HANDLE, wintypes.BYTE, wintypes.DWORD]
        return bool(
            dll.SetVCPFeature(handle, wintypes.BYTE(int(vcp_code) & 0xFF), wintypes.DWORD(max(0, int(new_value))))
        )
    except Exception:
        return False


# ---------------------------------------------------------------------------
# SystemParametersInfo helpers (ClearType / font smoothing)
# ---------------------------------------------------------------------------

SPI_GETFONTSMOOTHINGTYPE = 0x200A
SPI_SETFONTSMOOTHINGTYPE = 0x200B
FE_FONTSMOOTHINGSTANDARD = 0x0001  # grayscale
FE_FONTSMOOTHINGCLEARTYPE = 0x0002  # RGB subpixel

SPIF_UPDATEINIFILE = 0x0001
SPIF_SENDCHANGE = 0x0002


def get_tick_count_64() -> int:
    """Safe 64-bit millisecond counter that does not wrap after 49.7 days."""
    if not IS_WINDOWS or not hasattr(ctypes, "windll"):
        import time
        return int(time.monotonic() * 1000.0)
    k32 = ctypes.windll.kernel32
    try:
        k32.GetTickCount64.restype = ctypes.c_ulonglong
        return int(k32.GetTickCount64())
    except AttributeError:
        return int(k32.GetTickCount())


def get_font_smoothing_type() -> Optional[int]:
    """Return FE_FONTSMOOTHING* value or None if the call fails."""
    if not IS_WINDOWS:
        return None
    val = wintypes.UINT()
    ok = user32().SystemParametersInfoW(
        SPI_GETFONTSMOOTHINGTYPE, 0, ctypes.byref(val), 0
    )
    return val.value if ok else None


def set_font_smoothing_type(value: int) -> bool:
    """Set FE_FONTSMOOTHINGSTANDARD / FE_FONTSMOOTHINGCLEARTYPE with system broadcast.

    In the Win32 SystemParametersInfoW ABI for SPI_SETFONTSMOOTHINGTYPE, the 4th parameter pvParam
    is passed by value as a pointer-sized integer (PVOID/ULONG_PTR), NOT as an indirect pointer.
    Passing a pointer reference causes Windows to fail with ERROR_INVALID_PARAMETER (res=0).
    Using ctypes.c_void_p ensures standard pointer-width integer dispatch across 32-bit and 64-bit builds.

    We deliberately omit SPIF_UPDATEINIFILE so the change remains session-bound. If the application
    crashes or the workstation reboots, Windows automatically defaults back to the user's permanent
    registry settings, preventing stuck grayscale font smoothing.
    """
    ok = user32().SystemParametersInfoW(
        SPI_SETFONTSMOOTHINGTYPE, 0, ctypes.c_void_p(int(value)), SPIF_SENDCHANGE
    )
    return bool(ok)


# ---------------------------------------------------------------------------
# Gamma ramp fallback (when Magnification API is unavailable)
# ---------------------------------------------------------------------------

class GAMMA_RAMP(ctypes.Structure):
    _fields_ = [
        ("Red", wintypes.WORD * 256),
        ("Green", wintypes.WORD * 256),
        ("Blue", wintypes.WORD * 256),
    ]


def set_gamma_ramp(gains_rgb: Tuple[float, float, float], lift: float = 0.0) -> bool:
    """SetDeviceGammaRamp on all active monitors. gains 0..1, optional black lift.

    Uses per-monitor Device Contexts via CreateDCW(szDevice) to ensure proper
    multi-monitor hardware isolation rather than writing repeatedly to the primary DC.
    Note: many drivers clamp gamma ramps; used only as a fallback path.
    """
    r_gain, g_gain, b_gain = gains_rgb
    ramp = GAMMA_RAMP()
    for i in range(256):
        liftv = int(lift * 65535 * (1.0 - i / 255.0))
        base = int(65535 * (i / 255.0))
        ramp.Red[i] = max(0, min(65535, int(base * r_gain) + liftv))
        ramp.Green[i] = max(0, min(65535, int(base * g_gain) + liftv))
        ramp.Blue[i] = max(0, min(65535, int(base * b_gain) + liftv))

    ok_any = False
    u32 = user32()
    g32 = gdi32()

    for hmon, _hdc, _rect in enum_monitor_handles():
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        hdc = None
        is_created_dc = False

        if u32.GetMonitorInfoW(hmon, ctypes.byref(mi)) and mi.szDevice:
            dev_name = mi.szDevice
            hdc = g32.CreateDCW(dev_name, dev_name, None, None)
            is_created_dc = bool(hdc)

        if not hdc:
            hdc = u32.GetDC(None)
            is_created_dc = False

        if not hdc:
            continue

        try:
            if g32.SetDeviceGammaRamp(hdc, ctypes.byref(ramp)):
                ok_any = True
        finally:
            if is_created_dc:
                g32.DeleteDC(hdc)
            else:
                u32.ReleaseDC(None, hdc)

    return ok_any


# ---------------------------------------------------------------------------
# Advanced Color / HDR / ACM Detection (Windows 10 1709+ / Windows 11 24H2 CCD API)
# ---------------------------------------------------------------------------

QDC_ONLY_ACTIVE_PATHS = 0x0002
DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME = 2
DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO = 9
DISPLAYCONFIG_DEVICE_INFO_GET_SDR_WHITE_LEVEL = 11
DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO_2 = 15

DISPLAYCONFIG_ADVANCED_COLOR_MODE_SDR = 0
DISPLAYCONFIG_ADVANCED_COLOR_MODE_WCG = 1
DISPLAYCONFIG_ADVANCED_COLOR_MODE_HDR = 2


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class DISPLAYCONFIG_PATH_SOURCE_INFO(ctypes.Structure):
    _fields_ = [
        ("adapterId", LUID),
        ("id", wintypes.DWORD),
        ("modeInfoIdx", wintypes.DWORD),
        ("statusFlags", wintypes.DWORD),
    ]


class DISPLAYCONFIG_RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", wintypes.UINT), ("Denominator", wintypes.UINT)]


class DISPLAYCONFIG_PATH_TARGET_INFO(ctypes.Structure):
    _fields_ = [
        ("adapterId", LUID),
        ("id", wintypes.DWORD),
        ("modeInfoIdx", wintypes.DWORD),
        ("outputTechnology", wintypes.DWORD),
        ("rotation", wintypes.DWORD),
        ("scaling", wintypes.DWORD),
        ("refreshRate", DISPLAYCONFIG_RATIONAL),
        ("scanLineOrdering", wintypes.DWORD),
        ("targetAvailable", wintypes.BOOL),
        ("statusFlags", wintypes.DWORD),
    ]


class DISPLAYCONFIG_PATH_INFO(ctypes.Structure):
    _fields_ = [
        ("sourceInfo", DISPLAYCONFIG_PATH_SOURCE_INFO),
        ("targetInfo", DISPLAYCONFIG_PATH_TARGET_INFO),
        ("flags", wintypes.DWORD),
    ]


class DISPLAYCONFIG_DEVICE_INFO_HEADER(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("size", wintypes.DWORD),
        ("adapterId", LUID),
        ("id", wintypes.DWORD),
    ]


class DISPLAYCONFIG_TARGET_DEVICE_NAME(ctypes.Structure):
    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("flags", wintypes.DWORD),
        ("outputTechnology", wintypes.DWORD),
        ("edidManufactureId", wintypes.WORD),
        ("edidProductCodeId", wintypes.WORD),
        ("connectorInstance", wintypes.DWORD),
        ("monitorFriendlyDeviceName", wintypes.WCHAR * 64),
        ("monitorDevicePath", wintypes.WCHAR * 128),
    ]


class DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO(ctypes.Structure):
    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("value", wintypes.DWORD),
        ("colorEncoding", wintypes.DWORD),
        ("bitsPerColorChannel", wintypes.DWORD),
    ]


class DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO_2(ctypes.Structure):
    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("value", wintypes.DWORD),
        ("colorEncoding", wintypes.DWORD),
        ("bitsPerColorChannel", wintypes.DWORD),
        ("activeColorMode", wintypes.DWORD),
    ]


class DISPLAYCONFIG_SDR_WHITE_LEVEL(ctypes.Structure):
    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("SDRWhiteLevel", wintypes.ULONG),
    ]


def get_advanced_color_info() -> List[dict]:
    """Query HDR, Windows 11 ACM (WCG), and SDR White Level for all active displays.

    Tries Windows 11 24H2 DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO_2 first to distinguish
    SDR vs WCG/ACM vs HDR, falling back to legacy GET_ADVANCED_COLOR_INFO on Windows 10.
    Also queries DISPLAYCONFIG_SDR_WHITE_LEVEL to report effective SDR content nits.
    """
    if not IS_WINDOWS:
        return []
    u32 = user32()
    if not hasattr(u32, "GetDisplayConfigBufferSizes") or not hasattr(u32, "QueryDisplayConfig"):
        return []
    path_count = wintypes.UINT()
    mode_count = wintypes.UINT()
    res = u32.GetDisplayConfigBufferSizes(
        QDC_ONLY_ACTIVE_PATHS, ctypes.byref(path_count), ctypes.byref(mode_count)
    )
    if res != 0 or path_count.value == 0:
        return []
    paths = (DISPLAYCONFIG_PATH_INFO * path_count.value)()
    modes = (ctypes.c_byte * (mode_count.value * 64))()
    res = u32.QueryDisplayConfig(
        QDC_ONLY_ACTIVE_PATHS,
        ctypes.byref(path_count),
        paths,
        ctypes.byref(mode_count),
        modes,
        None,
    )
    if res != 0:
        return []
    displays = []
    for i in range(path_count.value):
        p = paths[i]
        target_name = DISPLAYCONFIG_TARGET_DEVICE_NAME()
        target_name.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME
        target_name.header.size = ctypes.sizeof(DISPLAYCONFIG_TARGET_DEVICE_NAME)
        target_name.header.adapterId = p.targetInfo.adapterId
        target_name.header.id = p.targetInfo.id
        name_ok = u32.DisplayConfigGetDeviceInfo(ctypes.byref(target_name)) == 0
        m_name = target_name.monitorFriendlyDeviceName if name_ok else f"Display {i+1}"

        # Query SDR white level (nits = (SDRWhiteLevel / 1000) * 80)
        sdr_nits: Optional[float] = None
        sdr_info = DISPLAYCONFIG_SDR_WHITE_LEVEL()
        sdr_info.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_SDR_WHITE_LEVEL
        sdr_info.header.size = ctypes.sizeof(DISPLAYCONFIG_SDR_WHITE_LEVEL)
        sdr_info.header.adapterId = p.targetInfo.adapterId
        sdr_info.header.id = p.targetInfo.id
        if u32.DisplayConfigGetDeviceInfo(ctypes.byref(sdr_info)) == 0 and sdr_info.SDRWhiteLevel > 0:
            sdr_nits = round((sdr_info.SDRWhiteLevel / 1000.0) * 80.0, 1)

        # Prefer Windows 11 24H2 INFO_2 (type 15)
        color_info2 = DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO_2()
        color_info2.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO_2
        color_info2.header.size = ctypes.sizeof(DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO_2)
        color_info2.header.adapterId = p.targetInfo.adapterId
        color_info2.header.id = p.targetInfo.id
        if u32.DisplayConfigGetDeviceInfo(ctypes.byref(color_info2)) == 0:
            val = color_info2.value
            mode_val = color_info2.activeColorMode
            mode_name = (
                "HDR"
                if mode_val == DISPLAYCONFIG_ADVANCED_COLOR_MODE_HDR
                else ("WCG/ACM" if mode_val == DISPLAYCONFIG_ADVANCED_COLOR_MODE_WCG else "SDR")
            )
            displays.append({
                "name": m_name,
                "hdr_supported": bool(val & 0x10) or bool(val & 0x01),
                "hdr_enabled": mode_val == DISPLAYCONFIG_ADVANCED_COLOR_MODE_HDR or bool(val & 0x20),
                "acm_supported": bool(val & 0x40),
                "acm_enabled": mode_val == DISPLAYCONFIG_ADVANCED_COLOR_MODE_WCG or bool(val & 0x80),
                "active_color_mode": mode_name,
                "sdr_white_level_nits": sdr_nits,
                "bits_per_channel": color_info2.bitsPerColorChannel,
            })
            continue

        # Fallback: Windows 10 / pre-24H2 INFO (type 9)
        color_info = DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO()
        color_info.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO
        color_info.header.size = ctypes.sizeof(DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO)
        color_info.header.adapterId = p.targetInfo.adapterId
        color_info.header.id = p.targetInfo.id
        if u32.DisplayConfigGetDeviceInfo(ctypes.byref(color_info)) == 0:
            val = color_info.value
            adv_on = bool(val & 0x02)
            displays.append({
                "name": m_name,
                "hdr_supported": bool(val & 0x01),
                "hdr_enabled": adv_on,
                "acm_supported": False,
                "acm_enabled": False,
                "active_color_mode": "HDR" if adv_on else "SDR",
                "sdr_white_level_nits": sdr_nits,
                "bits_per_channel": color_info.bitsPerColorChannel,
            })
        else:
            displays.append({
                "name": m_name,
                "hdr_supported": False,
                "hdr_enabled": False,
                "acm_supported": False,
                "acm_enabled": False,
                "active_color_mode": "SDR",
                "sdr_white_level_nits": sdr_nits,
                "bits_per_channel": 8,
            })
    return displays


# ---------------------------------------------------------------------------
# Foreground Window & Fullscreen App Detection
# ---------------------------------------------------------------------------

def is_foreground_fullscreen() -> bool:
    """Check if the currently focused window is covering its display (e.g. game, movie).

    Uses SHQueryUserNotificationState for direct OS-level D3D exclusive fullscreen detection,
    with fallback to per-monitor boundary checking (properly handling multi-monitor topologies).
    """
    if not IS_WINDOWS:
        return False
    try:
        # 1) Direct shell notification state (detects full-screen Direct3D / exclusive games)
        try:
            s32 = shell32()
            if hasattr(s32, "SHQueryUserNotificationState"):
                p_state = wintypes.DWORD()
                res = s32.SHQueryUserNotificationState(ctypes.byref(p_state))
                # QUNS_BUSY = 2, QUNS_RUNNING_D3D_FULL_SCREEN = 3, QUNS_PRESENTATION_MODE = 4
                if res == 0 and p_state.value in (2, 3, 4):
                    return True
        except Exception:
            pass

        # 2) Window geometry check against the monitor hosting the foreground window
        u32 = user32()
        u32.GetForegroundWindow.restype = wintypes.HWND
        u32.GetDesktopWindow.restype = wintypes.HWND
        u32.GetShellWindow.restype = wintypes.HWND
        u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u32.GetWindowRect.restype = wintypes.BOOL

        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return False
        desktop = u32.GetDesktopWindow()
        shell = u32.GetShellWindow()
        if hwnd in (desktop, shell):
            return False

        rect = wintypes.RECT()
        if not u32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False

        w = rect.right - rect.left
        h = rect.bottom - rect.top

        # Query the specific monitor for this window (MONITOR_DEFAULTTONEAREST = 2)
        if hasattr(u32, "MonitorFromWindow"):
            hmon = u32.MonitorFromWindow(hwnd, 2)
            if hmon:
                mi = MONITORINFOEXW()
                mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
                if u32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    mw = mi.rcMonitor.right - mi.rcMonitor.left
                    mh = mi.rcMonitor.bottom - mi.rcMonitor.top
                    return w >= mw and h >= mh

        # Fallback to primary screen metrics
        sw = u32.GetSystemMetrics(0)  # SM_CXSCREEN
        sh = u32.GetSystemMetrics(1)  # SM_CYSCREEN
        return w >= sw and h >= sh
    except Exception:
        return False


def get_foreground_process_name() -> str:
    """Return the lowercase executable name of the current foreground window (e.g. 'photoshop.exe')."""
    if not IS_WINDOWS:
        return ""
    try:
        import os
        u32 = user32()
        k32 = ctypes.windll.kernel32
        u32.GetForegroundWindow.restype = wintypes.HWND
        u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u32.GetWindowThreadProcessId.restype = wintypes.DWORD
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return ""
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h_proc = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not h_proc:
            return ""
        try:
            buf = (ctypes.c_wchar * 1024)()
            sz = wintypes.DWORD(1024)
            k32.QueryFullProcessImageNameW.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
            ]
            k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
            if k32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(sz)):
                return os.path.basename(buf.value).lower()
        finally:
            k32.CloseHandle(h_proc)
    except Exception:
        pass
    return ""


def is_windows_night_light_active() -> bool:
    """Check if Windows 10/11 built-in Night Light is currently active via CloudStore registry."""
    if not IS_WINDOWS:
        return False
    try:
        import winreg
        paths = (
            r"Software\Microsoft\Windows\CurrentVersion\CloudStore\Store\DefaultAccount\Current"
            r"\default$windows.data.bluelightreduction.bluelightreductionstate"
            r"\windows.data.bluelightreduction.bluelightreductionstate",
            r"Software\Microsoft\Windows\CurrentVersion\CloudStore\Store\Cache\DefaultAccount"
            r"\$$windows.data.bluelightreduction.bluelightreductionstate\Current",
        )
        for p in paths:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, p) as k:
                    data, _ = winreg.QueryValueEx(k, "Data")
                    if isinstance(data, (bytes, bytearray)) and len(data) > 18:
                        if data[18] == 0x15:
                            return True
            except OSError:
                continue
    except Exception:
        pass
    return False


def get_user_notification_state() -> Optional[int]:
    """Query SHQueryUserNotificationState -> int (1=NOT_PRESENT, 2=BUSY, 3=D3D_FULL_SCREEN, 4=PRESENTATION, 5=ACCEPTS_NOTIFICATIONS, 6=QUIET_TIME, 7=APP)."""
    if not IS_WINDOWS:
        return None
    try:
        s32 = shell32()
        if hasattr(s32, "SHQueryUserNotificationState"):
            p_state = wintypes.DWORD()
            if s32.SHQueryUserNotificationState(ctypes.byref(p_state)) == 0:
                return int(p_state.value)
    except Exception:
        pass
    return None


def _hex_to_colorref(hex_color: str) -> int:
    """Convert '#RRGGBB' to Win32 COLORREF (0x00BBGGRR)."""
    h = hex_color.lstrip("#")
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def apply_win11_window_style(
    hwnd: int,
    caption_hex: str = "#EFECE4",
    text_hex: str = "#2D2926",
    border_hex: str = "#D8D2C5",
) -> bool:
    """Apply Windows 11 DWM rounded corners and custom parchment titlebar chrome."""
    if not IS_WINDOWS or isinstance(hwnd, bool) or not isinstance(hwnd, int) or hwnd <= 0:
        return False
    try:
        dwm = dwmapi()
        dwm.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
        ]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long

        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        DWMWA_BORDER_COLOR = 34
        DWMWA_CAPTION_COLOR = 35
        DWMWA_TEXT_COLOR = 36
        DWMWCP_ROUND = 2

        pref = wintypes.DWORD(DWMWCP_ROUND)
        dwm.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), ctypes.sizeof(pref))

        cap = wintypes.DWORD(_hex_to_colorref(caption_hex))
        txt = wintypes.DWORD(_hex_to_colorref(text_hex))
        brd = wintypes.DWORD(_hex_to_colorref(border_hex))
        dwm.DwmSetWindowAttribute(hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(cap), ctypes.sizeof(cap))
        dwm.DwmSetWindowAttribute(hwnd, DWMWA_TEXT_COLOR, ctypes.byref(txt), ctypes.sizeof(txt))
        dwm.DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR, ctypes.byref(brd), ctypes.sizeof(brd))
        return True
    except Exception:
        return False


def _capture_gdi_grid(cols: int, rows: int, crop_px: int = 0) -> Optional[tuple[list[float], int, int, int, int]]:
    """Capture downsampled (or central cropped) pre-Magnification desktop Rec.709 luma in <1ms."""
    if not IS_WINDOWS:
        return None
    u32 = user32()
    g32 = gdi32()
    w = max(1, min(128, int(cols)))
    h = max(1, min(512, int(rows)))
    hdc_screen = None
    hdc_mem = None
    hbm = None
    old_obj = None
    try:
        hdc_screen = u32.GetDC(None)
        if not hdc_screen:
            return None
        sw = u32.GetSystemMetrics(0)
        sh = u32.GetSystemMetrics(1)
        if sw <= 0 or sh <= 0:
            return None

        if crop_px > 0:
            cw = min(sw, max(w, int(crop_px)))
            ch = min(sh, max(h, int(crop_px)))
            sx = max(0, (sw - cw) // 2)
            sy = max(0, (sh - ch) // 2)
        else:
            sx, sy, cw, ch = 0, 0, sw, sh

        hdc_mem = g32.CreateCompatibleDC(hdc_screen)
        if not hdc_mem:
            return None

        class _BMIH(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        bmi = _BMIH()
        bmi.biSize = ctypes.sizeof(_BMIH)
        bmi.biWidth = w
        bmi.biHeight = -h
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0

        p_bits = ctypes.c_void_p()
        hbm = g32.CreateDIBSection(hdc_screen, ctypes.byref(bmi), 0, ctypes.byref(p_bits), None, 0)
        if not hbm or not p_bits.value:
            return None

        g32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g32.SelectObject.restype = wintypes.HGDIOBJ
        g32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
        g32.SetStretchBltMode.restype = ctypes.c_int
        g32.StretchBlt.argtypes = [
            wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
        ]
        g32.StretchBlt.restype = wintypes.BOOL

        old_obj = g32.SelectObject(hdc_mem, hbm)
        g32.SetStretchBltMode(hdc_mem, 3)  # COLORONCOLOR
        SRCCOPY = 0x00CC0020
        if not g32.StretchBlt(hdc_mem, 0, 0, w, h, hdc_screen, sx, sy, cw, ch, SRCCOPY):
            return None

        n_pixels = w * h
        buf = (ctypes.c_uint8 * (n_pixels * 4)).from_address(p_bits.value)
        lumas = []
        for idx in range(0, n_pixels * 4, 4):
            b = buf[idx] / 255.0
            g = buf[idx + 1] / 255.0
            r = buf[idx + 2] / 255.0
            lumas.append(0.2126 * r + 0.7152 * g + 0.0722 * b)
        return lumas, sw, sh, cw, ch
    except Exception:
        return None
    finally:
        if hdc_mem and old_obj:
            try:
                g32.SelectObject(hdc_mem, old_obj)
            except Exception:
                pass
        if hbm:
            try:
                g32.DeleteObject(hbm)
            except Exception:
                pass
        if hdc_mem:
            try:
                g32.DeleteDC(hdc_mem)
            except Exception:
                pass
        if hdc_screen:
            try:
                u32.ReleaseDC(None, hdc_screen)
            except Exception:
                pass


def sample_screen_apl(grid_size: int = 16) -> Optional[float]:
    """Sample pre-Magnification desktop Average Picture Level (0.0..1.0) in <1ms via GDI StretchBlt.

    Because MagSetFullscreenColorEffect runs at DWM post-composition, sampling the
    desktop DC measures un-attenuated application content luminance without feedback.
    """
    size = max(4, min(64, int(grid_size)))
    res = _capture_gdi_grid(size, size)
    if not res:
        return None
    lumas = res[0]
    return round(sum(lumas) / len(lumas), 4)


def sample_vertical_scanlines(rows: int = 256, cols: int = 8) -> Optional[tuple[list[float], int, int]]:
    """Sample vertically averaged pre-Magnification desktop scanlines (length `rows`) for FFT stripe analysis."""
    r = max(32, min(512, int(rows)))
    c = max(1, min(32, int(cols)))
    res = _capture_gdi_grid(c, r)
    if not res:
        return None
    lumas, sw, sh = res[0], res[1], res[2]
    row_means = [
        sum(lumas[row * c:(row + 1) * c]) / float(c)
        for row in range(r)
    ]
    return row_means, sw, sh


def sample_desktop_luma_grid(size: int = 64, crop_px: int = 256) -> Optional[tuple[list[float], int, int, int, float]]:
    """Sample a square N x N pre-Magnification desktop luma patch and return (lumas, n, sw, sh, step_px)."""
    n = max(16, min(128, int(size)))
    res = _capture_gdi_grid(n, n, crop_px=crop_px)
    if not res:
        return None
    lumas, sw, sh, cw, _ch = res
    return lumas, n, sw, sh, float(cw) / float(n)


def find_tray_window() -> int:
    """Find the HWND of the resident PaperScreen tray hidden window. Returns 0 if not found."""
    if not IS_WINDOWS:
        return 0
    u32 = user32()
    u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u32.FindWindowW.restype = wintypes.HWND
    hwnd = u32.FindWindowW("PaperScreenTrayClass", "PaperScreen Tray")
    return int(hwnd) if hwnd else 0


def post_tray_command(cmd_id: int) -> bool:
    """Post a WM_COMMAND notification to the resident PaperScreen tray icon window."""
    hwnd = find_tray_window()
    if not hwnd:
        return False
    u32 = user32()
    u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.PostMessageW.restype = wintypes.BOOL
    return bool(u32.PostMessageW(hwnd, 0x0111, cmd_id, 0))


__all__ = [
    "IS_WINDOWS",
    "PaperAPIError",
    "MAGCOLOREFFECT",
    "PHYSICAL_MONITOR",
    "DISPLAY_DEVICEW",
    "DISPLAY_DEVICE",
    "MONITORINFOEXW",
    "DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO",
    "DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO_2",
    "DISPLAYCONFIG_SDR_WHITE_LEVEL",
    "GAMMA_RAMP",
    "FE_FONTSMOOTHINGSTANDARD",
    "FE_FONTSMOOTHINGCLEARTYPE",
    "get_tick_count_64",
    "mag_initialize",
    "mag_uninitialize",
    "mag_set_color_effect",
    "mag_get_color_effect",
    "enum_monitor_handles",
    "get_physical_monitors",
    "destroy_physical_monitors",
    "open_physical_monitors",
    "VCP_BRIGHTNESS",
    "VCP_CONTRAST",
    "VCP_COLOR_PRESET",
    "VCP_RED_GAIN",
    "VCP_GREEN_GAIN",
    "VCP_BLUE_GAIN",
    "ddc_get_raw_brightness",
    "ddc_get_brightness",
    "ddc_set_brightness",
    "ddc_get_contrast",
    "ddc_get_vcp",
    "ddc_set_vcp",
    "get_font_smoothing_type",
    "set_font_smoothing_type",
    "set_gamma_ramp",
    "get_advanced_color_info",
    "get_user_notification_state",
    "is_windows_night_light_active",
    "apply_win11_window_style",
    "sample_screen_apl",
    "sample_vertical_scanlines",
    "sample_desktop_luma_grid",
    "is_foreground_fullscreen",
    "get_foreground_process_name",
    "kernel32",
    "user32",
    "gdi32",
    "dxva2",
    "dwmapi",
    "magnification",
    "shell32",
    "find_tray_window",
    "post_tray_command",
]


