"""Configuration management: JSON file in %APPDATA%/PaperScreen/config.json.

Defaults are conservative; every field validated; round-trip tested.
"""

from __future__ import annotations

import json
import os
import sys

APP_DIR_NAME = "PaperScreen"
CONFIG_NAME = "config.json"

DEFAULTS = {
    "preset": "paper",            # paper | sepia | eink | eink_warm | warm_reading | amber_candle | nightpaper | inverted_paper | custom | auto | off
    "color_science": "classic",   # classic | bradford | cam16_hk (CIE 1931 Bradford or CIECAM16 H-K)
    "observer_age": 32,           # observer age 5..100 for CIE 203 / Pokorny lens transmittance mEDI scaling
    "kelvin": 4400,
    "desaturation": 0.65,
    "black_floor": 0.10,
    "white_ceiling": 0.90,
    "contrast": 1.04,
    "backlight_day": 60,          # DDC brightness when ambient unknown
    "backlight_night": 30,
    "night_start_hour": 19,       # 24h local time; night preset applied after
    "night_end_hour": 7,
    "invert_luminance": False,     # invert luminance (dark paper / light text)
    "grayscale_smoothing": False,  # ClearType -> grayscale while active
    "restore_backlight_on_exit": True,
    "breaks_enabled": True,
    "break_interval_minutes": 20,
    "break_duration_seconds": 20,
    "break_blink_prompts": True,  # include TFOS-backed slow complete blink cues
    "smooth_transition_ms": 1000,   # matrix transition duration
    "hotkey_toggle": True,          # Ctrl+Alt+P toggles paper mode
    "night_dim_matrix": False,      # dim via matrix at night (PWM-safe)
    "auto_pause_fullscreen": False, # temporarily revert matrix when running fullscreen games/videos
    "excluded_apps": [],            # list of .exe names (e.g. ["photoshop.exe", "figma.exe"]) where paper mode pauses
    "app_presets": {},              # optional per-app preset overrides (e.g. {"sumatrapdf.exe": "eink_warm"})
    "solar_circadian": False,       # calculate true astronomical sunrise/sunset
    "circadian_continuous": True,   # smooth Smootherstep twilight interpolation in auto mode
    "bedtime_hour": 23,             # habitual bedtime (24h); activates Brown et al. 3h <=10 mEDI lux window
    "melanopic_guard": True,        # enforce <=10 mEDI lux target during pre-bedtime window in auto mode
    "viewing_distance_cm": 60,      # eye-to-screen distance in cm (AAO 50-70 cm baseline)
    "screen_diagonal_in": 24.0,     # monitor diagonal inches for ocular irradiance modeling
    "hardware_rgb_gain": False,     # opt-in DDC/CI VCP 0x16/0x18/0x1A hardware monitor RGB gain warmth
    "content_adaptive_dimming": False,  # opt-in GDI desktop APL glare guard for bright white pages
    "pattern_glare_guard": False,   # opt-in Wilkins 1-4 cpd stripe glare spectral monitor & soft contrast trim
    "lca_blue_defocus": False,      # opt-in Swiatczak-Schaeffel Red-in-Focus blue LCA blur in GPU shader mode
    "smart_document_dark": False,   # opt-in ON/OFF local bright-document dark inversion in GPU shader mode
    "vcd_diopters": 0.0,            # opt-in Vision-Correcting Display spherical pre-compensation (-2.0..+2.0 D)
    "vcd_cylinder": 0.0,            # opt-in VCD astigmatic cylinder pre-compensation (-1.5..+1.5 D)
    "vcd_axis_deg": 90,             # VCD astigmatism axis in degrees (0..180)
    "on_pathway_boost": False,      # opt-in Poudel (2024) ON-pathway bright glyph lift for dark paper
    "shader_compositor": False,     # opt-in live DX11 Desktop Duplication + HLSL spatial shader overlay
    "panel_dimming_type": "unknown",# dc_safe | high_freq_pwm | oled_pwm | low_freq_pwm | unknown (TLM/SVM advisor)
    "circadian_model": "classic",   # classic | dynamical (FJK99 + Komal Nature 2026 ipRGC daytime gate ODE)
    "ocular_telemetry": False,      # opt-in contactless 11.7mm iris distance + EAR incomplete blink monitor
    "ocular_camera_index": 0,       # UVC/webcam index when ocular telemetry uses camera frames
    "ocular_focal_length_px": 600.0,# pinhole focal length calibration (px) for 11.7 mm iris distance
    "ocular_proximity_alert_cm": 40,# AAO minimum viewing distance alert threshold (cm)
    "ambient_auto_brightness": False,  # opt-in Windows ALS ambient lux brightness matching
    "monitor_pwm_safe_floor": 20,   # minimum hardware backlight % before delegating dimming to PWM-free matrix
    "monitor_offsets": {},          # per-monitor brightness offsets -50..+50 keyed by "<Name> #<N>"
    "latitude": None,               # optional GPS latitude (e.g. 40.71)
    "longitude": None,              # optional GPS longitude (e.g. -74.00)
    "utc_offset_hours": None,       # optional UTC offset override in hours
}


