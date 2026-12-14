"""State-of-the-art feature test suite for PaperScreen.

Covers:
- CIE 1931 Planckian/Daylight locus & Bradford Chromatic Adaptation Transform
- APCA (W3C WCAG 3.0 0.0.98G-4g) perceptual contrast & halation grading
- CIE S 026:2018 sRGB Melanopic Daylight Efficacy Ratio (mDER) & stimulus reduction
- Continuous solar-elevation Smootherstep circadian curves
- Windows 11 24H2 CCD Advanced Color (ACM / HDR / SDR white-level nits) diagnostics
- Windows Ambient Light Sensor (ALS) lux curve & classification
- Smart presentation-aware BreakScheduler with blink cues & adherence tracking
- CLI subcommands (`circadian`, `ambient`, `matrix --science bradford`)
"""

from __future__ import annotations

import ctypes
import datetime
import io
import json
import math
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from paperscreen import (
    ambient,
    backlight,
    breaks,
    circadian,
    cli,
    color_matrix,
    config,
    daemon,
    mhc2,
    ocular,
    pattern_glare,
    shader_engine,
    signals,
    tray,
    winlib,
)


class ColorimetryAndBradfordTests(unittest.TestCase):
    def test_cct_to_xy_d65_accuracy(self):
        x, y = color_matrix.cct_to_xy(6504.0, use_daylight_locus=True)
        self.assertAlmostEqual(x, 0.3127, places=3)
        self.assertAlmostEqual(y, 0.3290, places=3)

    def test_bradford_srgb_identity_at_6500k(self):
        m3 = color_matrix.bradford_srgb_matrix(6500.0)
        self.assertEqual(m3, ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)))

    def test_bradford_eink_is_strictly_achromatic(self):
        m = color_matrix.bradford_paper_matrix(kelvin=6500.0, desaturation=1.0)
        self.assertTrue(color_matrix.is_achromatic(m))

    def test_bradford_paper_4400k_calibrated_gamma_and_optimal_reading(self):
        m = color_matrix.paper_matrix(**color_matrix.PRESET_VALUES["paper"], color_science="bradford")
        erg = color_matrix.analyze_matrix(m)
        # Gamma-calibrated Bradford must not over-darken blue into heavy orange
        self.assertGreater(erg["white_rgb"][2], 0.55)
        self.assertGreater(erg["white_rgb"][0], erg["white_rgb"][2])
        self.assertEqual(erg["comfort_grade"], "optimal_reading")
        self.assertGreaterEqual(erg["apca_lc"], 65.0)
        self.assertLessEqual(erg["apca_lc"], 95.0)

    def test_adaptive_paper_matrix_endpoints_and_monotonic_blue_reduction(self):
        m_day = color_matrix.adaptive_paper_matrix(0.0)
        m_mid = color_matrix.adaptive_paper_matrix(0.5)
        m_night = color_matrix.adaptive_paper_matrix(1.0)

        w_day = color_matrix.apply_matrix(m_day, (1.0, 1.0, 1.0))
        w_mid = color_matrix.apply_matrix(m_mid, (1.0, 1.0, 1.0))
        w_night = color_matrix.apply_matrix(m_night, (1.0, 1.0, 1.0))

        self.assertGreater(w_day[2], w_mid[2])
        self.assertGreater(w_mid[2], w_night[2])
        self.assertEqual(m_day, color_matrix.preset("paper"))
        self.assertEqual(m_night, color_matrix.preset("nightpaper"))


