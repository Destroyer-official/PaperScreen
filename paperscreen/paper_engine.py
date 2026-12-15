"""PaperScreen engine: apply/release the paper effect via a resident daemon.

Architecture (verified against Windows behavior):
- The full-screen magnifier color transform is SESSION-BOUND: it vanishes
  when the applying process exits. Therefore `on` spawns a detached daemon
  that holds the effect; `off` flips the journal flag and the daemon reverts
  and exits. Killing the daemon also clears the effect (session teardown),
  so no stuck-tint state is possible.
- DDC backlight changes ARE persistent hardware state, so they are applied
  by the CLI process directly and journaled for cross-process restore.
"""

from __future__ import annotations

import datetime
import sys
import time

from . import backlight, breaks, circadian, cleartype, color_matrix, config, os_display, signals, spawn, winlib

MAX_DAEMON_WAIT = 10


def apply(preset: str = None, set_backlight: bool = True) -> dict:
    """Activate paper mode by spawning the daemon (Windows, Linux, macOS). Returns status dict."""
    cfg = config.load()
    preset = preset or cfg["preset"]
    if preset == "auto":
        preset = "auto"  # daemon resolves day/night matrices dynamically

    journal = signals.load()
    old_pid = journal.get("pid")
    report: dict = {"preset": preset, "matrix": None, "backlight": None, "smoothing": None, "status": "active"}

    if spawn.is_daemon_running():
        # daemon alive: update journal and wake daemon immediately
        signals.update(
            active=True,
            preset=preset,
            status="ready",
            applied_at=datetime.datetime.now().isoformat(timespec="seconds"),
        )
        if sys.platform == "win32":
            from . import tray
            winlib.post_tray_command(tray.CMD_HEADER)
        report["matrix"] = f"daemon pid {old_pid} updated" if old_pid else "daemon updated"
    else:
        signals.update(
            active=True,
            preset=preset,
            pid=None,
            status="starting",
            applied_at=datetime.datetime.now().isoformat(timespec="seconds"),
        )
        target_args = ["daemon"] if getattr(sys, "frozen", False) else ["paperscreen.daemon"]
        pid = spawn.start_detached(target_args)
        if pid:
            daemon_ready = False
            # Frozen --onefile PyInstaller binaries unpack to %TEMP% before starting Python.
            wait_secs = max(MAX_DAEMON_WAIT, 25) if getattr(sys, "frozen", False) else MAX_DAEMON_WAIT
            deadline = time.time() + wait_secs
            # Give a freshly launched process a brief grace window before checking liveness.
            grace_until = time.time() + 1.5
            while time.time() < deadline:
                if spawn.is_daemon_running():
                    daemon_ready = True
                    break
                if time.time() > grace_until and not spawn.is_alive(pid):
                    break
                time.sleep(0.1)

            if daemon_ready:
                report["matrix"] = f"daemon pid {pid} started"
                report["status"] = "ready"
            else:
                signals.update(active=False, pid=None, status="failed")
                report["matrix"] = "daemon failed to start within timeout"
                report["status"] = "failed"
                return report
        else:
            # spawn failed: fall back via cross-platform OS display layer
            try:
                res_os = os_display.apply_matrix(color_matrix.preset(preset))
                report["matrix"] = f"in-process fallback ({res_os.get('backend')})"
                report["status"] = "fallback" if res_os.get("ok") else "failed"
                if not res_os.get("ok"):
                    signals.update(active=False, status="failed")
                    return report
            except Exception as exc:
                signals.update(active=False, status="failed")
                report["matrix"] = f"in-process fallback failed: {exc}"
                report["status"] = "failed"
                return report

    if set_backlight:
        if preset == "auto" and cfg.get("circadian_continuous", True):
            level = circadian.circadian_state(cfg=cfg)["target_backlight"]
        else:
            level = cfg["backlight_night"] if config.is_night() else cfg["backlight_day"]
        hw_level, _pwm_scale = backlight.resolve_pwm_safe_split(level, cfg.get("monitor_pwm_safe_floor", 20))
        try:
            report["backlight"] = backlight.set_brightness(
                hw_level,
                rollback_on_failure=True,
                offsets=cfg.get("monitor_offsets"),
            )
        except winlib.PaperAPIError as exc:
            report["backlight"] = {"error": str(exc)}

    if sys.platform == "win32" and cfg["grayscale_smoothing"]:
        report["smoothing"] = cleartype.enable_grayscale_smoothing()

    return report


