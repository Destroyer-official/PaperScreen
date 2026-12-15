"""Backlight control via DDC/CI with graceful WMI fallback for laptops.

Chain: DDC/CI (dxva2) -> WMI (internal laptop panels) -> no-op with warning.
Never raises for unavailable hardware; reports what it did.
Supports multi-monitor setups with identical display names.
"""

from __future__ import annotations

import glob
import os
import subprocess
import sys
import threading
import time
from typing import List, Optional

from . import logger, signals, winlib
from .winlib import PaperAPIError

_BACKLIGHT_LOCK = threading.Lock()
_LAST_SET_TIME = 0.0
_LAST_SET_LEVEL = None


class MonitorBrightness:
    """One monitor's last-known state for restore purposes."""

    def __init__(self, handle: int, name: str, previous: Optional[int], key: str):
        self.handle = handle
        self.name = name
        self.previous = previous
        self.key = key


# ---------------------------------------------------------------------------
# WMI Fallback for Internal Laptop Displays
# ---------------------------------------------------------------------------

_INTERNAL_OUTPUT_TECHS = frozenset({
    6,           # DISPLAYCONFIG_OUTPUT_TECHNOLOGY_LVDS
    11,          # DISPLAYCONFIG_OUTPUT_TECHNOLOGY_DISPLAYPORT_EMBEDDED (eDP)
    13,          # DISPLAYCONFIG_OUTPUT_TECHNOLOGY_UDI_EMBEDDED
    0x80000000,  # DISPLAYCONFIG_OUTPUT_TECHNOLOGY_INTERNAL
    0xFFFFFFFF,  # DISPLAYCONFIG_OUTPUT_TECHNOLOGY_OTHER
})


def _has_internal_panel() -> bool:
    """Fast (<2 ms) CCD check whether an internal/embedded laptop panel is active.

    Falls back to True if CCD enumeration is unavailable/mocked so WMI still runs.
    """
    if not winlib.IS_WINDOWS:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        u32 = winlib.user32()
        if not hasattr(u32, "GetDisplayConfigBufferSizes") or not hasattr(u32, "QueryDisplayConfig"):
            return True
        path_count = wintypes.UINT()
        mode_count = wintypes.UINT()
        if u32.GetDisplayConfigBufferSizes(
            winlib.QDC_ONLY_ACTIVE_PATHS, ctypes.byref(path_count), ctypes.byref(mode_count)
        ) != 0 or path_count.value == 0:
            return True
        paths = (winlib.DISPLAYCONFIG_PATH_INFO * path_count.value)()
        modes = (ctypes.c_byte * (mode_count.value * 64))()
        if u32.QueryDisplayConfig(
            winlib.QDC_ONLY_ACTIVE_PATHS,
            ctypes.byref(path_count),
            paths,
            ctypes.byref(mode_count),
            modes,
            None,
        ) != 0:
            return True
        for i in range(path_count.value):
            tech = int(paths[i].targetInfo.outputTechnology) & 0xFFFFFFFF
            if tech in _INTERNAL_OUTPUT_TECHS:
                return True
        return False
    except Exception:
        return True


def _wmi_get_brightness() -> Optional[int]:
    """Query internal laptop display brightness via WMI (Windows only)."""
    if not winlib.IS_WINDOWS or not _has_internal_panel():
        return None
    try:
        cmd = [
            "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
            "(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness -ErrorAction Stop).CurrentBrightness"
        ]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=8, creationflags=flags)
        if res.returncode == 0 and res.stdout.strip().isdigit():
            return int(res.stdout.strip())
    except Exception as exc:
        logger.debug(f"WMI brightness query: {exc}")
    return None


def _wmi_set_brightness(level: int) -> bool:
    """Set internal laptop display brightness via WMI (Windows only)."""
    if not winlib.IS_WINDOWS or not _has_internal_panel():
        return False
    level = max(0, min(100, int(level)))
    try:
        cmd = [
            "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
            f"(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop) | ForEach-Object {{ $_.WmiSetBrightness(0, {level}) }}"
        ]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=8, creationflags=flags)
        return res.returncode == 0
    except Exception as exc:
        logger.debug(f"WMI brightness set: {exc}")
        return False


# ---------------------------------------------------------------------------
# Public Backlight API
# ---------------------------------------------------------------------------

