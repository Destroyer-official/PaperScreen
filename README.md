# PaperScreen

A zero-dependency Windows display comfort, circadian metrology, and paper-reading engine.

[![CI](https://github.com/Destroyer-official/PaperScreen/actions/workflows/ci.yml/badge.svg)](https://github.com/Destroyer-official/PaperScreen/actions)
[![Release](https://img.shields.io/github/v/release/Destroyer-official/PaperScreen?include_prereleases&color=blue)](https://github.com/Destroyer-official/PaperScreen/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python: 3.11+](https://img.shields.io/badge/python-3.11+-brightgreen.svg)](https://www.python.org/)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6.svg)](https://www.microsoft.com/windows)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20runtime%20pkgs-success.svg)](#installation)

---

## Overview

Emissive displays drive high peak luminance, specular white backgrounds, and saturated primaries that trigger glare halation, reduced blink rates, ocular surface dryness, and evening circadian suppression during long reading or coding sessions.

**PaperScreen** transforms Windows desktops at the OS composition, hardware monitor, and typography layers with **zero third-party runtime dependencies**:

1. **OS-Wide 5x5 Color Matrix Engine (`MagSetFullscreenColorEffect`)**: Maps harsh pure black (`#000000`) to soft charcoal (`#15120F`), compresses peak white (`#FFFFFF`) to warm parchment (`#EAC5A8`), desaturates jarring primaries, and supports calibrated **CIE 1931 Bradford CAT** (`color_science = "bradford"`) and **CIECAM16 + Hellwig–Fairchild Helmholtz–Kohlrausch (H–K)** (`color_science = "cam16_hk"`) brightness invariance.
2. **Real-Time Perceptual & Age-Personalized Circadian Metrology**: Computes **W3C APCA (WCAG 3.0)** readability polarity/contrast ($L_c$) + halation warnings, **CIE S 026:2018** **mDER**, **Pokorny / CIE 203** crystalline lens aging (`observer_age`), **3-Primary H–K Melanopic Pareto Optimization** (`paperscreen matrix --pareto`), **2D Anisotropic $1/f$ Cortical Stress Tensor & ON/OFF Polarity** (`paperscreen glare --2d`), **Forger–Jewett–Kronauer + Komal (*Nature* 2026) + Tristable Melanopsin $(R \leftrightarrow M \leftrightarrow E)$ & Skeldon–Dijk Process S** circadian/sleep ODE (`circadian_model = "dynamical"`), and **IEEE 1789 / CIE SVM** panel dimming risk (`assess_tlm_risk`).
3. **Dual-Channel Hardware Backlight, VCP RGB Gain & Ambient Matching**: Controls external monitor luminance (`0–100%`) and optional hardware RGB gains (`VCP 0x16`/`0x18`/`0x1A`) over **VESA DDC/CI**, internal laptop panels via **WMI**, per-monitor brightness offsets (`monitor_offsets`), **IEEE 1789 PWM Floor Profiling** (`panel_dimming_type`, `monitor_pwm_safe_floor`), and optional **Windows Ambient Light Sensor (ALS)** matching (`ambient_auto_brightness`).
4. **Windows 11 GPU `MHC2` ICC v4.3 Profile Engine**: Pure-Python ICC v4.3 + Microsoft `MHC2` (`3x4` XYZ matrix + `sf32` 1D LUTs) writer and Windows Color System (`mscms.dll`) association for 10-bit/HDR-ready per-display calibration (`paperscreen profile`).
5. **Session-Bound Grayscale Typography & DEWS III Adaptive Breaks**: Switches ClearType subpixel rendering to clean grayscale (`SPIF_SENDCHANGE`, never altering permanent registry defaults) and runs an idle-aware, fullscreen-deferring break scheduler inside the resident daemon with **TFOS DEWS III** evaporative stress adaptation (`[12–20]` min bounded), daily adherence stats, and slow-blink cues.
6. **DirectX 11 Spatial Shaders & Contactless Ocular Bio-Metrics**: Opt-in inbox `d3dcompiler_47.dll` + `d3d11.dll` HLSL spatial pipeline (`GpuShaderProcessor` & `Dx11OverlayEngine` via `IDXGIOutputDuplication` + `WDA_EXCLUDEFROMCAPTURE`) implementing **YUV-Luma Tikhonov Optical Pre-Compensation** (`vcd_diopters` $\in [-2.0, +2.0]$, zero chroma fringing), Swiatczak–Schaeffel blue LCA blur, steerable 2D $1/f$ 3 cpd stripe notch, smart doc-only dark inversion, **Poudel ON-Pathway Glyph Boost** (`on_pathway_boost`), and static 8x8 Bayer dithering, paired with closed-loop 11.7 mm iris distance, EAR incomplete-blink coaching, and SNR-gated **`0.04–2.0 Hz` pupillary hippus + SampEn** (`paperscreen ocular --hippus`).

> **Evidence-Based Ergonomics**: Peer-reviewed clinical syntheses (including the 2023 Cochrane Systematic Review and TFOS Lifestyle Report 2023) demonstrate that digital eye strain arises primarily from tear-film evaporation/incomplete blinking, accommodation fatigue, and display-to-surround luminance mismatch — not optical blue wavelength toxicity alone. PaperScreen pairs **ambient/glare attenuation and structured blink + 20-20-20 micro-breaks** with **CIE S 026 / Brown 2022 evening melanopic hygiene**.

---

## Color Presets

Positive polarity (dark ink on warm parchment) maximizes reading speed and visual acuity for daylight and office lighting; `inverted_paper` swaps background polarity while retaining relative syntax hue discrimination.

| Preset | Target CCT | Desaturation | Black Floor | White Ceiling | Best For |
|---|---|---|---|---|---|
| `paper` *(default)* | ~4400 K | 65% | 0.10 | 0.90 | Daylight technical reading, docs, and coding (`#15120F` on `#EAC5A8`) |
| `sepia` | ~3600 K | 70% | 0.12 | 0.86 | Afternoon study and long-form prose |
| `warm_reading` | ~3000 K | 55% | 0.12 | 0.84 | Dim indoor reading with richer syntax warmth |
| `eink` | 6500 K | 100% | 0.08 | 0.92 | Strictly achromatic monochrome grayscale ($R = G = B$) |
| `eink_warm` | ~4000 K | 100% | 0.08 | 0.90 | Warm e-reader matte paperwhite simulation |
| `amber_candle` | ~2200 K | 75% | 0.08 | 0.82 | Pre-bedtime amber protection with ~85–90% melanopic cut |
| `nightpaper` | ~3200 K | 60% | 0.07 | 0.72 | Late-night work with 0.85 software luminance scaling |
| `inverted_paper` | ~4400 K | 20% | 0.10 | 0.90 | Dark paper background preserving chromatic syntax tags |
| `custom` | Configurable | Configurable | Configurable | Configurable | Real-time tuning in Parchment Studio GUI |
| `auto` | Dynamic | Dynamic | Dynamic | Dynamic | $C^2$-continuous twilight transition + optional Brown `<=10 mEDI lx` guard |

---

## Installation

### Option A: Standalone Windows Executable (No Python Required)
1. Download `PaperScreen.exe` from the [Latest Release](https://github.com/Destroyer-official/PaperScreen/releases).
2. Run directly from PowerShell or Command Prompt:
   ```powershell
   .\PaperScreen.exe on
   ```

### Option B: Install via `pip`
```powershell
pip install git+https://github.com/Destroyer-official/PaperScreen.git
paperscreen on
```

### Option C: Run from Source (Zero External Dependencies)
```powershell
git clone https://github.com/Destroyer-official/PaperScreen.git
cd PaperScreen
python -m paperscreen on
```

---

## Parchment Studio GUI

Launch the built-in 4-tab Tkinter calibration workspace (no third-party GUI packages required):

```powershell
paperscreen settings
# Or
paperscreen config --gui
```

- **Tab 1 — `Display & Matrix`**: 10 clickable visual preset swatch cards (live-recolored per Color Model), `Classic` / `Bradford CAT` / `CAM16 H-K` color model selector, **DX11 Spatial Shaders & Optical Strip** (`LCA Blue Defocus`, `Smart Doc Dark`, `ON-Pathway Boost`, `Live DX11 Overlay`, **VCD Optics** Sphere/Cyl/Axis D, and **Pareto Min-mEDI** solver), Invert Dark Paper toggle, live **Simulated Reading & Syntax Code Preview** card, and real-time **APCA $L_c$ / WCAG / mDER / Retinal mEDI** telemetry.
- **Tab 2 — `Circadian & Apps`**: Day/night backlight sliders, interactive **24-hour Circadian Curve** (showing twilight ramp, Brown `<= 10 lx` melatonin protection band, FJK99 DLMO marker, Komal 2026 gate, **Skeldon–Dijk Process S** pressure %, and **tristable `|M>`** state), opt-in NOAA solar timing, `classic` / `dynamical` circadian selector, hardware VCP RGB gain, content-adaptive APL & 2D $1/f$ pattern glare guards, Ambient Light Sensor check, fullscreen auto-pause, excluded apps, and per-app presets (`app_presets`).
- **Tab 3 — `Breaks & Ergonomics`**: Presentation-aware DEWS III adaptive 20-20-20 timer intervals, TFOS slow complete blink cues, daily adherence counters with **Take Break Now** action, ClearType grayscale font smoothing toggle, hotkey control, CIE 203 observer age, **Panel Dimming Profile (IEEE 1789)** selector with live safe PWM floor recommendation, viewing-distance / diagonal geometry, and **Contactless Ocular Telemetry (11.7 mm Iris + EAR)** controls.
- **Tab 4 — `Hardware & Doctor`**: Non-blocking DDC/CI & WMI monitor scan showing live VCP Contrast/RGB gains with per-monitor brightness offset spinboxes (`-50%` to `+50%`), Windows 11 GPU `MHC2` ICC profile install/export/reset controls, and live Windows display diagnostics (including 2D $1/f$ stress + ON/OFF polarity, tristable ODE, and TLM risk) & repair.

---

## Desktop Integration & CLI

### Global Hotkeys & System Tray
- **`Ctrl + Alt + P`**: Instant toggle on/off (restores brightness and font smoothing without exiting daemon).
- **`Ctrl + Alt + N`**: Cycle presets (`Paper` -> `Sepia` -> `Warm Reading` -> `E-Ink` -> `E-Ink Warm` -> `Amber Candle` -> `Night Paper` -> `Inverted Paper`).
- **System Tray Icon**: Left-click for menu, double-click to toggle, right-click for presets, backlight levels (`25%`–`100%`), breaks (`Take Break Now`, `Snooze 30m`), font smoothing, and Studio Settings.

### CLI Command Reference

| Command | Description |
|---|---|
| `paperscreen on [--preset NAME] [--no-backlight]` | Start resident daemon, apply paper mode, and register system tray |
| `paperscreen off` | Revert display to neutral identity, restore backlight/ClearType/RGB gains, and exit |
| `paperscreen toggle` | Toggle active paper mode state on the resident daemon |
| `paperscreen cycle` (alias `next`) | Advance to the next preset cleanly |
| `paperscreen status` | JSON report of engine state, PID, ergonomics (APCA/mDER/mEDI), circadian phase, and break stats |
| `paperscreen settings` | Launch Parchment Studio calibration window |
| `paperscreen monitors [--vcp]` | Enumerate DDC/CI and WMI displays plus VESA VCP contrast (`0x12`) & RGB gains (`0x16/18/1A`) |
| `paperscreen circadian` | Report offline NOAA solar elevation, twilight blend, melatonin protection state, and targets |
| `paperscreen ambient` | Read Windows Ambient Light Sensor (lux) and recommended brightness |
| `paperscreen matrix [--preset P] [--science S] [--age Y] [--pareto]` | Print 5x5 matrix, APCA $L_c$, mDER, CIE 203 retinal mEDI, or solve 3-primary H-K Pareto optimum |
| `paperscreen glare [--2d]` | Measure live desktop Wilkins 1–4 cpd spectrum or 2D $1/f$ cone stress + ON/OFF polarity |
| `paperscreen shader` | Compile and verify DirectX 11 HLSL spatial filter pipeline (VCD Tikhonov / LCA / steerable notch / ON-boost / dither) |
| `paperscreen ocular [--list-cameras \| --demo \| --hippus]` | Query UVC cameras, run iris-distance & EAR blink simulation, or SNR-gated `0.04–2 Hz` hippus trace |
| `paperscreen profile --list \| --apply \| --export PATH \| --reset` | Inspect CCD targets or generate/associate pure-Python ICC v4.3 `MHC2` profiles |
| `paperscreen doctor [--repair]` | Run API/DDC/Windows 11 HDR & ACM/Night Light/ALS checks or repair stuck hardware/journal state |
| `paperscreen break [--detached] [--once]` | Run standalone 20-20-20 reminder or detached break worker |
| `paperscreen autostart --enable \| --disable` | Manage `HKCU\...\Run` login entry |
| `paperscreen config --show \| --get K \| --set K=V \| --gui` | Inspect, update, or visually edit persistent config |
| `paperscreen log [--lines N] [--clear]` | View or clear `%APPDATA%\PaperScreen\paperscreen.log` |

---

## Configuration & Architecture

Configuration is stored cleanly in `%APPDATA%\PaperScreen\config.json` (see [DOCUMENTATION.md](DOCUMENTATION.md) for full schema details, including `app_presets`, `monitor_offsets`, `color_science`, `melanopic_guard`, `shader_compositor`, `vcd_diopters`, `vcd_cylinder`, `vcd_axis_deg`, `on_pathway_boost`, `lca_blue_defocus`, `smart_document_dark`, `circadian_model`, `panel_dimming_type`, `ocular_telemetry`, `hardware_rgb_gain`, `content_adaptive_dimming`, and `ambient_auto_brightness`).

### Engineering Guarantees
- **Session-Bound Magnification API**: DWM tears down process transforms automatically upon exit; emergency cleanup (`paperscreen doctor --repair`) resets matrix, DDC brightness, VCP RGB gains, ClearType smoothing, and MHC2 associations transactionally.
- **Workstation Lock Isolation**: Listens for `WM_WTSSESSION_CHANGE` via `wtsapi32.dll` to neutralize the matrix on lock (`Win+L` / secure desktop / Windows Hello) and restore upon unlock.
- **0% Idle CPU Event Loop**: Uses `MsgWaitForMultipleObjects(..., QS_ALLINPUT)` with re-entrant `threading.RLock()` and generation counters so animations never collide with tray commands.
- **Fail-Closed Cross-Process State Journal**: `%APPDATA%\PaperScreen\state.json` is guarded by Windows Named Mutex `Local\PaperScreenJournalMutex` (5 s timeout) and atomic `os.fsync()` + `os.replace()` swaps.
- **Sleep / Wake & Explorer Recovery**: Re-syncs color and backlight on `WM_POWERBROADCAST` (`PBT_APMRESUMEAUTOMATIC`) and re-adds the tray icon on `TaskbarCreated`.

---

## Hardware Compatibility & Advisories

- **DDC/CI Requirements**: External monitor brightness and VCP RGB gain control require DDC/CI enabled in the monitor OSD over DisplayPort, HDMI, or USB-C DP Alt Mode. Docks/adapters that strip I2C fall back gracefully to software luminance/matrix control.
- **Multi-Monitor Calibration**: `MagSetFullscreenColorEffect` applies at the virtual desktop composition level; combine `monitor_offsets` (independent DDC/WMI luminance trimming) and per-display `paperscreen profile --apply` (`MHC2`) for heterogeneous multi-monitor setups.
- **Windows Night Light & HDR**: Avoid running Windows Night Light alongside PaperScreen so two warmth transforms do not stack (`paperscreen doctor` checks this automatically). Under Windows 11 HDR, prefer `paperscreen profile --apply` (`MHC2`) for GPU-native LUT/matrix transformation.

---

## Building & Testing

```powershell
# Run full test suite (pytest or stdlib unittest)
python -W default -m pytest -v
python -m unittest discover -s tests

# Build standalone single-file executable (requires PyInstaller for packaging only)
python build_exe.py
```

*142 automated tests covering colorimetry/APCA/CIE 203/CAM16 H-K metrology & 3-primary Pareto optimization, 2D anisotropic $1/f$ Pattern Glare FFT & ON/OFF polarity, tristable melanopsin & Skeldon–Dijk Process S + FJK99/Komal circadian ODE, DirectX 11 HLSL shaders (YUV Tikhonov VCD, steerable notch, ON-boost & DXGI overlay), SNR-gated hippus & DEWS III break adaptation, IEEE 1789 TLM profiling, Win32 struct layouts, DDC/WMI offsets, ICC/MHC2 generation, CLI flags, daemon lifecycle, and Parchment Studio GUI interactions.*

---

## License

Distributed under the [MIT License](LICENSE). Copyright (c) 2026 PaperScreen Contributors.