def release(reason: str = "manual") -> dict:
    """Deactivate paper mode: flag off; daemon reverts matrix/LUT and exits.
    Backlight + smoothing restored here (they're process-independent)."""
    cfg = config.load()
    report: dict = {"reason": reason, "matrix": None, "backlight": None, "smoothing": None}

    signals.update(active=False, status="stopping")

    # wait briefly for daemon to revert matrix (it does it on exit)
    if spawn.is_daemon_running():
        deadline = time.time() + MAX_DAEMON_WAIT
        while time.time() < deadline and spawn.is_daemon_running():
            time.sleep(0.1)
        if spawn.is_daemon_running():
            report["matrix"] = "daemon stop timed out"
            report["status"] = "timeout"
        else:
            report["matrix"] = "daemon reverted and exited"
            report["status"] = "stopped"
    else:
        # no daemon: restore neutral display directly on host OS
        try:
            res_r = os_display.restore()
            report["matrix"] = f"identity restored ({res_r.get('backend', 'os')})"
            report["status"] = "stopped"
        except winlib.PaperAPIError as exc:
            report["matrix"] = f"error: {exc}"
            report["status"] = "error"

    if cfg.get("restore_backlight_on_exit", True):
        try:
            pre_j = signals.load()
            bl_rep = backlight.restore()
            if (
                not bl_rep.get("restored")
                and not bl_rep.get("failed")
                and not bl_rep.get("pending")
                and isinstance(pre_j.get("last_backlight_restore"), dict)
            ):
                bl_rep = pre_j["last_backlight_restore"]
            report["backlight"] = bl_rep
            vcp_rep = backlight.restore_rgb_gains()
            if not vcp_rep.get("restored") and not vcp_rep.get("failed") and isinstance(pre_j.get("last_vcp_restore"), dict):
                vcp_rep = pre_j["last_vcp_restore"]
            if vcp_rep.get("restored") or vcp_rep.get("failed"):
                report["vcp_rgb"] = vcp_rep
        except winlib.PaperAPIError as exc:
            report["backlight"] = {"error": str(exc)}
    else:
        report["backlight"] = {"skipped": "restore_backlight_on_exit is false"}

    try:
        report["smoothing"] = cleartype.restore_previous()
    except winlib.PaperAPIError as exc:
        report["smoothing"] = f"error: {exc}"

    if report.get("status") != "timeout":
        signals.update(active=False, pid=None, status="stopped", last_backlight_restore=None, last_vcp_restore=None)
    else:
        signals.update(status="timeout", last_backlight_restore=None, last_vcp_restore=None)
    return report


def status() -> dict:
    journal = signals.load()
    daemon_running = spawn.is_daemon_running()
    identity = color_matrix.identity()
    if daemon_running:
        is_identity = False
    elif sys.platform != "win32":
        is_identity = None
    else:
        try:
            current = winlib.mag_get_color_effect()
        except winlib.PaperAPIError:
            current = None
        is_identity = current is not None and all(
            abs(current[r][c] - identity[r][c]) < 1e-6 for r in range(5) for c in range(5)
        )
    pid = journal.get("pid")
    active_preset = journal.get("preset")
    cfg = config.load()
    c_state = circadian.circadian_state(cfg=cfg, ode_state=journal.get("ode_state"))
    ocular_m = journal.get("ocular_metrics")
    eff_dist = (
        float(ocular_m["distance_cm"])
        if isinstance(ocular_m, dict) and isinstance(ocular_m.get("distance_cm"), (int, float)) and cfg.get("ocular_telemetry")
        else float(cfg.get("viewing_distance_cm", 60))
    )
    ergonomics = None
    if bool(journal.get("active")) and daemon_running and active_preset:
        try:
            from . import daemon
            night = c_state["is_night"] if cfg.get("solar_circadian") else config.is_night()
            bri = journal.get("backlight_level") or (c_state["target_backlight"] if active_preset == "auto" else cfg.get("backlight_day", 60))
            _hw_lvl, pwm_scale = backlight.resolve_pwm_safe_split(int(bri), cfg.get("monitor_pwm_safe_floor", 20))
            m = daemon.matrix_for(
                active_preset,
                night,
                cfg=cfg,
                night_blend=c_state["night_blend"],
                melatonin_blend=c_state.get("melatonin_blend", 0.0),
                pwm_scale=pwm_scale,
            )
            ergonomics = color_matrix.analyze_matrix(m)
            ergonomics["ocular_medi"] = color_matrix.estimate_ocular_medi(
                m,
                backlight_pct=float(bri),
                viewing_distance_cm=eff_dist,
                screen_diagonal_in=float(cfg.get("screen_diagonal_in", 24.0)),
                observer_age=int(cfg.get("observer_age", 32)),
            )
        except Exception:
            ergonomics = None

    bri_now = int(journal.get("backlight_level") or cfg.get("backlight_day", 60))
    tlm_risk = backlight.assess_tlm_risk(
        panel_dimming_type=str(cfg.get("panel_dimming_type", "unknown")),
        brightness_pct=bri_now,
        pwm_floor=int(cfg.get("monitor_pwm_safe_floor", 20)),
    )

    return {
        "engine_active": bool(journal.get("active")) and daemon_running,
        "daemon_pid": pid if daemon_running else None,
        "daemon_alive": daemon_running,
        "matrix_is_identity": is_identity,
        "display_backend": os_display.probe(),
        "preset": active_preset,
        "applied_at": journal.get("applied_at"),
        "backlight_level": journal.get("backlight_level"),
        "shader_compositor": bool(cfg.get("shader_compositor", False)),
        "cleartype": cleartype.status(),
        "ergonomics": ergonomics,
        "circadian": c_state,
        "ocular": ocular_m,
        "tlm_risk": tlm_risk,
        "glare_2d_metrics": journal.get("glare_2d_metrics"),
        "polarity_stats": journal.get("polarity_stats"),
        "break_stats": breaks.get_stats(),
    }


__all__ = [
    "apply",
    "release",
    "status",
]
