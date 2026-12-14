"""Zero-dependency Parchment Studio Settings & Calibration GUI for PaperScreen.

Features:
- Pure Python stdlib (tkinter + ttk), zero third-party packages.
- 4-Tab Parchment Studio layout:
  1. Display & Matrix: Clickable visual Preset Swatch Cards, Color Model (Classic / Bradford CAT),
     calibrated sliders, live simulated Reading & Code Preview card, and real-time APCA/mDER/ocular mEDI card.
  2. Circadian & Apps: Backlight sliders, interactive 24-hour Solar + Brown 2022 10-lux curve,
     hardware RGB gain & content-adaptive glare guard toggles, ALS check, and per-app presets.
  3. Breaks & Ergonomics: Live 20-20-20 adherence stats + instant break trigger, slow complete blink cues,
     grayscale font smoothing, global hotkeys, and viewing distance / display diagonal geometry.
  4. Hardware & Doctor: On-demand Monitor & VCP scan with per-monitor brightness offsets (-50..+50),
     Windows 11 GPU MHC2 ICC profile installation/export/reset, and live display diagnostics/repair.
- Instant 0ms IPC preview with resident daemon or direct in-process preview.
- Non-blocking background execution for hardware/WMI/DDC/MHC2/ALS/doctor actions.
"""

from __future__ import annotations

import contextlib
import datetime
import io
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from . import (
    ambient,
    backlight,
    breaks,
    circadian,
    cleartype,
    color_matrix,
    config,
    logger,
    mhc2,
    ocular,
    os_display,
    paper_engine,
    pattern_glare,
    shader_engine,
    signals,
    spawn,
    toasts,
    tray,
    winlib,
)


STUDIO_PRESET_CARDS = [
    ("paper", "Paper", "4400K Soft"),
    ("sepia", "Sepia", "4000K Warm"),
    ("warm_reading", "Warm Read", "3400K Cozy"),
    ("eink", "E-Ink", "Mono Matte"),
    ("eink_warm", "E-Ink Warm", "Warm Matte"),
    ("amber_candle", "Amber", "2200K Zero-B"),
    ("nightpaper", "Night", "2400K Dim"),
    ("inverted_paper", "Dark Paper", "Invert Light"),
    ("auto", "Auto", "Circadian"),
    ("custom", "Custom", "Manual Matrix"),
]


