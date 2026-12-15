"""Resident daemon: holds the magnification color effect while paper mode is on.

The Windows full-screen magnifier color transform is session-bound: it is
cleared when the applying process exits (verified empirically). So a
detached resident process must keep running while paper mode is active.

Features:
- Pure-Win32 zero-dependency System Tray Icon & Desktop Context Menu.
- Smooth eased matrix transitions (~1 s, 30 fps stepping — no flicker).
- Night schedule: auto-switches between day/night matrices at configured hours.
- Global hotkey toggle (RegisterHotKey, default Ctrl+Alt+P).
- Journal-driven: exits and reverts when `active` goes false.
- Hard kill also clears the effect automatically (session teardown).
- Survives Windows Explorer restarts (TaskbarCreated message).
- Re-applies matrix on system wake from sleep/hibernate (WM_POWERBROADCAST).
"""

from __future__ import annotations

import atexit
import ctypes
import datetime
import os
import sys
import threading
import time
from ctypes import wintypes

from . import (
    ambient,
    backlight,
    breaks,
    circadian,
    cleartype,
    color_matrix,
    config,
    logger,
    ocular,
    os_display,
    pattern_glare,
    shader_engine,
    signals,
    spawn,
    toasts,
    tray,
    winlib,
)

POLL_SECONDS = 0.5
TRANSITION_SECONDS = 1.0
TRANSITION_FPS = 30

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_P = 0x50
VK_N = 0x4E
HOTKEY_ID = 0xB001        # Ctrl+Alt+P (Toggle On/Off)
HOTKEY_CYCLE_ID = 0xB002  # Ctrl+Alt+N (Cycle Preset)

CYCLE_PRESETS = (
    "paper",
    "sepia",
    "warm_reading",
    "eink",
    "eink_warm",
    "amber_candle",
    "nightpaper",
    "inverted_paper",
)


_transition_lock = threading.RLock()
_transition_generation = 0


def matrix_for(
    preset: str,
    night: bool = False,
    cfg: Optional[dict] = None,
    night_blend: Optional[float] = None,
    melatonin_blend: float = 0.0,
    apl_scale: float = 1.0,
    pwm_scale: float = 1.0,
):
    if cfg is None:
        cfg = config.load()
    sci = cfg.get("color_science", "classic")
    dim = night and cfg.get("night_dim_matrix", False)
    scale = max(0.25, min(1.0, float(apl_scale))) * max(0.25, min(1.0, float(pwm_scale)))
    scale = max(0.25, min(1.0, scale))
    if preset == "auto":
        if cfg.get("circadian_continuous", True):
            c_st = circadian.circadian_state(cfg=cfg) if night_blend is None else None
            blend = night_blend if night_blend is not None else c_st["night_blend"]
            m_blend = melatonin_blend if night_blend is not None else c_st.get("melatonin_blend", 0.0)
            m = color_matrix.adaptive_paper_matrix(
                blend,
                color_science=sci,
                night_dim_matrix=cfg.get("night_dim_matrix", False),
                melatonin_blend=m_blend,
            )
        else:
            m = color_matrix.preset("nightpaper" if night else "paper", color_science=sci)
    elif preset in color_matrix.PRESET_VALUES:
        params = dict(color_matrix.PRESET_VALUES[preset])
        if dim and "luminance" not in params:
            params["luminance"] = 0.85
        if preset == "inverted_paper":
            m = color_matrix.inverted_paper_matrix(
                kelvin=cfg.get("kelvin", params.get("kelvin", 4400)),
                desaturation=cfg.get("desaturation", params.get("desaturation", 0.20)),
                black_floor=cfg.get("black_floor", params.get("black_floor", 0.10)),
                white_ceiling=cfg.get("white_ceiling", params.get("white_ceiling", 0.90)),
                luminance=params.get("luminance", 1.0),
            )
        else:
            m = color_matrix.paper_matrix(**params, color_science=sci)
    elif preset in color_matrix.PRESETS:
        m = color_matrix.preset(preset, color_science=sci)
    else:
        if cfg.get("invert_luminance", False) or preset == "inverted_paper":
            m = color_matrix.inverted_paper_matrix(
                kelvin=cfg.get("kelvin", 4400),
                desaturation=cfg.get("desaturation", 0.20),
                black_floor=cfg.get("black_floor", 0.10),
                white_ceiling=cfg.get("white_ceiling", 0.90),
                luminance=0.85 if dim else 1.0,
            )
        else:
            m = color_matrix.paper_matrix(
                kelvin=cfg["kelvin"],
                desaturation=cfg["desaturation"],
                black_floor=cfg["black_floor"],
                white_ceiling=cfg["white_ceiling"],
                contrast=cfg["contrast"],
                luminance=0.85 if dim else 1.0,
                color_science=sci,
            )
    if scale < 0.999 and preset != "off":
        m = tuple(
            tuple((m[r][c] * scale if (c < 3 and r != 3) else m[r][c]) for c in range(5))
            for r in range(5)
        )
    return m


def _lerp_apply(target, on_done=None):
    """Smoothly transition from current effect to `target` matrix.

    Guarded by re-entrant _transition_lock with generation tracking.
    Runs on the main GUI thread to comply strictly with the Windows Magnification
    API thread affinity rule (Win32 MagSetFullscreenColorEffect fails on secondary threads).
    Pumps Windows messages via PeekMessageW on every frame so UI, tray clicks, and hotkeys
    remain 100% responsive throughout transitions without deadlocking on re-entrant commands.
    """
    global _transition_generation
    with _transition_lock:
        _transition_generation += 1
        my_gen = _transition_generation

        cfg = config.load()
        trans_ms = cfg.get("smooth_transition_ms", 1000)
        trans_sec = max(0.0, trans_ms / 1000.0)

        if trans_sec <= 0.05:
            winlib.mag_set_color_effect(target)
            if on_done:
                on_done()
            return

        try:
            start = winlib.mag_get_color_effect()
        except Exception:
            start = None
        if start is None:
            winlib.mag_set_color_effect(target)
            if on_done:
                on_done()
            return
        start = tuple(tuple(row) for row in start)
        steps = max(2, int(trans_sec * TRANSITION_FPS))

        u32 = winlib.user32()
        msg = wintypes.MSG()
        pmsg = ctypes.byref(msg)

        for i in range(1, steps + 1):
            # Dispatch messages during transition so UI and tray never freeze
            while u32.PeekMessageW(pmsg, 0, 0, 0, 1):
                if msg.message == 0x0012:  # WM_QUIT
                    u32.PostQuitMessage(0)
                    return
                u32.TranslateMessage(pmsg)
                u32.DispatchMessageW(pmsg)
                # If a re-entrant command initiated a newer transition, yield immediately
                if _transition_generation != my_gen:
                    return

            if _transition_generation != my_gen:
                return

            t = color_matrix.ease(i / steps)
            try:
                winlib.mag_set_color_effect(color_matrix.lerp_matrix(start, target, t))
            except Exception as exc:
                logger.debug(f"Interpolation step failed: {exc}")
            time.sleep(1.0 / TRANSITION_FPS)

        if _transition_generation != my_gen:
            return

        # ensure exact target
        try:
            winlib.mag_set_color_effect(target)
        except Exception as exc:
            logger.warn(f"Final target matrix apply failed: {exc}")
        if on_done:
            on_done()