def _extract_original(val) -> Optional[int]:
    """Extract integer brightness from either legacy int or structured dict."""
    if isinstance(val, int):
        return val
    if isinstance(val, dict):
        orig = val.get("original")
        if isinstance(orig, int):
            return orig
    return None


def list_monitors(include_vcp: bool = False) -> List[dict]:
    """Info dict per monitor (current brightness and optional VCP contrast/RGB gains)."""
    out = []
    try:
        with winlib.open_physical_monitors() as opened:
            for i, item in enumerate(opened):
                handle, name = item[0], item[1]
                cur = winlib.ddc_get_brightness(handle)
                if i > 0:
                    time.sleep(0.05)  # I2C recovery between monitors
                entry = {
                    "id": f"{name} #{i+1}",
                    "name": name,
                    "brightness": cur,
                    "ddc": cur is not None,
                    "method": "ddc" if cur is not None else "unsupported",
                }
                if include_vcp:
                    vcp_info = {}
                    for label, code in (
                        ("contrast", winlib.VCP_CONTRAST),
                        ("red_gain", winlib.VCP_RED_GAIN),
                        ("green_gain", winlib.VCP_GREEN_GAIN),
                        ("blue_gain", winlib.VCP_BLUE_GAIN),
                    ):
                        val = winlib.ddc_get_vcp(handle, code)
                        if val is not None:
                            vcp_info[label] = {"current": val[0], "max": val[1]}
                        time.sleep(0.02)
                    entry["vcp"] = vcp_info
                out.append(entry)
    except PaperAPIError as exc:
        logger.warn(f"Failed to enumerate DDC monitors: {exc}")

    # Check for internal laptop display independently (Windows WMI or Linux /sys/class/backlight)
    wmi_val = _wmi_get_brightness()
    if wmi_val is not None:
        out.append({
            "id": "Internal Display #1",
            "name": "Internal Laptop Display",
            "brightness": wmi_val,
            "ddc": False,
            "method": "wmi",
        })
    elif sys.platform.startswith("linux"):
        for idx_l, bdir in enumerate(sorted(glob.glob("/sys/class/backlight/*")), start=1):
            try:
                max_p = os.path.join(bdir, "max_brightness")
                cur_p = os.path.join(bdir, "actual_brightness")
                if not os.path.isfile(cur_p):
                    cur_p = os.path.join(bdir, "brightness")
                with open(max_p, "r", encoding="utf-8") as fm, open(cur_p, "r", encoding="utf-8") as fc:
                    mx = max(1, int(fm.read().strip()))
                    cv = int(fc.read().strip())
                pct = max(0, min(100, int(round((cv / float(mx)) * 100.0))))
                out.append({
                    "id": f"{os.path.basename(bdir)} #{idx_l}",
                    "name": os.path.basename(bdir),
                    "brightness": pct,
                    "ddc": False,
                    "method": "linux_sysfs",
                })
            except OSError:
                continue

    return out


def _resolve_monitor_level(base_level: int, offsets: Optional[dict], key: str, name: str = "") -> int:
    """Compute per-monitor clamped brightness 0..100 with optional offset dict."""
    if not isinstance(offsets, dict) or not offsets:
        return base_level
    delta = offsets.get(key)
    if delta is None and name:
        delta = offsets.get(name, 0)
    if delta is None:
        delta = 0
    try:
        return max(0, min(100, int(base_level) + int(delta)))
    except (TypeError, ValueError):
        return base_level


