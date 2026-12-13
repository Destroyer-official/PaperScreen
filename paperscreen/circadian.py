"""Astronomical Solar Circadian Engine (pure Python, zero dependencies).

Computes approximate astronomical sunrise, sunset, and solar noon using NOAA's
solar geometry algorithms (Spencer formulas). Designed to automatically synchronize
display color temperature and paper presets with the natural daylight cycle within
a typical +/- 2-3 minute tolerance for display scheduling purposes.
"""

from __future__ import annotations

import calendar
import datetime
import math
from typing import Dict, Optional, Tuple


def calculate_solar_times(
    lat: float,
    lon: float,
    date: Optional[datetime.date] = None,
    utc_offset_hours: Optional[float] = None,
) -> Dict[str, Optional[datetime.time] | float | bool]:
    """Calculate approximate astronomical sunrise, sunset, solar noon, and day length.
    
    Uses NOAA solar geometry formulas. Accuracy is typically within 1-3 minutes
    of authoritative ephemerides, assuming standard atmospheric refraction (90.833° zenith).
    """
    if date is None:
        date = datetime.date.today()
    if utc_offset_hours is None:
        try:
            offset = datetime.datetime.now().astimezone().utcoffset()
            utc_offset_hours = offset.total_seconds() / 3600.0 if offset else 0.0
        except Exception:
            utc_offset_hours = 0.0

    day_of_year = date.timetuple().tm_yday
    days_in_year = 366.0 if calendar.isleap(date.year) else 365.0

    # Fractional year in radians
    gamma = 2.0 * math.pi / days_in_year * (day_of_year - 1 + (12.0 - 12.0) / 24.0)

    # Equation of time in minutes
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2.0 * gamma)
        - 0.040849 * math.sin(2.0 * gamma)
    )

    # Solar declination angle in radians
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2.0 * gamma)
        + 0.000907 * math.sin(2.0 * gamma)
        - 0.002697 * math.cos(3.0 * gamma)
        + 0.00148 * math.sin(3.0 * gamma)
    )

    lat_rad = math.radians(lat)
    zenith = math.radians(90.833)  # Official solar zenith (refraction corrected)

    cos_ha = (math.cos(zenith) / (math.cos(lat_rad) * math.cos(decl))) - (
        math.tan(lat_rad) * math.tan(decl)
    )

    # Handle extreme latitudes (polar day / night)
    if cos_ha > 1.0:
        return {
            "sunrise": None,
            "sunset": None,
            "solar_noon": None,
            "day_length_hours": 0.0,
            "polar_night": True,
            "polar_day": False,
        }
    elif cos_ha < -1.0:
        return {
            "sunrise": None,
            "sunset": None,
            "solar_noon": None,
            "day_length_hours": 24.0,
            "polar_night": False,
            "polar_day": True,
        }

    ha = math.degrees(math.acos(cos_ha))

    # UTC sunrise and sunset in minutes from midnight
    sunrise_utc_min = 720.0 - 4.0 * (lon + ha) - eqtime
    sunset_utc_min = 720.0 - 4.0 * (lon - ha) - eqtime
    solar_noon_utc_min = 720.0 - 4.0 * lon - eqtime

    # Convert to local time minutes
    sunrise_local_min = (sunrise_utc_min + utc_offset_hours * 60.0) % 1440.0
    sunset_local_min = (sunset_utc_min + utc_offset_hours * 60.0) % 1440.0
    solar_noon_local_min = (solar_noon_utc_min + utc_offset_hours * 60.0) % 1440.0

    sr_h, sr_m = int(sunrise_local_min // 60), int(sunrise_local_min % 60)
    ss_h, ss_m = int(sunset_local_min // 60), int(sunset_local_min % 60)
    sn_h, sn_m = int(solar_noon_local_min // 60), int(solar_noon_local_min % 60)

    return {
        "sunrise": datetime.time(sr_h, sr_m),
        "sunset": datetime.time(ss_h, ss_m),
        "solar_noon": datetime.time(sn_h, sn_m),
        "day_length_hours": round((2.0 * ha * 4.0) / 60.0, 2),
        "polar_night": False,
        "polar_day": False,
    }


def _resolve_location_and_offset(
    cfg: Optional[dict] = None,
    date: Optional[datetime.date] = None,
    utc_offset_hours: Optional[float] = None,
) -> Tuple[float, float, float, bool, str]:
    """Resolve (lat, lon, utc_offset_hours, is_approx, approx_note) cleanly."""
    from . import config

    if cfg is None:
        cfg = config.load()

    lat = cfg.get("latitude")
    lon = cfg.get("longitude")
    is_approx = False
    approx_note = ""

    if utc_offset_hours is None and cfg.get("utc_offset_hours") is not None:
        try:
            utc_offset_hours = float(cfg["utc_offset_hours"])
        except (ValueError, TypeError):
            utc_offset_hours = None

    if utc_offset_hours is None:
        try:
            ref_date = date or datetime.date.today()
            local_dt = datetime.datetime(ref_date.year, ref_date.month, ref_date.day, 12, 0).astimezone()
            sys_offset = local_dt.utcoffset().total_seconds() / 3600.0 if local_dt.utcoffset() else 0.0
        except Exception:
            sys_offset = 0.0

        if lat is not None and lon is not None:
            try:
                solar_lon_offset = float(lon) / 15.0
                if abs(sys_offset - solar_lon_offset) <= 2.5:
                    utc_offset_hours = sys_offset
                else:
                    utc_offset_hours = round(solar_lon_offset)
            except Exception:
                utc_offset_hours = sys_offset
        else:
            utc_offset_hours = sys_offset

    if lat is None or lon is None:
        is_approx = True
        approx_note = (
            "Approximation based on system civil timezone and temperate latitude (38°). "
            "Set latitude and longitude in configuration for true location-specific solar timing."
        )
        lon_val = utc_offset_hours * 15.0
        lat_val = 38.0
    else:
        try:
            lat_val = max(-90.0, min(90.0, float(lat)))
            lon_val = max(-180.0, min(180.0, float(lon)))
        except (ValueError, TypeError):
            is_approx = True
            approx_note = "Invalid coordinates; using temperate fallback."
            lat_val = 38.0
            lon_val = utc_offset_hours * 15.0

    return lat_val, lon_val, float(utc_offset_hours), is_approx, approx_note


def get_solar_schedule(
    cfg: Optional[dict] = None,
    date: Optional[datetime.date] = None,
    utc_offset_hours: Optional[float] = None,
) -> Dict:
    """Retrieve solar schedule based on user config and the system's civil timezone rules."""
    lat, lon, offset, is_approx, approx_note = _resolve_location_and_offset(
        cfg=cfg, date=date, utc_offset_hours=utc_offset_hours
    )
    res = calculate_solar_times(lat, lon, date=date, utc_offset_hours=offset)
    res["is_approximation"] = is_approx
    res["latitude"] = lat
    res["longitude"] = lon
    res["utc_offset_hours"] = offset
    if approx_note:
        res["note"] = approx_note
    return res


def calculate_solar_elevation(
    lat: float,
    lon: float,
    dt: Optional[datetime.datetime] = None,
    utc_offset_hours: Optional[float] = None,
) -> float:
    """Calculate solar elevation angle in degrees (-90..+90) using NOAA formulas."""
    if dt is None:
        dt = datetime.datetime.now().astimezone()
    if utc_offset_hours is None:
        if dt.tzinfo is not None and dt.utcoffset() is not None:
            utc_offset_hours = dt.utcoffset().total_seconds() / 3600.0
        else:
            utc_offset_hours = 0.0

    day_of_year = dt.timetuple().tm_yday
    days_in_year = 366.0 if calendar.isleap(dt.year) else 365.0
    frac_hour = dt.hour + dt.minute / 60.0 + dt.second / 3600.0
    gamma = 2.0 * math.pi / days_in_year * (day_of_year - 1.0 + (frac_hour - 12.0) / 24.0)

    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2.0 * gamma)
        - 0.040849 * math.sin(2.0 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2.0 * gamma)
        + 0.000907 * math.sin(2.0 * gamma)
        - 0.002697 * math.cos(3.0 * gamma)
        + 0.00148 * math.sin(3.0 * gamma)
    )

    time_offset = eqtime + 4.0 * lon - 60.0 * utc_offset_hours
    tst = frac_hour * 60.0 + time_offset
    ha_deg = (tst / 4.0) - 180.0
    ha_rad = math.radians(ha_deg)
    lat_rad = math.radians(lat)

    sin_elev = (
        math.sin(lat_rad) * math.sin(decl)
        + math.cos(lat_rad) * math.cos(decl) * math.cos(ha_rad)
    )
    sin_elev = max(-1.0, min(1.0, sin_elev))
    return math.degrees(math.asin(sin_elev))


def smootherstep(x: float) -> float:
    """Perlin's C2-continuous quintic Smootherstep curve (6x^5 - 15x^4 + 10x^3)."""
    x = max(0.0, min(1.0, x))
    return x * x * x * (x * (x * 6.0 - 15.0) + 10.0)


def _clock_night_blend(now: datetime.datetime, start_h: int, end_h: int, continuous: bool) -> float:
    """Compute smooth (or binary) night blend [0..1] from local clock schedule."""
    cur_min = now.hour * 60.0 + now.minute + now.second / 60.0
    start_min = float(start_h) * 60.0
    end_min = float(end_h) * 60.0

    if start_h <= end_h:
        in_night = start_min <= cur_min < end_min
    else:
        in_night = cur_min >= start_min or cur_min < end_min

    if not continuous:
        return 1.0 if in_night else 0.0

    # 60-minute smooth twilight ramp centered at start_h and end_h
    ramp_half = 30.0

    def _circular_dist(a: float, b: float) -> float:
        d = (a - b + 720.0) % 1440.0 - 720.0
        return d

    d_start = _circular_dist(cur_min, start_min)
    if -ramp_half <= d_start <= ramp_half:
        return smootherstep((d_start + ramp_half) / (2.0 * ramp_half))

    d_end = _circular_dist(cur_min, end_min)
    if -ramp_half <= d_end <= ramp_half:
        return 1.0 - smootherstep((d_end + ramp_half) / (2.0 * ramp_half))

    return 1.0 if in_night else 0.0


def melatonin_window_blend(now: datetime.datetime, bedtime_hour: int = 23) -> float:
    """Compute Brown et al. (2022) 3-hour pre-bedtime melatonin protection blend [0..1].

    Returns 0.0 during daytime, ramps smoothly via Smootherstep from (bedtime - 3h)
    to (bedtime - 1.5h), stays 1.0 through bedtime + 6h sleep window, and ramps
    down over 1h at wake time.
    """
    cur_h = now.hour + now.minute / 60.0 + now.second / 3600.0
    bed = float(int(bedtime_hour) % 24)
    # Signed hours relative to bedtime in [-12, +12)
    rel = ((cur_h - bed + 12.0) % 24.0) - 12.0
    if -3.0 <= rel < -1.5:
        return smootherstep((rel + 3.0) / 1.5)
    if -1.5 <= rel < 6.0:
        return 1.0
    if 6.0 <= rel < 7.0:
        return 1.0 - smootherstep((rel - 6.0) / 1.0)
    return 0.0


def circadian_state(now: Optional[datetime.datetime] = None, cfg: Optional[dict] = None) -> Dict:
    """Compute continuous circadian phase, solar elevation, and night blend [0..1].

    When `solar_circadian` is True, uses NOAA solar elevation mapped through
    C2-continuous Smootherstep across [-12 deg, +6 deg] (nautical twilight -> golden hour),
    protecting ipRGC/melanopsin onset prior to sunset per ISO/CIE 8995-1:2025.
    """
    from . import config

    if cfg is None:
        cfg = config.load()
    if now is None:
        now = datetime.datetime.now().astimezone()

    tz_offset = None
    if now.tzinfo is not None and now.utcoffset() is not None:
        tz_offset = now.utcoffset().total_seconds() / 3600.0

    lat, lon, offset, is_approx, approx_note = _resolve_location_and_offset(
        cfg=cfg, date=now.date(), utc_offset_hours=tz_offset
    )
    elev = calculate_solar_elevation(lat, lon, dt=now, utc_offset_hours=offset)
    schedule = calculate_solar_times(lat, lon, date=now.date(), utc_offset_hours=offset)

    if elev >= 6.0:
        phase = "day"
    elif elev >= 0.0:
        phase = "golden_hour"
    elif elev >= -6.0:
        phase = "civil_twilight"
    elif elev >= -12.0:
        phase = "nautical_twilight"
    else:
        phase = "night"

    continuous = bool(cfg.get("circadian_continuous", True))
    if cfg.get("solar_circadian", False):
        if continuous:
            # 1.0 at <= -12 deg, 0.0 at >= +6 deg
            x = (6.0 - elev) / 18.0
            night_blend = smootherstep(x)
        else:
            night_blend = 1.0 if is_solar_night(now, cfg) else 0.0
    else:
        night_blend = _clock_night_blend(
            now,
            int(cfg.get("night_start_hour", 19)),
            int(cfg.get("night_end_hour", 7)),
            continuous=continuous,
        )

    day_bri = int(cfg.get("backlight_day", 60))
    night_bri = int(cfg.get("backlight_night", 30))
    bedtime_h = int(cfg.get("bedtime_hour", 23))
    mel_guard = bool(cfg.get("melanopic_guard", True))
    mel_blend = melatonin_window_blend(now, bedtime_h) if mel_guard else 0.0

    # Target night parameters blend toward amber_candle (2200 K, <=10 mEDI lux) inside pre-bedtime window
    base_bri = day_bri + (night_bri - day_bri) * night_blend
    guard_bri = min(night_bri, 22)
    target_backlight = int(round(base_bri + (guard_bri - base_bri) * mel_blend))

    base_kelvin = 4400 + (3200 - 4400) * night_blend
    target_kelvin = int(round(base_kelvin + (2200 - base_kelvin) * mel_blend))

    return {
        "mode": "solar" if cfg.get("solar_circadian", False) else "clock",
        "continuous": continuous,
        "solar_elevation_deg": round(elev, 2),
        "solar_phase": phase,
        "night_blend": round(night_blend, 4),
        "melatonin_blend": round(mel_blend, 4),
        "melatonin_protection_active": mel_blend >= 0.25,
        "bedtime_hour": bedtime_h,
        "is_night": night_blend >= 0.5,
        "target_kelvin": target_kelvin,
        "target_backlight": target_backlight,
        "sunrise": str(schedule.get("sunrise")) if schedule.get("sunrise") else None,
        "sunset": str(schedule.get("sunset")) if schedule.get("sunset") else None,
        "solar_noon": str(schedule.get("solar_noon")) if schedule.get("solar_noon") else None,
        "day_length_hours": schedule.get("day_length_hours"),
        "is_approximation": is_approx,
        "note": approx_note or None,
    }


def is_solar_night(now: Optional[datetime.datetime] = None, cfg: Optional[dict] = None) -> bool:
    """Check if current time is outside daylight hours (before sunrise or after sunset)."""
    if now is None:
        now = datetime.datetime.now().astimezone()

    tz_offset = None
    if now.tzinfo is not None and now.utcoffset() is not None:
        tz_offset = now.utcoffset().total_seconds() / 3600.0

    info = get_solar_schedule(cfg, date=now.date(), utc_offset_hours=tz_offset)
    if info.get("polar_night"):
        return True
    if info.get("polar_day"):
        return False

    sr: datetime.time = info["sunrise"]  # type: ignore
    ss: datetime.time = info["sunset"]   # type: ignore

    cur_time = now.time()
    return cur_time < sr or cur_time >= ss


__all__ = [
    "calculate_solar_times",
    "calculate_solar_elevation",
    "get_solar_schedule",
    "melatonin_window_blend",
    "circadian_state",
    "smootherstep",
    "is_solar_night",
]

