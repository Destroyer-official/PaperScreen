"""Cross-platform OS Display Transform Layer (Windows / macOS / Linux, zero external deps).

Dispatches PaperScreen's 5x5 matrices and tone/warmth LUTs to the native OS compositor:
- Windows (`win32`): Hardware-accelerated DWM `MagSetFullscreenColorEffect` (`winlib`).
- macOS (`darwin`): `CoreGraphics.framework` per-display 256-entry `CGSetDisplayTransferByTable`
  and `CGDisplayRestoreColorSyncSettings`.
- Linux (`linux`):
  1. X11 RandR 256-entry per-CRTC 16-bit gamma LUT (`libXrandr.so.2` `XRRSetCrtcGamma`),
     supporting full warmth, parchment ceiling, charcoal black-floor lift, and inverted dark polarity.
  2. `xrandr --output ... --gamma R:G:B --brightness L` CLI fallback under X11/Xwayland.
  3. Wayland (`hyprctl hyprsunset`, `gammastep -P -O`, or ICC/compositor guidance).
"""

from __future__ import annotations

import ctypes
import math
import os
import shutil
import subprocess
import sys
from typing import Dict, List, Optional, Tuple

from . import color_matrix, logger


def compute_channel_luts(
    matrix: color_matrix.Matrix,
    size: int = 256,
) -> Tuple[List[float], List[float], List[float]]:
    """Sample diagonal tone/warmth response of a 5x5 matrix into (R, G, B) [0..1] LUTs.

    Preserves black-floor charcoal lift, white parchment ceiling compression, contrast,
    CCT white-point adaptation, luminance scaling, and inverted dark-mode polarity cleanly.
    """
    n = max(16, int(size))
    r_lut: List[float] = []
    g_lut: List[float] = []
    b_lut: List[float] = []
    denom = float(n - 1)
    for i in range(n):
        v = i / denom
        ro, go, bo = color_matrix.apply_matrix(matrix, (v, v, v))
        r_lut.append(max(0.0, min(1.0, ro)))
        g_lut.append(max(0.0, min(1.0, go)))
        b_lut.append(max(0.0, min(1.0, bo)))
    return r_lut, g_lut, b_lut


def _estimate_cct_and_bri(matrix: color_matrix.Matrix) -> Tuple[int, float]:
    """Estimate normalized (CCT_K, brightness_scale) from matrix white output."""
    wo = color_matrix.apply_matrix(matrix, (1.0, 1.0, 1.0))
    bri = max(0.25, min(1.0, max(wo[0], wo[1], wo[2])))
    ratio_rb = wo[2] / max(0.05, wo[0])
    # Monotonic approximation mapping blue/red ratio [0.28..1.0] -> [2000..6500 K]
    t = max(0.0, min(1.0, (ratio_rb - 0.25) / 0.75))
    cct = int(round(2000.0 + t * 4500.0))
    return cct, round(bri, 3)


def _is_identity(matrix: color_matrix.Matrix) -> bool:
    ident = color_matrix.identity()
    return all(abs(matrix[r][c] - ident[r][c]) < 1e-5 for r in range(5) for c in range(5))


# ---------------- macOS CoreGraphics ----------------


def _macos_load_cg():
    for path in (
        "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics",
        "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices",
    ):
        if os.path.exists(path):
            try:
                return ctypes.CDLL(path)
            except OSError:
                continue
    return None


def _macos_apply_luts(matrix: color_matrix.Matrix) -> Optional[dict]:
    cg = _macos_load_cg()
    if cg is None:
        return None
    try:
        if _is_identity(matrix) and hasattr(cg, "CGDisplayRestoreColorSyncSettings"):
            cg.CGDisplayRestoreColorSyncSettings.argtypes = []
            cg.CGDisplayRestoreColorSyncSettings.restype = None
            cg.CGDisplayRestoreColorSyncSettings()
            return {"ok": True, "backend": "macos_coregraphics", "restored": True}

        cg.CGGetActiveDisplayList.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
        cg.CGGetActiveDisplayList.restype = ctypes.c_int32
        cg.CGSetDisplayTransferByTable.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_float),
        ]
        cg.CGSetDisplayTransferByTable.restype = ctypes.c_int32

        displays = (ctypes.c_uint32 * 16)()
        count = ctypes.c_uint32(0)
        if cg.CGGetActiveDisplayList(16, displays, ctypes.byref(count)) != 0 or count.value == 0:
            return None

        r_l, g_l, b_l = compute_channel_luts(matrix, 256)
        r_arr = (ctypes.c_float * 256)(*r_l)
        g_arr = (ctypes.c_float * 256)(*g_l)
        b_arr = (ctypes.c_float * 256)(*b_l)
        applied = 0
        for idx in range(int(count.value)):
            if cg.CGSetDisplayTransferByTable(displays[idx], 256, r_arr, g_arr, b_arr) == 0:
                applied += 1
        return {"ok": applied > 0, "backend": "macos_coregraphics", "displays": applied}
    except Exception as exc:
        logger.debug(f"macOS CoreGraphics apply failed: {exc}")
        return None