def config_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, APP_DIR_NAME)
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", APP_DIR_NAME)
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(xdg, APP_DIR_NAME)


def config_path() -> str:
    return os.path.join(config_dir(), CONFIG_NAME)


def _safe_int(val, default: int, lo: int | None = None, hi: int | None = None) -> int:
    try:
        if val is None:
            return default
        res = int(val)
        if lo is not None:
            res = max(lo, res)
        if hi is not None:
            res = min(hi, res)
        return res
    except (ValueError, TypeError):
        return default


def _safe_float(val, default: float, lo: float | None = None, hi: float | None = None) -> float:
    try:
        if val is None:
            return default
        res = float(val)
        if lo is not None:
            res = max(lo, res)
        if hi is not None:
            res = min(hi, res)
        return res
    except (ValueError, TypeError):
        return default


def _safe_bool(val, default: bool = False) -> bool:
    """Strictly evaluate boolean values without treating truthy strings like 'false' as True."""
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "1", "yes", "on", "t"):
            return True
        if s in ("false", "0", "no", "off", "f"):
            return False
    return default


def _validate(cfg: dict) -> dict:
    out = dict(DEFAULTS)
    if not isinstance(cfg, dict):
        return out
    for k, v in cfg.items():
        if k not in DEFAULTS:
            continue  # unknown keys dropped silently (forward compat)
        out[k] = v
    VALID_PRESETS = (
        "paper",
        "sepia",
        "eink",
        "warm_reading",
        "eink_warm",
        "amber_candle",
        "nightpaper",
        "inverted_paper",
        "custom",
        "auto",
        "off",
    )
    p_str = str(out.get("preset", "paper"))
    out["preset"] = p_str if p_str in VALID_PRESETS else "paper"
    cs_str = str(out.get("color_science", "classic")).strip().lower()
    out["color_science"] = cs_str if cs_str in ("classic", "bradford", "cam16_hk") else "classic"
    out["observer_age"] = _safe_int(out.get("observer_age"), DEFAULTS["observer_age"], 5, 100)
    out["kelvin"] = _safe_int(out.get("kelvin"), DEFAULTS["kelvin"], 1000, 15000)
    out["desaturation"] = _safe_float(out.get("desaturation"), DEFAULTS["desaturation"], 0.0, 1.0)
    out["black_floor"] = _safe_float(out.get("black_floor"), DEFAULTS["black_floor"], 0.0, 0.5)
    out["white_ceiling"] = _safe_float(out.get("white_ceiling"), DEFAULTS["white_ceiling"], 0.2, 1.0)
    out["contrast"] = _safe_float(out.get("contrast"), DEFAULTS["contrast"], 0.2, 2.0)
    out["backlight_day"] = _safe_int(out.get("backlight_day"), DEFAULTS["backlight_day"], 0, 100)
    out["backlight_night"] = _safe_int(out.get("backlight_night"), DEFAULTS["backlight_night"], 0, 100)
    out["night_start_hour"] = _safe_int(out.get("night_start_hour"), DEFAULTS["night_start_hour"], 0, 23)
    out["night_end_hour"] = _safe_int(out.get("night_end_hour"), DEFAULTS["night_end_hour"], 0, 23)
    out["invert_luminance"] = _safe_bool(out.get("invert_luminance"), DEFAULTS["invert_luminance"])
    out["grayscale_smoothing"] = _safe_bool(out.get("grayscale_smoothing"), DEFAULTS["grayscale_smoothing"])
    out["restore_backlight_on_exit"] = _safe_bool(out.get("restore_backlight_on_exit"), DEFAULTS["restore_backlight_on_exit"])
    out["breaks_enabled"] = _safe_bool(out.get("breaks_enabled"), DEFAULTS["breaks_enabled"])
    out["break_interval_minutes"] = _safe_int(out.get("break_interval_minutes"), DEFAULTS["break_interval_minutes"], 1, 60)
    out["break_duration_seconds"] = _safe_int(out.get("break_duration_seconds"), DEFAULTS["break_duration_seconds"], 5, 120)
    out["break_blink_prompts"] = _safe_bool(out.get("break_blink_prompts"), DEFAULTS["break_blink_prompts"])
    out["smooth_transition_ms"] = _safe_int(out.get("smooth_transition_ms"), DEFAULTS["smooth_transition_ms"], 0, 10000)
    out["hotkey_toggle"] = _safe_bool(out.get("hotkey_toggle"), DEFAULTS["hotkey_toggle"])
    out["night_dim_matrix"] = _safe_bool(out.get("night_dim_matrix"), DEFAULTS["night_dim_matrix"])
    out["auto_pause_fullscreen"] = _safe_bool(out.get("auto_pause_fullscreen"), DEFAULTS["auto_pause_fullscreen"])
    if isinstance(out.get("excluded_apps"), list):
        out["excluded_apps"] = [str(a).lower().strip() for a in out["excluded_apps"] if str(a).strip()]
    else:
        out["excluded_apps"] = []
    raw_ap = out.get("app_presets")
    clean_ap = {}
    if isinstance(raw_ap, dict):
        for app_k, p_val in raw_ap.items():
            ak = str(app_k).lower().strip()
            pv = str(p_val).lower().strip()
            if ak and pv in VALID_PRESETS:
                clean_ap[ak] = pv
    out["app_presets"] = clean_ap
    out["solar_circadian"] = _safe_bool(out.get("solar_circadian"), DEFAULTS["solar_circadian"])
    out["circadian_continuous"] = _safe_bool(out.get("circadian_continuous"), DEFAULTS["circadian_continuous"])
    out["bedtime_hour"] = _safe_int(out.get("bedtime_hour"), DEFAULTS["bedtime_hour"], 0, 23)
    out["melanopic_guard"] = _safe_bool(out.get("melanopic_guard"), DEFAULTS["melanopic_guard"])
    out["viewing_distance_cm"] = _safe_int(out.get("viewing_distance_cm"), DEFAULTS["viewing_distance_cm"], 30, 150)
    out["screen_diagonal_in"] = _safe_float(out.get("screen_diagonal_in"), DEFAULTS["screen_diagonal_in"], 10.0, 65.0)
    out["hardware_rgb_gain"] = _safe_bool(out.get("hardware_rgb_gain"), DEFAULTS["hardware_rgb_gain"])
    out["content_adaptive_dimming"] = _safe_bool(out.get("content_adaptive_dimming"), DEFAULTS["content_adaptive_dimming"])
    out["pattern_glare_guard"] = _safe_bool(out.get("pattern_glare_guard"), DEFAULTS["pattern_glare_guard"])
    out["lca_blue_defocus"] = _safe_bool(out.get("lca_blue_defocus"), DEFAULTS["lca_blue_defocus"])
    out["smart_document_dark"] = _safe_bool(out.get("smart_document_dark"), DEFAULTS["smart_document_dark"])
    out["vcd_diopters"] = _safe_float(out.get("vcd_diopters"), DEFAULTS["vcd_diopters"], -2.0, 2.0)
    out["vcd_cylinder"] = _safe_float(out.get("vcd_cylinder"), DEFAULTS["vcd_cylinder"], -1.5, 1.5)
    out["vcd_axis_deg"] = _safe_int(out.get("vcd_axis_deg"), DEFAULTS["vcd_axis_deg"], 0, 180)
    out["on_pathway_boost"] = _safe_bool(out.get("on_pathway_boost"), DEFAULTS["on_pathway_boost"])
    out["shader_compositor"] = _safe_bool(out.get("shader_compositor"), DEFAULTS["shader_compositor"])
    pd_str = str(out.get("panel_dimming_type", "unknown")).strip().lower()
    out["panel_dimming_type"] = pd_str if pd_str in ("dc_safe", "high_freq_pwm", "oled_pwm", "low_freq_pwm", "unknown") else "unknown"
    cm_str = str(out.get("circadian_model", "classic")).strip().lower()
    out["circadian_model"] = cm_str if cm_str in ("classic", "dynamical") else "classic"
    out["ocular_telemetry"] = _safe_bool(out.get("ocular_telemetry"), DEFAULTS["ocular_telemetry"])
    out["ocular_camera_index"] = _safe_int(out.get("ocular_camera_index"), DEFAULTS["ocular_camera_index"], 0, 16)
    out["ocular_focal_length_px"] = _safe_float(out.get("ocular_focal_length_px"), DEFAULTS["ocular_focal_length_px"], 100.0, 4000.0)
    out["ocular_proximity_alert_cm"] = _safe_int(out.get("ocular_proximity_alert_cm"), DEFAULTS["ocular_proximity_alert_cm"], 25, 70)
    out["ambient_auto_brightness"] = _safe_bool(out.get("ambient_auto_brightness"), DEFAULTS["ambient_auto_brightness"])
    out["monitor_pwm_safe_floor"] = _safe_int(out.get("monitor_pwm_safe_floor"), DEFAULTS["monitor_pwm_safe_floor"], 0, 80)
    raw_offsets = out.get("monitor_offsets")
    clean_offsets = {}
    if isinstance(raw_offsets, dict):
        for mk, mv in raw_offsets.items():
            mk_s = str(mk).strip()
            if mk_s:
                clean_offsets[mk_s] = _safe_int(mv, 0, -50, 50)
    out["monitor_offsets"] = clean_offsets
    if out.get("latitude") is not None:
        try:
            out["latitude"] = min(90.0, max(-90.0, float(out["latitude"])))
        except (ValueError, TypeError):
            out["latitude"] = None
    if out.get("longitude") is not None:
        try:
            out["longitude"] = min(180.0, max(-180.0, float(out["longitude"])))
        except (ValueError, TypeError):
            out["longitude"] = None
    if out.get("utc_offset_hours") is not None:
        try:
            out["utc_offset_hours"] = min(14.0, max(-14.0, float(out["utc_offset_hours"])))
        except (ValueError, TypeError):
            out["utc_offset_hours"] = None
    return out