def set_brightness(
    level: int,
    remember: bool = True,
    rollback_on_failure: bool = False,
    offsets: Optional[dict] = None,
) -> dict:
    """Set brightness 0..100 on all DDC/WMI monitors. Returns report.

    Remembers previous values in on-disk journal so `paperscreen off` restores them.
    Keys monitors uniquely by compound ID so identical models do not collide.
    Optional ``offsets`` maps monitor IDs (e.g. ``"Dell U2720Q #1"``) or names to -50..+50 deltas.
    If rollback_on_failure is True, rolls back already changed monitors if a subsequent monitor fails.
    """
    global _LAST_SET_TIME, _LAST_SET_LEVEL
    level = max(0, min(100, int(level)))
    report = {"requested": level, "set": [], "failed": [], "skipped": [], "rolled_back": False}

    with _BACKLIGHT_LOCK:
        now = time.monotonic()
        # Trailing-edge deduplication: skip redundant write if same level requested within 150ms
        # (Bypass debounce when per-monitor offsets are supplied so offset calibration updates immediately.)
        if not offsets and level == _LAST_SET_LEVEL and (now - _LAST_SET_TIME) < 0.15:
            report["skipped"].append({"reason": "debounced"})
            return report

        _LAST_SET_TIME = now
        _LAST_SET_LEVEL = level

        journal = signals.load()
        previous_by_key: dict = dict(journal.get("backlight_previous", {}))

        try:
            with winlib.open_physical_monitors() as opened:
                for i, item in enumerate(opened):
                    handle, name = item[0], item[1]
                    dev_id = getattr(item, "device_id", "")
                    key = f"{name} #{i+1}"
                    mon_level = _resolve_monitor_level(level, offsets, key, name)
                    prev = winlib.ddc_get_brightness(handle)
                    time.sleep(0.05)  # I2C recovery window between read and write
                    if prev is None:
                        report["failed"].append({"name": key, "reason": "read brightness failed"})
                        continue
                    if prev == mon_level:
                        report["skipped"].append({"name": key, "reason": "already_at_level", "brightness": mon_level})
                        if remember and key not in previous_by_key:
                            previous_by_key[key] = {
                                "original": prev,
                                "status": "active",
                                "set_level": mon_level,
                                "device_id": dev_id,
                                "name": name,
                            }
                        continue
                    if winlib.ddc_set_brightness(handle, mon_level):
                        time.sleep(0.15)  # DDC write settling time for monitor microcontroller
                        report["set"].append({"name": key, "from": prev, "to": mon_level, "method": "ddc"})
                        if remember and key not in previous_by_key:
                            previous_by_key[key] = {
                                "original": prev,
                                "status": "active",
                                "set_level": mon_level,
                                "device_id": dev_id,
                                "name": name,
                            }
                    else:
                        report["failed"].append({"name": key, "reason": "SetMonitorBrightness failed"})
                        if rollback_on_failure:
                            break
        except PaperAPIError as exc:
            logger.warn(f"DDC set_brightness error: {exc}")

    # Rollback DDC changes if failure occurred and rollback requested
    if rollback_on_failure and report["failed"] and report["set"]:
        logger.warn("Activation failure detected; rolling back already modified monitors")
        try:
            with winlib.open_physical_monitors() as opened:
                for i, (handle, name) in enumerate(opened):
                    key = f"{name} #{i+1}"
                    for s in report["set"]:
                        if s["name"] == key:
                            winlib.ddc_set_brightness(handle, s["from"])
                            previous_by_key.pop(key, None)
        except Exception as exc:
            logger.error(f"Rollback error: {exc}")
        report["rolled_back"] = True
        report["set"] = []
        return report

    # Independent WMI (Windows) or Linux /sys/class/backlight adjustment
    wmi_prev = _wmi_get_brightness()
    if wmi_prev is not None:
        wmi_key = "Internal Display #1"
        wmi_level = _resolve_monitor_level(level, offsets, wmi_key, "Internal Laptop Display")
        if wmi_prev == wmi_level:
            report["skipped"].append({"name": wmi_key, "reason": "already_at_level", "brightness": wmi_level})
            if remember and wmi_key not in previous_by_key:
                previous_by_key[wmi_key] = {"original": wmi_prev, "status": "active", "set_level": wmi_level}
        elif _wmi_set_brightness(wmi_level):
            report["set"].append({"name": wmi_key, "from": wmi_prev, "to": wmi_level, "method": "wmi"})
            if remember and wmi_key not in previous_by_key:
                previous_by_key[wmi_key] = {"original": wmi_prev, "status": "active", "set_level": wmi_level}
        else:
            report["failed"].append({"name": wmi_key, "reason": "WMI set brightness failed"})
    elif not winlib.IS_WINDOWS and sys.platform.startswith("linux"):
        for idx_l, bdir in enumerate(sorted(glob.glob("/sys/class/backlight/*")), start=1):
            bname = os.path.basename(bdir)
            bkey = f"{bname} #{idx_l}"
            try:
                with open(os.path.join(bdir, "max_brightness"), "r", encoding="utf-8") as fm, \
                     open(os.path.join(bdir, "brightness"), "r", encoding="utf-8") as fc:
                    mx = max(1, int(fm.read().strip()))
                    cur_raw = int(fc.read().strip())
                prev_pct = max(0, min(100, int(round((cur_raw / float(mx)) * 100.0))))
                tgt_pct = _resolve_monitor_level(level, offsets, bkey, bname)
                new_raw = max(1 if tgt_pct > 0 else 0, int(round((tgt_pct / 100.0) * mx)))
                with open(os.path.join(bdir, "brightness"), "w", encoding="utf-8") as fw:
                    fw.write(str(new_raw))
                report["set"].append({"name": bkey, "from": prev_pct, "to": tgt_pct, "method": "linux_sysfs"})
                if remember and bkey not in previous_by_key:
                    previous_by_key[bkey] = {"original": prev_pct, "status": "active", "set_level": tgt_pct}
            except OSError:
                continue

    if remember and report["set"]:
        signals.update(backlight_previous=previous_by_key, backlight_level=level)

    return report