# ---------------- Linux X11 RandR / xrandr / Wayland ----------------


class _XRRScreenResources(ctypes.Structure):
    _fields_ = [
        ("timestamp", ctypes.c_ulong),
        ("configTimestamp", ctypes.c_ulong),
        ("ncrtc", ctypes.c_int),
        ("crtcs", ctypes.POINTER(ctypes.c_ulong)),
        ("noutput", ctypes.c_int),
        ("outputs", ctypes.POINTER(ctypes.c_ulong)),
        ("nmode", ctypes.c_int),
        ("modes", ctypes.c_void_p),
    ]


class _XRRCrtcGamma(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_int),
        ("red", ctypes.POINTER(ctypes.c_ushort)),
        ("green", ctypes.POINTER(ctypes.c_ushort)),
        ("blue", ctypes.POINTER(ctypes.c_ushort)),
    ]


def _linux_x11_randr_apply(matrix: color_matrix.Matrix) -> Optional[dict]:
    if not os.environ.get("DISPLAY"):
        return None
    try:
        x11 = ctypes.CDLL("libX11.so.6")
        xrandr = ctypes.CDLL("libXrandr.so.2")
    except OSError:
        return None

    dpy = None
    res = None
    try:
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]

        xrandr.XRRGetScreenResourcesCurrent.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        xrandr.XRRGetScreenResourcesCurrent.restype = ctypes.POINTER(_XRRScreenResources)
        xrandr.XRRFreeScreenResources.argtypes = [ctypes.POINTER(_XRRScreenResources)]
        xrandr.XRRGetCrtcGammaSize.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        xrandr.XRRGetCrtcGammaSize.restype = ctypes.c_int
        xrandr.XRRAllocGamma.argtypes = [ctypes.c_int]
        xrandr.XRRAllocGamma.restype = ctypes.POINTER(_XRRCrtcGamma)
        xrandr.XRRSetCrtcGamma.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_XRRCrtcGamma)]
        xrandr.XRRFreeGamma.argtypes = [ctypes.POINTER(_XRRCrtcGamma)]

        dpy = x11.XOpenDisplay(None)
        if not dpy:
            return None
        root = x11.XDefaultRootWindow(dpy)
        res = xrandr.XRRGetScreenResourcesCurrent(dpy, root)
        if not res:
            return None

        ncrtc = int(res.contents.ncrtc)
        applied = 0
        for idx in range(ncrtc):
            crtc = int(res.contents.crtcs[idx])
            gsize = int(xrandr.XRRGetCrtcGammaSize(dpy, crtc))
            if gsize < 16:
                continue
            r_l, g_l, b_l = compute_channel_luts(matrix, gsize)
            gamma_ptr = xrandr.XRRAllocGamma(gsize)
            if not gamma_ptr:
                continue
            try:
                g_st = gamma_ptr.contents
                for i in range(gsize):
                    g_st.red[i] = max(0, min(65535, int(round(r_l[i] * 65535.0))))
                    g_st.green[i] = max(0, min(65535, int(round(g_l[i] * 65535.0))))
                    g_st.blue[i] = max(0, min(65535, int(round(b_l[i] * 65535.0))))
                xrandr.XRRSetCrtcGamma(dpy, crtc, gamma_ptr)
                applied += 1
            finally:
                xrandr.XRRFreeGamma(gamma_ptr)
        x11.XFlush(dpy)
        return {"ok": applied > 0, "backend": "linux_xrandr_lut", "crtcs": applied}
    except Exception as exc:
        logger.debug(f"Linux libXrandr apply failed: {exc}")
        return None
    finally:
        if res:
            try:
                xrandr.XRRFreeScreenResources(res)
            except Exception:
                pass
        if dpy:
            try:
                x11.XCloseDisplay(dpy)
            except Exception:
                pass


def _linux_xrandr_cli_apply(matrix: color_matrix.Matrix) -> Optional[dict]:
    if not os.environ.get("DISPLAY") or not shutil.which("xrandr"):
        return None
    try:
        out = subprocess.run(["xrandr", "--query"], capture_output=True, text=True, timeout=3).stdout
        outputs = [line.split()[0] for line in out.splitlines() if " connected" in line]
        if not outputs:
            return None
        if _is_identity(matrix):
            args_tail = ["--gamma", "1.0:1.0:1.0", "--brightness", "1.0"]
        else:
            wo = color_matrix.apply_matrix(matrix, (1.0, 1.0, 1.0))
            peak = max(0.05, wo[0], wo[1], wo[2])
            # Invert ratio if inverted_paper dark background dominates
            gr = max(0.25, min(1.0, wo[0] / peak))
            gg = max(0.25, min(1.0, wo[1] / peak))
            gb = max(0.25, min(1.0, wo[2] / peak))
            bri = max(0.30, min(1.0, peak))
            args_tail = ["--gamma", f"{gr:.3f}:{gg:.3f}:{gb:.3f}", "--brightness", f"{bri:.3f}"]

        ok_cnt = 0
        for name in outputs:
            rc = subprocess.run(["xrandr", "--output", name, *args_tail], capture_output=True, timeout=3).returncode
            if rc == 0:
                ok_cnt += 1
        return {"ok": ok_cnt > 0, "backend": "linux_xrandr_cli", "outputs": ok_cnt}
    except Exception:
        return None


