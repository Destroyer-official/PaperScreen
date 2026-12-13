"""Zero-dependency Windows Ambient Light Sensor (ALS) & luminance-matching advisor.

Research basis (AAO, TFOS Lifestyle Report 2023):
Digital eye strain is strongly driven by luminance mismatch between the display
and ambient surroundings. When a hardware Ambient Light Sensor is available
(common on Windows laptops, 2-in-1s, and Surface devices), PaperScreen can
query room illuminance (lux) via WinRT `Windows.Devices.Sensors.LightSensor`
and compute an ergonomically matched display brightness target using a perceptual
logarithmic/Stevens power curve.
"""

from __future__ import annotations

import math
import subprocess
import sys
import time
from typing import Optional

from . import logger

_PS_ALS_SCRIPT = r"""
[Windows.Devices.Sensors.LightSensor, Windows.Devices.Sensors, ContentType = WindowsRuntime] | Out-Null
$s = [Windows.Devices.Sensors.LightSensor]::GetDefault()
if ($null -eq $s) { Write-Output "NONE"; exit 0 }
$r = $s.GetCurrentReading()
if ($null -eq $r) { Write-Output "NO_READING"; exit 0 }
Write-Output ([string]$r.IlluminanceInLux)
"""

_CACHE_TTL_SEC = 10.0
_last_query_time = 0.0
_last_lux: Optional[float] = None


def read_lux(use_cache: bool = True) -> Optional[float]:
    """Read current ambient illuminance in lux from Windows LightSensor.

    Returns None if no hardware ALS is present, on non-Windows hosts, or if unavailable.
    """
    global _last_query_time, _last_lux
    if sys.platform != "win32":
        return None

    now = time.monotonic()
    if use_cache and _last_query_time > 0.0 and (now - _last_query_time) < _CACHE_TTL_SEC:
        return _last_lux

    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _PS_ALS_SCRIPT],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=flags,
        )
        _last_query_time = now
        if res.returncode != 0:
            _last_lux = None
            return None
        out = res.stdout.strip()
        if not out or out in ("NONE", "NO_READING"):
            _last_lux = None
            return None
        val = float(out)
        if math.isfinite(val) and val >= 0.0:
            _last_lux = round(val, 1)
            return _last_lux
    except Exception as exc:
        logger.debug(f"ALS lux query failed: {exc}")
    _last_lux = None
    return None


def classify_environment(lux: float) -> str:
    """Classify ambient room lighting conditions from lux."""
    if lux < 15.0:
        return "dark_room"
    if lux < 75.0:
        return "dim_evening"
    if lux < 250.0:
        return "indoor_reading"
    if lux < 600.0:
        return "bright_office"
    return "daylight"


def recommended_brightness_from_lux(
    lux: float,
    min_bri: int = 15,
    max_bri: int = 95,
) -> int:
    """Map ambient illuminance (lux) to recommended monitor brightness (0..100).

    Uses a logarithmic Weber-Fechner / Stevens perceptual curve across
    1 lux (dark room) -> ~15-20% up to 1000+ lux (bright daylight) -> ~95%.
    """
    lo = max(0, min(100, int(min_bri)))
    hi = max(lo, min(100, int(max_bri)))
    clamped_lux = max(1.0, min(2000.0, float(lux)))
    # Log10 mapping: log10(1)=0.0, log10(1000)=3.0
    norm = math.log10(clamped_lux) / 3.0
    norm = max(0.0, min(1.0, norm))
    # Gentle gamma shaping (0.85) prevents sudden over-dimming in dim rooms
    shaped = norm ** 0.85
    return int(round(lo + (hi - lo) * shaped))


def status() -> dict:
    """Return full ambient sensor status & ergonomic recommendation."""
    lux = read_lux(use_cache=False)
    if lux is None:
        return {
            "available": False,
            "lux": None,
            "environment": "unknown",
            "recommended_brightness": None,
        }
    return {
        "available": True,
        "lux": lux,
        "environment": classify_environment(lux),
        "recommended_brightness": recommended_brightness_from_lux(lux),
    }


__all__ = [
    "read_lux",
    "classify_environment",
    "recommended_brightness_from_lux",
    "status",
]
