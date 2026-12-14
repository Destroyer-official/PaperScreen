# Changelog

All notable changes to **PaperScreen** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [2.0.0] - 2026-12-14

### Added
- **2D Anisotropic $1/f$ Cortical Stress Tensor & ON/OFF Polarity Hygiene (`pattern_glare.py`, `winlib.py`, `daemon.py`)**: Added 2D radix-2 FFT desktop stress analysis (`analyze_2d_spectrum`, `measure_desktop_2d_stress`, `glare --2d`) extracting anisotropic $1/f$ cone residuals, `dominant_angle_deg`, and daily retinal ON/OFF polarity exposure (`polarity_stats`).
- **Tristable Melanopsin & Skeldon–Dijk Process S Homeostat (`circadian.py`, `daemon.py`)**: Extended the coupled RK4 ODE solver with Emanuel–Do tristable melanopsin photodynamics $(R \leftrightarrow M \leftrightarrow E)$ responding to long-wave spectral ratio ($>580\text{ nm}$ photoreversal), automatic pre-bedtime `amber_photoreversal_assist`, and Skeldon–Dijk sleep pressure (`process_s`, `homeostatic_pressure_pct`) with overnight recovery.
- **Vision-Correcting Display YUV-Luma Tikhonov & Poudel ON-Pathway DX11 Shaders (`shader_engine.py`, `config.py`, `settings_gui.py`)**: Upgraded HLSL `PAPER_PIXEL_SHADER_HLSL` (`128B` `cbuffer`) with zero-chroma-fringing YUV-luma Tikhonov optical pre-compensation (`vcd_diopters`, `vcd_cylinder`, `vcd_axis_deg`, `build_tikhonov_luma_filter`), steerable 2D `aniso_dir` 3 cpd notch, and Poudel (*J. Neurosci.* 2024) ON-pathway bright glyph lift (`on_pathway_boost`), mirrored in CPU fallback and Studio Tab 1 controls.
- **Autonomic Pupillary Hippus & TFOS DEWS III Evaporative Break Adaptation (`ocular.py`, `breaks.py`, `daemon.py`)**: Added `analyze_pupil_hippus` (`0.04–2.0 Hz` LF/HF FFT + `sample_entropy` with strict SNR noise gate), live `pupil_ratio` streaming in `BlinkCompletenessAnalyzer` / `OcularCameraSession`, cumulative ON/OFF minutes + 90-min polarity diversity prompts, and `evaporative_exposure_score` feeding `BreakScheduler.tick()` bounded `[12, 20]` min break adaptation (`paperscreen ocular --hippus`).
- **3-Primary H–K Melanopic Pareto Optimizer & IEEE 1789 TLM Risk (`color_matrix.py`, `backlight.py`, `cli.py`, `settings_gui.py`)**: Added `optimize_melanopic_pareto` (`paperscreen matrix --pareto` + Studio **Pareto Min-mEDI** button) with transparent 3-primary silent-substitution rank bounds, plus `assess_tlm_risk` & `panel_dimming_type` IEEE 1789 / CIE SVM flicker profiling in Studio Tab 3/Tab 4 and `paperscreen doctor`.

---

## [1.1.0] - 2026-12-14