def _rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    r, g, b = (max(0, min(255, int(round(c * 255)))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


class SettingsWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("PaperScreen Studio — Eye-Comfort & Display Calibration")
        try:
            sw = max(720, int(self.root.winfo_screenwidth()))
            sh = max(640, int(self.root.winfo_screenheight()))
        except Exception:
            sw, sh = 1920, 1080
        win_w = min(800, max(690, sw - 40))
        win_h = min(850, max(640, sh - 70))
        self.root.geometry(f"{win_w}x{win_h}")
        self.root.minsize(690, min(720, win_h))

        # Style & Palette (Parchment Studio theme)
        self.bg_color = "#F4EFE6"
        self.header_bg = "#EAE2D3"
        self.card_color = "#FCFBF7"
        self.subcard_color = "#F2ECE1"
        self.border_color = "#D8CFC0"
        self.text_color = "#231F1C"
        self.accent_color = "#6E4726"
        self.sub_color = "#6D655B"
        self.green_color = "#256035"
        self.red_color = "#942A2B"

        self.root.configure(bg=self.bg_color)

        self.cfg = config.load()
        self._preview_timer: Optional[str] = None
        self._backlight_timer: Optional[str] = None
        self._status_poll_timer: Optional[str] = None
        self._queue_poll_timer: Optional[str] = None
        self._ui_queue: queue.Queue = queue.Queue()
        self._user_adjusting = True
        self._slider_labels = []
        self.preset_cards: dict[str, tk.Frame] = {}
        self._preset_chips: list[tuple[str, tk.Label]] = []
        self.monitor_offset_vars: dict[str, tk.IntVar] = {}

        self._init_vars()
        self._build_window_icon()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if winlib.IS_WINDOWS:
            try:
                self.root.update_idletasks()
                hwnd = winlib.user32().GetParent(self.root.winfo_id()) or self.root.winfo_id()
                if isinstance(hwnd, int) and not isinstance(hwnd, bool) and hwnd > 0:
                    winlib.apply_win11_window_style(hwnd)
            except Exception:
                pass

        # Apply initial preview ONLY if engine is currently active
        if self._is_engine_active() and self.var_live_preview.get():
            self._preview_timer = self.root.after(100, self._apply_live_preview)

        # Periodic status & worker-queue polling keeps UI deterministic and thread-safe
        self._status_poll_timer = self.root.after(500, self._poll_status_header)
        self._queue_poll_timer = self.root.after(50, self._drain_ui_queue)

    def _init_vars(self):
        j = signals.load()
        is_running = spawn.is_daemon_running()
        cur_preset = (j.get("preset") if is_running else None) or self.cfg.get("preset", "paper")
        is_inverted = (cur_preset == "inverted_paper") or bool(self.cfg.get("invert_luminance", False))
        self.var_preset = tk.StringVar(value=cur_preset)
        self.var_invert = tk.BooleanVar(value=is_inverted)
        self.var_color_science = tk.StringVar(value=self.cfg.get("color_science", "classic"))

        kelvin = self.cfg.get("kelvin", 4400)
        desat = self.cfg.get("desaturation", 0.65)
        floor = self.cfg.get("black_floor", 0.10)
        ceiling = self.cfg.get("white_ceiling", 0.90)
        contrast = self.cfg.get("contrast", 1.04)

        if cur_preset in color_matrix.PRESET_VALUES and cur_preset != "custom":
            pv = color_matrix.PRESET_VALUES[cur_preset]
            kelvin = pv.get("kelvin", kelvin)
            desat = pv.get("desaturation", desat)
            floor = pv.get("black_floor", floor)
            ceiling = pv.get("white_ceiling", ceiling)
            contrast = pv.get("contrast", contrast)

        self.var_kelvin = tk.IntVar(value=int(kelvin))
        self.var_desat = tk.DoubleVar(value=round(desat * 100, 1))
        self.var_floor = tk.DoubleVar(value=round(floor * 100, 1))
        self.var_ceiling = tk.DoubleVar(value=round(ceiling * 100, 1))
        self.var_contrast = tk.DoubleVar(value=round(contrast, 2))

        self.var_bri_day = tk.IntVar(value=self.cfg.get("backlight_day", 60))
        self.var_bri_night = tk.IntVar(value=self.cfg.get("backlight_night", 30))
        self.var_start_hour = tk.IntVar(value=self.cfg.get("night_start_hour", 19))
        self.var_end_hour = tk.IntVar(value=self.cfg.get("night_end_hour", 7))

        self.var_breaks = tk.BooleanVar(value=self.cfg.get("breaks_enabled", True))
        self.var_break_interval = tk.IntVar(value=self.cfg.get("break_interval_minutes", 20))
        self.var_break_duration = tk.IntVar(value=self.cfg.get("break_duration_seconds", 20))
        self.var_break_blink = tk.BooleanVar(value=self.cfg.get("break_blink_prompts", True))

        self.var_smoothing = tk.BooleanVar(value=self.cfg.get("grayscale_smoothing", False))
        self.var_hotkey = tk.BooleanVar(value=self.cfg.get("hotkey_toggle", True))
        self.var_auto_pause = tk.BooleanVar(value=self.cfg.get("auto_pause_fullscreen", False))
        self.var_excluded = tk.StringVar(value=", ".join(self.cfg.get("excluded_apps", [])))
        ap_items = [f"{k}={v}" for k, v in (self.cfg.get("app_presets") or {}).items()]
        self.var_app_presets = tk.StringVar(value=", ".join(ap_items))

        self.var_solar_circadian = tk.BooleanVar(value=self.cfg.get("solar_circadian", False))
        self.var_circadian_continuous = tk.BooleanVar(value=self.cfg.get("circadian_continuous", True))
        self.var_bedtime = tk.IntVar(value=self.cfg.get("bedtime_hour", 23))
        self.var_mel_guard = tk.BooleanVar(value=self.cfg.get("melanopic_guard", True))
        self.var_night_dim = tk.BooleanVar(value=self.cfg.get("night_dim_matrix", False))
        self.var_hw_rgb_gain = tk.BooleanVar(value=self.cfg.get("hardware_rgb_gain", False))
        self.var_apl_guard = tk.BooleanVar(value=self.cfg.get("content_adaptive_dimming", False))
        self.var_pattern_glare = tk.BooleanVar(value=self.cfg.get("pattern_glare_guard", False))
        self.var_circadian_model = tk.StringVar(value=self.cfg.get("circadian_model", "classic"))
        self.var_ambient_auto = tk.BooleanVar(value=self.cfg.get("ambient_auto_brightness", False))
        self.var_lca_defocus = tk.BooleanVar(value=bool(self.cfg.get("lca_blue_defocus", False)))
        self.var_smart_dark = tk.BooleanVar(value=bool(self.cfg.get("smart_document_dark", False)))
        self.var_shader_compositor = tk.BooleanVar(value=bool(self.cfg.get("shader_compositor", False)))
        self.var_ocular_telemetry = tk.BooleanVar(value=bool(self.cfg.get("ocular_telemetry", False)))
        self.var_ocular_prox = tk.IntVar(value=int(self.cfg.get("ocular_proximity_alert_cm", 40)))
        self.var_observer_age = tk.IntVar(value=int(self.cfg.get("observer_age", 32)))
        self.var_pwm_floor = tk.IntVar(value=int(self.cfg.get("monitor_pwm_safe_floor", 20)))
        self.var_panel_dimming = tk.StringVar(value=str(self.cfg.get("panel_dimming_type", "unknown")))
        self.var_vcd_diopters = tk.DoubleVar(value=float(self.cfg.get("vcd_diopters", 0.0)))
        self.var_vcd_cylinder = tk.DoubleVar(value=float(self.cfg.get("vcd_cylinder", 0.0)))
        self.var_vcd_axis = tk.IntVar(value=int(self.cfg.get("vcd_axis_deg", 90)))
        self.var_on_boost = tk.BooleanVar(value=bool(self.cfg.get("on_pathway_boost", False)))
        self.var_view_dist = tk.IntVar(value=self.cfg.get("viewing_distance_cm", 60))
        self.var_diag_in = tk.DoubleVar(value=self.cfg.get("screen_diagonal_in", 24.0))
        self.var_lat = tk.StringVar(value="" if self.cfg.get("latitude") is None else str(self.cfg.get("latitude")))
        self.var_lon = tk.StringVar(value="" if self.cfg.get("longitude") is None else str(self.cfg.get("longitude")))

        for mk, mv in (self.cfg.get("monitor_offsets") or {}).items():
            self.monitor_offset_vars[str(mk)] = tk.IntVar(value=int(mv))

        self.var_live_preview = tk.BooleanVar(value=True)

    def _sync_vars_from_cfg(self):
        """Sync existing Tk variables from self.cfg (used by _reset_defaults without recreating root)."""
        p = self.cfg.get("preset", "paper")
        self.var_preset.set(p)
        self.var_invert.set(p == "inverted_paper" or bool(self.cfg.get("invert_luminance", False)))
        self.var_color_science.set(self.cfg.get("color_science", "classic"))
        self.var_kelvin.set(int(self.cfg.get("kelvin", 4400)))
        self.var_desat.set(round(self.cfg.get("desaturation", 0.65) * 100, 1))
        self.var_floor.set(round(self.cfg.get("black_floor", 0.10) * 100, 1))
        self.var_ceiling.set(round(self.cfg.get("white_ceiling", 0.90) * 100, 1))
        self.var_contrast.set(round(self.cfg.get("contrast", 1.04), 2))
        self.var_bri_day.set(int(self.cfg.get("backlight_day", 60)))
        self.var_bri_night.set(int(self.cfg.get("backlight_night", 30)))
        self.var_start_hour.set(int(self.cfg.get("night_start_hour", 19)))
        self.var_end_hour.set(int(self.cfg.get("night_end_hour", 7)))
        self.var_bedtime.set(int(self.cfg.get("bedtime_hour", 23)))
        self.var_mel_guard.set(bool(self.cfg.get("melanopic_guard", True)))
        self.var_night_dim.set(bool(self.cfg.get("night_dim_matrix", False)))
        self.var_hw_rgb_gain.set(bool(self.cfg.get("hardware_rgb_gain", False)))
        self.var_apl_guard.set(bool(self.cfg.get("content_adaptive_dimming", False)))
        self.var_pattern_glare.set(bool(self.cfg.get("pattern_glare_guard", False)))
        self.var_circadian_model.set(str(self.cfg.get("circadian_model", "classic")))
        self.var_ambient_auto.set(bool(self.cfg.get("ambient_auto_brightness", False)))
        self.var_lca_defocus.set(bool(self.cfg.get("lca_blue_defocus", False)))
        self.var_smart_dark.set(bool(self.cfg.get("smart_document_dark", False)))
        self.var_shader_compositor.set(bool(self.cfg.get("shader_compositor", False)))
        self.var_ocular_telemetry.set(bool(self.cfg.get("ocular_telemetry", False)))
        self.var_ocular_prox.set(int(self.cfg.get("ocular_proximity_alert_cm", 40)))
        self.var_observer_age.set(int(self.cfg.get("observer_age", 32)))
        self.var_pwm_floor.set(int(self.cfg.get("monitor_pwm_safe_floor", 20)))
        self.var_panel_dimming.set(str(self.cfg.get("panel_dimming_type", "unknown")))
        self.var_vcd_diopters.set(float(self.cfg.get("vcd_diopters", 0.0)))
        self.var_vcd_cylinder.set(float(self.cfg.get("vcd_cylinder", 0.0)))
        self.var_vcd_axis.set(int(self.cfg.get("vcd_axis_deg", 90)))
        self.var_on_boost.set(bool(self.cfg.get("on_pathway_boost", False)))
        self.var_solar_circadian.set(bool(self.cfg.get("solar_circadian", False)))
        self.var_circadian_continuous.set(bool(self.cfg.get("circadian_continuous", True)))
        self.var_view_dist.set(int(self.cfg.get("viewing_distance_cm", 60)))
        self.var_diag_in.set(float(self.cfg.get("screen_diagonal_in", 24.0)))
        self.var_lat.set("" if self.cfg.get("latitude") is None else str(self.cfg.get("latitude")))
        self.var_lon.set("" if self.cfg.get("longitude") is None else str(self.cfg.get("longitude")))
        self.var_breaks.set(bool(self.cfg.get("breaks_enabled", True)))
        self.var_break_interval.set(int(self.cfg.get("break_interval_minutes", 20)))
        self.var_break_duration.set(int(self.cfg.get("break_duration_seconds", 20)))
        self.var_break_blink.set(bool(self.cfg.get("break_blink_prompts", True)))
        self.var_smoothing.set(bool(self.cfg.get("grayscale_smoothing", False)))
        self.var_hotkey.set(bool(self.cfg.get("hotkey_toggle", True)))
        self.var_auto_pause.set(bool(self.cfg.get("auto_pause_fullscreen", False)))
        self.var_excluded.set(", ".join(self.cfg.get("excluded_apps", [])))
        ap_items = [f"{k}={v}" for k, v in (self.cfg.get("app_presets") or {}).items()]
        self.var_app_presets.set(", ".join(ap_items))
        offsets = self.cfg.get("monitor_offsets") or {}
        for mk, mv_var in self.monitor_offset_vars.items():
            mv_var.set(int(offsets.get(mk, 0)))
        self._highlight_preset_card()

    def _build_ui(self):
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # ---------------- Masthead Status Bar ----------------
        self.header_frame = tk.Frame(
            self.root, bg=self.header_bg, padx=16, pady=12,
            highlightthickness=1, highlightbackground=self.border_color
        )
        self.header_frame.pack(fill="x", padx=14, pady=(12, 6))

        header_left = tk.Frame(self.header_frame, bg=self.header_bg)
        header_left.pack(side="left", fill="both", expand=True)

        self.lbl_status = tk.Label(
            header_left, text="", font=("Segoe UI", 11, "bold"), bg=self.header_bg
        )
        self.lbl_status.pack(anchor="w")

        self.lbl_substatus = tk.Label(
            header_left, text="", font=("Segoe UI", 8), bg=self.header_bg, fg=self.sub_color
        )
        self.lbl_substatus.pack(anchor="w", pady=(1, 0))

        header_actions = tk.Frame(self.header_frame, bg=self.header_bg)
        header_actions.pack(side="right")

        self.btn_header_break = tk.Button(
            header_actions, text="20s Break", font=("Segoe UI", 8, "bold"),
            bg="#DFD6C6", fg=self.text_color, activebackground="#D0C4AF",
            relief="flat", padx=10, pady=6, cursor="hand2",
            command=self._trigger_break_now
        )
        self.btn_header_break.pack(side="left", padx=(0, 8))

        self.btn_toggle_engine = tk.Button(
            header_actions, text="", font=("Segoe UI", 9, "bold"),
            relief="flat", padx=16, pady=6, cursor="hand2",
            command=self._toggle_engine
        )
        self.btn_toggle_engine.pack(side="right")

        # ---------------- Notebook Tabs ----------------
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TNotebook", background=self.bg_color, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background="#E5DCCB",
            foreground=self.text_color,
            padding=[14, 7],
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", self.card_color)],
            foreground=[("selected", self.accent_color)],
        )

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=14, pady=4)

        tab_display = tk.Frame(self.notebook, bg=self.card_color, padx=14, pady=12)
        self.notebook.add(tab_display, text="Display & Matrix")
        self._build_display_tab(tab_display)

        tab_circadian = tk.Frame(self.notebook, bg=self.card_color, padx=14, pady=12)
        self.notebook.add(tab_circadian, text="Circadian & Apps")
        self._build_circadian_tab(tab_circadian)

        tab_breaks = tk.Frame(self.notebook, bg=self.card_color, padx=14, pady=12)
        self.notebook.add(tab_breaks, text="Breaks & Ergonomics")
        self._build_breaks_tab(tab_breaks)

        tab_hardware = tk.Frame(self.notebook, bg=self.card_color, padx=14, pady=12)
        self.notebook.add(tab_hardware, text="Hardware & Doctor")
        self._build_hardware_tab(tab_hardware)

        # ---------------- Bottom Actions Bar ----------------
        bottom_bar = tk.Frame(self.root, bg=self.bg_color, padx=14, pady=10)
        bottom_bar.pack(fill="x", side="bottom")

        tk.Label(
            bottom_bar,
            text="Shortcuts: Ctrl+Alt+P Toggle  ·  Ctrl+Alt+N Cycle Preset",
            font=("Segoe UI", 8),
            bg=self.bg_color,
            fg=self.sub_color,
        ).pack(side="left")

        btn_save = tk.Button(
            bottom_bar, text="Save & Apply Changes", bg=self.accent_color, fg="#FFFFFF",
            activebackground="#4D3018", activeforeground="#FFFFFF",
            font=("Segoe UI", 9, "bold"), relief="flat", padx=18, pady=7, cursor="hand2",
            command=self._save_and_apply
        )
        btn_save.pack(side="right", padx=(6, 0))

        btn_reset = tk.Button(
            bottom_bar, text="Reset Defaults", bg="#E4DCCE", fg=self.text_color,
            activebackground="#D5CBB9",
            font=("Segoe UI", 9), relief="flat", padx=12, pady=7, cursor="hand2",
            command=self._reset_defaults
        )
        btn_reset.pack(side="right", padx=6)

        self._refresh_status_header()

    def _build_window_icon(self):
        """Create a crisp in-memory parchment paper sheet window icon (zero asset files)."""
        try:
            img = tk.PhotoImage(master=self.root, width=24, height=24)
            rows = []
            for y in range(24):
                row = []
                for x in range(24):
                    if 3 <= x <= 20 and 2 <= y <= 21:
                        if x in (3, 20) or y in (2, 21):
                            row.append("#6E4726")
                        elif y in (6, 10, 14, 18) and 6 <= x <= 17:
                            row.append("#B8A58F")
                        else:
                            row.append("#F3EBDD")
                    else:
                        row.append("#EAE2D3")
                rows.append("{" + " ".join(row) + "}")
            img.put(" ".join(rows))
            self._icon_img = img
            self.root.iconphoto(False, self._icon_img)
        except Exception:
            self._icon_img = None

    def _section_card(self, parent, title: str, padx: int = 12, pady: int = 10) -> tk.Frame:
        outer = tk.Frame(
            parent, bg=self.subcard_color, padx=padx, pady=pady,
            highlightthickness=1, highlightbackground=self.border_color
        )
        outer.pack(fill="x", pady=(0, 10))
        tk.Label(
            outer, text=title, font=("Segoe UI", 9, "bold"),
            bg=self.subcard_color, fg=self.accent_color, anchor="w"
        ).pack(fill="x", pady=(0, 6))
        return outer

    def _is_engine_active(self) -> bool:
        if not spawn.is_daemon_running():
            return False
        j = signals.load()
        return bool(j.get("active", False))

    def _poll_status_header(self):
        try:
            self._refresh_status_header()
        except Exception:
            pass
        self._status_poll_timer = self.root.after(500, self._poll_status_header)

    def _refresh_status_header(self):
        active = self._is_engine_active()
        sci = self.var_color_science.get().upper() if getattr(self, "var_color_science", None) else "CLASSIC"
        extras = []
        if getattr(self, "var_circadian_model", None) and self.var_circadian_model.get() == "dynamical":
            extras.append("FJK99 ODE")
        if getattr(self, "var_shader_compositor", None) and self.var_shader_compositor.get():
            extras.append("DX11 Overlay")
        if getattr(self, "var_ocular_telemetry", None) and self.var_ocular_telemetry.get():
            extras.append("Ocular")
        extra_str = (" · " + " + ".join(extras)) if extras else ""
        if active:
            j = signals.load()
            cur = (j.get("preset") or self.var_preset.get()).replace("_", " ").title()
            self.lbl_status.config(text=f"● PaperScreen: ACTIVE ({cur})", fg=self.green_color)
            self.lbl_substatus.config(
                text=f"Resident background daemon running · Model: {sci}{extra_str} · Native tray & hotkeys synced"
            )
            self.btn_toggle_engine.config(
                text="Turn OFF", bg="#F2D7D5", fg=self.red_color,
                activebackground="#D98880", activeforeground="#FFFFFF"
            )
        else:
            self.lbl_status.config(text="○ PaperScreen: INACTIVE", fg=self.sub_color)
            self.lbl_substatus.config(
                text=f"Real-time preview ready ({sci}{extra_str}) · Click 'Turn ON' to activate resident eye-comfort engine"
            )
            self.btn_toggle_engine.config(
                text="Turn ON", bg="#D4EFDF", fg=self.green_color,
                activebackground="#7DCEA0", activeforeground="#FFFFFF"
            )

    def _toggle_engine(self):
        active = self._is_engine_active()
        logger.info(f"Settings GUI: Toggle button clicked (currently active={active})")
        if active:
            if self._preview_timer:
                try:
                    self.root.after_cancel(self._preview_timer)
                except Exception:
                    pass
                self._preview_timer = None

            signals.update(active=False, preview_matrix=None)

            if spawn.is_daemon_running():
                if not winlib.post_tray_command(tray.CMD_TURN_OFF):
                    paper_engine.release()
            else:
                try:
                    winlib.mag_initialize()
                    winlib.mag_set_color_effect(color_matrix.identity())
                    winlib.mag_uninitialize()
                except Exception as exc:
                    logger.debug(f"Direct reset to identity on turn-off failed: {exc}", exc)

                cfg = config.load()
                if cfg.get("restore_backlight_on_exit", True):
                    try:
                        backlight.restore()
                    except Exception as exc:
                        logger.debug(f"Backlight restore on turn-off failed: {exc}", exc)
                try:
                    cleartype.restore_previous()
                except Exception as exc:
                    logger.debug(f"ClearType restore on turn-off failed: {exc}", exc)

            self._refresh_status_header()
        else:
            signals.update(preview_matrix=None)
            cur_preset = self.var_preset.get()
            if getattr(self, "var_invert", None) and self.var_invert.get():
                cur_preset = "inverted_paper"
                self.var_preset.set("inverted_paper")

            signals.update(active=True, preset=cur_preset)

            if spawn.is_daemon_running():
                if not winlib.post_tray_command(tray.CMD_TURN_ON):
                    paper_engine.apply(preset=cur_preset, set_backlight=True)
            else:
                try:
                    winlib.mag_uninitialize()
                except Exception:
                    pass
                paper_engine.apply(preset=cur_preset, set_backlight=True)

            self._refresh_status_header()

    # ---------------- Tab 1: Display & Matrix ----------------

    def _build_display_tab(self, parent):
        # Preset Swatch Grid (2 rows x 5 cols)
        swatch_container = tk.Frame(parent, bg=self.card_color)
        swatch_container.pack(fill="x", pady=(0, 8))
        tk.Label(
            swatch_container, text="Preset Studio Profiles",
            font=("Segoe UI", 9, "bold"), bg=self.card_color, fg=self.accent_color, anchor="w"
        ).pack(fill="x", pady=(0, 4))

        grid_frame = tk.Frame(swatch_container, bg=self.card_color)
        grid_frame.pack(fill="x")
        for col in range(5):
            grid_frame.columnconfigure(col, weight=1, uniform="swatch")

        sci = self.var_color_science.get() or "classic"
        self.preset_cards = {}
        self._preset_chips = []
        for idx, (pkey, plabel, psub) in enumerate(STUDIO_PRESET_CARDS):
            r_idx, c_idx = divmod(idx, 5)
            card = tk.Frame(
                grid_frame, bg=self.subcard_color, padx=6, pady=5, cursor="hand2",
                highlightthickness=2, highlightbackground=self.border_color
            )
            card.grid(row=r_idx, column=c_idx, padx=3, pady=3, sticky="nsew")

            bg_hex, fg_hex = self._chip_colors_for_preset(pkey, sci)

            top_row = tk.Frame(card, bg=self.subcard_color, cursor="hand2")
            top_row.pack(fill="x")
            chip = tk.Label(
                top_row, text="Aa", font=("Georgia", 9, "bold"),
                bg=bg_hex, fg=fg_hex, width=3, relief="solid", bd=1, cursor="hand2"
            )
            chip.pack(side="left", padx=(0, 5))
            self._preset_chips.append((pkey, chip))
            lbl_name = tk.Label(
                top_row, text=plabel, font=("Segoe UI", 8, "bold"),
                bg=self.subcard_color, fg=self.text_color, anchor="w", cursor="hand2"
            )
            lbl_name.pack(side="left", fill="x", expand=True)
            lbl_sub = tk.Label(
                card, text=psub, font=("Segoe UI", 7),
                bg=self.subcard_color, fg=self.sub_color, anchor="w", cursor="hand2"
            )
            lbl_sub.pack(fill="x", pady=(2, 0))

            for w in (card, top_row, chip, lbl_name, lbl_sub):
                w.bind("<Button-1>", lambda _e, name=pkey: self.select_preset(name))
            self.preset_cards[pkey] = card

        # Toolbar Row (Combobox + Invert + Color Model)
        toolbar = tk.Frame(
            parent, bg=self.subcard_color, padx=10, pady=6,
            highlightthickness=1, highlightbackground=self.border_color
        )
        toolbar.pack(fill="x", pady=(0, 10))

        tk.Label(toolbar, text="Preset:", font=("Segoe UI", 8, "bold"), bg=self.subcard_color, fg=self.text_color).pack(side="left")
        presets = ["paper", "sepia", "warm_reading", "eink", "eink_warm", "amber_candle", "nightpaper", "inverted_paper", "custom", "auto"]
        self.cb_preset = ttk.Combobox(toolbar, textvariable=self.var_preset, values=presets, state="readonly", width=15)
        self.cb_preset.pack(side="left", padx=(4, 12))
        self.cb_preset.bind("<<ComboboxSelected>>", self._on_preset_selected)

        tk.Checkbutton(
            toolbar, text="Invert (Dark Paper)",
            variable=self.var_invert, bg=self.subcard_color, activebackground=self.subcard_color,
            font=("Segoe UI", 8, "bold"), fg=self.text_color,
            command=self._on_invert_toggled
        ).pack(side="left")

        sci_frame = tk.Frame(toolbar, bg=self.subcard_color)
        sci_frame.pack(side="right")
        tk.Label(sci_frame, text="Color Model:", font=("Segoe UI", 8, "bold"), bg=self.subcard_color, fg=self.sub_color).pack(side="left", padx=(0, 4))
        cb_sci = ttk.Combobox(sci_frame, textvariable=self.var_color_science, values=["classic", "bradford", "cam16_hk"], state="readonly", width=10)
        cb_sci.pack(side="left")
        cb_sci.bind("<<ComboboxSelected>>", lambda _e: (self._refresh_preset_chips(), self._schedule_live_preview()))

        # Spatial Shaders & Optical Control Strip (DX11 HLSL + VCD Tikhonov + P6 Pareto)
        shader_bar = tk.Frame(
            parent, bg=self.subcard_color, padx=10, pady=5,
            highlightthickness=1, highlightbackground=self.border_color
        )
        shader_bar.pack(fill="x", pady=(0, 8))
        sh_r1 = tk.Frame(shader_bar, bg=self.subcard_color)
        sh_r1.pack(fill="x")
        tk.Label(sh_r1, text="DX11 Shaders:", font=("Segoe UI", 8, "bold"), bg=self.subcard_color, fg=self.accent_color).pack(side="left", padx=(0, 6))
        tk.Checkbutton(
            sh_r1, text="LCA Blue Defocus", variable=self.var_lca_defocus,
            bg=self.subcard_color, activebackground=self.subcard_color, font=("Segoe UI", 8),
            command=self._update_ergonomics_card,
        ).pack(side="left", padx=(0, 6))
        tk.Checkbutton(
            sh_r1, text="Smart Doc Dark", variable=self.var_smart_dark,
            bg=self.subcard_color, activebackground=self.subcard_color, font=("Segoe UI", 8),
            command=self._update_ergonomics_card,
        ).pack(side="left", padx=(0, 6))
        tk.Checkbutton(
            sh_r1, text="ON-Pathway Boost", variable=self.var_on_boost,
            bg=self.subcard_color, activebackground=self.subcard_color, font=("Segoe UI", 8),
            command=self._update_ergonomics_card,
        ).pack(side="left", padx=(0, 6))
        tk.Checkbutton(
            sh_r1, text="Live DX11 Overlay", variable=self.var_shader_compositor,
            bg=self.subcard_color, activebackground=self.subcard_color, font=("Segoe UI", 8),
            command=self._refresh_status_header,
        ).pack(side="left")
        self.lbl_dx11_pill = tk.Label(
            sh_r1, text="HLSL 5.0", font=("Segoe UI", 7, "bold"),
            bg="#E4DCCE", fg=self.accent_color, padx=6, pady=1,
        )
        self.lbl_dx11_pill.pack(side="right")

        sh_r2 = tk.Frame(shader_bar, bg=self.subcard_color)
        sh_r2.pack(fill="x", pady=(4, 0))
        tk.Label(sh_r2, text="VCD Optics (D):", font=("Segoe UI", 8, "bold"), bg=self.subcard_color, fg=self.text_color).pack(side="left")
        tk.Spinbox(
            sh_r2, from_=-2.0, to=2.0, increment=0.25, width=5,
            textvariable=self.var_vcd_diopters, bg=self.card_color, relief="solid", bd=1,
            command=self._update_ergonomics_card,
        ).pack(side="left", padx=(4, 8))
        tk.Label(sh_r2, text="Cyl:", font=("Segoe UI", 8), bg=self.subcard_color, fg=self.sub_color).pack(side="left")
        tk.Spinbox(
            sh_r2, from_=-1.5, to=1.5, increment=0.25, width=5,
            textvariable=self.var_vcd_cylinder, bg=self.card_color, relief="solid", bd=1,
            command=self._update_ergonomics_card,
        ).pack(side="left", padx=(3, 8))
        tk.Label(sh_r2, text="Axis:", font=("Segoe UI", 8), bg=self.subcard_color, fg=self.sub_color).pack(side="left")
        tk.Spinbox(
            sh_r2, from_=0, to=180, increment=15, width=4,
            textvariable=self.var_vcd_axis, bg=self.card_color, relief="solid", bd=1,
            command=self._update_ergonomics_card,
        ).pack(side="left", padx=(3, 8))
        tk.Button(
            sh_r2, text="Pareto Min-mEDI", font=("Segoe UI", 8, "bold"),
            bg="#DFD6C6", fg=self.accent_color, activebackground="#D0C4AF",
            relief="flat", padx=8, pady=2, cursor="hand2",
            command=self._apply_pareto_optimal,
        ).pack(side="right")

        # Split Studio Body: Left = Sliders, Right = Live Reading Preview & Telemetry
        split = tk.Frame(parent, bg=self.card_color)
        split.pack(fill="both", expand=True)
        split.columnconfigure(0, weight=11, uniform="split")
        split.columnconfigure(1, weight=10, uniform="split")

        left_col = tk.Frame(split, bg=self.card_color)
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        right_col = tk.Frame(split, bg=self.card_color)
        right_col.grid(row=0, column=1, sticky="nsew", padx=(4, 0))

        self._add_matrix_slider(left_col, "Color Temperature (Kelvin):", self.var_kelvin, 1000, 10000, 100, " K")
        self._add_matrix_slider(left_col, "Desaturation (%):", self.var_desat, 0, 100, 1, "%")
        self._add_matrix_slider(left_col, "Black Floor (Charcoal Lift %):", self.var_floor, 0, 40, 1, "%")
        self._add_matrix_slider(left_col, "White Ceiling (Parchment Cap %):", self.var_ceiling, 50, 100, 1, "%")
        self._add_matrix_slider(left_col, "Contrast Scale:", self.var_contrast, 0.4, 1.8, 0.05, "x")

        tk.Checkbutton(
            left_col, text="Real-Time Display Preview (live monitor output)",
            variable=self.var_live_preview, bg=self.card_color, activebackground=self.card_color,
            font=("Segoe UI", 8, "italic"), fg=self.accent_color,
            command=self._on_preview_checkbox_toggled
        ).pack(anchor="w", pady=(8, 0))

        # Live Simulated Reading & Syntax Preview Card
        preview_outer = tk.Frame(
            right_col, bg=self.subcard_color, padx=10, pady=8,
            highlightthickness=1, highlightbackground=self.border_color
        )
        preview_outer.pack(fill="x", pady=(0, 8))
        tk.Label(
            preview_outer, text="Live Simulated Reading & Code Sample",
            font=("Segoe UI", 8, "bold"), bg=self.subcard_color, fg=self.accent_color, anchor="w"
        ).pack(fill="x", pady=(0, 6))

        self.preview_card = tk.Frame(preview_outer, padx=12, pady=10, relief="solid", bd=1)
        self.preview_card.pack(fill="x")
        self.preview_title = tk.Label(
            self.preview_card, text="Typography on Warm Paper",
            font=("Georgia", 11, "bold"), anchor="w"
        )
        self.preview_title.pack(fill="x")
        self.preview_body = tk.Label(
            self.preview_card,
            text="Crisp dark ink on glare-free paper lowers halation while preserving fast lexical contrast.",
            font=("Segoe UI", 8), wraplength=260, justify="left", anchor="w"
        )
        self.preview_body.pack(fill="x", pady=(4, 6))

        code_row = tk.Frame(self.preview_card)
        code_row.pack(fill="x")
        self.preview_code_row = code_row
        self.preview_kw = tk.Label(code_row, text="def read():", font=("Consolas", 8, "bold"), padx=4)
        self.preview_kw.pack(side="left")
        self.preview_str = tk.Label(code_row, text='"e-ink"', font=("Consolas", 8), padx=4)
        self.preview_str.pack(side="left")
        self.preview_num = tk.Label(code_row, text="Lc=85", font=("Consolas", 8, "bold"), padx=4)
        self.preview_num.pack(side="left")

        # Live Ergonomics & Colorimetry Telemetry Card (APCA + CIE S 026 + Brown mEDI)
        erg_frame = tk.Frame(
            right_col, bg=self.subcard_color, padx=10, pady=8,
            highlightthickness=1, highlightbackground=self.border_color
        )
        erg_frame.pack(fill="x")
        erg_top = tk.Frame(erg_frame, bg=self.subcard_color)
        erg_top.pack(fill="x")
        self.lbl_swatch = tk.Label(
            erg_top, text=" Aa ", font=("Georgia", 11, "bold"),
            padx=8, pady=3, relief="solid", bd=1
        )
        self.lbl_swatch.pack(side="left", padx=(0, 8))
        self.lbl_erg_apca = tk.Label(
            erg_top, text="", font=("Segoe UI", 8, "bold"),
            bg=self.subcard_color, fg=self.text_color, anchor="w", justify="left", wraplength=210
        )
        self.lbl_erg_apca.pack(side="left", fill="x", expand=True)

        self.lbl_erg_mel = tk.Label(
            erg_frame, text="", font=("Segoe UI", 8),
            bg=self.subcard_color, fg=self.sub_color, anchor="w", justify="left", wraplength=280
        )
        self.lbl_erg_mel.pack(fill="x", pady=(6, 0))

        self._highlight_preset_card()
        self._update_ergonomics_card()

    def _chip_colors_for_preset(self, pkey: str, sci: str) -> tuple[str, str]:
        try:
            pm = (
                self._compute_current_matrix()
                if pkey == "custom"
                else color_matrix.preset("paper" if pkey == "auto" else pkey, color_science=sci)
            )
            bg_hex = _rgb_to_hex(color_matrix.apply_matrix(pm, (1.0, 1.0, 1.0)))
            fg_hex = _rgb_to_hex(color_matrix.apply_matrix(pm, (0.08, 0.08, 0.08)))
            return bg_hex, fg_hex
        except Exception:
            return "#EDE2D0", "#1E1915"

    def _refresh_preset_chips(self):
        sci = self.var_color_science.get() or "classic"
        for pkey, chip in getattr(self, "_preset_chips", []):
            bg_hex, fg_hex = self._chip_colors_for_preset(pkey, sci)
            chip.config(bg=bg_hex, fg=fg_hex)

    def _highlight_preset_card(self):
        cur = self.var_preset.get()
        for pkey, card in self.preset_cards.items():
            if pkey == cur:
                card.config(highlightbackground=self.accent_color, highlightthickness=2)
            else:
                card.config(highlightbackground=self.border_color, highlightthickness=1)

    def _apply_pareto_optimal(self):
        """Solve 3-primary H-K melanopic Pareto minimum while preserving >=70 |APCA Lc|."""
        bri = float(self.var_bri_night.get() if config.is_night() else self.var_bri_day.get())
        age = int(self.var_observer_age.get()) if hasattr(self, "var_observer_age") else int(self.cfg.get("observer_age", 32))
        vdist = float(self.var_view_dist.get()) if hasattr(self, "var_view_dist") else float(self.cfg.get("viewing_distance_cm", 60))
        diag = float(self.var_diag_in.get()) if hasattr(self, "var_diag_in") else float(self.cfg.get("screen_diagonal_in", 24.0))
        res = color_matrix.optimize_melanopic_pareto(
            min_apca_lc=70.0,
            target_j_hk=76.0,
            backlight_pct=bri,
            viewing_distance_cm=vdist,
            screen_diagonal_in=diag,
            observer_age=age,
            color_science="cam16_hk",
        )
        p = res["params"]
        self._user_adjusting = False
        self.var_invert.set(False)
        self.var_preset.set("custom")
        self.var_color_science.set("cam16_hk")
        self.var_kelvin.set(int(p.get("kelvin", 2700)))
        self.var_desat.set(round(float(p.get("desaturation", 0.45)) * 100.0, 1))
        self.var_floor.set(round(float(p.get("black_floor", 0.08)) * 100.0, 1))
        self.var_ceiling.set(round(float(p.get("white_ceiling", 0.86)) * 100.0, 1))
        self.var_contrast.set(round(float(p.get("contrast", 1.05)), 2))
        self._update_all_slider_labels()
        self._user_adjusting = True
        self._highlight_preset_card()
        self._schedule_live_preview()

    def select_preset(self, name: str):
        """Select a visual preset card and apply its calibrated slider values."""
        self.var_preset.set(name)
        self._on_preset_selected()

    def _on_preset_selected(self, event=None):
        name = self.var_preset.get()
        if name == "inverted_paper":
            self.var_invert.set(True)
        else:
            self.var_invert.set(False)

        if name in color_matrix.PRESET_VALUES:
            self._user_adjusting = False
            vals = color_matrix.PRESET_VALUES[name]
            self.var_kelvin.set(vals.get("kelvin", 4400))
            self.var_desat.set(round(vals.get("desaturation", 0.65) * 100, 1))
            self.var_floor.set(round(vals.get("black_floor", 0.10) * 100, 1))
            self.var_ceiling.set(round(vals.get("white_ceiling", 0.90) * 100, 1))
            self.var_contrast.set(round(vals.get("contrast", 1.04), 2))
            self._update_all_slider_labels()
            self._user_adjusting = True
        self._highlight_preset_card()
        self._schedule_live_preview()

    def _on_invert_toggled(self):
        if self.var_invert.get():
            self.var_preset.set("inverted_paper")
        else:
            if self.var_preset.get() == "inverted_paper":
                self.var_preset.set("paper")
        self._highlight_preset_card()
        self._schedule_live_preview()

    def _on_preview_checkbox_toggled(self):
        if not self.var_live_preview.get():
            if not self._is_engine_active():
                try:
                    os_display.restore()
                except Exception:
                    pass
            elif spawn.is_daemon_running():
                signals.update(preview_matrix=None)
                if sys.platform == "win32":
                    winlib.post_tray_command(tray.CMD_HEADER)
        else:
            self._schedule_live_preview()

    def _update_all_slider_labels(self):
        for var, lbl, res, unit in self._slider_labels:
            val = var.get()
            formatted = f"{float(val):.2f}" if isinstance(res, float) else f"{int(float(val))}"
            lbl.config(text=f"{formatted}{unit}")

    def _update_live_preview_sample(self, m, erg: dict):
        if not hasattr(self, "preview_card"):
            return
        try:
            smart_dark = bool(getattr(self, "var_smart_dark", None) and self.var_smart_dark.get())
            lca_on = bool(getattr(self, "var_lca_defocus", None) and self.var_lca_defocus.get())
            white_src = (0.04, 0.04, 0.04) if (smart_dark and erg["apca_lc"] >= 0) else (1.0, 1.0, 1.0)
            title_src = (0.92, 0.90, 0.88) if (smart_dark and erg["apca_lc"] >= 0) else (0.10, 0.08, 0.06)
            body_src = (0.82, 0.80, 0.78) if (smart_dark and erg["apca_lc"] >= 0) else (0.20, 0.18, 0.16)

            bg_hex = _rgb_to_hex(color_matrix.apply_matrix(m, white_src))
            title_hex = _rgb_to_hex(color_matrix.apply_matrix(m, title_src))
            body_hex = _rgb_to_hex(color_matrix.apply_matrix(m, body_src))
            kw_rgb = color_matrix.apply_matrix(m, (0.15, 0.35, 0.72))
            if lca_on:
                # Visually cue Swiatczak-Schaeffel blue LCA softness on preview token
                kw_rgb = (kw_rgb[0], kw_rgb[1], min(1.0, kw_rgb[2] * 0.85 + 0.08))
            kw_hex = _rgb_to_hex(kw_rgb)
            str_hex = _rgb_to_hex(color_matrix.apply_matrix(m, (0.16, 0.52, 0.24)))
            num_hex = _rgb_to_hex(color_matrix.apply_matrix(m, (0.72, 0.30, 0.14)))

            tags = []
            if smart_dark:
                tags.append("DocDark")
            if lca_on:
                tags.append("LCA")
            if getattr(self, "var_on_boost", None) and self.var_on_boost.get():
                tags.append("ON+")
            if getattr(self, "var_vcd_diopters", None) and abs(float(self.var_vcd_diopters.get())) >= 0.15:
                tags.append("VCD")
            tag_str = (" [" + "+".join(tags) + "]") if tags else ""

            self.preview_card.config(bg=bg_hex)
            self.preview_code_row.config(bg=bg_hex)
            self.preview_title.config(bg=bg_hex, fg=title_hex)
            self.preview_body.config(bg=bg_hex, fg=body_hex)
            self.preview_kw.config(bg=bg_hex, fg=kw_hex)
            self.preview_str.config(bg=bg_hex, fg=str_hex)
            self.preview_num.config(bg=bg_hex, fg=num_hex, text=f"Lc={erg['apca_lc']:+.0f}{tag_str}")
        except Exception:
            pass

    def _update_ergonomics_card(self, matrix=None):
        if not hasattr(self, "lbl_erg_apca"):
            return
        try:
            m = matrix if matrix is not None else self._compute_current_matrix()
            erg = color_matrix.analyze_matrix(m)
            is_inv = erg["apca_lc"] < 0
            fg_hex = erg["black_hex"]
            bg_hex = erg["white_hex"]
            self.lbl_swatch.config(fg=fg_hex, bg=bg_hex)
            self._update_live_preview_sample(m, erg)

            grade_map = {
                "optimal_reading": "Optimal Reading",
                "comfortable": "Comfortable",
                "halation_risk": "Halation Risk",
                "low_contrast": "Low Contrast",
            }
            grade = grade_map.get(erg["comfort_grade"], erg["comfort_grade"])
            pol = "Dark Paper" if is_inv else "Light Paper"
            bri = float(self.var_bri_night.get() if config.is_night() else self.var_bri_day.get())
            age = int(self.var_observer_age.get()) if hasattr(self, "var_observer_age") else int(self.cfg.get("observer_age", 32))
            medi = color_matrix.estimate_ocular_medi(
                m,
                backlight_pct=bri,
                viewing_distance_cm=float(self.var_view_dist.get() if hasattr(self, "var_view_dist") else self.cfg.get("viewing_distance_cm", 60)),
                screen_diagonal_in=float(self.var_diag_in.get() if hasattr(self, "var_diag_in") else self.cfg.get("screen_diagonal_in", 24.0)),
                observer_age=age,
            )
            brown_tag = "PASS <=10lx" if medi["brown_evening_compliant"] else ">10lx Bedtime"
            self.lbl_erg_apca.config(
                text=f"APCA Lc {erg['apca_lc']:+.1f} ({grade} · {pol})\nWCAG {erg['wcag2_ratio']}:1"
            )
            self.lbl_erg_mel.config(
                text=(
                    f"mDER: {erg['melanopic_der']:.3f} · Mel. Cut: {erg['melanopic_reduction_pct']:.1f}%\n"
                    f"Retinal mEDI (age {age}): ~{medi['retinal_medi_lux']} lx ({brown_tag})"
                )
            )
        except Exception:
            pass

    def _compute_current_matrix(self):
        p = self.var_preset.get()
        sci = self.var_color_science.get() if getattr(self, "var_color_science", None) else "classic"
        is_inverted = (p == "inverted_paper") or (getattr(self, "var_invert", None) and self.var_invert.get())
        if is_inverted:
            return color_matrix.inverted_paper_matrix(
                kelvin=float(self.var_kelvin.get()),
                desaturation=float(self.var_desat.get()) / 100.0,
                black_floor=float(self.var_floor.get()) / 100.0,
                white_ceiling=float(self.var_ceiling.get()) / 100.0,
            )
        elif p == "auto":
            sim_cfg = dict(self.cfg)
            if hasattr(self, "var_solar_circadian"):
                sim_cfg["solar_circadian"] = bool(self.var_solar_circadian.get())
                sim_cfg["circadian_continuous"] = bool(self.var_circadian_continuous.get())
                sim_cfg["bedtime_hour"] = int(self.var_bedtime.get())
                sim_cfg["melanopic_guard"] = bool(self.var_mel_guard.get())
                sim_cfg["night_dim_matrix"] = bool(self.var_night_dim.get())
            c_st = circadian.circadian_state(cfg=sim_cfg)
            return color_matrix.adaptive_paper_matrix(
                c_st["night_blend"],
                color_science=sci,
                night_dim_matrix=bool(sim_cfg.get("night_dim_matrix", False)),
                melatonin_blend=c_st.get("melatonin_blend", 0.0),
            )
        elif p == "eink":
            return color_matrix.preset("eink", color_science=sci)
        elif p == "eink_warm":
            return color_matrix.preset("eink_warm", color_science=sci)
        else:
            return color_matrix.paper_matrix(
                kelvin=float(self.var_kelvin.get()),
                desaturation=float(self.var_desat.get()) / 100.0,
                black_floor=float(self.var_floor.get()) / 100.0,
                white_ceiling=float(self.var_ceiling.get()) / 100.0,
                contrast=float(self.var_contrast.get()),
                color_science=sci,
            )

    def _schedule_live_preview(self):
        """Debounce preview application to 25ms so slider dragging is buttery smooth."""
        self._update_ergonomics_card()
        if self._preview_timer:
            self.root.after_cancel(self._preview_timer)
        self._preview_timer = self.root.after(25, self._apply_live_preview)

    def _apply_live_preview(self):
        self._preview_timer = None
        m = self._compute_current_matrix()
        self._update_ergonomics_card(m)
        if not getattr(self, "var_live_preview", None) or not self.var_live_preview.get():
            return
        cur_p = self.var_preset.get()
        logger.debug(f"Settings GUI: Applying live preview (preset={cur_p}, invert={self.var_invert.get()})")
        if spawn.is_daemon_running():
            signals.update(preview_matrix=m)
            if sys.platform == "win32" and not winlib.post_tray_command(tray.CMD_LIVE_PREVIEW):
                logger.debug("Settings GUI: Daemon running but failed to post CMD_LIVE_PREVIEW")
        else:
            try:
                if sys.platform == "win32":
                    winlib.mag_initialize()
                os_display.apply_matrix(m)
            except Exception as exc:
                logger.warn(f"Settings GUI: Live preview direct apply failed: {exc}", exc)

    def _post_ui(self, fn):
        """Schedule a callable onto the main Tk thread deterministically."""
        self._ui_queue.put(fn)

    def _drain_ui_queue(self):
        try:
            while True:
                fn = self._ui_queue.get_nowait()
                try:
                    fn()
                except Exception as exc:
                    logger.debug(f"Settings GUI UI callback error: {exc}")
        except queue.Empty:
            pass
        try:
            self._queue_poll_timer = self.root.after(50, self._drain_ui_queue)
        except Exception:
            self._queue_poll_timer = None

    def destroy(self):
        """Cancel any pending timers and release UI resources."""
        for attr in ("_status_poll_timer", "_queue_poll_timer", "_preview_timer", "_backlight_timer"):
            tid = getattr(self, attr, None)
            if tid:
                try:
                    self.root.after_cancel(tid)
                except Exception:
                    pass
                setattr(self, attr, None)

    def _on_close(self):
        self.destroy()
        logger.info("Settings GUI: Window closed, releasing preview state")
        if spawn.is_daemon_running():
            signals.update(preview_matrix=None)
            if sys.platform == "win32":
                winlib.post_tray_command(tray.CMD_HEADER)
        elif not self._is_engine_active():
            try:
                os_display.restore()
                if sys.platform == "win32":
                    winlib.mag_uninitialize()
            except Exception as exc:
                logger.debug(f"Settings GUI: Revert to identity on close failed: {exc}", exc)
        self.root.destroy()

    def _add_matrix_slider(self, parent, label_text, var, from_val, to_val, resolution, unit=""):
        frame = tk.Frame(parent, bg=parent.cget("bg"))
        frame.pack(fill="x", pady=4)

        header = tk.Frame(frame, bg=parent.cget("bg"))
        header.pack(fill="x")
        tk.Label(header, text=label_text, font=("Segoe UI", 8, "bold"), bg=parent.cget("bg"), fg=self.text_color).pack(side="left")

        lbl_val = tk.Label(header, text=f"{var.get()}{unit}", font=("Segoe UI", 9, "bold"), bg=parent.cget("bg"), fg=self.accent_color)
        lbl_val.pack(side="right")
        self._slider_labels.append((var, lbl_val, resolution, unit))

        def _on_move(val):
            formatted = f"{float(val):.2f}" if isinstance(resolution, float) else f"{int(float(val))}"
            lbl_val.config(text=f"{formatted}{unit}")
            if self._user_adjusting:
                cur = self.var_preset.get()
                if cur == "inverted_paper" or (getattr(self, "var_invert", None) and self.var_invert.get()):
                    self.var_preset.set("inverted_paper")
                    if getattr(self, "var_invert", None):
                        self.var_invert.set(True)
                elif cur not in ("custom", ""):
                    self.var_preset.set("custom")
                self._highlight_preset_card()
            self._schedule_live_preview()

        scale = tk.Scale(
            frame, from_=from_val, to=to_val, resolution=resolution, variable=var,
            orient="horizontal", showvalue=False, bg=parent.cget("bg"),
            troughcolor="#DFD7C8", activebackground=self.accent_color,
            highlightthickness=0, bd=0, command=_on_move
        )
        scale.pack(fill="x", pady=(1, 0))

    def _add_slider(self, parent, label_text, var, from_val, to_val, resolution, unit="", on_change=None):
        bg = parent.cget("bg")
        frame = tk.Frame(parent, bg=bg)
        frame.pack(fill="x", pady=4)

        header = tk.Frame(frame, bg=bg)
        header.pack(fill="x")
        tk.Label(header, text=label_text, font=("Segoe UI", 8, "bold"), bg=bg, fg=self.text_color).pack(side="left")

        lbl_val = tk.Label(header, text=f"{var.get()}{unit}", font=("Segoe UI", 9, "bold"), bg=bg, fg=self.accent_color)
        lbl_val.pack(side="right")
        self._slider_labels.append((var, lbl_val, resolution, unit))

        def _on_move(val):
            formatted = f"{float(val):.2f}" if isinstance(resolution, float) else f"{int(float(val))}"
            lbl_val.config(text=f"{formatted}{unit}")
            if on_change:
                on_change(val)

        scale = tk.Scale(
            frame, from_=from_val, to=to_val, resolution=resolution, variable=var,
            orient="horizontal", showvalue=False, bg=bg,
            troughcolor="#DFD7C8", activebackground=self.accent_color,
            highlightthickness=0, bd=0, command=_on_move
        )
        scale.pack(fill="x", pady=(1, 0))

    def _current_offsets_dict(self) -> dict[str, int]:
        out = dict(self.cfg.get("monitor_offsets") or {})
        for mk, mv in self.monitor_offset_vars.items():
            try:
                val = max(-50, min(50, int(mv.get())))
                if val == 0:
                    out.pop(mk, None)
                else:
                    out[mk] = val
            except (TypeError, ValueError):
                pass
        return out

    def _on_brightness_change(self, val):
        """Debounced background backlight adjustment: never blocks Tk UI thread."""
        if self._backlight_timer:
            self.root.after_cancel(self._backlight_timer)
        level = int(float(val))
        offsets = self._current_offsets_dict()

        def _worker():
            try:
                backlight.set_brightness(level, offsets=offsets)
            except Exception:
                pass

        self._backlight_timer = self.root.after(80, lambda: threading.Thread(target=_worker, daemon=True).start())

    def _on_smoothing_toggle(self):
        try:
            if self.var_smoothing.get():
                cleartype.enable_grayscale_smoothing()
            else:
                cleartype.restore_previous()
        except Exception:
            pass

    # ---------------- Tab 2: Circadian & Apps ----------------

    def _build_circadian_tab(self, parent):
        # Backlight Card
        bri_card = self._section_card(parent, "Hardware Backlight & Twilight Curve (DDC / WMI)")
        bri_row = tk.Frame(bri_card, bg=self.subcard_color)
        bri_row.pack(fill="x")
        bri_row.columnconfigure(0, weight=1, uniform="bri")
        bri_row.columnconfigure(1, weight=1, uniform="bri")

        c_left = tk.Frame(bri_row, bg=self.subcard_color)
        c_left.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._add_slider(c_left, "Daytime Brightness (Live):", self.var_bri_day, 10, 100, 5, "%", on_change=self._on_brightness_change)

        c_right = tk.Frame(bri_row, bg=self.subcard_color)
        c_right.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        self._add_slider(c_right, "Nighttime Brightness:", self.var_bri_night, 0, 80, 5, "%")

        sub_hours = tk.Frame(bri_card, bg=self.subcard_color)
        sub_hours.pack(fill="x", pady=(4, 2))
        tk.Label(sub_hours, text="Night:", bg=self.subcard_color, font=("Segoe UI", 8, "bold")).pack(side="left")
        for var_h in (self.var_start_hour, self.var_end_hour, self.var_bedtime):
            sb = tk.Spinbox(
                sub_hours, from_=0, to=23, width=3, textvariable=var_h,
                bg=self.card_color, relief="solid", bd=1,
                command=self._draw_circadian_curve,
            )
            sb.pack(side="left", padx=(3, 10))
            sb.bind("<FocusOut>", lambda _e: self._draw_circadian_curve())
            sb.bind("<Return>", lambda _e: self._draw_circadian_curve())
            if var_h is self.var_start_hour:
                tk.Label(sub_hours, text="End:", bg=self.subcard_color, font=("Segoe UI", 8, "bold")).pack(side="left")
            elif var_h is self.var_end_hour:
                tk.Label(sub_hours, text="Bedtime:", bg=self.subcard_color, font=("Segoe UI", 8, "bold")).pack(side="left")
        tk.Label(sub_hours, text="Lat / Lon:", bg=self.subcard_color, font=("Segoe UI", 8, "bold")).pack(side="left")
        for geo_var in (self.var_lat, self.var_lon):
            e_geo = tk.Entry(sub_hours, textvariable=geo_var, width=7, bg=self.card_color, relief="solid", bd=1)
            e_geo.pack(side="left", padx=3)
            e_geo.bind("<FocusOut>", lambda _e: self._draw_circadian_curve())
            e_geo.bind("<Return>", lambda _e: self._draw_circadian_curve())

        self.circadian_canvas = tk.Canvas(
            bri_card, height=84, bg=self.card_color,
            highlightthickness=1, highlightbackground=self.border_color
        )
        self.circadian_canvas.pack(fill="x", pady=(6, 2))
        self._draw_circadian_curve()

        # Opt-in Circadian & Hardware Guards Card
        guards_card = self._section_card(parent, "Circadian Safeguards & Optical Sensors")
        g_split = tk.Frame(guards_card, bg=self.subcard_color)
        g_split.pack(fill="x")
        g_split.columnconfigure(0, weight=1, uniform="g")
        g_split.columnconfigure(1, weight=1, uniform="g")

        g_l = tk.Frame(g_split, bg=self.subcard_color)
        g_l.grid(row=0, column=0, sticky="nw", padx=(0, 8))
        g_r = tk.Frame(g_split, bg=self.subcard_color)
        g_r.grid(row=0, column=1, sticky="nw", padx=(8, 0))

        tk.Checkbutton(
            g_l, text="NOAA Solar Elevation Twilight",
            variable=self.var_solar_circadian, bg=self.subcard_color, activebackground=self.subcard_color,
            font=("Segoe UI", 8), command=self._draw_circadian_curve
        ).pack(anchor="w")
        tk.Checkbutton(
            g_l, text="Continuous Smootherstep in 'auto'",
            variable=self.var_circadian_continuous, bg=self.subcard_color, activebackground=self.subcard_color,
            font=("Segoe UI", 8), command=self._draw_circadian_curve
        ).pack(anchor="w")
        tk.Checkbutton(
            g_l, text="Brown 2022 <=10lx Melatonin Guard",
            variable=self.var_mel_guard, bg=self.subcard_color, activebackground=self.subcard_color,
            font=("Segoe UI", 8), command=self._draw_circadian_curve
        ).pack(anchor="w")
        ode_row = tk.Frame(g_l, bg=self.subcard_color)
        ode_row.pack(anchor="w", pady=(2, 0))
        tk.Label(ode_row, text="Circadian Model:", font=("Segoe UI", 8), bg=self.subcard_color).pack(side="left")
        cb_cm = ttk.Combobox(ode_row, textvariable=self.var_circadian_model, values=["classic", "dynamical"], state="readonly", width=10)
        cb_cm.pack(side="left", padx=(4, 0))
        cb_cm.bind("<<ComboboxSelected>>", lambda _e: self._draw_circadian_curve())

        tk.Checkbutton(
            g_r, text="PWM-Safe Night Matrix Dimming",
            variable=self.var_night_dim, bg=self.subcard_color, activebackground=self.subcard_color,
            font=("Segoe UI", 8)
        ).pack(anchor="w")
        tk.Checkbutton(
            g_r, text="Content-Adaptive Glare Guard (APL)",
            variable=self.var_apl_guard, bg=self.subcard_color, activebackground=self.subcard_color,
            font=("Segoe UI", 8)
        ).pack(anchor="w")
        tk.Checkbutton(
            g_r, text="Wilkins 3 cpd Pattern Glare Guard",
            variable=self.var_pattern_glare, bg=self.subcard_color, activebackground=self.subcard_color,
            font=("Segoe UI", 8)
        ).pack(anchor="w")
        tk.Checkbutton(
            g_r, text="Hardware DDC RGB Gain (0x16/18/1A)",
            variable=self.var_hw_rgb_gain, bg=self.subcard_color, activebackground=self.subcard_color,
            font=("Segoe UI", 8)
        ).pack(anchor="w")

        als_row = tk.Frame(guards_card, bg=self.subcard_color)
        als_row.pack(fill="x", pady=(6, 0))
        tk.Checkbutton(
            als_row, text="Auto-match Brightness via Windows Ambient Light Sensor (ALS)",
            variable=self.var_ambient_auto, bg=self.subcard_color, activebackground=self.subcard_color, font=("Segoe UI", 8)
        ).pack(side="left")
        self.lbl_als_status = tk.Label(als_row, text="", font=("Segoe UI", 8), bg=self.subcard_color, fg=self.sub_color)
        self.lbl_als_status.pack(side="right")
        tk.Button(
            als_row, text="Test ALS", font=("Segoe UI", 8, "bold"), relief="flat", bg="#DFD6C6",
            padx=8, pady=2, cursor="hand2", command=self._check_als_async
        ).pack(side="right", padx=6)

        # App Rules Card
        apps_card = self._section_card(parent, "Focus, Exclusions & Per-App Presets")
        tk.Checkbutton(
            apps_card, text="Auto-pause when full-screen games or video players are focused",
            variable=self.var_auto_pause, bg=self.subcard_color, activebackground=self.subcard_color, font=("Segoe UI", 8)
        ).pack(anchor="w", pady=(0, 4))

        tk.Label(apps_card, text="Excluded Executables (e.g. photoshop.exe, figma.exe):", font=("Segoe UI", 8, "bold"), bg=self.subcard_color, fg=self.text_color).pack(anchor="w")
        tk.Entry(apps_card, textvariable=self.var_excluded, bg=self.card_color, relief="solid", bd=1, font=("Segoe UI", 9)).pack(fill="x", pady=(2, 6))

        tk.Label(apps_card, text="Per-App Presets (e.g. sumatrapdf.exe=eink_warm, code.exe=paper):", font=("Segoe UI", 8, "bold"), bg=self.subcard_color, fg=self.text_color).pack(anchor="w")
        tk.Entry(apps_card, textvariable=self.var_app_presets, bg=self.card_color, relief="solid", bd=1, font=("Segoe UI", 9)).pack(fill="x", pady=(2, 0))

    def _draw_circadian_curve(self):
        c = getattr(self, "circadian_canvas", None)
        if not c:
            return
        try:
            c.delete("all")
            w = 680
            h = 84
            pad_x, pad_y = 16, 12
            plot_w = w - 2 * pad_x
            plot_h = h - 2 * pad_y

            sim_cfg = dict(self.cfg)
            sim_cfg["solar_circadian"] = bool(self.var_solar_circadian.get())
            sim_cfg["circadian_continuous"] = bool(self.var_circadian_continuous.get())
            sim_cfg["night_start_hour"] = int(self.var_start_hour.get())
            sim_cfg["night_end_hour"] = int(self.var_end_hour.get())
            sim_cfg["bedtime_hour"] = int(self.var_bedtime.get())
            sim_cfg["melanopic_guard"] = bool(self.var_mel_guard.get())
            sim_cfg["circadian_model"] = str(self.var_circadian_model.get())
            try:
                lat_s = self.var_lat.get().strip()
                lon_s = self.var_lon.get().strip()
                sim_cfg["latitude"] = float(lat_s) if lat_s else None
                sim_cfg["longitude"] = float(lon_s) if lon_s else None
            except ValueError:
                pass

            today = datetime.date.today()
            pts = []
            for step in range(49):
                hr = int(step // 2)
                mn = 30 if (step % 2) else 0
                if hr == 24:
                    hr, mn = 23, 59
                dt = datetime.datetime(today.year, today.month, today.day, hr, mn).astimezone()
                st = circadian.circadian_state(now=dt, cfg=sim_cfg)
                x = pad_x + (step / 48.0) * plot_w
                k_norm = max(0.0, min(1.0, (st["target_kelvin"] - 2000.0) / 2600.0))
                y = pad_y + (1.0 - k_norm) * (plot_h - 14)
                pts.append((x, y, st))

            for x, _y, st in pts:
                if st.get("melatonin_protection_active"):
                    c.create_rectangle(x - 7, pad_y, x + 7, h - 16, fill="#EFE1C9", outline="")

            flat = [coord for x, y, _ in pts for coord in (x, y)]
            c.create_line(*flat, fill="#9E5B24", width=2.4, smooth=True)

            for hr_lbl in (0, 6, 12, 18, 24):
                xl = pad_x + (hr_lbl / 24.0) * plot_w
                c.create_text(xl, h - 7, text=f"{hr_lbl:02d}h", font=("Segoe UI", 7), fill="#7A7268")

            now = datetime.datetime.now().astimezone()
            persisted_ode = signals.load().get("ode_state") if sim_cfg["circadian_model"] == "dynamical" else None
            cur_st = circadian.circadian_state(now=now, cfg=sim_cfg, ode_state=persisted_ode)
            frac_now = (now.hour + now.minute / 60.0) / 24.0
            xn = pad_x + frac_now * plot_w
            kn = max(0.0, min(1.0, (cur_st["target_kelvin"] - 2000.0) / 2600.0))
            yn = pad_y + (1.0 - kn) * (plot_h - 14)

            ode_suffix = ""
            if sim_cfg["circadian_model"] == "dynamical" and isinstance(cur_st.get("ode"), dict):
                dlmo_h = float(cur_st["ode"].get("dlmo_hour", 21.0))
                xd = pad_x + (dlmo_h / 24.0) * plot_w
                c.create_line(xd, pad_y + 6, xd, h - 16, fill="#6E4726", dash=(3, 2), width=1.4)
                dlmo_hh = int(dlmo_h) % 24
                dlmo_mm = int(round((dlmo_h % 1.0) * 60)) % 60
                c.create_text(xd, pad_y + 2, text=f"DLMO {dlmo_hh:02d}:{dlmo_mm:02d}", font=("Segoe UI", 7, "bold"), fill="#6E4726", anchor="n")
                gate_tag = "Komal Block ON" if cur_st["ode"].get("komal_daytime_gate_active") else "SCN Gate Open"
                ps_pct = cur_st["ode"].get("homeostatic_pressure_pct")
                mel_m = cur_st["ode"].get("melanopsin_M")
                extra_s = f" · S={ps_pct}%" if ps_pct is not None else ""
                extra_m = f" · |M>={mel_m}" if mel_m is not None else ""
                ode_suffix = f" · FJK99 [{gate_tag}]{extra_s}{extra_m}"

            c.create_oval(xn - 4, yn - 4, xn + 4, yn + 4, fill=self.green_color, outline="#FFFFFF", width=1.5)
            c.create_text(
                pad_x + 4, 9, anchor="w",
                text=f"24h CCT Curve · Now: {cur_st['target_kelvin']} K ({cur_st['solar_phase'].replace('_', ' ')}){ode_suffix}",
                font=("Segoe UI", 8, "bold"), fill=self.accent_color
            )
        except Exception:
            pass

    def _check_als_async(self):
        if hasattr(self, "lbl_als_status"):
            self.lbl_als_status.config(text="Reading...")

        def _worker():
            st = ambient.status()
            txt = (
                f"{st['lux']} lx -> {st['recommended_brightness']}%"
                if st.get("available")
                else "No physical ALS detected"
            )
            try:
                self._post_ui(lambda txt=txt: self.lbl_als_status.config(text=txt))
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    # ---------------- Tab 3: Breaks & Ergonomics ----------------

    def _build_breaks_tab(self, parent):
        break_card = self._section_card(parent, "20-20-20 Visuomotor Breaks & Tear-Film Protection")
        tk.Checkbutton(
            break_card, text="Enable 20-20-20 Micro-Break Reminders (Presentation-Aware)",
            variable=self.var_breaks, bg=self.subcard_color, activebackground=self.subcard_color, font=("Segoe UI", 9, "bold")
        ).pack(anchor="w", pady=(0, 3))
        tk.Checkbutton(
            break_card, text="Include Slow Complete Blink Cues (TFOS DEWS tear-film protection)",
            variable=self.var_break_blink, bg=self.subcard_color, activebackground=self.subcard_color, font=("Segoe UI", 9)
        ).pack(anchor="w", pady=(0, 6))

        self._add_slider(break_card, "Interval Between Breaks (Minutes):", self.var_break_interval, 5, 60, 5, " min")
        self._add_slider(break_card, "Break Duration (Seconds):", self.var_break_duration, 10, 60, 5, " s")

        adherence_bar = tk.Frame(
            break_card, bg=self.card_color, padx=10, pady=8,
            highlightthickness=1, highlightbackground=self.border_color
        )
        adherence_bar.pack(fill="x", pady=(6, 2))
        self.lbl_break_stats = tk.Label(
            adherence_bar, text="", font=("Segoe UI", 9, "bold"),
            bg=self.card_color, fg=self.accent_color, anchor="w"
        )
        self.lbl_break_stats.pack(side="left", fill="x", expand=True)

        tk.Button(
            adherence_bar, text="Refresh", font=("Segoe UI", 8), bg="#EAE2D3", fg=self.text_color,
            relief="flat", padx=8, pady=4, cursor="hand2", command=self._refresh_break_stats
        ).pack(side="right", padx=(6, 0))
        tk.Button(
            adherence_bar, text="Take Break Now", font=("Segoe UI", 8, "bold"), bg=self.accent_color, fg="#FFFFFF",
            relief="flat", padx=10, pady=4, cursor="hand2", command=self._trigger_break_now
        ).pack(side="right")
        self._refresh_break_stats()

        typo_card = self._section_card(parent, "Typography & Global Hotkeys")
        tk.Checkbutton(
            typo_card, text="Grayscale Font Smoothing (Mitigates ClearType subpixel color fringing)",
            variable=self.var_smoothing, bg=self.subcard_color, activebackground=self.subcard_color, font=("Segoe UI", 9),
            command=self._on_smoothing_toggle
        ).pack(anchor="w", pady=2)
        tk.Checkbutton(
            typo_card, text="Global Keyboard Shortcuts (Ctrl+Alt+P Toggle, Ctrl+Alt+N Cycle Preset)",
            variable=self.var_hotkey, bg=self.subcard_color, activebackground=self.subcard_color, font=("Segoe UI", 9)
        ).pack(anchor="w", pady=2)

        geom_card = self._section_card(parent, "Ocular Irradiance Geometry, CIE 203 Age & PWM Floor")
        geom_row = tk.Frame(geom_card, bg=self.subcard_color)
        geom_row.pack(fill="x")
        for lbl_txt, lo, hi, inc, w, var_obj, cmd_fn in (
            ("Dist (cm):", 30, 150, 5, 4, self.var_view_dist, self._update_ergonomics_card),
            ("Diag (in):", 10, 65, 1, 5, self.var_diag_in, self._update_ergonomics_card),
            ("Age (CIE 203):", 5, 100, 1, 4, self.var_observer_age, self._update_ergonomics_card),
            ("PWM Floor %:", 0, 80, 5, 4, self.var_pwm_floor, self._update_tlm_badge),
        ):
            tk.Label(geom_row, text=lbl_txt, font=("Segoe UI", 8, "bold"), bg=self.subcard_color, fg=self.text_color).pack(side="left")
            sb = tk.Spinbox(
                geom_row, from_=lo, to=hi, increment=inc, width=w,
                textvariable=var_obj, bg=self.card_color, relief="solid", bd=1,
                command=cmd_fn,
            )
            sb.pack(side="left", padx=(4, 10 if cmd_fn else 0))
            if cmd_fn:
                sb.bind("<FocusOut>", lambda _e, fn=cmd_fn: fn())
                sb.bind("<Return>", lambda _e, fn=cmd_fn: fn())

        tlm_row = tk.Frame(geom_card, bg=self.subcard_color)
        tlm_row.pack(fill="x", pady=(6, 0))
        tk.Label(tlm_row, text="Panel Dimming Profile (IEEE 1789):", font=("Segoe UI", 8, "bold"), bg=self.subcard_color, fg=self.text_color).pack(side="left")
        cb_tlm = ttk.Combobox(
            tlm_row,
            textvariable=self.var_panel_dimming,
            values=["unknown", "dc_safe", "high_freq_pwm", "oled_pwm", "low_freq_pwm"],
            state="readonly",
            width=14,
        )
        cb_tlm.pack(side="left", padx=(6, 8))
        cb_tlm.bind("<<ComboboxSelected>>", lambda _e: self._update_tlm_badge())
        self.lbl_tlm_badge = tk.Label(tlm_row, text="", font=("Segoe UI", 8), bg=self.subcard_color, fg=self.accent_color, anchor="w")
        self.lbl_tlm_badge.pack(side="left", fill="x", expand=True)
        self._update_tlm_badge()

        ocular_row = tk.Frame(geom_card, bg=self.subcard_color)
        ocular_row.pack(fill="x", pady=(8, 0))
        tk.Checkbutton(
            ocular_row, text="Contactless Ocular Telemetry (11.7mm Iris + EAR)",
            variable=self.var_ocular_telemetry, bg=self.subcard_color, activebackground=self.subcard_color,
            font=("Segoe UI", 8, "bold"), command=self._refresh_status_header,
        ).pack(side="left")
        tk.Label(ocular_row, text="Prox <cm:", font=("Segoe UI", 8), bg=self.subcard_color).pack(side="left", padx=(8, 2))
        tk.Spinbox(
            ocular_row, from_=25, to=70, increment=5, width=3,
            textvariable=self.var_ocular_prox, bg=self.card_color, relief="solid", bd=1,
        ).pack(side="left")
        tk.Button(
            ocular_row, text="Probe / Demo", font=("Segoe UI", 8, "bold"), bg="#DFD6C6", fg=self.text_color,
            relief="flat", padx=8, pady=2, cursor="hand2", command=self._probe_ocular_async
        ).pack(side="right")

        self.lbl_ocular_status = tk.Label(
            geom_card,
            text="Opt-in iris pinhole distance (11.7 mm) & TFOS partial-blink detector runs on demand.",
            font=("Segoe UI", 8), bg=self.subcard_color, fg=self.sub_color, anchor="w"
        )
        self.lbl_ocular_status.pack(fill="x", pady=(4, 0))

    def _update_tlm_badge(self):
        if not hasattr(self, "lbl_tlm_badge"):
            return
        bri = int(self.var_bri_day.get()) if hasattr(self, "var_bri_day") else 60
        flr = int(self.var_pwm_floor.get()) if hasattr(self, "var_pwm_floor") else 20
        dim_t = str(self.var_panel_dimming.get()) if hasattr(self, "var_panel_dimming") else "unknown"
        rep = backlight.assess_tlm_risk(dim_t, bri, flr)
        self.lbl_tlm_badge.config(
            text=f"Risk: {rep['tlm_risk'].upper()} · Safe Floor: {rep['recommended_pwm_floor']}% (Scale {rep['matrix_dimming_scale']})"
        )

    def _probe_ocular_async(self):
        if hasattr(self, "lbl_ocular_status"):
            self.lbl_ocular_status.config(text="Probing UVC camera interfaces & ocular bio-metrics...")
        focal_px = float(self.cfg.get("ocular_focal_length_px", 600.0))

        def _worker():
            try:
                st = ocular.status()
                cams = st.get("camera_count", 0)
                metrics = st.get("latest_metrics") or ocular.simulate_demo_session(
                    focal_length_px=focal_px,
                    publish=False,
                )
                msg = (
                    f"Cameras: {cams} (OpenCV: {'Yes' if st.get('cv2_backend_available') else 'No'}) · "
                    f"Dist: {metrics.get('distance_cm')} cm · Blinks: {metrics.get('blinks_per_min')}/min · "
                    f"Incomplete: {metrics.get('incomplete_blink_pct')}% · "
                    f"Evap: {metrics.get('evaporative_load', 0)} ({metrics.get('recommended_break_interval_min', 20)}m) · "
                    f"TFOS Risk: {metrics.get('tfos_dry_eye_risk')}"
                )
            except Exception as exc:
                msg = f"Ocular probe failed: {exc}"
            self._post_ui(lambda msg=msg: self.lbl_ocular_status.config(text=msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _refresh_break_stats(self):
        if not hasattr(self, "lbl_break_stats"):
            return
        stats = breaks.get_stats()
        self.lbl_break_stats.config(
            text=(
                f"Today ({stats.get('date')}):  Taken: {stats.get('taken', 0)}  |  "
                f"Skipped: {stats.get('skipped', 0)}  |  Prompted: {stats.get('prompted', 0)}"
            )
        )

    def _trigger_break_now(self):
        if spawn.is_daemon_running():
            winlib.post_tray_command(tray.CMD_BREAK_NOW)
            breaks.record_event("prompted")
        else:
            breaks.record_event("prompted")
            toasts.show_async(
                title="PaperScreen 20-20-20 Break",
                body=(
                    f"Look ~20 ft (6 m) away for {int(self.var_break_duration.get())}s and blink slowly. "
                    "Relaxes ciliary muscle accommodation."
                ),
            )
        self._refresh_break_stats()

    # ---------------- Tab 4: Hardware & Doctor ----------------

    def _build_hardware_tab(self, parent):
        # Section A: Detected Monitors & Per-Monitor Offsets
        mon_card = self._section_card(parent, "Detected Monitors & Per-Monitor Brightness Offsets (-50% to +50%)")
        mon_top = tk.Frame(mon_card, bg=self.subcard_color)
        mon_top.pack(fill="x", pady=(0, 6))
        tk.Label(
            mon_top,
            text="Scan DDC/CI and WMI displays to inspect VCP Contrast/RGB Gains and set per-monitor brightness offsets.",
            font=("Segoe UI", 8), bg=self.subcard_color, fg=self.sub_color
        ).pack(side="left")
        tk.Button(
            mon_top, text="Scan Monitors & VCP", font=("Segoe UI", 8, "bold"),
            bg=self.accent_color, fg="#FFFFFF", relief="flat", padx=10, pady=4,
            cursor="hand2", command=self._scan_monitors_async
        ).pack(side="right")

        self.monitors_list_frame = tk.Frame(
            mon_card, bg=self.card_color, padx=8, pady=6,
            highlightthickness=1, highlightbackground=self.border_color
        )
        self.monitors_list_frame.pack(fill="x")
        self.lbl_monitors_empty = tk.Label(
            self.monitors_list_frame,
            text="Click 'Scan Monitors & VCP' to inspect physical DDC/WMI panels without slowing startup.",
            font=("Segoe UI", 8, "italic"), bg=self.card_color, fg=self.sub_color, anchor="w"
        )
        self.lbl_monitors_empty.pack(fill="x")

        # Section B: Windows 11 GPU MHC2 ICC Profile Engine
        mhc2_card = self._section_card(parent, "Windows 11 GPU MHC2 ICC Profile Engine (Color Pipeline)")
        mhc2_btns = tk.Frame(mhc2_card, bg=self.subcard_color)
        mhc2_btns.pack(fill="x", pady=(0, 6))

        tk.Button(
            mhc2_btns, text="Apply MHC2 Profile", font=("Segoe UI", 8, "bold"),
            bg=self.accent_color, fg="#FFFFFF", relief="flat", padx=10, pady=4,
            cursor="hand2", command=self._apply_mhc2_profile_async
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            mhc2_btns, text="Scan Display Targets", font=("Segoe UI", 8),
            bg="#DFD6C6", fg=self.text_color, relief="flat", padx=10, pady=4,
            cursor="hand2", command=self._scan_mhc2_targets_async
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            mhc2_btns, text="Export .icm...", font=("Segoe UI", 8),
            bg="#DFD6C6", fg=self.text_color, relief="flat", padx=10, pady=4,
            cursor="hand2", command=self._export_mhc2_profile
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            mhc2_btns, text="Reset Display Profiles", font=("Segoe UI", 8),
            bg="#F2D7D5", fg=self.red_color, relief="flat", padx=10, pady=4,
            cursor="hand2", command=self._reset_mhc2_profiles_async
        ).pack(side="right")

        self.lbl_mhc2_status = tk.Label(
            mhc2_card,
            text="ICC v4.3 + Microsoft MHC2 embeds the current matrix & LUT into Windows Display Calibration.",
            font=("Segoe UI", 8), bg=self.subcard_color, fg=self.sub_color, anchor="w", justify="left", wraplength=690
        )
        self.lbl_mhc2_status.pack(fill="x")

        # Section C: Live Display Diagnostics & Repair
        diag_card = self._section_card(parent, "Live Display Diagnostics & State Repair")
        diag_btns = tk.Frame(diag_card, bg=self.subcard_color)
        diag_btns.pack(fill="x", pady=(0, 6))

        tk.Button(
            diag_btns, text="Run Diagnostics", font=("Segoe UI", 8, "bold"),
            bg="#DFD6C6", fg=self.text_color, relief="flat", padx=10, pady=4,
            cursor="hand2", command=self._run_diagnostics_async
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            diag_btns, text="Repair Display & Restore", font=("Segoe UI", 8, "bold"),
            bg="#F2D7D5", fg=self.red_color, relief="flat", padx=10, pady=4,
            cursor="hand2", command=self._run_repair_async
        ).pack(side="left")

        self.lbl_diag_summary = tk.Label(
            diag_card,
            text="Run diagnostics to inspect Windows 11 ACM/HDR, SDR white level nits, Night Light conflicts, and daemon state.",
            font=("Consolas", 8), bg=self.card_color, fg=self.text_color,
            padx=8, pady=8, anchor="w", justify="left", wraplength=680,
            relief="solid", bd=1
        )
        self.lbl_diag_summary.pack(fill="x")

    def _populate_monitor_rows(self, monitors: list[dict]):
        if not hasattr(self, "monitors_list_frame"):
            return
        for child in self.monitors_list_frame.winfo_children():
            child.destroy()

        if not monitors:
            tk.Label(
                self.monitors_list_frame,
                text="No controllable DDC/CI or WMI monitors reported.",
                font=("Segoe UI", 8, "italic"), bg=self.card_color, fg=self.sub_color, anchor="w"
            ).pack(fill="x")
            return

        saved_offsets = self.cfg.get("monitor_offsets") or {}
        for m in monitors:
            mon_id = str(m.get("id") or m.get("name") or "Monitor #1")
            if mon_id not in self.monitor_offset_vars:
                self.monitor_offset_vars[mon_id] = tk.IntVar(value=int(saved_offsets.get(mon_id, 0)))

            row = tk.Frame(self.monitors_list_frame, bg=self.card_color, pady=3)
            row.pack(fill="x")

            method = str(m.get("method", "ddc")).upper()
            bri = m.get("brightness", "?")
            vcp = m.get("vcp") or {}
            extra = ""
            if vcp:
                def _vcp_cur(val):
                    return val.get("current") if isinstance(val, dict) else val

                con = _vcp_cur(vcp.get("contrast"))
                gains = (
                    _vcp_cur(vcp.get("red_gain") if "red_gain" in vcp else vcp.get("gain_r")),
                    _vcp_cur(vcp.get("green_gain") if "green_gain" in vcp else vcp.get("gain_g")),
                    _vcp_cur(vcp.get("blue_gain") if "blue_gain" in vcp else vcp.get("gain_b")),
                )
                if con is not None:
                    extra += f" · Contrast: {con}%"
                if all(g is not None for g in gains):
                    extra += f" · RGB: {gains[0]}/{gains[1]}/{gains[2]}"

            tk.Label(
                row,
                text=f"{mon_id}  [{method}]  Bri: {bri}%{extra}",
                font=("Segoe UI", 8, "bold"), bg=self.card_color, fg=self.text_color, anchor="w"
            ).pack(side="left", fill="x", expand=True)

            tk.Label(row, text="Offset:", font=("Segoe UI", 8), bg=self.card_color, fg=self.sub_color).pack(side="left", padx=(6, 3))
            tk.Spinbox(
                row, from_=-50, to=50, increment=5, width=4,
                textvariable=self.monitor_offset_vars[mon_id]
            ).pack(side="left")

    def _scan_monitors_async(self):
        for child in self.monitors_list_frame.winfo_children():
            child.destroy()
        tk.Label(
            self.monitors_list_frame, text="Scanning DDC/CI & WMI displays...",
            font=("Segoe UI", 8, "italic"), bg=self.card_color, fg=self.sub_color, anchor="w"
        ).pack(fill="x")

        def _worker():
            try:
                mons = backlight.list_monitors(include_vcp=True)
            except Exception:
                mons = []
            try:
                self._post_ui(lambda mons=mons: self._populate_monitor_rows(mons))
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _scan_mhc2_targets_async(self):
        if hasattr(self, "lbl_mhc2_status"):
            self.lbl_mhc2_status.config(text="Scanning Windows DisplayConfig MHC2 targets...")

        def _worker():
            try:
                targets = mhc2.enumerate_display_targets()
                adv_map = {h.get("name"): h for h in (winlib.get_advanced_color_info() or [])}
                if targets:
                    parts = []
                    for t in targets:
                        name = t.get("name", "Display")
                        mode = (adv_map.get(name) or {}).get("active_color_mode", "SDR")
                        parts.append(f"{name} ({mode})")
                    msg = f"Found {len(targets)} display target(s): {', '.join(parts)}"
                else:
                    msg = "No active DisplayConfig targets enumerated."
            except Exception as exc:
                msg = f"MHC2 target scan failed: {exc}"
            self._post_ui(lambda msg=msg: self.lbl_mhc2_status.config(text=msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _mhc2_icc_params(self) -> dict:
        return {
            "kelvin": float(self.var_kelvin.get()),
            "desaturation": float(self.var_desat.get()) / 100.0,
            "black_floor": float(self.var_floor.get()) / 100.0,
            "white_ceiling": float(self.var_ceiling.get()) / 100.0,
            "contrast": float(self.var_contrast.get()),
        }

    def _apply_mhc2_profile_async(self):
        preset_name = self.var_preset.get() or "custom"
        icc_params = self._mhc2_icc_params()
        if hasattr(self, "lbl_mhc2_status"):
            self.lbl_mhc2_status.config(text=f"Generating & associating MHC2 profile for '{preset_name}'...")

        def _worker():
            try:
                rep = mhc2.install_and_associate(preset_name=preset_name, **icc_params)
                if rep.get("ok"):
                    msg = f"Associated MHC2 profile '{rep.get('profile')}' on {rep.get('target')}: {rep.get('path')}"
                else:
                    msg = f"MHC2 association notice: {rep.get('error', 'unknown')} ({rep.get('path', '')})"
            except Exception as exc:
                msg = f"MHC2 install failed: {exc}"
            self._post_ui(lambda msg=msg: self.lbl_mhc2_status.config(text=msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _export_mhc2_profile(self):
        preset_name = self.var_preset.get() or "custom"
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export PaperScreen MHC2 ICC Profile",
            defaultextension=".icm",
            initialfile=f"paperscreen_{preset_name}.icm",
            filetypes=[("ICC Color Profile", "*.icm *.icc"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            out = mhc2.export_profile(path, preset_name=preset_name, **self._mhc2_icc_params())
            self.lbl_mhc2_status.config(text=f"Exported MHC2 ICC v4.3 profile -> {out}")
        except Exception as exc:
            self.lbl_mhc2_status.config(text=f"Export failed: {exc}")

    def _reset_mhc2_profiles_async(self):
        if hasattr(self, "lbl_mhc2_status"):
            self.lbl_mhc2_status.config(text="Resetting PaperScreen MHC2 display profile associations...")

        def _worker():
            try:
                rep = mhc2.reset_profiles()
                removed = len(rep.get("removed", []))
                failed = rep.get("failed", [])
                if failed:
                    msg = f"Removed {removed} MHC2 profile(s) ({len(failed)} failure(s))."
                elif removed:
                    msg = f"Removed {removed} MHC2 display profile association(s)."
                else:
                    msg = "No PaperScreen MHC2 profiles recorded in journal."
            except Exception as exc:
                msg = f"MHC2 reset failed: {exc}"
            self._post_ui(lambda msg=msg: self.lbl_mhc2_status.config(text=msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _run_diagnostics_async(self):
        if hasattr(self, "lbl_diag_summary"):
            self.lbl_diag_summary.config(text="Collecting Windows display diagnostics...")
        fallback_preset = self.var_preset.get()
        view_dist = float(self.var_view_dist.get() if hasattr(self, "var_view_dist") else 60)
        diag_in = float(self.var_diag_in.get() if hasattr(self, "var_diag_in") else 24.0)
        cfg_snap = dict(self.cfg)

        def _worker():
            lines = []
            try:
                running = spawn.is_daemon_running()
                j = signals.load()
                disp = os_display.probe()
                lines.append(
                    f"Daemon Running: {running} | Active: {j.get('active', False)} | "
                    f"Preset: {j.get('preset', fallback_preset)} | Compositor: {disp.get('backend')}"
                )
                if sys.platform == "win32":
                    nl = winlib.is_windows_night_light_active()
                    lines.append(f"Windows Night Light Active: {nl}")
                    targets = winlib.get_advanced_color_info()
                    for t in targets:
                        nits = t.get("sdr_white_level_nits")
                        nits_s = f"{nits} nits" if nits is not None else "n/a"
                        lines.append(
                            f"Display {t.get('name', 'Panel')}: {t.get('active_color_mode', 'SDR')} "
                            f"({t.get('bits_per_channel', 8)}-bit, SDR_White={nits_s})"
                        )
                st = ambient.status()
                lines.append(f"Ambient Light Sensor: {st.get('lux')} lx" if st.get("available") else "Ambient Light Sensor: not present")
                sp = shader_engine.probe_gpu_shader_pipeline()
                lines.append(
                    f"DirectX {sp.get('feature_level')} HLSL Shader: READY (PS={sp.get('ps_dxbc_bytes')}B)"
                    if sp.get("supported")
                    else f"GPU HLSL Shader: {sp.get('error', 'Windows DirectX 11 only')}"
                )
                pg2 = pattern_glare.measure_desktop_2d_stress(
                    viewing_distance_cm=view_dist,
                    screen_diagonal_in=diag_in,
                )
                if pg2:
                    lines.append(
                        f"2D Stress Tensor (1/f): cone={pg2['cone_residual_energy']} ({pg2['risk_level']}, "
                        f"angle={pg2['dominant_angle_deg']} deg, OFF={pg2['bright_off_fraction']})"
                    )
                cs = circadian.circadian_state(cfg=cfg_snap, ode_state=j.get("ode_state"))
                if cs.get("model") == "dynamical" and isinstance(cs.get("ode"), dict):
                    ode_d = cs["ode"]
                    lines.append(
                        f"Circadian ODE (FJK99+Komal+RME): DLMO={ode_d.get('dlmo_hour')}h | "
                        f"|M>={ode_d.get('melanopsin_M')} | S={ode_d.get('homeostatic_pressure_pct')}%"
                    )
                else:
                    lines.append(f"Circadian Model: {cs.get('model')} | SolarElev={cs.get('solar_elevation_deg')} deg ({cs.get('solar_phase')})")
                oc = ocular.status()
                tlm = backlight.assess_tlm_risk(
                    str(cfg_snap.get("panel_dimming_type", "unknown")),
                    int(cfg_snap.get("backlight_day", 60)),
                    int(cfg_snap.get("monitor_pwm_safe_floor", 20)),
                )
                lines.append(
                    f"Ocular Telemetry: Cameras={oc.get('camera_count')} | OpenCV={oc.get('cv2_backend_available')} | "
                    f"TLM={tlm['tlm_risk']} (SafeFloor={tlm['recommended_pwm_floor']}%)"
                )
            except Exception as exc:
                lines.append(f"Diagnostics error: {exc}")
            summary = "\n".join(lines)
            self._post_ui(lambda summary=summary: self.lbl_diag_summary.config(text=summary))

        threading.Thread(target=_worker, daemon=True).start()

    def _run_repair_async(self):
        if hasattr(self, "lbl_diag_summary"):
            self.lbl_diag_summary.config(text="Repairing Magnification matrix, DDC backlight, VCP RGB gains, and ClearType...")

        def _worker():
            buf = io.StringIO()
            try:
                from . import cli
                with contextlib.redirect_stdout(buf):
                    cli.doctor(repair=True)
                out = buf.getvalue().strip() or "Repair completed."
            except Exception as exc:
                out = f"Repair failed: {exc}"
            self._post_ui(lambda out=out: (self.lbl_diag_summary.config(text=out), self._refresh_status_header()))

        threading.Thread(target=_worker, daemon=True).start()

    # ---------------- Save / Reset ----------------

    def _save_and_apply(self):
        cfg = dict(self.cfg)
        preset_name = self.var_preset.get()
        if getattr(self, "var_invert", None) and self.var_invert.get():
            preset_name = "inverted_paper"
            self.var_preset.set("inverted_paper")
        cfg["preset"] = preset_name
        cfg["color_science"] = self.var_color_science.get() if getattr(self, "var_color_science", None) else "classic"
        cfg["kelvin"] = int(self.var_kelvin.get())
        cfg["desaturation"] = round(float(self.var_desat.get()) / 100.0, 4)
        cfg["black_floor"] = round(float(self.var_floor.get()) / 100.0, 4)
        cfg["white_ceiling"] = round(float(self.var_ceiling.get()) / 100.0, 4)
        cfg["contrast"] = round(float(self.var_contrast.get()), 2)

        cfg["backlight_day"] = int(self.var_bri_day.get())
        cfg["backlight_night"] = int(self.var_bri_night.get())
        cfg["night_start_hour"] = int(self.var_start_hour.get())
        cfg["night_end_hour"] = int(self.var_end_hour.get())

        cfg["solar_circadian"] = bool(self.var_solar_circadian.get())
        cfg["circadian_continuous"] = bool(self.var_circadian_continuous.get())
        cfg["bedtime_hour"] = int(self.var_bedtime.get())
        cfg["melanopic_guard"] = bool(self.var_mel_guard.get())
        cfg["night_dim_matrix"] = bool(self.var_night_dim.get())
        cfg["hardware_rgb_gain"] = bool(self.var_hw_rgb_gain.get())
        cfg["content_adaptive_dimming"] = bool(self.var_apl_guard.get())
        cfg["pattern_glare_guard"] = bool(self.var_pattern_glare.get())
        cfg["lca_blue_defocus"] = bool(self.var_lca_defocus.get())
        cfg["smart_document_dark"] = bool(self.var_smart_dark.get())
        cfg["shader_compositor"] = bool(self.var_shader_compositor.get())
        cfg["circadian_model"] = str(self.var_circadian_model.get())
        cfg["ambient_auto_brightness"] = bool(self.var_ambient_auto.get())
        cfg["ocular_telemetry"] = bool(self.var_ocular_telemetry.get())
        cfg["ocular_proximity_alert_cm"] = int(self.var_ocular_prox.get())
        cfg["observer_age"] = int(self.var_observer_age.get())
        cfg["monitor_pwm_safe_floor"] = int(self.var_pwm_floor.get())
        cfg["panel_dimming_type"] = str(self.var_panel_dimming.get())
        cfg["vcd_diopters"] = round(float(self.var_vcd_diopters.get()), 2)
        cfg["vcd_cylinder"] = round(float(self.var_vcd_cylinder.get()), 2)
        cfg["vcd_axis_deg"] = int(self.var_vcd_axis.get())
        cfg["on_pathway_boost"] = bool(self.var_on_boost.get())
        cfg["monitor_offsets"] = self._current_offsets_dict()
        cfg["viewing_distance_cm"] = int(self.var_view_dist.get())
        cfg["screen_diagonal_in"] = float(self.var_diag_in.get())
        raw_lat = self.var_lat.get().strip()
        raw_lon = self.var_lon.get().strip()
        try:
            cfg["latitude"] = float(raw_lat) if raw_lat else None
        except ValueError:
            cfg["latitude"] = None
        try:
            cfg["longitude"] = float(raw_lon) if raw_lon else None
        except ValueError:
            cfg["longitude"] = None

        cfg["breaks_enabled"] = bool(self.var_breaks.get())
        cfg["break_interval_minutes"] = int(self.var_break_interval.get())
        cfg["break_duration_seconds"] = int(self.var_break_duration.get())
        cfg["break_blink_prompts"] = bool(self.var_break_blink.get())

        cfg["grayscale_smoothing"] = bool(self.var_smoothing.get())
        cfg["hotkey_toggle"] = bool(self.var_hotkey.get())
        cfg["auto_pause_fullscreen"] = bool(self.var_auto_pause.get())

        raw_ex = self.var_excluded.get()
        cfg["excluded_apps"] = [x.strip().lower() for x in raw_ex.split(",") if x.strip()]
        ap_dict = {}
        for pair in self.var_app_presets.get().split(","):
            if "=" in pair:
                ak, pv = pair.split("=", 1)
                ak = ak.strip().lower()
                pv = pv.strip().lower()
                if ak and pv:
                    ap_dict[ak] = pv
        cfg["app_presets"] = ap_dict

        config.save(cfg)
        self.cfg = cfg

        if cfg["grayscale_smoothing"]:
            cleartype.enable_grayscale_smoothing()
        else:
            cleartype.restore_previous()

        if cfg["preset"] == "auto" and cfg["circadian_continuous"]:
            target_bri = circadian.circadian_state(cfg=cfg)["target_backlight"]
        else:
            target_bri = cfg["backlight_night"] if config.is_night() else cfg["backlight_day"]
        hw_bri, _ = backlight.resolve_pwm_safe_split(target_bri, cfg.get("monitor_pwm_safe_floor", 20))
        try:
            backlight.set_brightness(hw_bri, offsets=cfg.get("monitor_offsets"))
        except Exception:
            pass

        if spawn.is_daemon_running():
            signals.update(preset=cfg["preset"], preview_matrix=None, active=True)
            if sys.platform == "win32" and not winlib.post_tray_command(tray.CMD_TURN_ON):
                paper_engine.apply(preset=cfg["preset"], set_backlight=True)
        else:
            if sys.platform == "win32":
                try:
                    winlib.mag_uninitialize()
                except Exception:
                    pass
            paper_engine.apply(preset=cfg["preset"], set_backlight=True)

        self._highlight_preset_card()
        self._refresh_status_header()
        messagebox.showinfo("PaperScreen", "Configuration saved and applied to your screen!", parent=self.root)

    def _reset_defaults(self):
        if messagebox.askyesno("PaperScreen", "Reset all settings to default factory values?", parent=self.root):
            config.save(dict(config.DEFAULTS))
            self.cfg = config.load()
            logger.info("Settings GUI: Reset configuration to defaults")
            self._user_adjusting = False
            self._sync_vars_from_cfg()
            self._update_all_slider_labels()
            self._user_adjusting = True
            self._refresh_preset_chips()
            self._update_ergonomics_card()
            self._draw_circadian_curve()
            self._refresh_status_header()
            self._schedule_live_preview()


def open_settings_gui() -> int:
    """Launch the Tkinter GUI dialog."""
    logger.enable_console_logging(level="DEBUG")
    logger.info("Initializing PaperScreen Studio GUI...")
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception as exc:
        logger.debug(f"SetProcessDpiAwareness: {exc}", exc)

    try:
        root = tk.Tk()
    except Exception as exc:
        logger.error(f"Failed to initialize Tkinter window: {exc}", exc)
        return 1

    def _tk_error_handler(exc_type, exc_val, exc_tb):
        logger.error(f"Unhandled Tkinter callback exception: {exc_val}", exc_val)

    root.report_callback_exception = _tk_error_handler

    try:
        app = SettingsWindow(root)
        root.mainloop()
        return 0
    except Exception as exc:
        logger.error(f"Settings GUI fatal crash: {exc}", exc)
        return 1


__all__ = [
    "STUDIO_PRESET_CARDS",
    "SettingsWindow",
    "open_settings_gui",
]


if __name__ == "__main__":
    sys.exit(open_settings_gui())