def restore() -> dict:
    """Restore brightness from the on-disk journal transactional record.
    
    Retains entries for any monitors that fail to restore so subsequent
    retries or `paperscreen doctor --repair` can restore them.
    """
    report = {"restored": [], "failed": [], "pending": []}
    journal = signals.load()
    previous_by_key: dict = dict(journal.get("backlight_previous", {}))
    if not previous_by_key:
        return report

    restored_keys = set()

    try:
        with winlib.open_physical_monitors() as opened:
            for i, item in enumerate(opened):
                handle, name = item[0], item[1]
                dev_id = getattr(item, "device_id", "")
                key = f"{name} #{i+1}"

                # 1. Exact compound key match (e.g. "Dell U2720Q #1")
                entry = previous_by_key.get(key)
                matched_key = key

                # 2. Match by hardware device_id if enumeration order or port shifted
                if entry is None and dev_id:
                    for k, v in list(previous_by_key.items()):
                        if isinstance(v, dict) and v.get("device_id") == dev_id and k not in restored_keys:
                            entry = v
                            matched_key = k
                            break

                # 3. Match by model name or topology-shifted key (e.g. was #2, now enumerated as #1)
                if entry is None:
                    if name in previous_by_key and name not in restored_keys:
                        entry = previous_by_key[name]
                        matched_key = name
                    else:
                        for k, v in list(previous_by_key.items()):
                            if (k.startswith(f"{name} #") or k == name) and k not in restored_keys:
                                entry = v
                                matched_key = k
                                break

                prev_val = _extract_original(entry)
                if prev_val is not None:
                    cur = winlib.ddc_get_brightness(handle)
                    if cur == prev_val:
                        report["restored"].append({"name": matched_key, "to": prev_val, "method": "ddc", "skipped": "already_at_level"})
                        restored_keys.add(matched_key)
                        continue
                    if winlib.ddc_set_brightness(handle, prev_val):
                        time.sleep(0.15)  # DDC write settling time
                        report["restored"].append({"name": matched_key, "to": prev_val, "method": "ddc"})
                        restored_keys.add(matched_key)
                    else:
                        report["failed"].append({"name": matched_key, "reason": "DDC set failed"})
    except PaperAPIError as exc:
        logger.warn(f"DDC restore error: {exc}")

    # Restore WMI internal display if present in journal
    wmi_key = "Internal Display #1"
    if wmi_key in previous_by_key:
        wmi_val = _extract_original(previous_by_key[wmi_key])
        if wmi_val is not None:
            if _wmi_set_brightness(wmi_val):
                report["restored"].append({"name": wmi_key, "to": wmi_val, "method": "wmi"})
                restored_keys.add(wmi_key)
            else:
                report["failed"].append({"name": wmi_key, "reason": "WMI restore failed"})

    if sys.platform.startswith("linux") and not winlib.IS_WINDOWS:
        for idx_l, bdir in enumerate(sorted(glob.glob("/sys/class/backlight/*")), start=1):
            bname = os.path.basename(bdir)
            bkey = f"{bname} #{idx_l}"
            entry_l = previous_by_key.get(bkey)
            prev_pct = _extract_original(entry_l)
            if prev_pct is not None:
                try:
                    with open(os.path.join(bdir, "max_brightness"), "r", encoding="utf-8") as fm:
                        mx = max(1, int(fm.read().strip()))
                    with open(os.path.join(bdir, "brightness"), "w", encoding="utf-8") as fw:
                        fw.write(str(max(1 if prev_pct > 0 else 0, int(round((prev_pct / 100.0) * mx)))))
                    report["restored"].append({"name": bkey, "to": prev_pct, "method": "linux_sysfs"})
                    restored_keys.add(bkey)
                except OSError:
                    report["failed"].append({"name": bkey, "reason": "linux sysfs write permission denied"})

    # Transactional journal update: only remove successfully restored monitors
    for rk in restored_keys:
        previous_by_key.pop(rk, None)

    report["pending"] = list(previous_by_key.keys())

    if not previous_by_key:
        signals.update(backlight_previous=None, backlight_level=None)
    else:
        signals.update(backlight_previous=previous_by_key)

    return report