class Daemon:
    def __init__(self):
        self.stop = threading.Event()
        self.current_preset = None
        self.current_night = None
        self.tray_icon: tray.SystemTray | None = None
        self.last_matrix = None
        self.session_locked = False
        self.break_scheduler = breaks.BreakScheduler()
        self.last_circadian_backlight: Optional[int] = None
        self.last_ambient_check: float = 0.0
        self._ambient_busy: bool = False
        self._last_ambient_backlight: Optional[int] = None
        self._apl_ema: float = 0.5
        self._last_apl_check: float = 0.0
        self._glare_scale: float = 1.0
        self._glare_damp: float = 0.0
        self._last_glare_check: float = 0.0
        self._pwm_scale: float = 1.0
        self._effective_view_dist: float = 60.0
        self._last_vcp_kelvin: Optional[int] = None
        self._ode_state: Optional[dict] = None
        self._last_ode_ts: float = 0.0
        self._dx11_overlay: Optional[shader_engine.Dx11OverlayEngine] = None
        self._ocular_session: Optional[ocular.OcularCameraSession] = None
        self._last_ocular_coach_ts: float = 0.0
        self._proximity_alert_since: Optional[float] = None
        self._glare_angle_deg: float = 90.0
        self._latest_ocular_metrics: Optional[dict] = None
        self._polarity_date: str = ""
        self._polarity_ticks: int = 0
        self._polarity_off_sum: float = 0.0
        self._polarity_on_sum: float = 0.0
        self._off_exposure_min: float = 0.0
        self._on_exposure_min: float = 0.0
        self._continuous_off_min: float = 0.0
        self._last_polarity_nudge_ts: float = 0.0

    def _sync_hardware_rgb(self, preset: str, cfg: dict, c_state: Optional[dict] = None) -> None:
        """Apply hardware DDC/CI VCP RGB gain warmth if `hardware_rgb_gain` is enabled."""
        if not cfg.get("hardware_rgb_gain", False):
            return
        try:
            if preset == "auto":
                st = c_state or circadian.circadian_state(cfg=cfg)
                k_val = int(st.get("target_kelvin", 4400))
            elif preset in color_matrix.PRESET_VALUES:
                k_val = int(color_matrix.PRESET_VALUES[preset].get("kelvin", 4400))
            else:
                k_val = int(cfg.get("kelvin", 4400))
            if self._last_vcp_kelvin is None or abs(k_val - self._last_vcp_kelvin) >= 150:
                backlight.set_rgb_gains(color_matrix.tint_gains(k_val))
                self._last_vcp_kelvin = k_val
        except Exception as exc:
            logger.debug(f"_sync_hardware_rgb failed: {exc}")

    def _is_standalone_breaks_running(self) -> bool:
        """Return True if an independent `paperscreen break` timer holds its mutex."""
        if sys.platform != "win32":
            return False
        try:
            k32 = winlib.kernel32()
            SYNCHRONIZE = 0x00100000
            h = k32.OpenMutexW(SYNCHRONIZE, False, breaks._BREAKS_MUTEX_NAME)
            if h:
                k32.CloseHandle(h)
                return True
        except Exception:
            pass
        return False

    def _maybe_sync_ambient(self, now: float) -> None:
        """Non-blocking background Ambient Light Sensor poll (every 60s)."""
        if self._ambient_busy or (now - self.last_ambient_check) < 60.0:
            return
        self.last_ambient_check = now
        self._ambient_busy = True

        def _worker():
            try:
                lux = ambient.read_lux(use_cache=False)
                if lux is not None:
                    rec = ambient.recommended_brightness_from_lux(lux)
                    if self._last_ambient_backlight is None or abs(rec - self._last_ambient_backlight) >= 5:
                        cfg_now = config.load()
                        backlight.set_brightness(rec, offsets=cfg_now.get("monitor_offsets"))
                        self._last_ambient_backlight = rec
                        logger.info(f"ALS ambient match: {lux} lux -> {rec}% brightness")
            except Exception as exc:
                logger.debug(f"Ambient auto-brightness sync failed: {exc}")
            finally:
                self._ambient_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _step_persistent_ode(self, cfg: dict, now: float, night: bool) -> Optional[dict]:
        """Advance & persist FJK99 + Komal (2026) circadian ODE state across daemon runtime."""
        if str(cfg.get("circadian_model", "classic")).lower() != "dynamical":
            return None
        now_dt = datetime.datetime.now().astimezone()
        local_hr = now_dt.hour + now_dt.minute / 60.0 + now_dt.second / 3600.0
        if self._ode_state is None:
            saved_ode = signals.load().get("ode_state")
            if isinstance(saved_ode, dict) and "x" in saved_ode and "xc" in saved_ode:
                self._ode_state = dict(saved_ode)
            else:
                self._ode_state = circadian.default_ode_state(
                    bedtime_hour=int(cfg.get("bedtime_hour", 23)),
                    local_hour=local_hr,
                )
        if self._last_ode_ts > 0.0 and (now - self._last_ode_ts) < 30.0 and "dlmo_hour" in self._ode_state:
            return self._ode_state

        asleep_gap = False
        if self._last_ode_ts <= 0.0:
            prev_ts = float((self._ode_state or {}).get("updated_at", 0.0))
            if prev_ts > 0.0 and (now - prev_ts) >= 4.0 * 3600.0:
                dt_hours = min(12.0, (now - prev_ts) / 3600.0)
                asleep_gap = True
            else:
                dt_hours = 1.0 / 120.0
        else:
            dt_hours = max(0.008, min(2.0, (now - self._last_ode_ts) / 3600.0))
        self._last_ode_ts = now

        cur_m = self.last_matrix if isinstance(self.last_matrix, tuple) else color_matrix.preset(cfg.get("preset", "paper"))
        w_rgb = color_matrix.apply_matrix(cur_m, (1.0, 1.0, 1.0))
        lw_ratio = max(0.05, min(0.95, w_rgb[0] / max(1e-6, w_rgb[0] + w_rgb[1] + w_rgb[2])))
        bri = float(self.last_circadian_backlight or (cfg.get("backlight_night", 30) if night else cfg.get("backlight_day", 60)))
        screen_lux = color_matrix.estimate_ocular_medi(
            cur_m,
            backlight_pct=bri,
            viewing_distance_cm=float(cfg.get("viewing_distance_cm", 60)),
            screen_diagonal_in=float(cfg.get("screen_diagonal_in", 24.0)),
            observer_age=int(cfg.get("observer_age", 32)),
        )["retinal_medi_lux"]
        amb_lux = 35.0 if not night else 4.0
        self._ode_state = circadian.step_circadian_ode(
            state=self._ode_state,
            medi_lux=0.5 if asleep_gap else (float(screen_lux) + amb_lux),
            dt_hours=dt_hours,
            local_hour=local_hr,
            bedtime_hour=int(cfg.get("bedtime_hour", 23)),
            observer_age=int(cfg.get("observer_age", 32)),
            long_wave_ratio=lw_ratio,
            asleep=asleep_gap,
        )
        signals.update(ode_state=self._ode_state)
        return self._ode_state

    def _sync_ocular_closed_loop(self, cfg: dict, j: dict, now: float) -> float:
        """Maintain opt-in ocular bio-metrics session and return active viewing distance (cm)."""
        base_dist = float(cfg.get("viewing_distance_cm", 60))
        if not cfg.get("ocular_telemetry", False):
            if self._ocular_session is not None:
                self._ocular_session.stop()
                self._ocular_session = None
            self._proximity_alert_since = None
            return base_dist

        if self._ocular_session is None and ocular.has_camera_backend() and ocular.list_cameras():
            sess = ocular.OcularCameraSession(
                camera_index=int(cfg.get("ocular_camera_index", 0)),
                focal_length_px=float(cfg.get("ocular_focal_length_px", 600.0)),
                proximity_alert_cm=float(cfg.get("ocular_proximity_alert_cm", 40)),
            )
            if sess.start():
                self._ocular_session = sess

        metrics = None
        if self._ocular_session is not None:
            metrics = self._ocular_session.latest_metrics()
        if not metrics:
            persisted = j.get("ocular_metrics")
            if isinstance(persisted, dict) and (now - float(persisted.get("updated_at", 0.0))) < 30.0:
                metrics = persisted

        if not metrics:
            self._proximity_alert_since = None
            self._latest_ocular_metrics = None
            return base_dist

        self._latest_ocular_metrics = metrics

        measured_dist = metrics.get("distance_cm")
        eff_dist = float(measured_dist) if isinstance(measured_dist, (int, float)) else base_dist
        prox_thr = float(cfg.get("ocular_proximity_alert_cm", 40))

        # Track sustained proximity (< threshold cm) or high TFOS dry-eye risk with 5m cooldown
        too_close = bool(measured_dist is not None and float(measured_dist) < prox_thr)
        if too_close:
            if self._proximity_alert_since is None:
                self._proximity_alert_since = now
        else:
            self._proximity_alert_since = None

        prox_sustained = bool(self._proximity_alert_since is not None and (now - self._proximity_alert_since) >= 20.0)
        high_dry = metrics.get("tfos_dry_eye_risk") == "high"
        if (prox_sustained or high_dry) and (now - self._last_ocular_coach_ts) >= 300.0:
            self._last_ocular_coach_ts = now
            parts = []
            if prox_sustained and measured_dist is not None:
                parts.append(f"Viewing distance ~{measured_dist} cm (< {int(prox_thr)} cm target) — sit back slightly.")
            if high_dry:
                parts.append(
                    f"Incomplete blinks {metrics.get('incomplete_blink_pct', 0)}% ({metrics.get('blinks_per_min', 0)}/min) — take 5 slow full blinks."
                )
            if parts:
                toasts.show_async("PaperScreen Ocular Coach", " ".join(parts), reminder=True)
        return eff_dist

    def _sync_shader_compositor(
        self,
        cfg: dict,
        target_matrix: color_matrix.Matrix,
        view_dist_cm: float,
        glare_damp: float,
        active: bool,
        dominant_angle_deg: float = 90.0,
    ) -> None:
        """Start/update or stop opt-in DX11 Desktop Duplication spatial shader overlay."""
        want = bool(active and cfg.get("shader_compositor", False))
        if not want:
            if self._dx11_overlay is not None:
                self._dx11_overlay.stop()
                self._dx11_overlay = None
            return

        params = shader_engine.build_shader_params(
            target_matrix,
            viewing_distance_cm=view_dist_cm,
            screen_diagonal_in=float(cfg.get("screen_diagonal_in", 24.0)),
            lca_blue_defocus=bool(cfg.get("lca_blue_defocus", False)),
            pattern_glare_damp=float(glare_damp),
            smart_document_dark=bool(cfg.get("smart_document_dark", False)),
            dominant_angle_deg=float(dominant_angle_deg),
            vcd_diopters=float(cfg.get("vcd_diopters", 0.0)),
            vcd_cylinder=float(cfg.get("vcd_cylinder", 0.0)),
            vcd_axis_deg=float(cfg.get("vcd_axis_deg", 90)),
            on_pathway_boost=bool(cfg.get("on_pathway_boost", False)),
        )
        if self._dx11_overlay is None:
            eng = shader_engine.Dx11OverlayEngine()
            if eng.start(initial_params=params):
                self._dx11_overlay = eng
                logger.info("DX11 HLSL Spatial Shader Overlay started cleanly")
            else:
                logger.debug(f"DX11 Shader Overlay fallback to Mag API: {eng.status().get('last_error')}")
        elif self._dx11_overlay.is_running:
            self._dx11_overlay.update_params(params)
        else:
            # Stopped cleanly due to ACCESS_LOST / fullscreen -> recreate cleanly on next cycle
            self._dx11_overlay.stop()
            self._dx11_overlay = None

    # ---------------- hotkey & menu handling ----------------

    def _apply_active_transform(
        self,
        cfg: dict,
        target: color_matrix.Matrix,
        view_dist_cm: float,
        glare_damp: float,
    ) -> None:
        """Apply active color transform cleanly via DX11 Shader Overlay OR Magnification API."""
        self._sync_shader_compositor(cfg, target, view_dist_cm, glare_damp, active=True)
        if self._dx11_overlay is not None and self._dx11_overlay.is_running:
            try:
                winlib.mag_set_color_effect(color_matrix.identity())
            except Exception:
                pass
        else:
            _lerp_apply(target)

    def turn_on(self, preset: Optional[str] = None) -> None:
        """Explicitly activate paper mode (deterministic, no race conditions)."""
        j = signals.load()
        cfg = config.load()
        p = preset or j.get("preset") or cfg.get("preset", "paper")
        ode_now = self._step_persistent_ode(cfg, time.time(), config.is_night())
        c_state = circadian.circadian_state(cfg=cfg, ode_state=ode_now)
        night = c_state["is_night"] if cfg.get("solar_circadian") else config.is_night()
        if p == "auto" and cfg.get("circadian_continuous", True):
            level = c_state["target_backlight"]
        else:
            level = cfg["backlight_night"] if night else cfg["backlight_day"]
        hw_level, pwm_scale = backlight.resolve_pwm_safe_split(level, cfg.get("monitor_pwm_safe_floor", 20))
        self._pwm_scale = pwm_scale
        self.last_circadian_backlight = level
        target = matrix_for(
            p, night, cfg=cfg,
            night_blend=c_state["night_blend"],
            melatonin_blend=c_state.get("melatonin_blend", 0.0),
            pwm_scale=pwm_scale,
        )
        signals.update(active=True, preset=p, status="ready", preview_matrix=None)
        eff_dist = float(cfg.get("viewing_distance_cm", 60))
        self._apply_active_transform(cfg, target, eff_dist, self._glare_damp)
        self.current_preset, self.current_night = p, night
        self.last_matrix = target
        try:
            backlight.set_brightness(hw_level, offsets=cfg.get("monitor_offsets"))
        except Exception as exc:
            logger.debug(f"turn_on backlight set: {exc}", exc)
        self._sync_hardware_rgb(p, cfg, c_state)
        if cfg.get("grayscale_smoothing"):
            try:
                cleartype.enable_grayscale_smoothing()
            except Exception as exc:
                logger.debug(f"turn_on cleartype enable: {exc}", exc)
        title = p.replace("_", " ").title()
        if self.tray_icon:
            self.tray_icon.update_tooltip(f"PaperScreen - Active: {title}", active=True)
        logger.info(f"PaperScreen turned ON (preset: {title})")

    def turn_off(self) -> None:
        """Explicitly deactivate paper mode and restore display to neutral."""
        cfg = config.load()
        if self._dx11_overlay is not None:
            self._dx11_overlay.stop()
            self._dx11_overlay = None
        signals.update(active=False, status="paused", preview_matrix=None)
        _lerp_apply(color_matrix.identity())
        self.last_matrix = color_matrix.identity()
        if cfg.get("restore_backlight_on_exit", True):
            try:
                backlight.restore()
                backlight.restore_rgb_gains()
            except Exception as exc:
                logger.debug(f"turn_off backlight restore: {exc}", exc)
        try:
            cleartype.restore_previous()
        except Exception as exc:
            logger.debug(f"turn_off cleartype restore: {exc}", exc)
        if self.tray_icon:
            self.tray_icon.update_tooltip("PaperScreen - Off", active=False)
        logger.info("PaperScreen turned OFF")

    def on_hotkey(self) -> None:
        j = signals.load()
        if j.get("active"):
            self.turn_off()
            if self.tray_icon:
                self.tray_icon.show_balloon("PaperScreen", "Paper mode turned off.")
            else:
                toasts.show_async("PaperScreen", "Paper mode turned off.")
        else:
            self.turn_on()
            p = signals.load().get("preset") or "paper"
            title = p.replace("_", " ").title()
            if self.tray_icon:
                self.tray_icon.show_balloon("PaperScreen", f"Paper mode active ({title}).")
            else:
                toasts.show_async("PaperScreen", f"Paper mode active ({title}).")

    def on_cycle_preset(self) -> None:
        """Cycle to next preset in CYCLE_PRESETS (Ctrl+Alt+N)."""
        j = signals.load()
        cur = j.get("preset") or self.current_preset or "paper"
        try:
            idx = CYCLE_PRESETS.index(cur)
            next_preset = CYCLE_PRESETS[(idx + 1) % len(CYCLE_PRESETS)]
        except ValueError:
            next_preset = CYCLE_PRESETS[0]
        signals.update(active=True, preset=next_preset)
        cfg = config.load()
        target = matrix_for(next_preset, config.is_night(), cfg=cfg, pwm_scale=self._pwm_scale)
        self._apply_active_transform(cfg, target, float(cfg.get("viewing_distance_cm", 60)), self._glare_damp)
        self.current_preset = next_preset
        self.last_matrix = target
        self._sync_hardware_rgb(next_preset, cfg)
        title = next_preset.replace("_", " ").title()
        if self.tray_icon:
            self.tray_icon.update_tooltip(f"PaperScreen - Active: {title}", active=True)
            self.tray_icon.show_balloon("PaperScreen Preset", f"Switched to {title}")
        else:
            toasts.show_async("PaperScreen", f"Switched to {title}")

    def handle_menu_command(self, cmd_id: int) -> None:
        """Handle context menu selections from the system tray."""
        if cmd_id == tray.CMD_TOGGLE:
            self.on_hotkey()

        elif cmd_id == tray.CMD_TURN_ON:
            self.turn_on()

        elif cmd_id == tray.CMD_TURN_OFF:
            self.turn_off()

        elif cmd_id == tray.CMD_HEADER:
            # Refresh current matrix (called after sleep/resume, display change, or settings save)
            j = signals.load()
            cfg = config.load()
            p = j.get("preset") or cfg["preset"]
            target = matrix_for(p, config.is_night(), cfg=cfg, pwm_scale=self._pwm_scale)
            self._apply_active_transform(cfg, target, self._effective_view_dist, self._glare_damp)
            self.last_matrix = target

        elif cmd_id in (
            tray.CMD_PRESET_PAPER,
            tray.CMD_PRESET_SEPIA,
            tray.CMD_PRESET_WARM_READING,
            tray.CMD_PRESET_EINK,
            tray.CMD_PRESET_EINK_WARM,
            tray.CMD_PRESET_AMBER_CANDLE,
            tray.CMD_PRESET_NIGHTPAPER,
            tray.CMD_PRESET_INVERTED,
            tray.CMD_PRESET_CUSTOM,
            tray.CMD_PRESET_AUTO,
        ):
            mapping = {
                tray.CMD_PRESET_PAPER: "paper",
                tray.CMD_PRESET_SEPIA: "sepia",
                tray.CMD_PRESET_WARM_READING: "warm_reading",
                tray.CMD_PRESET_EINK: "eink",
                tray.CMD_PRESET_EINK_WARM: "eink_warm",
                tray.CMD_PRESET_AMBER_CANDLE: "amber_candle",
                tray.CMD_PRESET_NIGHTPAPER: "nightpaper",
                tray.CMD_PRESET_INVERTED: "inverted_paper",
                tray.CMD_PRESET_CUSTOM: "custom",
                tray.CMD_PRESET_AUTO: "auto",
            }
            new_preset = mapping[cmd_id]
            signals.update(active=True, preset=new_preset)
            cfg = config.load()
            target = matrix_for(new_preset, config.is_night(), cfg=cfg, pwm_scale=self._pwm_scale)
            self._apply_active_transform(cfg, target, self._effective_view_dist, self._glare_damp)
            self.current_preset = new_preset
            self.last_matrix = target
            self._sync_hardware_rgb(new_preset, cfg)
            if self.tray_icon:
                self.tray_icon.update_tooltip(f"PaperScreen - Active: {new_preset.title()}", active=True)

        elif cmd_id in (
            tray.CMD_BRI_100,
            tray.CMD_BRI_75,
            tray.CMD_BRI_60,
            tray.CMD_BRI_40,
            tray.CMD_BRI_25,
        ):
            bri_map = {
                tray.CMD_BRI_100: 100,
                tray.CMD_BRI_75: 75,
                tray.CMD_BRI_60: 60,
                tray.CMD_BRI_40: 40,
                tray.CMD_BRI_25: 25,
            }
            cfg_now = config.load()
            backlight.set_brightness(bri_map[cmd_id], offsets=cfg_now.get("monitor_offsets"))

        elif cmd_id == tray.CMD_BREAK_TOGGLE:
            cfg = config.load()
            cfg["breaks_enabled"] = not cfg.get("breaks_enabled", True)
            config.save(cfg)
            if cfg["breaks_enabled"]:
                self.break_scheduler.reset()
            if self.tray_icon:
                st = "enabled" if cfg["breaks_enabled"] else "disabled"
                self.tray_icon.show_balloon("PaperScreen Breaks", f"20-20-20 break reminders {st}.")

        elif cmd_id == tray.CMD_BREAK_NOW:
            self.break_scheduler.reset()
            toasts.show_async(
                "PaperScreen Eye Break (20-20-20)",
                "Look ~6 m (20 ft) away for 20 s, and take 5 slow complete blinks.",
                reminder=True,
            )

        elif cmd_id == tray.CMD_BREAK_SNOOZE:
            self.break_scheduler.snooze(30)
            if self.tray_icon:
                self.tray_icon.show_balloon("PaperScreen Breaks", "20-20-20 reminders snoozed for 30 minutes.")

        elif cmd_id == tray.CMD_AMBIENT_CHECK:
            def _als_worker():
                st = ambient.status()
                if st["available"]:
                    msg = (
                        f"Room light: {st['lux']} lux ({st['environment'].replace('_', ' ')})\n"
                        f"Recommended brightness: {st['recommended_brightness']}%"
                    )
                else:
                    msg = "No Windows Ambient Light Sensor detected on this PC."
                if self.tray_icon:
                    self.tray_icon.show_balloon("PaperScreen Ambient Light", msg)
                else:
                    toasts.show("PaperScreen Ambient Light", msg)
            threading.Thread(target=_als_worker, daemon=True).start()

        elif cmd_id == tray.CMD_SMOOTHING_TOGGLE:
            cfg = config.load()
            new_val = not cfg.get("grayscale_smoothing", False)
            cfg["grayscale_smoothing"] = new_val
            config.save(cfg)
            if new_val:
                cleartype.enable_grayscale_smoothing()
            else:
                cleartype.restore_previous()

        elif cmd_id == tray.CMD_AUTOSTART_TOGGLE:
            from . import cli
            is_auto = False
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                    winreg.QueryValueEx(k, "PaperScreen")
                    is_auto = True
            except OSError:
                pass
            cli.autostart(enable=not is_auto, disable=is_auto)

        elif cmd_id == tray.CMD_APL_TOGGLE:
            cfg = config.load()
            cfg["content_adaptive_dimming"] = not cfg.get("content_adaptive_dimming", False)
            config.save(cfg)
            if self.tray_icon:
                st = "enabled" if cfg["content_adaptive_dimming"] else "disabled"
                self.tray_icon.show_balloon("PaperScreen Glare Guard", f"Content-adaptive APL dimming {st}.")

        elif cmd_id == tray.CMD_VCP_RGB_TOGGLE:
            cfg = config.load()
            new_val = not cfg.get("hardware_rgb_gain", False)
            cfg["hardware_rgb_gain"] = new_val
            config.save(cfg)
            if new_val:
                self._last_vcp_kelvin = None
                self._sync_hardware_rgb(self.current_preset or cfg["preset"], cfg)
            else:
                backlight.restore_rgb_gains()
                self._last_vcp_kelvin = None
            if self.tray_icon:
                st = "enabled" if new_val else "disabled (restored)"
                self.tray_icon.show_balloon("PaperScreen Hardware RGB", f"DDC/CI RGB Gain warmth {st}.")

        elif cmd_id == tray.CMD_MEL_GUARD_TOGGLE:
            cfg = config.load()
            cfg["melanopic_guard"] = not cfg.get("melanopic_guard", True)
            config.save(cfg)
            if self.tray_icon:
                st = "enabled" if cfg["melanopic_guard"] else "disabled"
                self.tray_icon.show_balloon("PaperScreen Melatonin Guard", f"Brown 10-lux evening guard {st}.")

        elif cmd_id == tray.CMD_GLARE_GUARD_TOGGLE:
            cfg = config.load()
            cfg["pattern_glare_guard"] = not cfg.get("pattern_glare_guard", False)
            config.save(cfg)
            if self.tray_icon:
                st = "enabled" if cfg["pattern_glare_guard"] else "disabled"
                self.tray_icon.show_balloon("PaperScreen Pattern Glare", f"Wilkins 3 cpd stripe guard {st}.")

        elif cmd_id == tray.CMD_SHADER_TOGGLE:
            cfg = config.load()
            new_val = not cfg.get("shader_compositor", False)
            cfg["shader_compositor"] = new_val
            config.save(cfg)
            cur_m = self.last_matrix if isinstance(self.last_matrix, tuple) else matrix_for(self.current_preset or "paper", False, cfg=cfg)
            self._apply_active_transform(cfg, cur_m, self._effective_view_dist, self._glare_damp)
            if self.tray_icon:
                st = "enabled" if new_val else "disabled"
                self.tray_icon.show_balloon("PaperScreen DX11 Shaders", f"DirectX 11 spatial shader overlay {st}.")

        elif cmd_id == tray.CMD_SETTINGS:
            target_args = ["settings"] if getattr(sys, "frozen", False) else ["paperscreen", "settings"]
            pid = spawn.start_detached(target_args)
            if not pid:
                from . import settings_gui
                threading.Thread(target=settings_gui.open_settings_gui, daemon=True).start()

        elif cmd_id == tray.CMD_DOCTOR:
            hdr_info = winlib.get_advanced_color_info()
            modes = ", ".join(
                f"{h.get('name', 'Display')}: {h.get('active_color_mode', 'SDR')}"
                + (f" ({h['sdr_white_level_nits']} nits)" if h.get("sdr_white_level_nits") else "")
                for h in hdr_info
            ) or "SDR (normal)"
            j = signals.load()
            has_failed = bool(j.get("backlight_failed") or j.get("status") == "failed")
            status_str = "Degraded (Hardware Warnings)" if has_failed else "Optimal"
            cur_m = self.last_matrix if isinstance(self.last_matrix, tuple) else matrix_for(self.current_preset or "paper", False)
            erg = color_matrix.analyze_matrix(cur_m)
            msg = (
                f"Mode: {self.current_preset or 'paper'} | APCA Lc: {erg['apca_lc']} | mDER: {erg['melanopic_der']}\n"
                f"Display: {modes}\nStatus: {status_str}"
            )
            if self.tray_icon:
                self.tray_icon.show_balloon("PaperScreen Diagnostics", msg)

        elif cmd_id == tray.CMD_SESSION_LOCK:
            self.session_locked = True
            if self._dx11_overlay is not None:
                self._dx11_overlay.stop()
                self._dx11_overlay = None
            logger.info("Workstation locked: resetting display matrix to identity")
            try:
                winlib.mag_set_color_effect(color_matrix.identity())
            except Exception as exc:
                logger.debug(f"Failed to reset matrix on session lock: {exc}")

        elif cmd_id == tray.CMD_SESSION_UNLOCK:
            self.session_locked = False
            logger.info("Workstation unlocked: restoring active paper preset")
            j = signals.load()
            if j.get("active", True):
                cfg = config.load()
                preset = j.get("preset") or cfg["preset"]
                night = config.is_night()
                target = matrix_for(preset, night, cfg=cfg, pwm_scale=self._pwm_scale)
                self._apply_active_transform(cfg, target, self._effective_view_dist, self._glare_damp)
                self.current_preset, self.current_night = preset, night
                self.last_matrix = target

        elif cmd_id == tray.CMD_LIVE_PREVIEW:
            # Live tuning preview from settings GUI dialog
            j = signals.load()
            live_m = j.get("preview_matrix")
            if live_m:
                try:
                    if self._dx11_overlay is not None and self._dx11_overlay.is_running:
                        cfg = config.load()
                        params = shader_engine.build_shader_params(
                            live_m,
                            viewing_distance_cm=self._effective_view_dist,
                            screen_diagonal_in=float(cfg.get("screen_diagonal_in", 24.0)),
                            lca_blue_defocus=bool(cfg.get("lca_blue_defocus", False)),
                            pattern_glare_damp=self._glare_damp,
                            smart_document_dark=bool(cfg.get("smart_document_dark", False)),
                            dominant_angle_deg=self._glare_angle_deg,
                            vcd_diopters=float(cfg.get("vcd_diopters", 0.0)),
                            vcd_cylinder=float(cfg.get("vcd_cylinder", 0.0)),
                            vcd_axis_deg=float(cfg.get("vcd_axis_deg", 90)),
                            on_pathway_boost=bool(cfg.get("on_pathway_boost", False)),
                        )
                        self._dx11_overlay.update_params(params)
                    else:
                        winlib.mag_set_color_effect(live_m)
                    self.last_matrix = live_m
                except Exception as exc:
                    logger.debug(f"Live preview matrix apply failed: {exc}")

        elif cmd_id == tray.CMD_EXIT:
            if self._dx11_overlay is not None:
                self._dx11_overlay.stop()
                self._dx11_overlay = None
            if self._ocular_session is not None:
                self._ocular_session.stop()
                self._ocular_session = None
            _lerp_apply(color_matrix.identity())
            backlight.restore()
            backlight.restore_rgb_gains()
            cleartype.restore_previous()
            signals.update(active=False, pid=None)
            self.stop.set()

    # ---------------- lifecycle ----------------

    def _run_posix(self) -> int:
        """Cross-platform resident daemon loop for Linux (X11/Wayland) and macOS."""
        import signal as pysig

        if spawn.is_daemon_running():
            logger.info("Another PaperScreen POSIX daemon instance is already running; exiting.")
            return 0

        os.makedirs(config.config_dir(), exist_ok=True)
        pid_file = spawn._pid_path()
        with open(pid_file, "w", encoding="utf-8") as pf:
            pf.write(str(os.getpid()))

        def _sig_handler(_signum, _frame):
            self.stop.set()

        for sig in (getattr(pysig, "SIGTERM", None), getattr(pysig, "SIGINT", None)):
            if sig is not None:
                try:
                    pysig.signal(sig, _sig_handler)
                except Exception:
                    pass

        atexit.register(_revert)
        j = signals.load()
        cfg = config.load()
        preset = j.get("preset") or cfg["preset"]
        c_state = circadian.circadian_state(cfg=cfg, ode_state=self._ode_state)
        night = c_state["is_night"] if cfg.get("solar_circadian") else config.is_night()
        init_m = matrix_for(preset, night, cfg=cfg, night_blend=c_state["night_blend"], melatonin_blend=c_state.get("melatonin_blend", 0.0))
        os_display.apply_matrix(init_m)
        self.last_matrix = init_m
        self.current_preset, self.current_night = preset, night
        signals.update(pid=os.getpid(), active=True, status="ready", preset=preset)

        try:
            last_check = 0.0
            while not self.stop.is_set():
                now = time.time()
                if (now - last_check) >= POLL_SECONDS:
                    last_check = now
                    j = signals.load()
                    live_m = j.get("preview_matrix")
                    if live_m is not None:
                        if live_m != self.last_matrix:
                            os_display.apply_matrix(live_m)
                            self.last_matrix = live_m
                    elif j.get("status") in ("stopping", "repaired") or j.get("active") is False:
                        self.stop.set()
                        break
                    else:
                        cfg = config.load()
                        preset = j.get("preset") or cfg["preset"]
                        night_prelim = circadian.is_solar_night(cfg=cfg) if cfg.get("solar_circadian") else config.is_night()
                        ode_now = self._step_persistent_ode(cfg, now, night_prelim)
                        c_state = circadian.circadian_state(cfg=cfg, ode_state=ode_now)
                        night = c_state["is_night"] if cfg.get("solar_circadian") else config.is_night()
                        target = matrix_for(
                            preset, night, cfg=cfg,
                            night_blend=round(float(c_state["night_blend"]), 2),
                            melatonin_blend=round(float(c_state.get("melatonin_blend", 0.0)), 2),
                            pwm_scale=self._pwm_scale,
                        )
                        if target != self.last_matrix:
                            os_display.apply_matrix(target)
                            self.last_matrix = target
                            self.current_preset, self.current_night = preset, night
                            signals.update(active=True, preset=preset, applied_at=datetime.datetime.now().isoformat(timespec="seconds"))
                        if cfg.get("breaks_enabled", True):
                            om = self._latest_ocular_metrics if isinstance(self._latest_ocular_metrics, dict) else {}
                            ev = self.break_scheduler.tick(
                                enabled=True,
                                interval_minutes=int(cfg.get("break_interval_minutes", 20)),
                                duration_seconds=int(cfg.get("break_duration_seconds", 20)),
                                blink_prompts=bool(cfg.get("break_blink_prompts", True)),
                                evaporative_load=float(om.get("evaporative_load", 0.0) or 0.0),
                                hippus_fatigue_index=om.get("hippus_fatigue_index"),
                            )
                            if ev and ev.get("event") == "break_prompt":
                                toasts.show_async(ev["title"], ev["message"], reminder=True)
                time.sleep(0.25)
        finally:
            self.stop.set()
            _revert()
            last_bl = None
            last_vcp = None
            if config.load().get("restore_backlight_on_exit", True):
                try:
                    last_bl = backlight.restore()
                    last_vcp = backlight.restore_rgb_gains()
                except Exception:
                    pass
            upd_kwargs = dict(active=False, pid=None, status="stopped")
            if isinstance(last_bl, dict) and (last_bl.get("restored") or last_bl.get("failed") or last_bl.get("pending")):
                upd_kwargs["last_backlight_restore"] = last_bl
            if isinstance(last_vcp, dict) and (last_vcp.get("restored") or last_vcp.get("failed")):
                upd_kwargs["last_vcp_restore"] = last_vcp
            signals.update(**upd_kwargs)
            try:
                if os.path.isfile(pid_file):
                    os.remove(pid_file)
            except OSError:
                pass
        return 0

    def run(self) -> int:
        if sys.platform != "win32":
            return self._run_posix()
        logger.info(f"Daemon.run() invoked on PID {os.getpid()}")
        # OS-level single instance check
        k32 = winlib.kernel32()
        DAEMON_MUTEX_NAME = "Local\\PaperScreenDaemonSingleInstanceMutex"
        h_mutex = k32.CreateMutexW(None, True, DAEMON_MUTEX_NAME)
        err = k32.GetLastError()
        logger.info(f"CreateMutexW result: handle={h_mutex}, error={err}")
        ERROR_ALREADY_EXISTS = 183
        if err == ERROR_ALREADY_EXISTS:
            logger.info("Another PaperScreen daemon instance is already running; exiting redundant instance.")
            if h_mutex:
                k32.CloseHandle(h_mutex)
            return 0

        # Initialize Magnification API strictly on this main thread
        if not winlib.mag_initialize():
            logger.error("winlib.mag_initialize() failed on main thread")
            signals.update(pid=None, active=False, status="failed")
            if h_mutex:
                k32.ReleaseMutex(h_mutex)
                k32.CloseHandle(h_mutex)
            return 1

        j = signals.load()
        preset = j.get("preset") or config.load()["preset"]
        night = config.is_night()

        msg = wintypes.MSG()
        pmsg = ctypes.byref(msg)
        last_check = 0.0
        self.last_matrix = None
        try:
            initial_target = matrix_for(preset, night)
            winlib.mag_set_color_effect(initial_target)
            self.last_matrix = initial_target
            logger.info(f"Initial matrix applied for preset: {preset}")
        except Exception as exc:
            logger.error(f"Failed initial matrix apply: {exc}")
            signals.update(pid=None, active=False, status="failed")
            if h_mutex:
                k32.ReleaseMutex(h_mutex)
                k32.CloseHandle(h_mutex)
            return 1

        self.current_preset, self.current_night = preset, night
        atexit.register(_revert)
        signals.update(pid=os.getpid(), active=True, status="ready")

        # Initialize System Tray
        self.tray_icon = tray.SystemTray(on_command=self.handle_menu_command)
        tray_ok = self.tray_icon.create()
        if not tray_ok:
            logger.warn("System tray creation failed; continuing in headless mode")
        else:
            self.tray_icon.update_tooltip(f"PaperScreen - Active: {preset.title()}", active=True)

        # RegisterHotKey (optional; ignore failure)
        hotkey_ok = False
        cycle_hotkey_ok = False
        if config.load().get("hotkey_toggle", True):
            hotkey_ok = bool(
                winlib.user32().RegisterHotKey(
                    None, HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_P
                )
            )
            cycle_hotkey_ok = bool(
                winlib.user32().RegisterHotKey(
                    None, HOTKEY_CYCLE_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_N
                )
            )

        msg = wintypes.MSG()
        pmsg = ctypes.byref(msg)
        last_check = 0.0

        try:
            while not self.stop.is_set():
                while winlib.user32().PeekMessageW(pmsg, 0, 0, 0, 1):
                    if msg.message == 0x0012: # WM_QUIT
                        logger.info("Daemon received WM_QUIT; exiting loop")
                        self.stop.set()
                        break
                    if msg.message == WM_HOTKEY:
                        if msg.wParam == HOTKEY_ID:
                            self.on_hotkey()
                        elif msg.wParam == HOTKEY_CYCLE_ID:
                            self.on_cycle_preset()
                    winlib.user32().TranslateMessage(pmsg)
                    winlib.user32().DispatchMessageW(pmsg)

                if self.stop.is_set():
                    break

                now = time.time()
                if now - last_check >= POLL_SECONDS:
                    last_check = now

                    # Skip adjustments while workstation session is locked
                    if getattr(self, "session_locked", False):
                        continue

                    j = signals.load()
                    if j.get("status") == "stopping":
                        logger.info("Stopping signal received; shutting down daemon.")
                        self.stop.set()
                        break

                    # While settings live preview is being tuned, do not overwrite the matrix
                    if j.get("preview_matrix") is not None:
                        continue

                    if j.get("active") is False:
                        # Daemon is paused/toggled off
                        if self._dx11_overlay is not None:
                            self._dx11_overlay.stop()
                            self._dx11_overlay = None
                        if self.last_matrix != color_matrix.identity():
                            _lerp_apply(color_matrix.identity())
                            self.last_matrix = color_matrix.identity()
                            if self.tray_icon:
                                self.tray_icon.update_tooltip("PaperScreen - Off", active=False)
                        continue

                    cfg = config.load()
                    preset = j.get("preset") or cfg["preset"]
                    night_prelim = circadian.is_solar_night(cfg=cfg) if cfg.get("solar_circadian") else config.is_night()
                    ode_now = self._step_persistent_ode(cfg, now, night_prelim)
                    c_state = circadian.circadian_state(cfg=cfg, ode_state=ode_now)
                    night = c_state["is_night"] if cfg.get("solar_circadian") else config.is_night()
                    quantized_blend = round(float(c_state["night_blend"]), 2)
                    quantized_mel = round(float(c_state.get("melatonin_blend", 0.0)), 2)

                    # Closed-loop Ocular Bio-Metrics (feeds live measured distance_cm into glare & shader)
                    eff_view_dist = self._sync_ocular_closed_loop(cfg, j, now)
                    self._effective_view_dist = eff_view_dist

                    # Optional Content-Adaptive APL Glare Guard (samples pre-filter desktop luminance ~1 Hz)
                    apl_scale = 1.0
                    if cfg.get("content_adaptive_dimming", False):
                        if (now - self._last_apl_check) >= 1.5:
                            self._last_apl_check = now
                            raw_apl = winlib.sample_screen_apl(16)
                            if raw_apl is not None:
                                self._apl_ema = 0.25 * raw_apl + 0.75 * self._apl_ema
                        if self._apl_ema > 0.60:
                            # Attenuate blinding white documents gently (up to 14% reduction at APL=1.0)
                            apl_scale = round(1.0 - 0.14 * ((self._apl_ema - 0.60) / 0.40), 2)

                    # Opt-in Wilkins 1-4 cpd & Penacchio 2D Anisotropic 1/f Stress + Polarity Guard
                    glare_damp = 0.0
                    if cfg.get("pattern_glare_guard", False):
                        if (now - self._last_glare_check) >= 2.0:
                            self._last_glare_check = now
                            pg2 = pattern_glare.measure_desktop_2d_stress(
                                viewing_distance_cm=eff_view_dist,
                                screen_diagonal_in=float(cfg.get("screen_diagonal_in", 24.0)),
                            )
                            pg = pg2 or pattern_glare.measure_desktop_pattern_glare(
                                viewing_distance_cm=eff_view_dist,
                                screen_diagonal_in=float(cfg.get("screen_diagonal_in", 24.0)),
                            )
                            if pg:
                                self._glare_angle_deg = float(pg.get("dominant_angle_deg", 90.0))
                                stress_val = max(
                                    float(pg.get("pattern_glare_index", 0.0)),
                                    float(pg.get("cone_residual_energy", 0.0)),
                                )
                                if stress_val > 0.45:
                                    exc_pg = (stress_val - 0.45) / 0.55
                                    self._glare_scale = round(max(0.88, 1.0 - 0.10 * exc_pg), 2)
                                else:
                                    self._glare_scale = 1.0
                                if pg2:
                                    today_iso = datetime.date.today().isoformat()
                                    if self._polarity_date != today_iso:
                                        self._polarity_date = today_iso
                                        self._polarity_ticks = 0
                                        self._polarity_off_sum = 0.0
                                        self._polarity_on_sum = 0.0
                                        self._off_exposure_min = 0.0
                                        self._on_exposure_min = 0.0
                                        self._continuous_off_min = 0.0
                                    self._polarity_ticks += 1
                                    b_off = float(pg2.get("bright_off_fraction", 0.0))
                                    d_on = float(pg2.get("dark_on_fraction", 0.0))
                                    self._polarity_off_sum += b_off * 100.0
                                    self._polarity_on_sum += d_on * 100.0
                                    dt_min = 2.0 / 60.0
                                    if b_off >= 0.50:
                                        self._off_exposure_min += dt_min
                                    if d_on >= 0.50:
                                        self._on_exposure_min += dt_min
                                    if b_off >= 0.65 and effective_preset != "inverted_paper" and not cfg.get("smart_document_dark", False):
                                        self._continuous_off_min += dt_min
                                    else:
                                        self._continuous_off_min = 0.0
                                    if self._continuous_off_min >= 90.0 and (now - self._last_polarity_nudge_ts) >= 5400.0:
                                        self._last_polarity_nudge_ts = now
                                        toasts.show_async(
                                            "PaperScreen Polarity Diversity",
                                            "90+ min continuous bright OFF-pathway pages detected; consider 'Smart Doc Dark' or Inverted Paper for retinal ON/OFF balance.",
                                            reminder=True,
                                        )
                                    pol_stats = {
                                        "date": today_iso,
                                        "samples": self._polarity_ticks,
                                        "avg_bright_off_pct": round(self._polarity_off_sum / self._polarity_ticks, 1),
                                        "avg_dark_on_pct": round(self._polarity_on_sum / self._polarity_ticks, 1),
                                        "off_exposure_minutes": round(self._off_exposure_min, 1),
                                        "on_exposure_minutes": round(self._on_exposure_min, 1),
                                        "continuous_off_minutes": round(self._continuous_off_min, 1),
                                    }
                                    signals.update(
                                        glare_2d_metrics={
                                            "cone_residual_energy": pg2.get("cone_residual_energy", 0.0),
                                            "dominant_angle_deg": pg2.get("dominant_angle_deg", 90.0),
                                            "anisotropy_ratio": pg2.get("anisotropy_ratio", 1.0),
                                        },
                                        polarity_stats=pol_stats,
                                    )
                            else:
                                self._glare_scale = 1.0
                        if self._glare_scale < 0.999:
                            glare_damp = min(0.35, round((1.0 - self._glare_scale) * 2.0, 3))
                        self._glare_damp = glare_damp
                        apl_scale = round(min(1.0, apl_scale * self._glare_scale), 2)
                    else:
                        self._glare_scale = 1.0
                        self._glare_damp = 0.0
                        self._glare_angle_deg = 90.0

                    # Integrated 20-20-20 + DEWS III Evaporative Adaptive Break Scheduler
                    if cfg.get("breaks_enabled", True) and not self._is_standalone_breaks_running():
                        quns = winlib.get_user_notification_state()
                        pres_blocked = (quns in (2, 3, 4, 6)) or winlib.is_foreground_fullscreen()
                        om = self._latest_ocular_metrics if isinstance(self._latest_ocular_metrics, dict) else {}
                        ev = self.break_scheduler.tick(
                            enabled=True,
                            interval_minutes=int(cfg.get("break_interval_minutes", 20)),
                            duration_seconds=int(cfg.get("break_duration_seconds", 20)),
                            presentation_blocked=pres_blocked,
                            blink_prompts=bool(cfg.get("break_blink_prompts", True)),
                            evaporative_load=float(om.get("evaporative_load", 0.0) or 0.0),
                            hippus_fatigue_index=om.get("hippus_fatigue_index"),
                        )
                        if ev and ev.get("event") == "break_prompt":
                            toasts.show_async(ev["title"], ev["message"], reminder=True)

                    # Auto-pause for fullscreen apps or excluded processes, and per-app preset overrides
                    paused = False
                    app_presets = cfg.get("app_presets") or {}
                    effective_preset = preset
                    if cfg.get("auto_pause_fullscreen", False) and winlib.is_foreground_fullscreen():
                        paused = True
                    elif cfg.get("excluded_apps") or app_presets:
                        fg_proc = winlib.get_foreground_process_name()
                        if fg_proc and fg_proc in cfg.get("excluded_apps", []):
                            paused = True
                        elif fg_proc and fg_proc in app_presets:
                            override = app_presets[fg_proc]
                            if override == "off":
                                paused = True
                            else:
                                effective_preset = override

                    if paused:
                        self._sync_shader_compositor(cfg, color_matrix.identity(), eff_view_dist, 0.0, active=False)
                        if self.last_matrix != "paused":
                            _lerp_apply(color_matrix.identity())
                            self.last_matrix = "paused"
                            if self.tray_icon:
                                self.tray_icon.update_tooltip("PaperScreen - Paused (App Exclusion)", active=False)
                        continue
                    elif self.last_matrix == "paused":
                        self.last_matrix = None

                    # Opt-in Ambient Light Sensor (ALS) luminance matching OR Circadian backlight sync
                    if cfg.get("ambient_auto_brightness", False):
                        self._maybe_sync_ambient(now)
                    elif j.get("active", True):
                        if preset == "auto" and cfg.get("circadian_continuous", True):
                            target_bri = c_state["target_backlight"]
                            hw_level, self._pwm_scale = backlight.resolve_pwm_safe_split(target_bri, cfg.get("monitor_pwm_safe_floor", 20))
                            if self.last_circadian_backlight is None or abs(target_bri - self.last_circadian_backlight) >= 3:
                                try:
                                    backlight.set_brightness(hw_level, offsets=cfg.get("monitor_offsets"))
                                    self.last_circadian_backlight = target_bri
                                    logger.info(f"Circadian continuous transition: backlight adjusted to {hw_level}% (target {target_bri}%)")
                                except Exception as exc:
                                    logger.debug(f"Backlight circadian transition failed: {exc}")
                        elif night != self.current_night:
                            level = cfg["backlight_night"] if night else cfg["backlight_day"]
                            hw_level, self._pwm_scale = backlight.resolve_pwm_safe_split(level, cfg.get("monitor_pwm_safe_floor", 20))
                            try:
                                backlight.set_brightness(hw_level, offsets=cfg.get("monitor_offsets"))
                                self.last_circadian_backlight = level
                                logger.info(f"Circadian transition: backlight adjusted to {hw_level}%")
                            except Exception as exc:
                                logger.debug(f"Backlight circadian transition failed: {exc}")

                    # Detect if target matrix changed (preset, per-app override, day/night, twilight blend, or custom config)
                    target = matrix_for(
                        effective_preset,
                        night,
                        cfg=cfg,
                        night_blend=quantized_blend,
                        melatonin_blend=quantized_mel,
                        apl_scale=apl_scale,
                        pwm_scale=self._pwm_scale,
                    )
                    was_overlay = bool(self._dx11_overlay and self._dx11_overlay.is_running)
                    self._sync_shader_compositor(
                        cfg, target, eff_view_dist, glare_damp, active=True, dominant_angle_deg=self._glare_angle_deg
                    )
                    now_overlay = bool(self._dx11_overlay and self._dx11_overlay.is_running)
                    matrix_changed = (target != self.last_matrix)

                    if now_overlay and not was_overlay:
                        try:
                            winlib.mag_set_color_effect(color_matrix.identity())
                        except Exception:
                            pass
                    elif not now_overlay and (matrix_changed or was_overlay):
                        _lerp_apply(target)

                    if matrix_changed or (was_overlay != now_overlay):
                        self.current_preset, self.current_night = effective_preset, night
                        self.last_matrix = target
                        self._sync_hardware_rgb(effective_preset, cfg, c_state)
                        signals.update(
                            active=True,
                            preset=preset,
                            applied_at=datetime.datetime.now().isoformat(timespec="seconds"),
                        )
                        if self.tray_icon:
                            self.tray_icon.update_tooltip(f"PaperScreen - Active: {effective_preset.title()}", active=True)

                # Efficient message wait: sleeps up to 500ms, or wakes instantly when a message arrives
                u32 = winlib.user32()
                if hasattr(u32, "MsgWaitForMultipleObjects"):
                    u32.MsgWaitForMultipleObjects(0, None, False, int(POLL_SECONDS * 1000), 0x04FF)
                else:
                    time.sleep(0.04)
        finally:
            logger.info(f"Daemon process {os.getpid()} entering finally cleanup block")
            if self._dx11_overlay is not None:
                self._dx11_overlay.stop()
                self._dx11_overlay = None
            if self._ocular_session is not None:
                self._ocular_session.stop()
                self._ocular_session = None
            if hotkey_ok:
                winlib.user32().UnregisterHotKey(None, HOTKEY_ID)
            if cycle_hotkey_ok:
                winlib.user32().UnregisterHotKey(None, HOTKEY_CYCLE_ID)
            if self.tray_icon:
                self.tray_icon.remove()
            self.stop.set()
            _revert()
            cfg = config.load()
            last_bl = None
            last_vcp = None
            if cfg.get("restore_backlight_on_exit", True):
                try:
                    last_bl = backlight.restore()
                    last_vcp = backlight.restore_rgb_gains()
                except Exception as exc:
                    logger.debug(f"Daemon cleanup backlight restore: {exc}")
            try:
                cleartype.restore_previous()
            except Exception as exc:
                logger.debug(f"Daemon cleanup cleartype restore: {exc}")
            upd_kwargs = dict(active=False, pid=None, status="stopped")
            if isinstance(last_bl, dict) and (last_bl.get("restored") or last_bl.get("failed") or last_bl.get("pending")):
                upd_kwargs["last_backlight_restore"] = last_bl
            if isinstance(last_vcp, dict) and (last_vcp.get("restored") or last_vcp.get("failed")):
                upd_kwargs["last_vcp_restore"] = last_vcp
            signals.update(**upd_kwargs)
            if h_mutex:
                k32.ReleaseMutex(h_mutex)
                k32.CloseHandle(h_mutex)
            logger.info(f"Daemon process {os.getpid()} finished finally cleanup")
        return 0


def _revert() -> None:
    try:
        os_display.restore()
    except Exception as exc:
        logger.debug(f"Revert error: {exc}")


def _unregister_revert(daemon: Daemon) -> None:
    """Superseded daemon: do NOT revert (the new owner keeps the effect)."""
    try:
        atexit.unregister(_revert)
    except Exception:
        pass


def daemon_main() -> int:
    d = Daemon()
    try:
        return d.run()
    except KeyboardInterrupt:
        d.stop.set()
        _revert()
        return 0
    except Exception as exc:
        logger.error(f"Daemon crashed with unhandled exception: {exc}", exc)
        _revert()
        return 1


run = daemon_main


__all__ = [
    "Daemon",
    "matrix_for",
    "daemon_main",
    "run",
]


if __name__ == "__main__":
    sys.exit(daemon_main())