### Added
- **CIE 1931 Colorimetry, Bradford CAT, APCA (WCAG 3.0), & CIE S 026 Metrics** (`color_matrix.py`): Added Planckian/Daylight locus `cct_to_xy`, gamma-calibrated 3x3 Bradford Chromatic Adaptation (`color_science="bradford"`), APCA `0.0.98G-4g` contrast & halation grading, and CIE S 026 sRGB `melanopic_der` telemetry.
- **Brown et al. (2022) Ocular Melanopic EDI Guard** (`color_matrix.py`, `circadian.py`, `config.py`): Added solid-angle eye-level mEDI lux estimation (`estimate_ocular_medi`) and `melanopic_guard` (`<= 10 mEDI lux` during the 3-hour pre-bedtime window).
- **Continuous Solar-Elevation Twilight Engine** (`circadian.py`): Added NOAA solar elevation calculation and $C^2$-continuous Smootherstep twilight ramps (`circadian_continuous`).
- **Windows 11 24H2 CCD Advanced Color & Ambient Light Sensor** (`winlib.py`, `ambient.py`): Added `DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO_2` (`SDR` / `WCG/ACM` / `HDR`) and `SDR_WHITE_LEVEL` nits diagnostics, Windows Night Light conflict detection, and WinRT `LightSensor` lux matching (`paperscreen ambient`).
- **Windows 11 GPU `MHC2` ICC Profile Engine** (`mhc2.py`, `paperscreen profile`): Added pure-Python ICC v4.3 + `MHC2` (`3x4` XYZ matrix + `sf32` 1D LUTs) generator and Windows 11 WCS display association.
- **Hardware DDC/CI VCP RGB Gain & Content-Adaptive Glare Guard** (`winlib.py`, `backlight.py`, `daemon.py`): Added `0x12` contrast & `0x16`/`0x18`/`0x1A` RGB gain inspection (`monitors --vcp`), transactional hardware warmth (`hardware_rgb_gain`), and `<1 ms` pre-composition GDI desktop APL metering (`content_adaptive_dimming`).
- **Integrated Presentation-Aware 20-20-20 + Blink Scheduler & Per-App Profiles** (`breaks.py`, `daemon.py`, `toasts.py`, `tray.py`): Wired `BreakScheduler` directly into `Daemon` with fullscreen/presentation deferral, TFOS slow-blink/visuomotor cues, daily adherence stats, async toast dispatch, High-DPI tray icons, and `app_presets` per-application overrides.
- **Parchment Studio 4-Tab GUI Overhaul** (`settings_gui.py`): Redesigned the settings experience with clickable visual preset swatch cards, live simulated reading & syntax preview card, APCA/mDER/ocular mEDI card, interactive 24-hour circadian curve canvas, live 20-20-20 break action bar, and a dedicated **Hardware & Doctor** tab for on-demand VCP/monitor scans, per-monitor brightness offsets (`-50..+50`), Windows 11 GPU MHC2 ICC install/export/reset, and live diagnostics/repair.
- **Per-Monitor Brightness Offsets** (`config.py`, `backlight.py`, `daemon.py`, `paper_engine.py`): Added `monitor_offsets` schema and offset-aware DDC/CI + WMI brightness application across heterogeneous multi-monitor setups.
- **CIECAM16 Helmholtz–Kohlrausch & CIE 203 Age Transmittance** (`color_matrix.py`, `config.py`): Added Hellwig–Fairchild (2022–2024) H–K brightness-invariant `cam16_hk` color model (`color_science="cam16_hk"`) and Pokorny/CIE 203 crystalline lens yellowing model (`observer_age`, `age_melanopic_correction`, retinal mEDI).
- **Wilkins 1–4 cpd Pattern Glare FFT & DirectX 11 HLSL Spatial Engine** (`pattern_glare.py`, `shader_engine.py`, `winlib.py`): Added pure-Python radix-2 FFT vertical scanline analyzer (`paperscreen glare`, `pattern_glare_guard`) and inbox `d3dcompiler_47.dll`/`d3d11.dll` HLSL compiler (`paperscreen shader`) supporting Swiatczak–Schaeffel Red-in-Focus blue LCA blur, Wilkins 3 cpd stripe notch, ON/OFF smart document-only dark inversion, and static 8x8 spatial Bayer dithering.
- **DirectX 11 GPU Execution & Live Overlay Compositor (`shader_engine.py`, `daemon.py`, `settings_gui.py`)**: Added real `GpuShaderProcessor` offscreen GPU rendering (`process_rgba`, `process_spatial_frame`) with clockwise fullscreen triangle winding & exact `RowPitch` readback, plus opt-in `Dx11OverlayEngine` (DXGI Desktop Duplication + `WDA_EXCLUDEFROMCAPTURE` click-through swapchain with automatic Magnification API fallback) and Studio Tab 1 spatial shader toggles & simulated dark-document preview.
- **Persistent FJK99 + Komal (2026) ODE State (`daemon.py`, `paper_engine.py`, `settings_gui.py`)**: Wired continuous RK4 ODE progression (`ode_state` persisted to `state.json`), live retinal irradiance coupling, `paperscreen status` reporting, and Studio Tab 2 DLMO + Komal gate visualization.
- **Contactless Ocular Bio-Metrics Closed-Loop & CLI (`ocular.py`, `daemon.py`, `cli.py`, `settings_gui.py`)**: Added `winreg` Windows UVC camera enumeration, optional OpenCV capture session (`OcularCameraSession`), `paperscreen ocular` CLI (`--list-cameras`, `--demo`, `--record-ear`), closed-loop dynamic `viewing_distance_cm` coupling, debounced TFOS dry-eye / proximity coaching toasts, and Studio Tab 3 probe & proximity controls.
- **Dynamical FJK99 + Komal (Nature 2026) Circadian ODE, PWM Flicker Floor & Ocular Bio-Metrics** (`circadian.py`, `backlight.py`, `ocular.py`): Added RK4 Process L/P pacemaker solver with Komal et al. (2026) daytime ipRGC depolarization-block gating (`circadian_model="dynamical"`), `monitor_pwm_safe_floor` hardware/matrix luminance split, and 11.7 mm iris pinhole distance + EAR incomplete-blink completeness analyzer.