def set_rgb_gains(gains_rgb: tuple, remember: bool = True) -> dict:
    """Set hardware monitor RGB gains (0x16/0x18/0x1A) proportionally on supported DDC monitors.

    Saves baseline per-monitor VCP gains transactionally in `state.json` (`vcp_rgb_previous`)
    so `restore_rgb_gains()` / `restore()` / `doctor --repair` always reverts hardware OSD state.
    """
    r_scale, g_scale, b_scale = (max(0.1, min(1.0, float(x))) for x in gains_rgb)
    report = {"requested": (round(r_scale, 3), round(g_scale, 3), round(b_scale, 3)), "set": [], "skipped": []}

    with _BACKLIGHT_LOCK:
        journal = signals.load()
        prev_map = dict(journal.get("vcp_rgb_previous", {}))
        try:
            with winlib.open_physical_monitors() as opened:
                for i, item in enumerate(opened):
                    handle, name = item[0], item[1]
                    dev_id = getattr(item, "device_id", "")
                    key = f"{name} #{i+1}"

                    r_cur = winlib.ddc_get_vcp(handle, winlib.VCP_RED_GAIN)
                    g_cur = winlib.ddc_get_vcp(handle, winlib.VCP_GREEN_GAIN)
                    b_cur = winlib.ddc_get_vcp(handle, winlib.VCP_BLUE_GAIN)
                    if not (r_cur and g_cur and b_cur):
                        report["skipped"].append({"name": key, "reason": "vcp_rgb_unsupported"})
                        continue

                    if key not in prev_map:
                        prev_map[key] = {
                            "r": r_cur[0], "g": g_cur[0], "b": b_cur[0],
                            "device_id": dev_id, "name": name,
                        }
                    base = prev_map[key]
                    target_r = max(1, int(round(base["r"] * r_scale)))
                    target_g = max(1, int(round(base["g"] * g_scale)))
                    target_b = max(1, int(round(base["b"] * b_scale)))

                    ok_r = True if r_cur[0] == target_r else winlib.ddc_set_vcp(handle, winlib.VCP_RED_GAIN, target_r)
                    time.sleep(0.03)
                    ok_g = True if g_cur[0] == target_g else winlib.ddc_set_vcp(handle, winlib.VCP_GREEN_GAIN, target_g)
                    time.sleep(0.03)
                    ok_b = True if b_cur[0] == target_b else winlib.ddc_set_vcp(handle, winlib.VCP_BLUE_GAIN, target_b)
                    time.sleep(0.03)

                    if ok_r and ok_g and ok_b:
                        report["set"].append({"name": key, "rgb": (target_r, target_g, target_b)})
                    else:
                        report["skipped"].append({"name": key, "reason": "vcp_write_partial_or_failed"})
        except PaperAPIError as exc:
            logger.warn(f"DDC set_rgb_gains error: {exc}")

        if remember and report["set"]:
            signals.update(vcp_rgb_previous=prev_map)
    return report