def load() -> dict:
    path = config_path()
    if not os.path.isfile(path):
        return dict(DEFAULTS)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return dict(DEFAULTS)
        return _validate(data)
    except (OSError, ValueError, TypeError):
        return dict(DEFAULTS)


def save(cfg: dict) -> str:
    os.makedirs(config_dir(), exist_ok=True)
    clean = _validate(cfg)
    target = config_path()
    tmp = target + f".{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(clean, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except Exception:
        if os.path.isfile(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    return target


def is_night(now=None) -> bool:
    """True if local hour is inside the night window (or outside solar daylight).

    If solar_circadian is enabled, uses astronomical solar times.
    Otherwise compares against night_start_hour and night_end_hour:
      - Default window (e.g. 19 to 7) wraps midnight: True when h >= 19 or h < 7.
      - Non-wrapping window (e.g. 21 to 23): True when 21 <= h < 23.
    """
    import datetime
    cfg = load()
    if now is None:
        now = datetime.datetime.now().astimezone()
    if cfg.get("solar_circadian"):
        try:
            from . import circadian
            return circadian.is_solar_night(now, cfg)
        except Exception:
            pass
    h = now.hour
    start, end = cfg["night_start_hour"], cfg["night_end_hour"]
    if start <= end:
        return start <= h < end
    return h >= start or h < end


__all__ = [
    "DEFAULTS",
    "config_dir",
    "config_path",
    "load",
    "save",
    "is_night",
]