### Fixed
- **Autostart Duplicate Break Process** (`autostart_helper.py`): Avoided launching a redundant standalone break timer when the daemon is active.
- **Daemon APL Scaling & Detached Settings** (`daemon.py`): Fixed operator precedence in `matrix_for()` so `apl_scale` applies uniformly across presets, synced `hardware_rgb_gain` across preset changes, and detached `CMD_SETTINGS` into its own GUI process.

---

## [1.0.4] - 2026-10-21

### Fixed
- **Daemon Transition Deadlock**: Converted `_transition_lock` to `threading.RLock()` and added generation tracking (`_transition_generation`) to prevent deadlocks when window messages or tray actions are dispatched mid-transition.
- **Hardware State Restoration on Toggle**: Fixed `on_hotkey()` and tray toggle so disabling paper mode restores backlight and ClearType font smoothing without terminating the background daemon, allowing seamless two-way toggling.
- **Hardware EEPROM Protection**: Skipped redundant no-op DDC/CI brightness writes and settling delays when the monitor is already at the target brightness level.
- **Zero-CPU Idle Waiting**: Replaced 25 Hz busy-polling loop with `MsgWaitForMultipleObjects(..., QS_ALLINPUT)`, eliminating idle CPU usage while waking with sub-millisecond latency.
- **State Journal Resilience**: Restricted `.corrupt` backup quarantine strictly to `ValueError` (corrupted JSON) rather than transient `OSError` (antivirus or file sharing locks). Added `flush()` and `os.fsync()` before atomic file replacement.
- **Configuration Crash Resilience**: Added `TypeError` handling and safe numeric conversions in `config._validate()` to prevent crashes when values are `None` or invalid types. Added `utc_offset_hours` to default schema.
- **Session-Only Font Smoothing**: Removed `SPIF_UPDATEINIFILE` from `winlib.set_font_smoothing_type()`, ensuring font smoothing modifications are session-bound and do not alter the user's permanent registry defaults.
- **Multi-Monitor Fullscreen Detection**: Integrated `SHQueryUserNotificationState` and per-monitor geometry checks via `MonitorFromWindow`.
- **Standalone Binary Packaging**: Added `--onefile` to `build_exe.py` and updated release workflow checksum generation for standard `sha256sum -c` compatibility.
- **Exported Symbols (`__all__`)**: Corrected module exports across `color_matrix.py`, `paper_engine.py`, and `daemon.py`.

### Changed
- **Documentation & Color Calibration**: Replaced outdated prototype values in documentation with measured matrix outputs (Paper white `#EAC5A8`, Paper black `#15120F`), clarified paper-balanced luma weights, and refined scientific context.
- **Test Suite**: Expanded test suite to 74 automated unit, reliability, and transactional tests with 100% pass rate.

---

## [1.0.3] - 2026-10-20

### Added
- **NOAA Astronomical Solar Circadian Engine (`circadian.py`)**: Computes exact astronomical sunrise and sunset times offline using Meeus solar geometry equations from system timezone or configured GPS coordinates.
- **Amber Candle Preset**: 2200 K warm amber reading profile with significant blue-channel attenuation.
- **Preset Cycling Hotkey**: Global hotkey `Ctrl+Alt+N` and CLI commands `paperscreen cycle` / `paperscreen next` to cycle presets on the fly.
- **Hue-Preserving Inverted Paper**: Dark paper mode with cross-channel coupling designed to invert background/foreground luminance while maintaining chromatic syntax distinction.

---

## [1.0.2] - 2026-10-20

### Fixed
- **Tkinter Python 3.14 Compatibility**: Used list-based tracking for slider labels to resolve unhashable type issues in Python 3.14 runtime.
- **Tray LOWORD Masking**: Masked `wparam & 0xFFFF` on `WM_COMMAND` dispatch to avoid integer overflow and missing attribute errors.

---

