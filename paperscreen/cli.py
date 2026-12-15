"""Command-line interface: python -m paperscreen <command> [options]."""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import (
    __version__,
    ambient,
    backlight,
    breaks,
    circadian,
    cleartype,
    color_matrix,
    config,
    logger,
    mhc2,
    paper_engine,
    signals,
)


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


ALL_PRESETS = [
    "paper",
    "sepia",
    "warm_reading",
    "eink",
    "eink_warm",
    "amber_candle",
    "nightpaper",
    "inverted_paper",
    "custom",
    "auto",
]


def _detach_standalone_frozen_console() -> None:
    """Hide Explorer-spawned console window when PaperScreen.exe is double-clicked."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        u32 = ctypes.windll.user32
        hwnd = k32.GetConsoleWindow()
        if not hwnd:
            return
        pids = (ctypes.c_uint * 16)()
        count = k32.GetConsoleProcessList(pids, 16)
        # Double-clicking a --onefile EXE attaches only the bootloader + payload (<= 2).
        # Interactive terminals (PowerShell/cmd/Windows Terminal) have > 2 attached processes.
        if 0 < count <= 2:
            u32.ShowWindow(hwnd, 0)  # SW_HIDE
            k32.FreeConsole()
    except Exception:
        pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="paperscreen",
        description="Make your monitor behave like paper (Windows).",
    )
    parser.add_argument(
        "-V", "--version",
        action="version",
        version=f"PaperScreen {__version__}",
    )
    parser.add_argument(
        "-v", "--verbose", "--debug",
        action="store_true",
        help="enable verbose debug logging to console",
    )
    sub = parser.add_subparsers(dest="command", required=False)

    p_on = sub.add_parser("on", help="activate paper mode (runs daemon with system tray)")
    p_on.add_argument("--preset", choices=ALL_PRESETS, default=None)
    p_on.add_argument("--no-backlight", action="store_true", help="skip DDC/WMI backlight change")

    p_off = sub.add_parser("off", help="restore normal display")

    sub.add_parser("status", help="current engine + monitor state")
    p_mon = sub.add_parser("monitors", help="list monitors and DDC/WMI brightness")
    p_mon.add_argument("--vcp", action="store_true", help="include DDC/CI VCP contrast & RGB gain registers")

    p_br = sub.add_parser("break", help="run 20-20-20 break timer")
    p_br.add_argument("--interval", type=int, default=None, help="minutes between breaks")
    p_br.add_argument("--duration", type=int, default=None, help="break length seconds")
    p_br.add_argument("--detached", action="store_true", help="run in background (toast reminders)")
    p_br.add_argument("--once", action="store_true", help="emit one break reminder immediately and exit")
    p_br.add_argument("--console", action="store_true", help="console output instead of toasts")
    p_br.add_argument("--console-quiet", action="store_true", help=argparse.SUPPRESS)

    p_doc = sub.add_parser("doctor", help="diagnose APIs, DDC, HDR, matrix round-trip, restore")
    p_doc.add_argument("--repair", action="store_true", help="repair display state, restore unrestored backlight/smoothing, reset matrix to identity")

    p_matrix = sub.add_parser("matrix", help="preview a preset matrix and ergonomics telemetry")
    p_matrix.add_argument(
        "--preset",
        choices=["paper", "sepia", "warm_reading", "eink", "eink_warm", "amber_candle", "nightpaper", "inverted_paper", "custom", "off"],
        default="paper",
    )
    p_matrix.add_argument(
        "--science",
        choices=["classic", "bradford", "cam16_hk"],
        default=None,
        help="white-point adaptation model (classic, Bradford CAT, or CIECAM16 H-K)",
    )
    p_matrix.add_argument(
        "--age",
        type=int,
        default=None,
        help="observer age (5..100) for CIE 203 / Pokorny lens transmittance mEDI scaling",
    )
    p_matrix.add_argument("--pareto", action="store_true", help="solve 3-primary H-K melanopic Pareto minimum matrix")
    p_matrix.add_argument("--min-apca", type=float, default=70.0, help="minimum |APCA Lc| for Pareto optimizer (default 70)")
    p_matrix.add_argument("--target-j", type=float, default=76.0, help="minimum H-K lightness J_hk for Pareto optimizer (default 76)")

    sub.add_parser("circadian", help="show NOAA solar elevation, twilight phase, and circadian targets")
    sub.add_parser("ambient", help="read Windows Ambient Light Sensor (lux) and brightness recommendation")
    p_glare = sub.add_parser("glare", help="measure desktop Wilkins 1-4 cpd or 2D 1/f cone Pattern Glare")
    p_glare.add_argument("--2d", dest="two_d", action="store_true", help="measure 2D anisotropic 1/f residual & ON/OFF polarity")
    sub.add_parser("shader", help="compile & verify Windows DirectX 11 HLSL spatial filter pipeline")
    p_oc = sub.add_parser("ocular", help="contactless 11.7 mm iris distance, EAR blinks & 0.04-2 Hz hippus")
    p_oc.add_argument("--list-cameras", action="store_true", help="enumerate Windows UVC cameras and capture backend")
    p_oc.add_argument("--demo", action="store_true", help="run deterministic 60s iris + EAR demo and publish metrics")
    p_oc.add_argument("--hippus", action="store_true", help="run deterministic 0.04-2 Hz pupillary hippus + SNR gate demo")
    p_oc.add_argument("--record-ear", type=float, default=None, help="ingest live EAR observation into metrics journal")
    p_oc.add_argument("--record-iris-px", type=float, default=None, help="ingest horizontal iris width (px) into distance estimate")

    p_prof = sub.add_parser("profile", help="Windows 11 GPU MHC2 ICC profile engine (per-monitor / HDR-ready)")
    p_prof.add_argument("--preset", choices=["paper", "sepia", "warm_reading", "eink", "eink_warm", "amber_candle", "nightpaper"], default="paper")
    p_prof.add_argument("--export", metavar="PATH", default=None, help="export ICC v4+MHC2 .icm file")
    p_prof.add_argument("--apply", action="store_true", help="install and associate MHC2 ICC profile with display target")
    p_prof.add_argument("--reset", action="store_true", help="disassociate and uninstall PaperScreen MHC2 profiles")
    p_prof.add_argument("--list", action="store_true", help="list CCD display targets for profile association")
    p_prof.add_argument("--target", type=int, default=0, help="display target index (default 0)")
    p_prof.add_argument("--hdr", action="store_true", help="associate as Advanced Color / HDR profile")

    p_auto = sub.add_parser("autostart", help="start paper mode + break timer when you log in")
    p_auto.add_argument("--enable", action="store_true")
    p_auto.add_argument("--disable", action="store_true")

    p_cfg = sub.add_parser("config")
    p_cfg.add_argument("--show", action="store_true", help="show current validated configuration JSON")
    p_cfg.add_argument("--get", default=None, metavar="KEY", help="get a single configuration value")
    p_cfg.add_argument(
        "--set", action="extend", nargs="+", default=None, metavar="KEY=VALUE",
        help="set one or more config keys, then show config",
    )
    p_cfg.add_argument("--gui", action="store_true", help="open visual preferences GUI")

    sub.add_parser("toggle", help="toggle paper mode on/off instantly")
    sub.add_parser("cycle", help="cycle through paper presets (or Ctrl+Alt+N)")
    sub.add_parser("next", help="cycle through paper presets (or Ctrl+Alt+N)")
    sub.add_parser("settings", help="open visual preferences & calibration GUI")

    p_log = sub.add_parser("log", help="view recent PaperScreen logs")
    p_log.add_argument("-n", "--lines", type=int, default=30, help="number of lines to show")
    p_log.add_argument("--clear", action="store_true", help="clear the log file")

    sub.add_parser("daemon", help=argparse.SUPPRESS)

    args = parser.parse_args(argv)

    if getattr(args, "verbose", False) or os.environ.get("PAPERSCREEN_DEBUG") in ("1", "true", "True"):
        logger.enable_console_logging(level="DEBUG")
    elif args.command == "settings":
        logger.enable_console_logging(level="DEBUG")

    if args.command is None:
        if argv is None and len(sys.argv) <= 1:
            _detach_standalone_frozen_console()
        logger.enable_console_logging(level="DEBUG")
        try:
            from . import settings_gui
            return settings_gui.open_settings_gui()
        except Exception as exc:
            logger.debug(f"Studio GUI launch skipped ({exc}); printing CLI help")
            parser.print_help()
            return 0

    if args.command == "daemon":
        from . import daemon
        return daemon.daemon_main()

    if args.command in ("cycle", "next"):
        from . import daemon, tray, winlib
        st = paper_engine.status()
        if st.get("engine_active"):
            cur = st.get("preset") or "paper"
            try:
                idx = daemon.CYCLE_PRESETS.index(cur)
                next_preset = daemon.CYCLE_PRESETS[(idx + 1) % len(daemon.CYCLE_PRESETS)]
            except ValueError:
                next_preset = daemon.CYCLE_PRESETS[0]
            signals.update(active=True, preset=next_preset)
            winlib.post_tray_command(tray.CMD_HEADER)
            print(f"PaperScreen cycled to {next_preset.title()}.")
        else:
            report = paper_engine.apply()
            print(f"PaperScreen turned ON (preset: {report.get('preset')}).")
        return 0

    if args.command == "toggle":
        st = paper_engine.status()
        if st.get("engine_active"):
            report = paper_engine.release()
            print("PaperScreen turned OFF.")
        else:
            report = paper_engine.apply()
            print(f"PaperScreen turned ON (preset: {report.get('preset')}).")
        return 0

    if args.command == "settings":
        from . import settings_gui
        return settings_gui.open_settings_gui()

    if args.command == "on":
        report = paper_engine.apply(preset=args.preset, set_backlight=not args.no_backlight)
        _print(report)
        return 1 if report.get("status") == "failed" else 0

    if args.command == "off":
        _print(paper_engine.release())
        return 0

    if args.command == "status":
        _print(paper_engine.status())
        return 0

    if args.command == "monitors":
        _print(backlight.list_monitors(include_vcp=getattr(args, "vcp", False)))
        return 0

    if args.command == "config":
        if getattr(args, "gui", False):
            from . import settings_gui
            return settings_gui.open_settings_gui()
        if args.set:
            cfg = config.load()
            for pair in args.set:
                if "=" not in pair:
                    print(f"bad --set syntax: {pair!r} (expected KEY=VALUE)", file=sys.stderr)
                    return 2
                k, v = pair.split("=", 1)
                if k not in config.DEFAULTS:
                    print(f"unknown key {k!r}; valid: {sorted(config.DEFAULTS)}", file=sys.stderr)
                    return 2
                try:
                    cfg[k] = json.loads(v)
                except ValueError:
                    cfg[k] = v
                if isinstance(cfg[k], str) and cfg[k].lower() in ("true", "false"):
                    cfg[k] = cfg[k].lower() == "true"
            config.save(cfg)
        if getattr(args, "get", None):
            k = args.get
            if k not in config.DEFAULTS:
                print(f"unknown key {k!r}; valid: {sorted(config.DEFAULTS)}", file=sys.stderr)
                return 2
            _print({k: config.load().get(k)})
            return 0
        _print(config.load())
        return 0

    if args.command == "break":
        cfg = config.load()
        interval = args.interval or cfg["break_interval_minutes"]
        duration = args.duration or cfg["break_duration_seconds"]
        if getattr(args, "once", False):
            console_mode = args.console and not getattr(args, "console_quiet", False)
            breaks._notify(0, console_mode, blink_prompts=bool(cfg.get("break_blink_prompts", True)))
            breaks.record_event("prompted")
            return 0
        if args.detached:
            rc = breaks.run_detached(interval, duration)
            print(
                "Break timer started in background (toast reminders)."
                if rc == 0
                else "Failed to start background timer.",
                file=sys.stderr if rc else sys.stdout,
            )
            return rc
        console_mode = args.console and not getattr(args, "console_quiet", False)
        return breaks.run(interval, duration, console=console_mode)

    if args.command == "autostart":
        return autostart(args.enable, args.disable)

    if args.command == "doctor":
        return doctor(repair=getattr(args, "repair", False))

    if args.command == "circadian":
        _print(circadian.circadian_state())
        return 0

    if args.command == "ambient":
        _print(ambient.status())
        return 0

    if args.command == "glare":
        from . import pattern_glare
        cfg_now = config.load()
        if getattr(args, "two_d", False):
            res = pattern_glare.measure_desktop_2d_stress(
                viewing_distance_cm=float(cfg_now.get("viewing_distance_cm", 60)),
                screen_diagonal_in=float(cfg_now.get("screen_diagonal_in", 24.0)),
            )
        else:
            res = pattern_glare.measure_desktop_pattern_glare(
                viewing_distance_cm=float(cfg_now.get("viewing_distance_cm", 60)),
                screen_diagonal_in=float(cfg_now.get("screen_diagonal_in", 24.0)),
            )
        _print(res or {"error": "desktop scanline capture unavailable"})
        return 0 if res else 1

    if args.command == "shader":
        from . import shader_engine
        cfg_now = config.load()
        m = color_matrix.preset(cfg_now.get("preset", "paper"), color_science=cfg_now.get("color_science", "classic"))
        res = {
            "gpu": shader_engine.probe_gpu_shader_pipeline(),
            "params": shader_engine.build_shader_params(
                m,
                viewing_distance_cm=float(cfg_now.get("viewing_distance_cm", 60)),
                screen_diagonal_in=float(cfg_now.get("screen_diagonal_in", 24.0)),
                lca_blue_defocus=bool(cfg_now.get("lca_blue_defocus", False)),
                pattern_glare_damp=0.15 if cfg_now.get("pattern_glare_guard", False) else 0.0,
                smart_document_dark=bool(cfg_now.get("smart_document_dark", False)),
                vcd_diopters=float(cfg_now.get("vcd_diopters", 0.0)),
                vcd_cylinder=float(cfg_now.get("vcd_cylinder", 0.0)),
                vcd_axis_deg=float(cfg_now.get("vcd_axis_deg", 90)),
                on_pathway_boost=bool(cfg_now.get("on_pathway_boost", False)),
            ),
        }
        _print(res)
        return 0 if res["gpu"].get("supported") else 1

    if args.command == "ocular":
        from . import ocular
        cfg_now = config.load()
        if args.list_cameras:
            _print({"cameras": ocular.list_cameras(), "cv2_backend_available": ocular.has_camera_backend()})
            return 0
        if getattr(args, "hippus", False):
            import math
            trace = [0.28 + 0.035 * math.sin(2.0 * math.pi * 0.18 * (i / 10.0)) for i in range(120)]
            _print(ocular.analyze_pupil_hippus(trace, sample_hz=10.0))
            return 0
        if args.demo:
            rep = ocular.simulate_demo_session(
                focal_length_px=float(cfg_now.get("ocular_focal_length_px", 600.0)),
                publish=True,
            )
            _print({"demo": rep, "status": ocular.status()})
            return 0
        if args.record_ear is not None:
            rep = ocular.record_ocular_sample(
                ear=float(args.record_ear),
                iris_width_px=args.record_iris_px,
                focal_length_px=float(cfg_now.get("ocular_focal_length_px", 600.0)),
                proximity_alert_cm=float(cfg_now.get("ocular_proximity_alert_cm", 40)),
                publish=True,
            )
            _print(rep)
            return 0
        _print(ocular.status())
        return 0

    if args.command == "profile":
        if args.list:
            _print(mhc2.enumerate_display_targets())
            return 0
        if args.reset:
            _print(mhc2.reset_profiles())
            return 0
        if args.export:
            out_p = mhc2.export_profile(args.export, preset_name=args.preset)
            _print({"exported": out_p, "preset": args.preset})
            return 0
        if args.apply:
            res = mhc2.install_and_associate(
                preset_name=args.preset,
                target_index=args.target,
                advanced_color=args.hdr,
            )
            _print(res)
            return 0 if res.get("ok") else 1
        _print(mhc2.enumerate_display_targets())
        return 0

    if args.command == "matrix":
        cfg_now = config.load()
        sci = args.science or cfg_now.get("color_science", "classic")
        bri = cfg_now.get("backlight_night") if config.is_night() else cfg_now.get("backlight_day")
        age = args.age if getattr(args, "age", None) is not None else int(cfg_now.get("observer_age", 32))
        if getattr(args, "pareto", False):
            res = color_matrix.optimize_melanopic_pareto(
                min_apca_lc=float(args.min_apca),
                target_j_hk=float(args.target_j),
                backlight_pct=float(bri or 40),
                viewing_distance_cm=float(cfg_now.get("viewing_distance_cm", 60)),
                screen_diagonal_in=float(cfg_now.get("screen_diagonal_in", 24.0)),
                observer_age=age,
                color_science="cam16_hk" if args.science is None else sci,
            )
            _print(
                {
                    "params": res["params"],
                    "apca_lc": res["apca_lc"],
                    "j_hk": res["j_hk"],
                    "melanopic_der": res["melanopic_der"],
                    "retinal_medi_lux": res["retinal_medi_lux"],
                    "brown_evening_compliant": res["brown_evening_compliant"],
                    "three_primary_bound_note": res["three_primary_bound_note"],
                }
            )
            return 0
        m = color_matrix.preset(args.preset, color_science=sci)
        erg = color_matrix.analyze_matrix(m)
        bri = cfg_now.get("backlight_night") if config.is_night() else cfg_now.get("backlight_day")
        age = args.age if getattr(args, "age", None) is not None else int(cfg_now.get("observer_age", 32))
        medi = color_matrix.estimate_ocular_medi(
            m,
            backlight_pct=float(bri or 60),
            viewing_distance_cm=float(cfg_now.get("viewing_distance_cm", 60)),
            screen_diagonal_in=float(cfg_now.get("screen_diagonal_in", 24.0)),
            observer_age=age,
        )
        print(f"preset {args.preset!r} (color_science={sci!r}):")
        for row in m:
            print("  " + " ".join(f"{v:6.3f}" for v in row))
        print(f"  black -> {erg['black_rgb']} ({erg['black_hex']})")
        print(f"  white -> {erg['white_rgb']} ({erg['white_hex']})")
        print(f"  gray  -> {erg['gray_rgb']}")
        print(
            f"  ergonomics -> APCA Lc={erg['apca_lc']} ({erg['comfort_grade']}), "
            f"WCAG2={erg['wcag2_ratio']}:1, "
            f"CIE S 026 mDER={erg['melanopic_der']} "
            f"(melanopic reduction={erg['melanopic_reduction_pct']}%)"
        )
        print(
            f"  ocular mEDI -> corneal={medi['ocular_medi_lux']} lx, retinal(age={age})={medi['retinal_medi_lux']} lx "
            f"at {cfg_now.get('viewing_distance_cm', 60)} cm "
            f"(Brown 2022 <=10 lux evening target: {'PASS' if medi['brown_evening_compliant'] else 'EXCEEDS'})"
        )
        return 0

    if args.command == "log":
        path = logger.log_path()
        if getattr(args, "clear", False):
            try:
                if os.path.isfile(path):
                    with open(path, "w", encoding="utf-8") as _:
                        pass
                print(f"Cleared log file: {path}")
                return 0
            except OSError as exc:
                print(f"Failed to clear log: {exc}", file=sys.stderr)
                return 1
        if not os.path.isfile(path):
            print(f"No log file found at {path}")
            return 0
        try:
            with open(path, "r", encoding="utf-8") as f:
                lines = f.readlines()
            for line in lines[-args.lines:]:
                sys.stdout.write(line)
            return 0
        except OSError as exc:
            print(f"Failed to read log: {exc}", file=sys.stderr)
            return 1

    return 1


def autostart(enable: bool, disable: bool) -> int:
    """Manage HKCU Run entry: starts daemon + break timer at login."""
    if enable == disable:
        print("Specify exactly one of --enable / --disable", file=sys.stderr)
        return 2
    if sys.platform != "win32":
        print(
            "autostart registry integration is Windows-only; on Linux/macOS add `paperscreen break --console` or ICC load to your user session.",
            file=sys.stderr,
        )
        return 1
    import winreg

    RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
    VALUE_NAME = "PaperScreen"
    if disable:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, VALUE_NAME)
            print("Autostart disabled.")
            return 0
        except FileNotFoundError:
            print("Autostart was not enabled.")
            return 0
        except OSError as exc:
            print(f"Failed: {exc}", file=sys.stderr)
            return 1

    # enable
    if getattr(sys, "frozen", False):
        cmd = f'"{sys.executable}" on'
    else:
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        exe = pythonw if os.path.isfile(pythonw) else sys.executable
        cmd = f'"{exe}" -m paperscreen.autostart_helper'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, VALUE_NAME, 0, winreg.REG_SZ, cmd)
        print(f"Autostart enabled (runs at login: {cmd})")
        return 0
    except OSError as exc:
        print(f"Failed: {exc}", file=sys.stderr)
        return 1


def doctor(repair: bool = False) -> int:
    """Live diagnostics or state repair with guaranteed restore."""
    from . import winlib

    if sys.platform != "win32":
        from . import os_display
        if repair:
            print(f"== PaperScreen doctor --repair ({sys.platform}) ==")
            rep_d = os_display.restore()
            print(f"[ok] Restored neutral display color state ({rep_d.get('backend')})")
            signals.update(active=False, pid=None, status="repaired")
            return 0
        print(f"== PaperScreen doctor ({sys.platform}) ==")
        disp = os_display.probe()
        print(
            f"[{'ok' if disp.get('live_transform_supported') else 'info'}] Live OS display transform backend: "
            f"{disp.get('backend')} (supported={disp.get('live_transform_supported')})"
        )
        try:
            icc = mhc2.build_paper_icc(preset_name=config.load().get("preset", "paper"))
            print(f"[ok] Pure-Python color/ICC v4 engine ready ({len(icc)} B profile generated)")
        except Exception as exc:
            print(f"[FAIL] ICC engine: {exc}")
            return 1
        try:
            cs = circadian.circadian_state()
            print(f"[ok] Circadian math ready ({cs.get('target_kelvin')} K, {cs.get('solar_phase')})")
        except Exception as exc:
            print(f"[warn] Circadian check: {exc}")
        try:
            mons = backlight.list_monitors()
            print(f"[info] Displays/backlight interfaces detected: {len(mons)}")
        except Exception:
            pass
        print("== done ==")
        return 0

    if repair:
        print("== PaperScreen doctor (--repair) ==")
        # 1) Reset Magnification matrix to identity
        try:
            winlib.mag_initialize()
            winlib.mag_set_color_effect(color_matrix.identity())
            print("[ok] Reset Magnification color matrix to neutral identity")
        except Exception as exc:
            print(f"[warn] Magnification matrix reset: {exc}")

        # 2) Repair backlight from persistent journal
        try:
            rep = backlight.repair()
            if rep.get("restored"):
                for r in rep["restored"]:
                    print(f"[ok] Restored monitor {r['name']} to {r['to']}% via {r.get('method', 'ddc').upper()}")
            if rep.get("failed"):
                for f in rep["failed"]:
                    print(f"[warn] Failed to restore monitor {f['name']}: {f.get('reason')}")
            if not rep.get("restored") and not rep.get("failed"):
                print("[ok] No pending or unrestored backlight records in journal")
        except Exception as exc:
            print(f"[warn] Backlight repair: {exc}")

        # 3) Restore ClearType font smoothing
        try:
            ct_rep = cleartype.restore_previous()
            if ct_rep.get("changed"):
                print(f"[ok] Restored font smoothing to saved type {ct_rep.get('restored')}")
            else:
                print("[ok] Font smoothing already standard or no pending restore")
        except Exception as exc:
            print(f"[warn] Font smoothing restore: {exc}")

        # 3b) Reset any installed MHC2 ICC profiles
        try:
            prof_rep = mhc2.reset_profiles()
            if prof_rep.get("removed"):
                print(f"[ok] Removed PaperScreen MHC2 profiles: {prof_rep['removed']}")
        except Exception as exc:
            print(f"[warn] MHC2 profile reset: {exc}")

        # 4) Normalize journal state
        signals.update(active=False, pid=None, status="repaired")
        print("[ok] Persistent state journal normalized (active=False)")
        print("== Repair complete ==")
        return 0

    print("== PaperScreen doctor ==")
    ok = True

    # 1) Magnification API
    try:
        winlib.mag_initialize()
        print("[ok] Magnification API initialized")
    except Exception as exc:
        print(f"[FAIL] Magnification API: {exc}")
        return 1

    # 2) matrix round-trip
    try:
        paper = color_matrix.preset("paper")
        winlib.mag_set_color_effect(paper)
        after = winlib.mag_get_color_effect()
        match = all(abs(after[r][c] - paper[r][c]) < 1e-6 for r in range(5) for c in range(5))
        print(f"[{'ok' if match else 'FAIL'}] matrix set/get round-trip")
        ok = ok and match
        winlib.mag_set_color_effect(color_matrix.identity())
        ident = winlib.mag_get_color_effect()
        ident_ok = all(abs(ident[r][c] - (1.0 if r == c else 0.0)) < 1e-6 for r in range(5) for c in range(5))
        print(f"[{'ok' if ident_ok else 'WARN'}] identity restored")
    except Exception as exc:
        print(f"[FAIL] matrix round-trip: {exc}")
        ok = False

    # 3) DDC / WMI monitors
    try:
        mons = backlight.list_monitors()
        if mons:
            for m in mons:
                state = f"brightness={m['brightness']}% via {m.get('method', 'unknown').upper()}" if m.get("brightness") is not None else "no brightness control"
                status_tag = "ok" if m.get("brightness") is not None else "warn"
                print(f"[{status_tag}] monitor {m['name']!r} ({m['id']}): {state}")
        else:
            print("[warn] no physical monitors or WMI panels found (backlight sync unavailable)")
    except Exception as exc:
        print(f"[warn] Backlight hardware enumeration: {exc}")

    # 4) HDR / Windows 11 ACM / Advanced Color
    try:
        hdr_info = winlib.get_advanced_color_info()
        if hdr_info:
            for h in hdr_info:
                mode = h.get("active_color_mode", "HDR" if h.get("hdr_enabled") else "SDR")
                nits = h.get("sdr_white_level_nits")
                nits_str = f", SDR white={nits} nits" if nits is not None else ""
                if h.get("hdr_enabled"):
                    print(
                        f"[warn] monitor {h['name']!r}: {mode} active ({h['bits_per_channel']}-bit{nits_str}) "
                        "- GPU HDR tone-mapping may alter 8-bit Magnification matrices"
                    )
                elif h.get("acm_enabled"):
                    print(
                        f"[info] monitor {h['name']!r}: Windows 11 ACM/WCG active ({h['bits_per_channel']}-bit{nits_str}) "
                        "- DWM wide-gamut clamping engaged"
                    )
                else:
                    print(f"[ok] monitor {h['name']!r}: {mode} ({h['bits_per_channel']}-bit{nits_str}) optimal for matrix transformation")
        else:
            print("[info] advanced color query not supported or no paths found (defaulting to SDR)")
    except Exception as exc:
        print(f"[info] HDR query: {exc}")

    # 4b) Ambient Light Sensor (ALS)
    try:
        als = ambient.status()
        if als["available"]:
            print(
                f"[ok] ambient light sensor: {als['lux']} lux ({als['environment']}) "
                f"-> recommended brightness {als['recommended_brightness']}%"
            )
        else:
            print("[info] ambient light sensor: none detected (normal on external desktop monitors)")
    except Exception as exc:
        print(f"[info] ambient light sensor query: {exc}")

    # 4c) GPU DirectX 11 HLSL spatial shader probe
    try:
        from . import shader_engine
        sp = shader_engine.probe_gpu_shader_pipeline()
        if sp.get("supported"):
            print(f"[ok] DirectX {sp.get('feature_level')} HLSL shader compiler ready (PS={sp.get('ps_dxbc_bytes')} B DXBC)")
        else:
            print(f"[info] DirectX 11 shader probe: {sp.get('error', 'unavailable')}")
    except Exception as exc:
        print(f"[info] DirectX 11 shader probe: {exc}")

    # 4d) IEEE 1789 / CIE SVM panel dimming flicker profile
    try:
        cfg_now = config.load()
        tlm = backlight.assess_tlm_risk(
            panel_dimming_type=str(cfg_now.get("panel_dimming_type", "unknown")),
            brightness_pct=int(cfg_now.get("backlight_day", 60)),
            pwm_floor=int(cfg_now.get("monitor_pwm_safe_floor", 20)),
        )
        print(
            f"[info] Panel TLM risk ({tlm['panel_dimming_profile']} @ {cfg_now.get('backlight_day', 60)}%): "
            f"{tlm['tlm_risk']} (recommended PWM floor {tlm['recommended_pwm_floor']}%)"
        )
    except Exception as exc:
        print(f"[info] Panel TLM check: {exc}")

    # 5) font smoothing
    try:
        st = cleartype.status()
        print(f"[ok] font smoothing: {st.get('mode')}")
    except Exception as exc:
        print(f"[warn] font smoothing query: {exc}")

    # 6) toasts
    from . import toasts
    if toasts.show("PaperScreen doctor", "Toast test — if you can read this, break reminders will work."):
        print("[ok] toast notifications")
    else:
        print("[warn] toasts unavailable (break reminders fall back to console)")

    # 7) conflicts
    conflicts = []
    try:
        import subprocess
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq flux.exe"], capture_output=True, text=True).stdout
        if "flux.exe" in out:
            conflicts.append("f.lux (flux.exe) is running — stacked color transforms!")
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq LightBulb.exe"], capture_output=True, text=True).stdout
        if "LightBulb.exe" in out:
            conflicts.append("LightBulb is running — stacked color transforms!")
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\ColorFiltering") as k:
                active_filter, _ = winreg.QueryValueEx(k, "Active")
                if active_filter:
                    conflicts.append("Windows Color Filter is active — Magnification API conflict!")
        except OSError:
            pass
        if winlib.is_windows_night_light_active():
            conflicts.append("Windows Night Light is active — stacked gamma warmth transform!")
    except Exception:
        pass
    if conflicts:
        for c in conflicts:
            print(f"[warn] conflict: {c}")
    else:
        print("[ok] no known gamma-tool or Magnification conflicts active")

    # 8) autostart status
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
            winreg.QueryValueEx(k, "PaperScreen")
        print("[ok] autostart is enabled")
    except FileNotFoundError:
        print("[info] autostart not configured (optional: paperscreen autostart --enable)")

    # 9) log file
    print(f"[info] log file: {logger.log_path()}")

    print("== done ==")
    return 0 if ok else 1


__all__ = [
    "main",
    "autostart",
    "doctor",
]


if __name__ == "__main__":
    sys.exit(main())