def _linux_wayland_apply(matrix: color_matrix.Matrix) -> Optional[dict]:
    if not os.environ.get("WAYLAND_DISPLAY"):
        return None
    cct, bri = _estimate_cct_and_bri(matrix)
    if _is_identity(matrix):
        cct, bri = 6500, 1.0
    if shutil.which("hyprctl"):
        try:
            r = subprocess.run(["hyprctl", "hyprsunset", "temperature", str(cct)], capture_output=True, timeout=2)
            if r.returncode == 0:
                return {"ok": True, "backend": "linux_hyprsunset", "kelvin": cct}
        except Exception:
            pass
    if shutil.which("gammastep"):
        try:
            r = subprocess.run(
                ["gammastep", "-m", "wayland", "-P", "-O", str(cct), "-b", f"{bri:.2f}"],
                capture_output=True,
                timeout=3,
            )
            if r.returncode == 0:
                return {"ok": True, "backend": "linux_gammastep", "kelvin": cct, "brightness": bri}
        except Exception:
            pass
    return None


# ---------------- Unified Public API ----------------


def apply_matrix(matrix: color_matrix.Matrix) -> dict:
    """Apply a 5x5 color matrix to live displays on Windows, macOS, or Linux."""
    if sys.platform == "win32":
        from . import winlib
        winlib.mag_set_color_effect(matrix)
        return {"ok": True, "backend": "win32_magnification"}

    if sys.platform == "darwin":
        res = _macos_apply_luts(matrix)
        if res and res.get("ok"):
            return res
        return {"ok": False, "backend": "macos_unavailable", "reason": "CoreGraphics active display table unavailable"}

    if sys.platform.startswith("linux"):
        for fn in (_linux_x11_randr_apply, _linux_xrandr_cli_apply, _linux_wayland_apply):
            res = fn(matrix)
            if res and res.get("ok"):
                return res
        return {
            "ok": False,
            "backend": "linux_no_live_compositor",
            "reason": "No X11 RandR / supported Wayland gamma protocol active; use `paperscreen profile --export` for ICC.",
        }

    return {"ok": False, "backend": "unsupported_os", "platform": sys.platform}


def restore() -> dict:
    """Restore neutral unmodified display color state across the host OS."""
    if sys.platform == "win32":
        from . import winlib
        winlib.mag_initialize()
        winlib.mag_set_color_effect(color_matrix.identity())
        return {"ok": True, "backend": "win32_magnification"}

    if sys.platform == "darwin":
        cg = _macos_load_cg()
        if cg is not None and hasattr(cg, "CGDisplayRestoreColorSyncSettings"):
            try:
                cg.CGDisplayRestoreColorSyncSettings()
                return {"ok": True, "backend": "macos_coregraphics"}
            except Exception:
                pass
        return apply_matrix(color_matrix.identity())

    return apply_matrix(color_matrix.identity())


def probe() -> dict:
    """Detect available OS display color-transform capabilities without mutating state."""
    if sys.platform == "win32":
        return {"platform": "win32", "backend": "win32_magnification", "live_transform_supported": True}
    if sys.platform == "darwin":
        cg = _macos_load_cg()
        return {
            "platform": "darwin",
            "backend": "macos_coregraphics" if cg else "unavailable",
            "live_transform_supported": bool(cg),
        }
    if sys.platform.startswith("linux"):
        has_x11 = bool(os.environ.get("DISPLAY"))
        has_wl = bool(os.environ.get("WAYLAND_DISPLAY"))
        has_xrandr_lib = False
        if has_x11:
            try:
                ctypes.CDLL("libXrandr.so.2")
                has_xrandr_lib = True
            except OSError:
                has_xrandr_lib = False
        has_cli = bool(shutil.which("xrandr") or shutil.which("hyprctl") or shutil.which("gammastep"))
        backend = (
            "linux_xrandr_lut" if has_xrandr_lib
            else ("linux_xrandr_cli" if (has_x11 and shutil.which("xrandr"))
                  else ("linux_wayland" if (has_wl and has_cli) else "headless_or_icc_only"))
        )
        return {
            "platform": sys.platform,
            "backend": backend,
            "live_transform_supported": backend != "headless_or_icc_only",
        }
    return {"platform": sys.platform, "backend": "unsupported", "live_transform_supported": False}


__all__ = [
    "compute_channel_luts",
    "apply_matrix",
    "restore",
    "probe",
]