class ApcaAndMelanopicTests(unittest.TestCase):
    def test_apca_canonical_polarity_and_magnitude(self):
        bow = color_matrix.apca_contrast((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
        wob = color_matrix.apca_contrast((1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
        self.assertGreater(bow, 100.0)
        self.assertLess(wob, -100.0)

    def test_identity_flagged_as_halation_risk_while_paper_is_optimal(self):
        erg_id = color_matrix.analyze_matrix(color_matrix.identity())
        erg_paper = color_matrix.analyze_matrix(color_matrix.preset("paper"))
        self.assertEqual(erg_id["comfort_grade"], "halation_risk")
        self.assertEqual(erg_paper["comfort_grade"], "optimal_reading")
        self.assertEqual(erg_id["melanopic_der"], 1.0)
        self.assertEqual(erg_id["melanopic_reduction_pct"], 0.0)

    def test_melanopic_der_and_stimulus_reduction_warm_presets(self):
        erg_amber = color_matrix.analyze_matrix(color_matrix.preset("amber_candle"))
        self.assertLess(erg_amber["melanopic_der"], 0.35)
        self.assertGreater(erg_amber["melanopic_reduction_pct"], 85.0)

    def test_inverted_paper_has_negative_apca_polarity(self):
        erg_inv = color_matrix.analyze_matrix(color_matrix.preset("inverted_paper"))
        self.assertLess(erg_inv["apca_lc"], -45.0)


class ContinuousCircadianTests(unittest.TestCase):
    def test_solar_elevation_noon_vs_midnight(self):
        # Summer solstice in NYC
        noon = datetime.datetime(2026, 6, 21, 13, 0, 0)
        midnight = datetime.datetime(2026, 6, 21, 1, 0, 0)
        elev_noon = circadian.calculate_solar_elevation(40.71, -74.01, dt=noon, utc_offset_hours=-4.0)
        elev_night = circadian.calculate_solar_elevation(40.71, -74.01, dt=midnight, utc_offset_hours=-4.0)
        self.assertGreater(elev_noon, 60.0)
        self.assertLess(elev_night, -15.0)

    def test_continuous_solar_circadian_twilight_ramp(self):
        cfg = dict(config.DEFAULTS)
        cfg["solar_circadian"] = True
        cfg["circadian_continuous"] = True
        cfg["latitude"] = 40.71
        cfg["longitude"] = -74.01
        cfg["utc_offset_hours"] = -4.0

        # Afternoon -> evening twilight -> night
        t_day = datetime.datetime(2026, 6, 21, 15, 0, 0)
        t_twilight = datetime.datetime(2026, 6, 21, 20, 45, 0)
        t_night = datetime.datetime(2026, 6, 21, 23, 30, 0)

        s_day = circadian.circadian_state(now=t_day, cfg=cfg)
        s_twi = circadian.circadian_state(now=t_twilight, cfg=cfg)
        s_night = circadian.circadian_state(now=t_night, cfg=cfg)

        self.assertEqual(s_day["night_blend"], 0.0)
        self.assertGreater(s_twi["night_blend"], 0.0)
        self.assertLess(s_twi["night_blend"], 1.0)
        self.assertEqual(s_night["night_blend"], 1.0)
        self.assertGreater(s_day["target_backlight"], s_twi["target_backlight"])
        self.assertGreater(s_twi["target_backlight"], s_night["target_backlight"])

    def test_clock_continuous_twilight_ramp(self):
        cfg = dict(config.DEFAULTS)
        cfg["solar_circadian"] = False
        cfg["circadian_continuous"] = True
        cfg["night_start_hour"] = 19
        cfg["night_end_hour"] = 7

        s_before = circadian.circadian_state(now=datetime.datetime(2026, 1, 1, 18, 0, 0), cfg=cfg)
        s_mid = circadian.circadian_state(now=datetime.datetime(2026, 1, 1, 19, 0, 0), cfg=cfg)
        s_after = circadian.circadian_state(now=datetime.datetime(2026, 1, 1, 20, 0, 0), cfg=cfg)

        self.assertEqual(s_before["night_blend"], 0.0)
        self.assertAlmostEqual(s_mid["night_blend"], 0.5, places=3)
        self.assertEqual(s_after["night_blend"], 1.0)


class Windows11AdvancedColorTests(unittest.TestCase):
    def test_win11_24h2_acm_wcg_and_sdr_white_level(self):
        """Verify DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO_2 (WCG/ACM) and SDR_WHITE_LEVEL nits."""
        mock_u32 = MagicMock()
        mock_u32.GetDisplayConfigBufferSizes.side_effect = lambda flags, p_cnt, m_cnt: (
            setattr(p_cnt._obj, "value", 1) or setattr(m_cnt._obj, "value", 1) or 0
        )
        mock_u32.QueryDisplayConfig.return_value = 0

        def fake_get_device_info(ptr):
            hdr = ctypes.cast(ptr, ctypes.POINTER(winlib.DISPLAYCONFIG_DEVICE_INFO_HEADER)).contents
            if hdr.type == winlib.DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME:
                obj = ctypes.cast(ptr, ctypes.POINTER(winlib.DISPLAYCONFIG_TARGET_DEVICE_NAME)).contents
                obj.monitorFriendlyDeviceName = "Studio ProDisplay"
                return 0
            if hdr.type == winlib.DISPLAYCONFIG_DEVICE_INFO_GET_SDR_WHITE_LEVEL:
                obj = ctypes.cast(ptr, ctypes.POINTER(winlib.DISPLAYCONFIG_SDR_WHITE_LEVEL)).contents
                obj.SDRWhiteLevel = 2500  # 200.0 nits
                return 0
            if hdr.type == winlib.DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO_2:
                obj = ctypes.cast(ptr, ctypes.POINTER(winlib.DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO_2)).contents
                obj.value = 0xC0  # wideColorSupported + wideColorUserEnabled
                obj.bitsPerColorChannel = 10
                obj.activeColorMode = winlib.DISPLAYCONFIG_ADVANCED_COLOR_MODE_WCG
                return 0
            return 1

        mock_u32.DisplayConfigGetDeviceInfo.side_effect = fake_get_device_info

        with patch("paperscreen.winlib.IS_WINDOWS", True), \
             patch("paperscreen.winlib.user32", return_value=mock_u32):
            res = winlib.get_advanced_color_info()

        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["name"], "Studio ProDisplay")
        self.assertEqual(res[0]["active_color_mode"], "WCG/ACM")
        self.assertTrue(res[0]["acm_enabled"])
        self.assertFalse(res[0]["hdr_enabled"])
        self.assertEqual(res[0]["bits_per_channel"], 10)
        self.assertEqual(res[0]["sdr_white_level_nits"], 200.0)


class AmbientLightSensorTests(unittest.TestCase):
    def test_lux_to_brightness_monotonic_and_bounded(self):
        b_dark = ambient.recommended_brightness_from_lux(2.0)
        b_indoor = ambient.recommended_brightness_from_lux(150.0)
        b_day = ambient.recommended_brightness_from_lux(1000.0)
        self.assertLess(b_dark, b_indoor)
        self.assertLess(b_indoor, b_day)
        self.assertGreaterEqual(b_dark, 15)
        self.assertLessEqual(b_day, 95)

    def test_read_lux_parses_winrt_output_and_handles_missing_sensor(self):
        ambient._last_query_time = 0.0
        with patch("sys.platform", "win32"), \
             patch("subprocess.run", return_value=MagicMock(returncode=0, stdout="184.5\n")):
            self.assertEqual(ambient.read_lux(use_cache=False), 184.5)

        with patch("sys.platform", "win32"), \
             patch("subprocess.run", return_value=MagicMock(returncode=0, stdout="NONE\n")):
            self.assertIsNone(ambient.read_lux(use_cache=False))


class SmartBreakSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.patch_signals = patch.object(signals, "config_dir", return_value=self.tmpdir.name)
        self.patch_signals.start()
        signals.clear()

    def tearDown(self):
        self.patch_signals.stop()
        self.tmpdir.cleanup()

    def test_presentation_deferral_and_adherence_tracking(self):
        sched = breaks.BreakScheduler(start_mono=100.0)

        # Before 20 min elapsed -> None
        self.assertIsNone(sched.tick(now_mono=1200.0, idle_seconds=2.0, interval_minutes=20))

        # At 20 min elapsed, presentation active -> deferred cleanly
        ev_def = sched.tick(
            now_mono=1305.0, idle_seconds=2.0, interval_minutes=20, presentation_blocked=True
        )
        self.assertIsNone(ev_def)
        self.assertTrue(sched.deferred_for_presentation)

        # Once presentation ends -> prompt fires with blink cue
        ev = sched.tick(
            now_mono=1310.0,
            idle_seconds=2.0,
            interval_minutes=20,
            duration_seconds=20,
            presentation_blocked=False,
            blink_prompts=True,
        )
        self.assertIsNotNone(ev)
        self.assertEqual(ev["event"], "break_prompt")
        self.assertIn("blink", ev["message"].lower())

        # After 20s break window, user actually rested (idle=18s) -> taken=True
        ev_eval = sched.tick(
            now_mono=1332.0,
            idle_seconds=18.0,
            interval_minutes=20,
            duration_seconds=20,
        )
        self.assertIsNotNone(ev_eval)
        self.assertEqual(ev_eval["event"], "break_evaluated")
        self.assertTrue(ev_eval["taken"])
        self.assertEqual(ev_eval["stats"]["taken"], 1)

    def test_natural_rest_resets_work_timer_and_snooze_delays(self):
        sched = breaks.BreakScheduler(start_mono=0.0)
        # User stepped away for 60s at t=900 -> resets work timer
        sched.tick(now_mono=900.0, idle_seconds=60.0, interval_minutes=20)
        self.assertEqual(sched.last_reset_mono, 900.0)

        # Snooze 30 min from t=1000 -> no prompt at t=2200
        sched.snooze(minutes=30, now_mono=1000.0)
        self.assertIsNone(sched.tick(now_mono=2200.0, idle_seconds=1.0, interval_minutes=20))


class ConfigAndCliSotaTests(unittest.TestCase):
    def test_new_config_keys_round_trip(self):
        clean = config._validate({
            "color_science": "bradford",
            "circadian_continuous": "false",
            "ambient_auto_brightness": "true",
            "break_blink_prompts": "0",
        })
        self.assertEqual(clean["color_science"], "bradford")
        self.assertFalse(clean["circadian_continuous"])
        self.assertTrue(clean["ambient_auto_brightness"])
        self.assertFalse(clean["break_blink_prompts"])

        invalid = config._validate({"color_science": "unknown"})
        self.assertEqual(invalid["color_science"], "classic")

        ap_clean = config._validate({
            "app_presets": {"SumatraPDF.exe": "eink_warm", "bad.exe": "not_a_preset", "  Code.EXE ": "paper"}
        })
        self.assertEqual(ap_clean["app_presets"], {"sumatrapdf.exe": "eink_warm", "code.exe": "paper"})

    def test_windows_night_light_detection_mock(self):
        blob_on = bytearray(25)
        blob_on[18] = 0x15
        blob_off = bytearray(25)
        blob_off[18] = 0x13

        mock_key = MagicMock()
        mock_key.__enter__.return_value = mock_key
        with patch("paperscreen.winlib.IS_WINDOWS", True), \
             patch("winreg.OpenKey", return_value=mock_key), \
             patch("winreg.QueryValueEx", return_value=(bytes(blob_on), 3)):
            self.assertTrue(winlib.is_windows_night_light_active())

        with patch("paperscreen.winlib.IS_WINDOWS", True), \
             patch("winreg.OpenKey", return_value=mock_key), \
             patch("winreg.QueryValueEx", return_value=(bytes(blob_off), 3)):
            self.assertFalse(winlib.is_windows_night_light_active())

    def test_autostart_helper_skips_duplicate_breaks_when_daemon_active(self):
        from paperscreen import autostart_helper
        with patch("paperscreen.config.load", return_value={**config.DEFAULTS, "preset": "paper", "breaks_enabled": True}), \
             patch("paperscreen.paper_engine.apply") as mock_apply, \
             patch("paperscreen.breaks.run_detached") as mock_breaks:
            rc = autostart_helper.main()
            self.assertEqual(rc, 0)
            mock_apply.assert_called_once()
            mock_breaks.assert_not_called()

        with patch("paperscreen.config.load", return_value={**config.DEFAULTS, "preset": "off", "breaks_enabled": True}), \
             patch("paperscreen.paper_engine.apply") as mock_apply, \
             patch("paperscreen.breaks.run_detached") as mock_breaks:
            rc = autostart_helper.main()
            self.assertEqual(rc, 0)
            mock_apply.assert_not_called()
            mock_breaks.assert_called_once()

    def test_cli_circadian_ambient_and_bradford_matrix(self):
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            rc1 = cli.main(["circadian"])
        self.assertEqual(rc1, 0)
        data = json.loads(buf.getvalue())
        self.assertIn("solar_elevation_deg", data)
        self.assertIn("night_blend", data)

        buf2 = io.StringIO()
        with patch("paperscreen.ambient.status", return_value={"available": True, "lux": 120.0, "environment": "indoor_reading", "recommended_brightness": 61}), \
             patch("sys.stdout", buf2):
            rc2 = cli.main(["ambient"])
        self.assertEqual(rc2, 0)
        self.assertEqual(json.loads(buf2.getvalue())["lux"], 120.0)

        buf3 = io.StringIO()
        with patch("sys.stdout", buf3):
            rc3 = cli.main(["matrix", "--preset", "paper", "--science", "bradford"])
        self.assertEqual(rc3, 0)
        self.assertIn("APCA Lc=", buf3.getvalue())
        self.assertIn("CIE S 026 mDER=", buf3.getvalue())
        self.assertIn("ocular mEDI ->", buf3.getvalue())

        with patch("paperscreen.backlight.list_monitors", return_value=[]) as mock_mons:
            rc4 = cli.main(["monitors", "--vcp"])
        self.assertEqual(rc4, 0)
        mock_mons.assert_called_once_with(include_vcp=True)


class BrownMelanopicBudgetTests(unittest.TestCase):
    def test_ocular_medi_budget_unfiltered_vs_amber_evening(self):
        unfiltered = color_matrix.estimate_ocular_medi(
            color_matrix.identity(), backlight_pct=100.0, viewing_distance_cm=60.0, screen_diagonal_in=24.0
        )
        amber_eve = color_matrix.estimate_ocular_medi(
            color_matrix.preset("amber_candle"), backlight_pct=25.0, viewing_distance_cm=60.0, screen_diagonal_in=24.0
        )
        self.assertFalse(unfiltered["brown_evening_compliant"])
        self.assertGreater(unfiltered["ocular_medi_lux"], 50.0)
        self.assertTrue(amber_eve["brown_evening_compliant"])
        self.assertLessEqual(amber_eve["ocular_medi_lux"], 10.0)

    def test_melatonin_protection_window_and_guard(self):
        cfg = {**config.DEFAULTS, "bedtime_hour": 23, "melanopic_guard": True, "solar_circadian": False}
        midday = datetime.datetime(2026, 6, 15, 13, 0, 0)
        pre_bed = datetime.datetime(2026, 6, 15, 22, 15, 0)

        st_day = circadian.circadian_state(now=midday, cfg=cfg)
        st_bed = circadian.circadian_state(now=pre_bed, cfg=cfg)

        self.assertFalse(st_day["melatonin_protection_active"])
        self.assertTrue(st_bed["melatonin_protection_active"])
        self.assertGreaterEqual(st_bed["melatonin_blend"], 0.9)
        self.assertLessEqual(st_bed["target_kelvin"], 2300)


class HardwareVcpRgbGainTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.patch_signals = patch.object(signals, "config_dir", return_value=self.tmpdir.name)
        self.patch_signals.start()
        signals.clear()

    def tearDown(self):
        self.patch_signals.stop()
        self.tmpdir.cleanup()

    def test_transactional_vcp_rgb_gain_set_and_restore(self):
        from paperscreen import backlight
        vcp_state = {0x16: 50, 0x18: 50, 0x1A: 50}

        def fake_get_vcp(handle, code):
            return (vcp_state[code], 100)

        def fake_set_vcp(handle, code, val):
            vcp_state[code] = val
            return True

        mock_mon = winlib.PhysicalMonitorHandle(101, "Dell U2723QE", "MONITOR\\DELA1\\1")
        with patch("paperscreen.winlib.open_physical_monitors") as mock_open, \
             patch("paperscreen.winlib.ddc_get_vcp", side_effect=fake_get_vcp), \
             patch("paperscreen.winlib.ddc_set_vcp", side_effect=fake_set_vcp):
            mock_open.return_value.__enter__.return_value = [mock_mon]
            mock_open.return_value.__exit__.return_value = None

            rep = backlight.set_rgb_gains((1.0, 0.70, 0.40), remember=True)
            self.assertEqual(len(rep["set"]), 1)
            self.assertEqual(vcp_state, {0x16: 50, 0x18: 35, 0x1A: 20})
            self.assertIn("Dell U2723QE #1", signals.load().get("vcp_rgb_previous", {}))

            rep_rest = backlight.restore_rgb_gains()
            self.assertEqual(len(rep_rest["restored"]), 1)
            self.assertEqual(vcp_state, {0x16: 50, 0x18: 50, 0x1A: 50})
            self.assertNotIn("vcp_rgb_previous", signals.load())


class WinlibAplAndDwmTests(unittest.TestCase):
    def test_colorref_and_live_screen_apl(self):
        self.assertEqual(winlib._hex_to_colorref("#EFECE4"), 0x00E4ECEF)
        apl = winlib.sample_screen_apl(16)
        self.assertIsNotNone(apl)
        self.assertGreaterEqual(apl, 0.0)
        self.assertLessEqual(apl, 1.0)

    def test_apply_win11_window_style_rejects_non_int_hwnd(self):
        self.assertFalse(winlib.apply_win11_window_style(MagicMock()))
        self.assertFalse(winlib.apply_win11_window_style(True))
        self.assertFalse(winlib.apply_win11_window_style(0))
        self.assertFalse(winlib.apply_win11_window_style(-5))


class Mhc2ProfileTests(unittest.TestCase):
    def test_build_icc_v4_with_mhc2_tag_and_export(self):
        import struct
        from paperscreen import mhc2

        icc = mhc2.build_paper_icc(preset_name="paper", lut_size=64)
        self.assertGreater(len(icc), 500)
        self.assertEqual(len(icc) % 4, 0)
        total_size = struct.unpack(">I", icc[0:4])[0]
        self.assertEqual(total_size, len(icc))
        self.assertEqual(icc[12:16], b"mntr")
        self.assertEqual(icc[16:20], b"RGB ")
        self.assertEqual(icc[20:24], b"XYZ ")
        self.assertEqual(icc[36:40], b"acsp")
        # Non-zero ICC v4 MD5 profile ID at bytes 84..99
        self.assertNotEqual(icc[84:100], b"\x00" * 16)
        self.assertIn(b"MHC2", icc)
        self.assertIn(b"sf32", icc)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "test_paper.icm")
            buf = io.StringIO()
            with patch("sys.stdout", buf):
                rc = cli.main(["profile", "--preset", "sepia", "--export", out_path])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.isfile(out_path))
            self.assertGreater(os.path.getsize(out_path), 500)


class DaemonSotaCommandsTests(unittest.TestCase):
    def test_daemon_snooze_and_continuous_auto_matrix(self):
        d = daemon.Daemon()
        d.tray_icon = MagicMock()
        d.handle_menu_command(tray.CMD_BREAK_SNOOZE)
        self.assertGreater(d.break_scheduler.snooze_until_mono, 0.0)
        d.tray_icon.show_balloon.assert_called()

        m_auto = daemon.matrix_for(
            "auto",
            night=False,
            cfg={**config.DEFAULTS, "circadian_continuous": True},
            night_blend=0.5,
            melatonin_blend=1.0,
        )
        self.assertEqual(len(m_auto), 5)

    def test_matrix_for_apl_scale_uniform_across_presets(self):
        for p_name in ("paper", "eink", "custom", "auto"):
            m_full = daemon.matrix_for(p_name, night=False, cfg={**config.DEFAULTS}, night_blend=0.0, apl_scale=1.0)
            m_dim = daemon.matrix_for(p_name, night=False, cfg={**config.DEFAULTS}, night_blend=0.0, apl_scale=0.80)
            w_full = color_matrix.apply_matrix(m_full, (1.0, 1.0, 1.0))
            w_dim = color_matrix.apply_matrix(m_dim, (1.0, 1.0, 1.0))
            for ch in range(3):
                self.assertAlmostEqual(w_dim[ch], w_full[ch] * 0.80, places=4)

    def test_daemon_ergonomic_toggles_and_detached_settings(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(config, "config_dir", return_value=tmpdir), \
                 patch.object(signals, "config_dir", return_value=tmpdir):
                d = daemon.Daemon()
                d.tray_icon = MagicMock()
                d.current_preset = "paper"

                d.handle_menu_command(tray.CMD_APL_TOGGLE)
                self.assertTrue(config.load()["content_adaptive_dimming"])

                d.handle_menu_command(tray.CMD_MEL_GUARD_TOGGLE)
                self.assertFalse(config.load()["melanopic_guard"])

                with patch("paperscreen.backlight.set_rgb_gains") as mock_set_rgb, \
                     patch("paperscreen.backlight.restore_rgb_gains") as mock_rest_rgb:
                    d.handle_menu_command(tray.CMD_VCP_RGB_TOGGLE)
                    self.assertTrue(config.load()["hardware_rgb_gain"])
                    mock_set_rgb.assert_called_once()
                    d.handle_menu_command(tray.CMD_VCP_RGB_TOGGLE)
                    self.assertFalse(config.load()["hardware_rgb_gain"])
                    mock_rest_rgb.assert_called_once()

                with patch("paperscreen.spawn.start_detached", return_value=9999) as mock_spawn:
                    d.handle_menu_command(tray.CMD_SETTINGS)
                    mock_spawn.assert_called_once()


class SettingsWindowSotaTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.patch_cfg = patch.object(config, "config_dir", return_value=self.tmpdir.name)
        self.patch_sig = patch.object(signals, "config_dir", return_value=self.tmpdir.name)
        self.patch_cfg.start()
        self.patch_sig.start()
        signals.clear()
        import tkinter as tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = None

    def tearDown(self):
        if self.app:
            try:
                self.app.destroy()
            except Exception:
                pass
            self.app = None
        try:
            self.root.update()
            self.root.destroy()
        except Exception:
            pass
        self.patch_sig.stop()
        self.patch_cfg.stop()
        self.tmpdir.cleanup()

    def test_sota_controls_save_and_in_place_reset_defaults(self):
        from paperscreen import settings_gui
        self.app = settings_gui.SettingsWindow(self.root)
        self.app.var_night_dim.set(True)
        self.app.var_apl_guard.set(True)
        self.app.var_hw_rgb_gain.set(True)
        self.app.var_view_dist.set(75)
        self.app.var_diag_in.set(27.0)
        self.app.var_app_presets.set("sumatrapdf.exe=eink_warm, code.exe=paper")

        with patch("tkinter.messagebox.showinfo"), \
             patch("paperscreen.spawn.is_daemon_running", return_value=False), \
             patch("paperscreen.paper_engine.apply"), \
             patch("paperscreen.backlight.set_brightness"):
            self.app._save_and_apply()

        saved = config.load()
        self.assertTrue(saved["night_dim_matrix"])
        self.assertTrue(saved["content_adaptive_dimming"])
        self.assertTrue(saved["hardware_rgb_gain"])
        self.assertEqual(saved["viewing_distance_cm"], 75)
        self.assertEqual(saved["screen_diagonal_in"], 27.0)
        self.assertEqual(saved["app_presets"], {"sumatrapdf.exe": "eink_warm", "code.exe": "paper"})

        # In-place reset must restore DEFAULTS without destroying root
        with patch("tkinter.messagebox.askyesno", return_value=True), \
             patch("paperscreen.winlib.mag_set_color_effect"):
            self.app._reset_defaults()

        self.assertFalse(self.app.var_night_dim.get())
        self.assertFalse(self.app.var_apl_guard.get())
        self.assertEqual(self.app.var_view_dist.get(), 60)
        self.assertEqual(self.app.var_diag_in.get(), 24.0)
        self.assertEqual(self.app.var_app_presets.get(), "")

    def test_studio_preset_cards_and_live_sample_preview(self):
        from paperscreen import settings_gui
        self.app = settings_gui.SettingsWindow(self.root)
        self.assertEqual(len(self.app.preset_cards), len(settings_gui.STUDIO_PRESET_CARDS))
        self.app.select_preset("eink_warm")
        self.assertEqual(self.app.var_preset.get(), "eink_warm")
        warm_bg = self.app.preview_card.cget("bg")
        self.app.select_preset("inverted_paper")
        dark_bg = self.app.preview_card.cget("bg")
        self.assertNotEqual(warm_bg, dark_bg)
        # Inverted paper background should be dark (< 0x40 per channel)
        r = int(dark_bg[1:3], 16)
        self.assertLess(r, 0x40)

    def test_hardware_tab_monitor_offsets_save_and_reset(self):
        from paperscreen import settings_gui
        self.app = settings_gui.SettingsWindow(self.root)
        self.app._populate_monitor_rows([
            {"id": "S22F350 #1", "name": "S22F350", "brightness": 60, "ddc": True, "method": "ddc", "vcp": {"contrast": 75, "gain_r": 50, "gain_g": 50, "gain_b": 50}},
        ])
        self.assertIn("S22F350 #1", self.app.monitor_offset_vars)
        self.app.monitor_offset_vars["S22F350 #1"].set(-15)

        with patch("tkinter.messagebox.showinfo"), \
             patch("paperscreen.spawn.is_daemon_running", return_value=False), \
             patch("paperscreen.paper_engine.apply"), \
             patch("paperscreen.backlight.set_brightness") as mock_bri:
            self.app._save_and_apply()
            mock_bri.assert_called_with(mock_bri.call_args[0][0], offsets={"S22F350 #1": -15})

        saved = config.load()
        self.assertEqual(saved["monitor_offsets"], {"S22F350 #1": -15})

        with patch("tkinter.messagebox.askyesno", return_value=True), \
             patch("paperscreen.winlib.mag_set_color_effect"):
            self.app._reset_defaults()
        self.assertEqual(self.app.monitor_offset_vars["S22F350 #1"].get(), 0)

    def test_trigger_break_now_updates_adherence_and_toasts(self):
        from paperscreen import settings_gui
        self.app = settings_gui.SettingsWindow(self.root)
        before = breaks.get_stats().get("prompted", 0)
        with patch("paperscreen.spawn.is_daemon_running", return_value=False), \
             patch("paperscreen.toasts.show_async") as mock_toast:
            self.app._trigger_break_now()
            mock_toast.assert_called_once()
        after = breaks.get_stats().get("prompted", 0)
        self.assertGreater(after, before)

    def test_hardware_tab_mhc2_and_diagnostics_actions(self):
        from paperscreen import settings_gui
        import time
        self.app = settings_gui.SettingsWindow(self.root)
        self.app.select_preset("paper")

        with patch("paperscreen.mhc2.enumerate_display_targets", return_value=[{"name": "S22F350"}]), \
             patch("paperscreen.winlib.get_advanced_color_info", return_value=[{"name": "S22F350", "active_color_mode": "SDR", "bits_per_channel": 8, "sdr_white_level_nits": 80.0}]), \
             patch("paperscreen.winlib.is_windows_night_light_active", return_value=False), \
             patch("paperscreen.ambient.status", return_value={"available": False, "lux": None}), \
             patch("paperscreen.spawn.is_daemon_running", return_value=False):
            self.app._scan_mhc2_targets_async()
            self.app._run_diagnostics_async()
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                self.root.update()
                self.app._drain_ui_queue()
                if "S22F350 (SDR)" in self.app.lbl_mhc2_status.cget("text") and "Night Light" in self.app.lbl_diag_summary.cget("text"):
                    break
                time.sleep(0.02)

        self.assertIn("S22F350 (SDR)", self.app.lbl_mhc2_status.cget("text"))
        self.assertIn("Windows Night Light Active: False", self.app.lbl_diag_summary.cget("text"))

        out_icm = os.path.join(self.tmpdir.name, "studio_export.icm")
        with patch("tkinter.filedialog.asksaveasfilename", return_value=out_icm):
            self.app._export_mhc2_profile()
        self.assertTrue(os.path.isfile(out_icm))
        with open(out_icm, "rb") as f:
            raw = f.read()
        self.assertEqual(raw[36:40], b"acsp")
        self.assertIn(b"MHC2", raw)

        with patch("paperscreen.mhc2.install_and_associate", return_value={"ok": True, "profile": "PaperScreen_paper_t0.icm", "target": "S22F350", "path": out_icm}):
            self.app._apply_mhc2_profile_async()
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                self.root.update()
                self.app._drain_ui_queue()
                if "Associated MHC2" in self.app.lbl_mhc2_status.cget("text"):
                    break
                time.sleep(0.02)
        self.assertIn("Associated MHC2", self.app.lbl_mhc2_status.cget("text"))

        with patch("paperscreen.mhc2.reset_profiles", return_value={"removed": ["PaperScreen_paper_t0.icm"], "failed": []}):
            self.app._reset_mhc2_profiles_async()
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                self.root.update()
                self.app._drain_ui_queue()
                if "Removed 1" in self.app.lbl_mhc2_status.cget("text"):
                    break
                time.sleep(0.02)
        self.assertIn("Removed 1", self.app.lbl_mhc2_status.cget("text"))


class MonitorOffsetsTests(unittest.TestCase):
    def test_config_validates_and_clamps_monitor_offsets(self):
        cleaned = config._validate({
            "monitor_offsets": {
                "Dell U2720Q #1": -15,
                "Internal Display #1": 120,
                "TooDark #2": -90,
                "": 10,
            }
        })
        self.assertEqual(
            cleaned["monitor_offsets"],
            {"Dell U2720Q #1": -15, "Internal Display #1": 50, "TooDark #2": -50},
        )

    @patch("paperscreen.backlight._wmi_get_brightness", return_value=70)
    @patch("paperscreen.backlight._wmi_set_brightness", return_value=True)
    @patch("paperscreen.backlight.winlib.ddc_get_brightness", side_effect=[50, 50])
    @patch("paperscreen.backlight.winlib.ddc_set_brightness", return_value=True)
    @patch("paperscreen.backlight.winlib.open_physical_monitors")
    def test_set_brightness_applies_per_monitor_offsets(self, mock_open, mock_ddc_set, mock_ddc_get, mock_wmi_set, mock_wmi_get):
        class _MonCtx:
            def __enter__(self):
                return [(101, "Dell"), (102, "LG")]
            def __exit__(self, *args):
                return False

        mock_open.return_value = _MonCtx()
        with patch("paperscreen.signals.load", return_value={}), \
             patch("paperscreen.signals.update"):
            rep = backlight.set_brightness(
                60,
                remember=False,
                offsets={"Dell #1": -20, "LG #2": 15, "Internal Display #1": -10},
            )
        mock_ddc_set.assert_any_call(101, 40)
        mock_ddc_set.assert_any_call(102, 75)
        mock_wmi_set.assert_called_with(50)
        self.assertEqual(len(rep["set"]), 3)


class Ciec203AndCam16HkTests(unittest.TestCase):
    def test_cie203_age_transmittance_and_retinal_medi(self):
        self.assertEqual(color_matrix.age_melanopic_correction(32), 1.0)
        young = color_matrix.age_melanopic_correction(15)
        older = color_matrix.age_melanopic_correction(65)
        elderly = color_matrix.age_melanopic_correction(80)
        self.assertGreater(young, 1.0)
        self.assertLess(older, 0.90)
        self.assertLess(elderly, older)

        m = color_matrix.preset("paper")
        medi_32 = color_matrix.estimate_ocular_medi(m, observer_age=32)
        medi_70 = color_matrix.estimate_ocular_medi(m, observer_age=70)
        self.assertEqual(medi_32["ocular_medi_lux"], medi_32["retinal_medi_lux"])
        self.assertLess(medi_70["retinal_medi_lux"], medi_70["ocular_medi_lux"])

    def test_cam16_hk_perceived_lightness_invariance(self):
        m_hk = color_matrix.preset("paper", color_science="cam16_hk")
        w_out = color_matrix.apply_matrix(m_hk, (1.0, 1.0, 1.0))
        hk_out = color_matrix.srgb_to_cam16_hk(w_out)
        hk_ref = color_matrix.srgb_to_cam16_hk((0.90, 0.90, 0.90))
        self.assertLess(abs(hk_out["J_hk"] - hk_ref["J_hk"]), 2.0)


class WilkinsPatternGlareTests(unittest.TestCase):
    def test_3cpd_grating_triggers_high_pattern_glare_while_flat_is_low(self):
        ppd = pattern_glare.pixels_per_degree(1920, 1080, 24.0, 60.0)
        period_px = max(2, int(round(ppd / 3.0)))
        stripes = [1.0 if (i % period_px) < (period_px / 2.0) else 0.05 for i in range(512)]
        rep_stripe = pattern_glare.analyze_scanlines(stripes, 60.0, 24.0, 1920, 512)
        rep_flat = pattern_glare.analyze_scanlines([0.85] * 512, 60.0, 24.0, 1920, 512)
        self.assertEqual(rep_stripe["risk_level"], "high")
        self.assertGreater(rep_stripe["pattern_glare_index"], 0.65)
        self.assertEqual(rep_flat["risk_level"], "low")
        self.assertEqual(rep_flat["pattern_glare_index"], 0.0)


class DynamicalCircadianOdeTests(unittest.TestCase):
    def test_fjk99_and_komal_2026_daytime_gate(self):
        # Entrained noon state under bright sunlight should activate Komal daytime depolarization block
        noon_st = circadian.default_ode_state(bedtime_hour=23, local_hour=13.0)
        noon_st["n"] = 0.60
        out_day = circadian.step_circadian_ode(noon_st, medi_lux=800.0, dt_hours=1.0, local_hour=13.0)
        self.assertTrue(out_day["komal_daytime_gate_active"])
        self.assertGreater(out_day["melatonin_suppression_pct"], 80.0)

        # Late evening dim screen keeps Komal gate open for natural nocturnal sensitivity
        eve_st = circadian.default_ode_state(bedtime_hour=23, local_hour=22.5)
        eve_st["n"] = 0.08
        out_eve = circadian.step_circadian_ode(eve_st, medi_lux=5.0, dt_hours=0.5, local_hour=22.5)
        self.assertFalse(out_eve["komal_daytime_gate_active"])
        self.assertLess(out_eve["melatonin_suppression_pct"], 15.0)
        self.assertGreater(out_eve["melatonin_blend"], 0.4)


class OcularBioMetricsAndPwmTests(unittest.TestCase):
    def test_iris_11_7mm_pinhole_distance_and_ear_blink_completeness(self):
        # At 600 px focal length and ~11.7 px iris width -> 60.0 cm exactly
        d_cm = ocular.distance_cm_from_iris(iris_width_px=11.7, focal_length_px=600.0)
        self.assertEqual(d_cm, 60.0)

        open_pts = [(0, 5), (3, 9), (7, 9), (10, 5), (7, 1), (3, 1)]
        self.assertAlmostEqual(ocular.eye_aspect_ratio(open_pts), 0.8, places=2)

        ana = ocular.BlinkCompletenessAnalyzer(window_sec=60.0)
        # 1 complete blink (EAR trough 0.08 <= 0.13) + 1 incomplete blink (EAR trough 0.17)
        samples = [
            (0.0, 0.30, 36.0), (0.1, 0.19, 36.0), (0.2, 0.08, 36.0), (0.3, 0.28, 36.0),
            (5.0, 0.30, 36.0), (5.1, 0.19, 36.0), (5.2, 0.17, 36.0), (5.3, 0.27, 36.0),
            (10.0, 0.30, 36.0),
        ]
        events = [ana.update(t, ear, d) for t, ear, d in samples]
        self.assertIn("complete", events)
        self.assertIn("incomplete", events)
        m = ana.metrics()
        self.assertEqual(m["complete_blinks"], 1)
        self.assertEqual(m["incomplete_blinks"], 1)
        self.assertEqual(m["incomplete_blink_pct"], 50.0)
        self.assertTrue(m["accommodative_alert"])  # 36 cm < 40 cm
        self.assertEqual(m["tfos_dry_eye_risk"], "high")

    def test_pwm_safe_backlight_floor_delegates_dimming_to_matrix(self):
        hw, lum = backlight.resolve_pwm_safe_split(target_level=10, pwm_floor=25)
        self.assertEqual(hw, 25)
        self.assertAlmostEqual(lum, 0.4, places=3)
        hw2, lum2 = backlight.resolve_pwm_safe_split(target_level=60, pwm_floor=25)
        self.assertEqual(hw2, 60)
        self.assertEqual(lum2, 1.0)


class Dx11ShaderEngineTests(unittest.TestCase):
    def test_hlsl_compile_and_spatial_cpu_filters(self):
        probe = shader_engine.probe_gpu_shader_pipeline()
        self.assertTrue(probe["supported"], f"DX11 probe failed: {probe}")
        self.assertGreater(probe["vs_dxbc_bytes"], 200)
        self.assertGreater(probe["ps_dxbc_bytes"], 1000)

        p = color_matrix.preset("paper")
        px = [(1.0, 1.0, 1.0) if y < 2 else (0.95, 0.1, 0.1) for y in range(5) for _x in range(5)]
        out = shader_engine.apply_spatial_filters_cpu(
            px, 5, 5, p, lca_blue_defocus=True, smart_document_dark=True, dither_amp=0.75
        )
        # Bright top document area selectively inverted dark; saturated bottom red spared
        self.assertLess(out[0][0], 0.15)
        self.assertGreater(out[-1][0], 0.45)

    def test_gpu_shader_processor_real_render_and_rowpitch_warp_and_hw(self):
        p = color_matrix.preset("paper")
        # Odd 9x5 grid exercises D3D11 RowPitch alignment on readback
        px = [(1.0, 1.0, 1.0) if y < 2 else (0.95, 0.10, 0.10) for y in range(5) for _x in range(9)]
        res = shader_engine.process_spatial_frame(
            px, 9, 5, p,
            lca_blue_defocus=True,
            smart_document_dark=True,
            dither_amp=0.0,
            prefer_gpu=True,
        )
        self.assertTrue(res["backend"].startswith("d3d11_"), f"Expected GPU backend, got {res['backend']}")
        # Top white document inverted dark; bottom saturated red spared
        self.assertLess(res["pixels"][0][0], 0.15)
        self.assertGreater(res["pixels"][-1][0], 0.45)

        # Direct GpuShaderProcessor WARP check for headless CI safety
        with shader_engine.GpuShaderProcessor(driver="warp") as proc:
            params = shader_engine.build_shader_params(p, width=5, height=5, dither_amp=0.0)
            rgba = bytes([255, 255, 255, 255] * 25)
            out = proc.process_rgba(rgba, 5, 5, params)
            self.assertEqual(len(out), 100)
            self.assertGreater(out[0], out[2])  # warm parchment R > B

    def test_dx11_overlay_lifecycle_and_safe_wda_fallback(self):
        eng = shader_engine.Dx11OverlayEngine()
        st = eng.status()
        self.assertFalse(st["running"])
        eng.update_params(shader_engine.build_shader_params(color_matrix.preset("paper")))
        eng.stop()


class Phase2Through4ClosedLoopTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.patch_cfg = patch.object(config, "config_dir", return_value=self.tmpdir.name)
        self.patch_sig = patch.object(signals, "config_dir", return_value=self.tmpdir.name)
        self.patch_cfg.start()
        self.patch_sig.start()
        signals.clear()

    def tearDown(self):
        self.patch_sig.stop()
        self.patch_cfg.stop()
        self.tmpdir.cleanup()

    def test_daemon_persistent_ode_state_and_closed_loop_ocular_nudge(self):
        import time
        d = daemon.Daemon()
        cfg = {
            **config.DEFAULTS,
            "circadian_model": "dynamical",
            "ocular_telemetry": True,
            "ocular_proximity_alert_cm": 40,
        }
        ode_out = d._step_persistent_ode(cfg, now=1000.0, night=False)
        self.assertIsNotNone(ode_out)
        self.assertIn("dlmo_hour", ode_out)
        saved = signals.load()
        self.assertIn("ode_state", saved)
        self.assertEqual(saved["ode_state"]["dlmo_hour"], ode_out["dlmo_hour"])

        # Ocular closed-loop distance + TFOS coaching toast trigger
        metrics = ocular.publish_metrics({
            "blinks_per_min": 6.0,
            "incomplete_blink_pct": 50.0,
            "distance_cm": 34.0,
            "tfos_dry_eye_risk": "high",
            "accommodative_alert": True,
        }, source="test")
        self.assertEqual(metrics["distance_cm"], 34.0)

        with patch("paperscreen.toasts.show_async") as mock_toast:
            now_t = time.time()
            d._proximity_alert_since = now_t - 25.0
            eff_dist = d._sync_ocular_closed_loop(cfg, signals.load(), now=now_t)
            self.assertEqual(eff_dist, 34.0)
            mock_toast.assert_called_once()
            self.assertIn("34.0 cm", mock_toast.call_args[0][1])

    def test_ocular_camera_session_and_cli_subcommand(self):
        import time
        seq = iter([
            (0.30, 11.7),
            (0.18, 11.7),
            (0.08, 11.7),
            (0.28, 11.7),
        ])
        sess = ocular.OcularCameraSession(
            focal_length_px=600.0,
            sample_provider=lambda: next(seq, (0.30, 11.7)),
        )
        self.assertTrue(sess.start())
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and (not sess.latest_metrics() or sess.latest_metrics()["complete_blinks"] < 1):
            time.sleep(0.05)
        m = sess.latest_metrics()
        sess.stop()
        self.assertIsNotNone(m)
        self.assertEqual(m["distance_cm"], 60.0)
        self.assertGreaterEqual(m["complete_blinks"], 1)

        buf = io.StringIO()
        with patch("sys.stdout", buf):
            rc = cli.main(["ocular", "--demo"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertIn("demo", payload)
        self.assertGreater(payload["demo"]["blinks_per_min"], 0.0)

    def test_settings_studio_v2_shader_and_ocular_controls(self):
        import gc
        import time
        import tkinter as tk
        from paperscreen import settings_gui

        root = tk.Tk()
        root.withdraw()
        app = settings_gui.SettingsWindow(root)
        try:
            app.select_preset("paper")
            light_bg = app.preview_card.cget("bg")
            app.var_smart_dark.set(True)
            app.var_lca_defocus.set(True)
            app.var_shader_compositor.set(True)
            app.var_ocular_telemetry.set(True)
            app.var_ocular_prox.set(45)
            app.var_circadian_model.set("dynamical")
            app._update_ergonomics_card()
            app._draw_circadian_curve()
            dark_bg = app.preview_card.cget("bg")
            self.assertNotEqual(light_bg, dark_bg)
            self.assertLess(int(dark_bg[1:3], 16), 0x40)

            with patch("tkinter.messagebox.showinfo"), \
                 patch("paperscreen.spawn.is_daemon_running", return_value=False), \
                 patch("paperscreen.paper_engine.apply"), \
                 patch("paperscreen.backlight.set_brightness"):
                app._save_and_apply()

            saved = config.load()
            self.assertTrue(saved["smart_document_dark"])
            self.assertTrue(saved["lca_blue_defocus"])
            self.assertTrue(saved["shader_compositor"])
            self.assertTrue(saved["ocular_telemetry"])
            self.assertEqual(saved["ocular_proximity_alert_cm"], 45)
            self.assertEqual(saved["circadian_model"], "dynamical")

            with patch("paperscreen.ocular.status", return_value={
                "camera_count": 0, "cv2_backend_available": False, "latest_metrics": None,
            }):
                app._probe_ocular_async()
                deadline = time.monotonic() + 1.5
                while time.monotonic() < deadline:
                    root.update()
                    app._drain_ui_queue()
                    if "TFOS Risk:" in app.lbl_ocular_status.cget("text"):
                        break
                    time.sleep(0.02)
            self.assertIn("TFOS Risk:", app.lbl_ocular_status.cget("text"))
        finally:
            app.destroy()
            del app
            root.update()
            root.destroy()
            del root
            gc.collect()

    def test_tray_new_toggles_and_cli_config_break_log_flags(self):
        with patch.object(signals, "config_dir", return_value=self.tmpdir.name), \
             patch.object(config, "config_dir", return_value=self.tmpdir.name):
            signals.clear()
            d = daemon.Daemon()
            d.tray_icon = MagicMock()
            d.current_preset = "paper"

            with patch("paperscreen.winlib.mag_set_color_effect"):
                d.handle_menu_command(tray.CMD_GLARE_GUARD_TOGGLE)
                self.assertTrue(config.load()["pattern_glare_guard"])
                with patch.object(d, "_apply_active_transform") as mock_apply:
                    d.handle_menu_command(tray.CMD_SHADER_TOGGLE)
                    self.assertTrue(config.load()["shader_compositor"])
                    mock_apply.assert_called_once()

            # CLI config --get / --show, break --once, log --clear
            buf_cfg = io.StringIO()
            with patch("sys.stdout", buf_cfg):
                rc_cfg = cli.main(["config", "--get", "color_science"])
            self.assertEqual(rc_cfg, 0)
            self.assertEqual(json.loads(buf_cfg.getvalue()), {"color_science": "classic"})

            with patch("paperscreen.toasts.show", return_value=True) as mock_br:
                rc_br = cli.main(["break", "--once"])
            self.assertEqual(rc_br, 0)
            mock_br.assert_called_once()

            buf_log = io.StringIO()
            with patch("paperscreen.logger.log_path", return_value=os.path.join(self.tmpdir.name, "ps.log")), \
                 patch("sys.stdout", buf_log):
                with open(os.path.join(self.tmpdir.name, "ps.log"), "w", encoding="utf-8") as lf:
                    lf.write("old line\n")
                rc_log = cli.main(["log", "--clear"])
            self.assertEqual(rc_log, 0)
            self.assertEqual(os.path.getsize(os.path.join(self.tmpdir.name, "ps.log")), 0)

    def test_paper_engine_status_truthful_auto_ergonomics_and_studio_chips(self):
        from paperscreen import paper_engine, settings_gui
        import gc
        import tkinter as tk

        with patch.object(signals, "config_dir", return_value=self.tmpdir.name), \
             patch.object(config, "config_dir", return_value=self.tmpdir.name):
            signals.update(active=True, preset="auto", pid=os.getpid())
            config.save({**config.DEFAULTS, "preset": "auto", "circadian_model": "dynamical"})
            with patch("paperscreen.spawn.is_daemon_running", return_value=True), \
                 patch("paperscreen.cleartype.status", return_value={"ok": True, "mode": "cleartype"}):
                st = paper_engine.status()
            self.assertTrue(st["engine_active"])
            self.assertIsNotNone(st["ergonomics"])
            self.assertEqual(st["circadian"]["model"], "dynamical")

            root = tk.Tk()
            root.withdraw()
            app = settings_gui.SettingsWindow(root)
            try:
                self.assertIsNotNone(getattr(app, "_icon_img", None))
                app.select_preset("auto")
                m_auto = app._compute_current_matrix()
                self.assertEqual(len(m_auto), 5)
                app.var_color_science.set("cam16_hk")
                app._refresh_preset_chips()
                paper_chip = next(ch for pk, ch in app._preset_chips if pk == "paper")
                self.assertTrue(paper_chip.cget("bg").startswith("#"))
                app.var_lat.set("40.71")
                app.var_lon.set("-74.01")
                app._draw_circadian_curve()
            finally:
                app.destroy()
                del app
                root.update()
                root.destroy()
                del root
                gc.collect()

            with self.assertRaises(SystemExit) as ctx_v:
                cli.main(["--version"])
            self.assertEqual(ctx_v.exception.code, 0)


class FrontierV2TracksTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_p1_2d_anisotropic_stress_and_polarity(self):
        # Diagonal ~45 deg periodic stripe pattern triggers anisotropic cone energy vs flat gray
        n = 32
        ppd = pattern_glare.pixels_per_degree(1920, 1080, 24.0, 60.0)
        period = max(4.0, ppd / 3.0)
        grid = [
            0.5 + 0.45 * math.sin(2.0 * math.pi * ((x + y) / math.sqrt(2.0)) / period)
            for y in range(n)
            for x in range(n)
        ]
        res_stripe = pattern_glare.analyze_2d_spectrum(grid, n, viewing_distance_cm=60.0, screen_diagonal_in=24.0)
        res_flat = pattern_glare.analyze_2d_spectrum([0.2] * (n * n), n, viewing_distance_cm=60.0, screen_diagonal_in=24.0)
        self.assertGreater(res_stripe["cone_residual_energy"], res_flat["cone_residual_energy"])
        self.assertGreater(res_stripe["anisotropy_ratio"], 1.5)
        self.assertEqual(res_flat["bright_off_fraction"], 0.0)
        self.assertGreater(res_flat["dark_on_fraction"], 0.9)

    def test_p2_tristable_melanopsin_and_process_s_ode(self):
        st0 = circadian.default_ode_state(bedtime_hour=23, local_hour=10.0)
        # Wake progression builds Process S toward upper asymptote
        st_wake = circadian.step_circadian_ode(st0, medi_lux=120.0, dt_hours=4.0, local_hour=14.0, long_wave_ratio=0.33, asleep=False)
        self.assertGreater(st_wake["process_s"], st0["process_s"])
        self.assertAlmostEqual(st_wake["melanopsin_R"] + st_wake["melanopsin_M"] + st_wake["melanopsin_E"], 1.0, places=3)

        # Sleep clearance reduces Process S cleanly
        st_sleep = circadian.step_circadian_ode(st_wake, medi_lux=0.5, dt_hours=4.0, local_hour=2.0, long_wave_ratio=0.5, asleep=True)
        self.assertLess(st_sleep["process_s"], st_wake["process_s"])

        # Long-wave amber photoreversal lowers M signalling state relative to short-wave-rich light
        st_blue = circadian.step_circadian_ode(st0, medi_lux=80.0, dt_hours=1.0, local_hour=21.5, long_wave_ratio=0.25)
        st_amber = circadian.step_circadian_ode(st0, medi_lux=80.0, dt_hours=1.0, local_hour=21.5, long_wave_ratio=0.80)
        self.assertTrue(st_amber["amber_photoreversal_active"])
        self.assertLess(st_amber["melanopsin_M"], st_blue["melanopsin_M"])

        # High sleep pressure + elevated |M> near bedtime triggers amber_photoreversal_assist
        st_assist_in = circadian.default_ode_state(bedtime_hour=23, local_hour=21.5)
        st_assist_in.update({"R": 0.40, "M": 0.55, "E": 0.05, "process_s": 0.80})
        st_assist = circadian.step_circadian_ode(st_assist_in, medi_lux=10.0, dt_hours=0.1, local_hour=21.5, bedtime_hour=23)
        self.assertTrue(st_assist["amber_photoreversal_assist"])
        self.assertGreaterEqual(st_assist["melatonin_blend"], 0.55)

    def test_p3_p4_vcd_tikhonov_zero_chroma_fringing_and_on_boost_gpu(self):
        probe = shader_engine.probe_gpu_shader_pipeline()
        self.assertTrue(probe["supported"])

        # Pure neutral sharp step edge processed with -1.5D VCD must keep R == G == B (zero chroma fringing)
        px = [(0.80, 0.80, 0.80) if x < 4 else (0.20, 0.20, 0.20) for y in range(8) for x in range(8)]
        res = shader_engine.process_spatial_frame(
            px, 8, 8, color_matrix.identity(),
            dither_amp=0.0,
            vcd_diopters=-1.5,
            vcd_cylinder=-0.5,
            vcd_axis_deg=45.0,
            on_pathway_boost=True,
            dominant_angle_deg=45.0,
        )
        self.assertIn("d3d11_", res["backend"])
        for r, g, b in res["pixels"]:
            self.assertLess(abs(r - g), 0.01)
            self.assertLess(abs(g - b), 0.01)

    def test_p5_hippus_snr_gate_and_dews_iii_break_adaptation(self):
        # True 0.18 Hz oscillatory signal passes SNR gate
        clean_trace = [0.28 + 0.035 * math.sin(2.0 * math.pi * 0.18 * (i / 10.0)) for i in range(120)]
        h_ok = ocular.analyze_pupil_hippus(clean_trace, sample_hz=10.0)
        self.assertEqual(h_ok["hippus_confidence"], "ok")
        self.assertIsNotNone(h_ok["hippus_fatigue_index"])
        self.assertGreater(h_ok["lf_power_004_030"], h_ok["hf_power_030_150"])

        # Tiny random frame jitter must stay strictly SNR-gated (never fabricate fatigue)
        import random
        rng = random.Random(42)
        noisy_trace = [0.28 + rng.uniform(-0.002, 0.002) for _ in range(120)]
        h_low = ocular.analyze_pupil_hippus(noisy_trace, sample_hz=10.0)
        self.assertEqual(h_low["hippus_confidence"], "low")
        self.assertTrue(h_low["snr_gated"])
        self.assertIsNone(h_low["hippus_fatigue_index"])

        # DEWS III evaporative stress tightens 20m interval cleanly within [12, 20] bound
        ev = ocular.evaporative_exposure_score(open_ear=0.36, incomplete_blink_pct=48.0, mean_ibi_sec=8.0)
        self.assertGreater(ev["evaporative_load"], 0.65)
        self.assertGreaterEqual(ev["recommended_break_interval_min"], 12)
        self.assertLess(ev["recommended_break_interval_min"], 20)

        from paperscreen import breaks
        sch = breaks.BreakScheduler(start_mono=0.0)
        prompt = sch.tick(
            now_mono=14.0 * 60.0,
            idle_seconds=0.0,
            interval_minutes=20,
            evaporative_load=ev["evaporative_load"],
        )
        self.assertIsNotNone(prompt)
        self.assertTrue(prompt["dews_iii_adapted"])
        self.assertGreaterEqual(prompt["effective_interval_minutes"], 12)

        # Streaming pupil_ratio samples feed BlinkCompletenessAnalyzer rolling hippus metrics
        ana = ocular.BlinkCompletenessAnalyzer(window_sec=60.0)
        for i in range(60):
            ana.update(i * 0.1, 0.30, 58.0, pupil_ratio=clean_trace[i])
        am = ana.metrics()
        self.assertEqual(am["hippus_confidence"], "ok")
        self.assertIsNotNone(am["hippus_fatigue_index"])

    def test_p6_pareto_optimizer_and_ieee1789_tlm_risk(self):
        par = color_matrix.optimize_melanopic_pareto(min_apca_lc=70.0, target_j_hk=76.0, backlight_pct=40.0)
        self.assertGreaterEqual(abs(par["apca_lc"]), 70.0)
        self.assertIn("3-primary", par["three_primary_bound_note"])

        tlm_low = backlight.assess_tlm_risk("low_freq_pwm", brightness_pct=35, pwm_floor=20)
        self.assertEqual(tlm_low["tlm_risk"], "high")
        self.assertGreaterEqual(tlm_low["recommended_pwm_floor"], 60)

        tlm_dc = backlight.assess_tlm_risk("dc_safe", brightness_pct=35, pwm_floor=20)
        self.assertEqual(tlm_dc["tlm_risk"], "low")

        # Config validation clamps VCD diopters strictly to [-2.0, +2.0]
        cleaned = config._validate({"vcd_diopters": -5.0, "vcd_cylinder": 3.0, "panel_dimming_type": "invalid"})
        self.assertEqual(cleaned["vcd_diopters"], -2.0)
        self.assertEqual(cleaned["vcd_cylinder"], 1.5)
        self.assertEqual(cleaned["panel_dimming_type"], "unknown")

    def test_v2_studio_controls_and_cli_flags(self):
        from paperscreen import settings_gui
        import gc
        import tkinter as tk

        with patch.object(signals, "config_dir", return_value=self.tmpdir.name), \
             patch.object(config, "config_dir", return_value=self.tmpdir.name):
            root = tk.Tk()
            root.withdraw()
            app = settings_gui.SettingsWindow(root)
            try:
                app.var_panel_dimming.set("low_freq_pwm")
                app._update_tlm_badge()
                self.assertIn("HIGH", app.lbl_tlm_badge.cget("text"))

                app.var_vcd_diopters.set(-1.25)
                app.var_on_boost.set(True)
                app._apply_pareto_optimal()
                self.assertEqual(app.var_preset.get(), "custom")
                self.assertEqual(app.var_color_science.get(), "cam16_hk")
                with patch("paperscreen.settings_gui.messagebox.showinfo"), \
                     patch("paperscreen.paper_engine.apply"), \
                     patch("paperscreen.backlight.set_brightness"):
                    app._save_and_apply()
                saved = config.load()
                self.assertEqual(saved["panel_dimming_type"], "low_freq_pwm")
                self.assertEqual(saved["vcd_diopters"], -1.25)
                self.assertTrue(saved["on_pathway_boost"])
            finally:
                app.destroy()
                del app
                root.update()
                root.destroy()
                del root
                gc.collect()

            buf = io.StringIO()
            with patch("sys.stdout", buf):
                rc_p = cli.main(["matrix", "--pareto"])
                rc_h = cli.main(["ocular", "--hippus"])
            self.assertEqual(rc_p, 0)
            self.assertEqual(rc_h, 0)

    def test_cross_platform_non_windows_graceful_fallbacks(self):
        from paperscreen import cleartype, os_display, paper_engine, toasts, winlib

        # 1) Verify 256-entry RGB channel LUT generation preserves warmth, floor lift, ceiling, and dark polarity
        m_paper = color_matrix.preset("paper")
        r_lut, g_lut, b_lut = os_display.compute_channel_luts(m_paper, 256)
        self.assertEqual(len(r_lut), 256)
        self.assertGreater(r_lut[0], 0.05)  # charcoal black-floor lift preserved in 1D LUT
        self.assertGreater(r_lut[-1], b_lut[-1])  # parchment warmth R > B

        m_inv = color_matrix.preset("inverted_paper")
        ri, _, _ = os_display.compute_channel_luts(m_inv, 256)
        self.assertGreater(ri[0], ri[-1])  # inverted polarity flips black/white ramp

        # 2) Verify Linux X11 xrandr fallback, daemon POSIX paths, release, notifications, and CLI
        with patch.object(sys, "platform", "linux"), \
             patch.object(winlib, "IS_WINDOWS", False), \
             patch.object(config, "config_dir", return_value=self.tmpdir.name), \
             patch.object(signals, "config_dir", return_value=self.tmpdir.name), \
             patch.dict(os.environ, {"DISPLAY": ":0"}, clear=False), \
             patch("paperscreen.os_display._linux_x11_randr_apply", return_value=None), \
             patch("paperscreen.os_display._linux_xrandr_cli_apply", return_value={"ok": True, "backend": "linux_xrandr_cli"}), \
             patch("paperscreen.spawn.start_detached", return_value=0), \
             patch("paperscreen.spawn.is_daemon_running", return_value=False):
            signals.clear()
            self.assertEqual(cleartype.status()["mode"], "unsupported_platform")
            ap = paper_engine.apply("paper", set_backlight=False)
            self.assertEqual(ap["status"], "fallback")
            self.assertIn("linux_xrandr_cli", ap["matrix"])
            rel = paper_engine.release()
            self.assertEqual(rel["status"], "stopped")
            self.assertIn("linux_xrandr_cli", rel["matrix"])
            st = paper_engine.status()
            self.assertIsNone(st["matrix_is_identity"])
            self.assertFalse(st["engine_active"])

            # Linux CLI paths never crash with WinDLL AttributeError or winreg ImportError
            buf = io.StringIO()
            with patch("sys.stdout", buf), patch("sys.stderr", buf):
                self.assertEqual(cli.main(["status"]), 0)
                self.assertEqual(cli.main(["monitors"]), 0)
                self.assertEqual(cli.main(["doctor"]), 0)
                self.assertEqual(cli.main(["autostart", "--enable"]), 1)

        # 3) macOS CoreGraphics + osascript & Linux notify-send dispatch
        with patch.object(sys, "platform", "darwin"), \
             patch("paperscreen.toasts.subprocess.run") as mock_sub:
            mock_sub.return_value = MagicMock(returncode=0)
            self.assertTrue(toasts.show("Break", "Look away"))
            self.assertIn("osascript", mock_sub.call_args[0][0][0])

        with patch.object(sys, "platform", "linux"), \
             patch("paperscreen.toasts.shutil.which", return_value="/usr/bin/notify-send"), \
             patch("paperscreen.toasts.subprocess.run") as mock_sub:
            mock_sub.return_value = MagicMock(returncode=0)
            self.assertTrue(toasts.show("Break", "Look away"))
            self.assertEqual(mock_sub.call_args[0][0][0], "notify-send")

        # 4) Real non-EXE config path resolution check for XDG & macOS
        with patch.object(sys, "platform", "linux"), \
             patch.dict(os.environ, {"XDG_CONFIG_HOME": "/tmp/xdg_cfg"}, clear=False):
            got_lin = config.config_dir().replace("\\", "/")
            self.assertEqual(got_lin, "/tmp/xdg_cfg/PaperScreen")
        with patch.object(sys, "platform", "darwin"):
            got_mac = config.config_dir().replace("\\", "/")
            self.assertTrue(got_mac.endswith("Library/Application Support/PaperScreen"), got_mac)


if __name__ == "__main__":
    unittest.main()