def restore_rgb_gains() -> dict:
    """Restore hardware monitor RGB gains (0x16/0x18/0x1A) from journal."""
    report = {"restored": [], "failed": []}
    journal = signals.load()
    prev_map = dict(journal.get("vcp_rgb_previous", {}))
    if not prev_map:
        return report

    restored_keys = set()
    try:
        with winlib.open_physical_monitors() as opened:
            for i, item in enumerate(opened):
                handle, name = item[0], item[1]
                dev_id = getattr(item, "device_id", "")
                key = f"{name} #{i+1}"
                entry = prev_map.get(key)
                matched = key
                if entry is None and dev_id:
                    for k, v in list(prev_map.items()):
                        if isinstance(v, dict) and v.get("device_id") == dev_id and k not in restored_keys:
                            entry, matched = v, k
                            break
                if not isinstance(entry, dict):
                    continue
                ok_all = True
                for ch_k, code in (("r", winlib.VCP_RED_GAIN), ("g", winlib.VCP_GREEN_GAIN), ("b", winlib.VCP_BLUE_GAIN)):
                    if ch_k in entry:
                        if not winlib.ddc_set_vcp(handle, code, int(entry[ch_k])):
                            ok_all = False
                        time.sleep(0.03)
                if ok_all:
                    report["restored"].append({"name": matched, "rgb": (entry.get("r"), entry.get("g"), entry.get("b"))})
                    restored_keys.add(matched)
                else:
                    report["failed"].append({"name": matched, "reason": "vcp_restore_failed"})
    except PaperAPIError as exc:
        logger.warn(f"DDC restore_rgb_gains error: {exc}")

    for rk in restored_keys:
        prev_map.pop(rk, None)
    signals.update(vcp_rgb_previous=prev_map if prev_map else None)
    return report


def resolve_pwm_safe_split(target_level: int, pwm_floor: int = 20) -> tuple[int, float]:
    """Keep hardware backlight >= `pwm_floor` to avoid sub-240Hz PWM flicker, delegating extra dim to matrix.

    Returns (hardware_backlight_pct, software_luminance_scale_in_0_25_to_1_0).
    """
    tgt = max(0, min(100, int(target_level)))
    floor = max(0, min(80, int(pwm_floor)))
    if floor <= 0 or tgt >= floor:
        return tgt, 1.0
    ratio = max(0.25, min(1.0, float(tgt) / float(floor)))
    return floor, round(ratio, 3)


def assess_tlm_risk(panel_dimming_type: str = "unknown", brightness_pct: int = 60, pwm_floor: int = 20) -> dict:
    """Assess IEEE 1789 / CIE Stroboscopic Visibility (SVM) TLM flicker risk for the panel dimming profile."""
    ptype = str(panel_dimming_type or "unknown").strip().lower()
    bri = max(0, min(100, int(brightness_pct)))
    floor = max(0, min(80, int(pwm_floor)))

    profiles = {
        "dc_safe": {"recommended_floor": 0, "freq_note": "DC continuous current (no PWM duty ripple)", "base_risk": "low"},
        "high_freq_pwm": {"recommended_floor": 20, "freq_note": ">=3 kHz IEEE 1789 low-risk zone", "base_risk": "low"},
        "oled_pwm": {"recommended_floor": 45, "freq_note": "OLED 240-480 Hz PWM / BFI ripple at low gray/lum", "base_risk": "moderate"},
        "low_freq_pwm": {"recommended_floor": 60, "freq_note": "<1 kHz PWM risk zone (elevated SVM / occipital fatigue)", "base_risk": "high"},
        "unknown": {"recommended_floor": 20, "freq_note": "Standard conservative >=20% hardware backlight floor", "base_risk": "moderate"},
    }
    info = profiles.get(ptype, profiles["unknown"])
    hw_bri, sw_scale = resolve_pwm_safe_split(bri, floor)
    rec_floor = info["recommended_floor"]
    if floor >= rec_floor:
        effective_risk = "low" if ptype in ("dc_safe", "high_freq_pwm") else "mitigated"
    else:
        effective_risk = info["base_risk"]
    return {
        "panel_dimming_profile": ptype if ptype in profiles else "unknown",
        "hardware_backlight_pct": hw_bri,
        "matrix_dimming_scale": sw_scale,
        "current_pwm_floor": floor,
        "recommended_pwm_floor": rec_floor,
        "tlm_risk": effective_risk,
        "mitigation_active": sw_scale < 0.999,
        "note": info["freq_note"],
    }


def repair() -> dict:
    """Scan journal for unrestored/pending backlight and VCP RGB records and attempt restoration."""
    rep = restore()
    vcp_rep = restore_rgb_gains()
    if vcp_rep["restored"] or vcp_rep["failed"]:
        rep["vcp_rgb"] = vcp_rep
    return rep


__all__ = [
    "MonitorBrightness",
    "list_monitors",
    "set_brightness",
    "set_rgb_gains",
    "restore_rgb_gains",
    "resolve_pwm_safe_split",
    "assess_tlm_risk",
    "restore",
    "repair",
]