### Added
- **Visual Preferences & Calibration GUI (`settings_gui.py`)**: Zero-dependency Tkinter dialog for fine-tuning Kelvin, desaturation, black floor, white ceiling, contrast, circadian backlight targets, 20-20-20 breaks, and excluded apps with live instant preview.
- **CLI `toggle` Subcommand**: Added `paperscreen toggle` to flip the paper display state on or off instantly from scripts, Stream Decks, or hotkey daemons.
- **CLI `settings` Subcommand & Flag**: Added `paperscreen settings` and `paperscreen config --gui` to launch the preferences GUI directly.
- **Expanded Test Coverage**: Extended production unit test suite to 41 comprehensive tests with 100% pass rate.

### Fixed
- **Win32 GUID & LRESULT Types**: Implemented explicit ctypes `GUID` and pointer-sized `LRESULT` structures in `tray.py` to ensure reliable compatibility across all Python 3.10+ Windows runtimes.
- **System Tray Preferences Hook**: Added direct "Preferences & Settings..." menu item to the system tray context menu.

---

## [1.0.0] - 2026-10-19

### Added
- **Native Win32 System Tray**: Zero-dependency `Shell_NotifyIconW` desktop interface with live dynamic context menu (presets, backlight, breaks, autostart, diagnostics).
- **In-Memory High-DPI Tray Icon**: 16x16 parchment paper icon dynamically generated via GDI DIB sections without requiring external asset files.
- **Explorer Crash Recovery**: Intercepts Windows `TaskbarCreated` broadcast message to automatically recreate the tray icon if `explorer.exe` crashes or restarts.
- **Sleep & Power Event Synchronization**: Intercepts `WM_POWERBROADCAST` to reapply the color matrix and restore hardware backlight levels upon system wake from sleep/hibernate.
- **Topology Change Detection**: Intercepts `WM_DISPLAYCHANGE` to re-query display geometry and refresh active transforms.
- **Dual Hardware Backlight Control**: Added WMI (`WmiMonitorBrightnessMethods`) fallback for internal laptop displays alongside DDC/CI (`dxva2.dll`) for external monitors.
- **Advanced Color & HDR Awareness**: Implemented Windows CCD API integration (`QueryDisplayConfig` / `DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO`) to diagnose HDR/WCG states in `doctor`.
- **New Presets**:
  - `warm_reading` (3200 K, 40% desaturation, gentle contrast compression for PDFs and documentation).
  - `eink_warm` (4200 K amber monochrome Kindle Paperwhite warm light emulation).
  - `inverted_paper` (Dark charcoal `#1C1A18` background with warm parchment `#E8DFC8` text).
- **Auto-Pause for Fullscreen & Excluded Apps**: Detects when full-screen games, media players, or color-sensitive software (e.g. Photoshop, Figma) are active, temporarily reverting the screen to identity until unfocused.
- **Diagnostic Logging Subsystem**: Lightweight rotating file logger writing to `%APPDATA%\PaperScreen\paperscreen.log` with `paperscreen log` CLI command.
- **OS-Level Named Mutex**: Implemented `Local\PaperScreenDaemonSingleInstanceMutex` to prevent concurrent daemon collisions.
- **Atomic File Operations**: Safe `os.replace` transactions for `config.json` and `state.json` to prevent file corruption during unexpected power loss.
- **Standalone Binary Packaging**: Created PyInstaller build automation (`build_exe.py`) generating a 2.1 MB self-contained `PaperScreen.exe`.
- **Automated CI/CD Workflows**: Added GitHub Actions workflows for continuous integration and automated release asset publishing.
- **Production Test Suite**: Expanded unit tests to 37 test cases with 100% pass rate.

### Fixed
- **ClearType Font Smoothing Broadcast Bug**: Added `SPIF_UPDATEINIFILE | SPIF_SENDCHANGE` flags to `SystemParametersInfoW(SPI_SETFONTSMOOTHINGTYPE)` so top-level windows re-render font smoothing immediately without sign-out.
- **Timer Overflow Bug**: Replaced 32-bit `GetTickCount()` in idle calculations with 64-bit `GetTickCount64()` to prevent integer wrap-around on systems running past 49.7 days of uptime.
- **Multi-Monitor Identifier Collisions**: Unique compound keying (`name #index`) prevents identical monitor models from overwriting each other's remembered brightness states.
- **Relative Import Failure in Frozen Executable**: Enabled absolute import fallback in `paperscreen/__main__.py` to support PyInstaller frozen binaries.
