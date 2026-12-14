# PaperScreen

A zero-dependency cross-platform display comfort, computational optics, circadian photobiology, and paper-reading engine for **Windows, macOS, Linux, and POSIX systems**.

[![CI](https://github.com/Destroyer-official/PaperScreen/actions/workflows/ci.yml/badge.svg)](https://github.com/Destroyer-official/PaperScreen/actions)
[![Release](https://img.shields.io/github/v/release/Destroyer-official/PaperScreen?include_prereleases&color=blue)](https://github.com/Destroyer-official/PaperScreen/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python: 3.11+](https://img.shields.io/badge/python-3.11+-brightgreen.svg)](https://www.python.org/)
[![Platforms: Windows | macOS | Linux](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-0078D6.svg)](#platform-setup--user-guides-windows-macos-linux--other-systems)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20runtime%20pkgs-success.svg)](#installation)

---

## Table of Contents

1. [Overview & Evidence Base](#overview--evidence-base)
2. [Installation](#installation)
3. [Platform Setup & User Guides (Windows, macOS, Linux & Other Systems)](#platform-setup--user-guides-windows-macos-linux--other-systems)
   - [Windows 10 & Windows 11](#windows-10--windows-11-full-stack-exe-or-python)
   - [macOS (Apple Silicon & Intel)](#macos-darwin--apple-silicon--intel)
   - [Linux (X11 & Wayland)](#linux-x11--wayland--ubuntu--debian--fedora--arch)
   - [Other Systems (BSD, WSL, ChromeOS & Headless POSIX)](#other-systems-bsd-wsl-chromeos-crostini--headless-posix)
4. [User Guide: Beginner (Zero-Config Daily Comfort)](#user-guide-beginner-zero-config-daily-comfort)
5. [User Guide: Intermediate (Parchment Studio GUI Calibration)](#user-guide-intermediate-parchment-studio-gui-calibration)
6. [User Guide: Expert (CLI Automation, Shaders, Ocular Bio-Metrics & Multi-Monitor)](#user-guide-expert-cli-automation-shaders-ocular-bio-metrics--multi-monitor)
7. [Complete Mathematical Models & Algorithms](#complete-mathematical-models--algorithms)
   - [6.1 5x5 Color Transform, Bradford CAT & CIECAM16 H-K Lightness](#61-5x5-color-transform-bradford-cat--ciecam16-h-k-lightness)
   - [6.2 Perceptual Contrast (W3C APCA & WCAG 2.x)](#62-perceptual-contrast-w3c-apca--wcag-2x)
   - [6.3 CIE S 026 mDER, CIE 203 Observer Age, Ocular mEDI & 3-Primary Pareto Solver](#63-cie-s-026-mder-cie-203-observer-age-ocular-medi--3-primary-pareto-solver)
   - [6.4 NOAA Solar Geometry & Dynamical FJK99 + Komal 2026 + Tristable Melanopsin + Process S ODE](#64-noaa-solar-geometry--dynamical-fjk99--komal-2026--tristable-melanopsin--process-s-ode)
   - [6.5 1D & 2D FFT Cortical Pattern Glare (`1/f` Stress Tensor) & ON/OFF Polarity](#65-1d--2d-fft-cortical-pattern-glare-1f-stress-tensor--onoff-polarity)
   - [6.6 DirectX 11 HLSL Spatial Pipeline & YUV-Luma Tikhonov Pre-Compensation](#66-directx-11-hlsl-spatial-pipeline--yuv-luma-tikhonov-pre-compensation)
   - [6.7 Contactless Ocular Bio-Metrics, Pupillary Hippus & TFOS DEWS III Break Adapter](#67-contactless-ocular-bio-metrics-pupillary-hippus--tfos-dews-iii-break-adapter)
   - [6.8 IEEE 1789 / CIE TLM Hardware Flicker Floor Splitting](#68-ieee-1789--cie-tlm-hardware-flicker-floor-splitting)
8. [Architecture, Hardware Compatibility & Troubleshooting](#architecture-hardware-compatibility--troubleshooting)
9. [Building & Testing](#building--testing)

---

## Overview & Evidence Base

Emissive LCD/OLED monitors emit harsh specular `#FFFFFF` glare, deep `#000000` crush, high-contrast periodic text rows around `3 cpd` (cycles per degree), and short-wavelength radiation into late evening hours. PaperScreen transforms the Windows visual stack across **three coordinated layers** with **zero third-party runtime dependencies**:

1. **OS Composition & Spatial Shaders**: Applies either a zero-overhead `5x5` Windows Magnification API matrix or an opt-in **DirectX 11 HLSL spatial shader overlay** (`IDXGIOutputDuplication` + `WDA_EXCLUDEFROMCAPTURE`) capable of pixel-neighborhood filtering (optical defocus pre-compensation, selective white-document dark mode, blue chromatic blur, oriented stripe damping, and static spatial dithering).
2. **Hardware Backlight & GPU Color Profiles**: Directly synchronizes external monitors via **VESA DDC/CI** (`0x10` luminance + optional `0x12` contrast & `0x16/0x18/0x1A` RGB gains), internal laptop panels via **WMI**, per-monitor brightness offsets, **IEEE 1789 PWM flicker-floor protection**, Ambient Light Sensor matching, and **Windows 11 `MHC2` ICC v4.3** calibration profiles.
3. **Closed-Loop Circadian & Ocular Ergonomics**: Combines presentation-aware **20-20-20 + blink** breaks (with **TFOS DEWS III** evaporative adaptation), **2D `1/f` cortical stress** monitoring, **NOAA + FJK99 + Komal 2026 + Tristable Melanopsin + Process S** circadian tracking, and opt-in **11.7 mm iris distance + EAR + `0.04-2.0 Hz` hippus** webcam telemetry.

> **Clinical Grounding**: Systematic clinical evidence (Cochrane 2023; TFOS DEWS II/III 2023–2025) establishes that digital eye strain stems primarily from tear-film evaporation during incomplete blinking, glare/surround mismatch, visual pattern stress, and accommodative load — while evening melanopsin activation shifts circadian phase and suppresses melatonin. PaperScreen addresses **both** pathways without making unsupported medical claims.

---

## Installation

### Option A — Standalone Windows Executable (Fastest for Beginners)
No Python installation required:
1. Download `PaperScreen.exe` from the [Latest Release](https://github.com/Destroyer-official/PaperScreen/releases).
2. Place it anywhere (e.g., `C:\Tools\PaperScreen.exe`) and run in PowerShell:
   ```powershell
   .\PaperScreen.exe on
   ```

### Option B — Install Python Package via `pip`
```powershell
pip install git+https://github.com/Destroyer-official/PaperScreen.git
paperscreen on
```

### Option C — Run Without EXE (Source, Windows `pip`, Linux & macOS)
```powershell
git clone https://github.com/Destroyer-official/PaperScreen.git
cd PaperScreen
python -m paperscreen on        # Windows, Linux, or macOS (zero external dependencies!)
```
Platform capability matrix via **`os_display.py`**:
- **Windows 10 / 11**: Full 5x5 DWM `MagSetFullscreenColorEffect`, DX11 HLSL spatial overlay (`GpuShaderProcessor`/`Dx11OverlayEngine`), DDC/CI + WMI backlight & VCP RGB gains, Windows 11 `MHC2` ICC association, ClearType smoothing, and WinRT toasts.
- **macOS (`darwin`)**: Native **CoreGraphics `CGSetDisplayTransferByTable` (256-entry RGB LUTs)** for `on`/`off`/`cycle`/`toggle`/Studio live previews + `CGDisplayRestoreColorSyncSettings` on restore, `osascript` break notifications, and ColorSync ICC `.icm` export (`profile --export`).
- **Linux (`X11` / `Wayland`)**: Native **X11 RandR 256-entry 16-bit CRTC gamma LUTs (`libXrandr.so.2`)**, automatic `xrandr --gamma/--brightness` fallback, Wayland (`hyprsunset` / `gammastep`) or pure-Python ICC v4 export (`profile --export`), `/sys/class/backlight/*` laptop brightness read/write, `notify-send` break reminders, XDG config (`~/.config/PaperScreen`), and POSIX background daemon (`daemon.pid`).

*(Replace `paperscreen` with `.\PaperScreen.exe` or `python -m paperscreen` in any command below depending on your install method.)*

---

## Platform Setup & User Guides (Windows, macOS, Linux & Other Systems)

Choose the section matching your operating system for installation notes, native display transform backends, hardware brightness setup, and login autostart.

### Windows 10 & Windows 11 (Full Stack: EXE or Python)

1. **Install & Run**:
   - **Standalone EXE**: Download `PaperScreen.exe` and run `.\PaperScreen.exe on`.
   - **Without EXE**: `pip install git+https://github.com/Destroyer-official/PaperScreen.git` then `paperscreen on` (or `python -m paperscreen on` from source).
2. **Display & Hardware Controls**:
   - **Color Transform**: Uses Windows `Magnification.dll` (`MagSetFullscreenColorEffect`) by default for 5x5 matrices, or opt-in DirectX 11 spatial shaders (`paperscreen config --set shader_compositor=true`) for YUV-luma VCD sharpening, blue LCA defocus, steerable 3 cpd notch filtering, ON-pathway glyph lift, and static Bayer dithering.
   - **Monitor Brightness**: External monitors require **DDC/CI** enabled in the monitor OSD (`paperscreen monitors --vcp`); internal laptops use WMI automatically.
   - **HDR / Wide Color Gamut (WCG)**: Avoid stacking **Windows Night Light** (`Settings -> System -> Display -> Night light` off). Under active HDR, apply Windows 11 GPU calibration: `paperscreen profile --apply --target 0 --hdr`.
3. **Daily Shortcuts & Autostart**:
   - System Tray icon + Global Hotkeys (`Ctrl+Alt+P` toggle, `Ctrl+Alt+N` cycle preset).
   - Enable login startup cleanly: `paperscreen autostart --enable`.
   - Config & Logs location: `%APPDATA%\PaperScreen\config.json` and `state.json`.
   - Emergency restore: `paperscreen doctor --repair`.

---

### macOS (`darwin` — Apple Silicon & Intel)

1. **Install (Python 3.11+)**:
   ```bash
   python3 -m pip install git+https://github.com/Destroyer-official/PaperScreen.git
   # Or run from source:
   python3 -m paperscreen on
   ```
   *(If using Homebrew Python and Studio GUI `paperscreen settings`, install Tk if omitted: `brew install python-tk`.)*
2. **Live Display & ColorSync Behavior**:
   - **CoreGraphics LUTs**: `paperscreen on`, `cycle`, `toggle`, and Studio GUI sliders write 256-entry RGB transfer tables directly to every active display via `CoreGraphics` (`CGSetDisplayTransferByTable`), preserving parchment ceiling, warm CCT, charcoal floor lift, and `inverted_paper` polarity!
   - **Instant Restore**: `paperscreen off` or `paperscreen doctor --repair` restores Apple's exact ColorSync profiles (`CGDisplayRestoreColorSyncSettings`).
   - **Static ColorSync `.icm` Export**: Generate an ICC v4 profile to load inside **System Settings -> Displays -> Color Profile**:
     ```bash
     paperscreen profile --preset warm_reading --export ~/Library/ColorSync/Profiles/PaperScreen.icm
     ```
   - **Note on macOS Night Shift / True Tone**: Turn off Night Shift / f.lux while running PaperScreen so LUT transforms do not double-stack.
3. **Break Notifications & Config Path**:
   - 20-20-20 + blink reminders dispatch natively via AppleScript (`osascript`).
   - Config lives at `~/Library/Application Support/PaperScreen/config.json`.
4. **Optional Login Autostart (`launchd`)**:
   Save to `~/Library/LaunchAgents/io.paperscreen.daemon.plist` and load with `launchctl load ~/Library/LaunchAgents/io.paperscreen.daemon.plist`:
   ```xml
   <?xml version="1.0" encoding="UTF-8"?>
   <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
   <plist version="1.0"><dict>
     <key>Label</key><string>io.paperscreen.daemon</string>
     <key>ProgramArguments</key><array><string>/usr/bin/env</string><string>paperscreen</string><string>daemon</string></array>
     <key>RunAtLoad</key><true/>
   </dict></plist>
   ```

---

### Linux (`X11` & `Wayland` — Ubuntu / Debian / Fedora / Arch)

1. **Install (Zero External `pip` Dependencies)**:
   ```bash
   python3 -m pip install --no-deps git+https://github.com/Destroyer-official/PaperScreen.git
   ```
   Optional OS packages only if your minimal distro omits them:
   - Ubuntu / Debian: `sudo apt install python3-tk libnotify-bin x11-xserver-utils` *(for Studio GUI, desktop break toasts, and `xrandr` fallback)*
   - Fedora: `sudo dnf install python3-tkinter libnotify xrandr`
   - Arch: `sudo pacman -S tk libnotify xorg-xrandr`
2. **X11 (`DISPLAY` set — Xorg / Xwayland)**:
   - Run `paperscreen on` or `paperscreen settings` directly!
   - PaperScreen loads `libXrandr.so.2` via `ctypes` and pushes 256-entry 16-bit RGB CRTC gamma LUTs (`XRRSetCrtcGamma`), supporting **all presets including `inverted_paper`, circadian `auto` curves, and live Studio slider preview**. If `libXrandr.so.2` is missing, it falls back cleanly to `xrandr --output ... --gamma R:G:B --brightness L`.
3. **Wayland (`WAYLAND_DISPLAY` set — Hyprland / Sway / GNOME / KDE)**:
   - **Hyprland / wlroots (`hyprsunset` or `gammastep`)**: `paperscreen on` updates live screen warmth automatically when `hyprctl` (`hyprsunset`) or `gammastep` is available.
   - **GNOME / KDE / Pure Wayland ICC Workflow**: Wayland restricts raw global gamma tables from unprivileged apps; generate a standard ICC v4 profile and load it cleanly via `colormgr` / GNOME Settings -> Color / KDE Display Color Profile / `dispwin`:
     ```bash
     paperscreen matrix --pareto
     paperscreen profile --preset warm_reading --export ~/.local/share/icc/paperscreen.icm
     ```
4. **Laptop Backlight (`/sys/class/backlight/*`) Permissions**:
   - Reading backlight via `paperscreen monitors` works immediately. To let `paperscreen on`/`off` adjust internal laptop backlight without `sudo`, add a standard `video` group rule (e.g., `sudo usermod -aG video $USER` + udev rule `/etc/udev/rules.d/90-backlight.rules`).
5. **Break Toasts, XDG Config & `systemd --user` Autostart**:
   - Config follows XDG: `~/.config/PaperScreen/config.json`.
   - Break notifications fire natively via `notify-send`.
   - Enable login startup (`~/.config/systemd/user/paperscreen.service`):
     ```ini
     [Unit]
     Description=PaperScreen Paper Display Comfort Daemon
     After=graphical-session.target

     [Service]
     ExecStart=%h/.local/bin/paperscreen daemon
     Restart=on-failure

     [Install]
     WantedBy=default.target
     ```
     Then run `systemctl --user enable --now paperscreen.service`.
   - Restore neutral display anytime: `paperscreen off` or `paperscreen doctor --repair`.

---

### Other Systems (BSD, WSL, ChromeOS Crostini & Headless POSIX)

On FreeBSD/OpenBSD, Windows Subsystem for Linux (WSL), ChromeOS Linux containers (Crostini), or headless SSH/CI hosts without a native display compositor:
- All **computational vision-science & ergonomic workflows** work natively with zero dependencies (`XDG` config in `~/.config/PaperScreen`):
  - **Calibration & Metrology**: `paperscreen matrix --preset paper --science cam16_hk --age 65`, `paperscreen matrix --pareto`
  - **Circadian Modeling**: `paperscreen circadian` (NOAA solar + FJK99/Komal + tristable melanopsin + Process S)
  - **Ocular Bio-Metrics**: `paperscreen ocular --demo`, `paperscreen ocular --hippus`
  - **ICC v4 Profile Export**: `paperscreen profile --export ./paper_4000k.icm` (copy `.icm` to any host monitor color manager)
  - **Headless 20-20-20 Break Coach**: `paperscreen break --console --interval 20 --duration 20`
- Running `paperscreen doctor` or `paperscreen status` detects `"headless_or_icc_only"` / `"unsupported"` cleanly without crashing.

---

## User Guide: Beginner (Zero-Config Daily Comfort)

### Your First 60 Seconds
1. **Start Paper Mode**:
   ```powershell
   paperscreen on
   ```
   Pure white (`#FFFFFF`) immediately warms into soft parchment (`#EAC5A8`), pure black (`#000000`) lifts to charcoal ink (`#15120F`), harsh color saturation drops by 65%, and a PaperScreen icon appears in your Windows System Tray.
2. **Toggle & Cycle Effortlessly**:
   - Press **`Ctrl + Alt + P`** anywhere in Windows to pause or resume PaperScreen.
   - Press **`Ctrl + Alt + N`** to cycle through all built-in paper tones.
   - Double-click the **System Tray icon** to toggle, or right-click it for presets, quick brightness (`25%`–`100%`), `Take Break Now`, `Snooze 30m`, `Settings...`, and `Exit`.
3. **Open the Visual App**:
   ```powershell
   paperscreen settings
   ```
4. **Turn Off & Restore Everything Cleanly**:
   ```powershell
   paperscreen off
   ```
   Reverts your screen matrix, hardware monitor brightness, VCP RGB gains, and font smoothing back to original defaults.

### Choosing the Right Preset

| Preset | Warmth (CCT) | Character | Best Time & Task |
|---|---|---|---|
| `paper` *(default)* | ~4400 K | Charcoal `#15120F` on Warm Parchment `#EAC5A8` (65% desat) | All-day coding, docs, reading, spreadsheets |
| `sepia` | ~3600 K | Antique book page tone (70% desat) | Afternoon literature, PDFs, studying |
| `warm_reading` | ~3000 K | Cozy warm tint keeping gentle syntax cues (55% desat) | Indoors / cloudy days / warm room lamps |
| `eink` | 6500 K | Strictly neutral monochrome grayscale (`R = G = B`) | Maximum distraction-free grayscale typography |
| `eink_warm` | ~4000 K | Warm e-reader paperwhite monochrome (100% desat) | Nighttime e-book reading without glare |
| `amber_candle` | ~2200 K | Deep amber protection (~85%+ melanopic cut) | 1–3 hours before bedtime |
| `nightpaper` | ~3200 K | Warm dark-room balance with `0.85x` software dimming | Late-night reading when monitor hardware is already dim |
| `inverted_paper` | ~4400 K | Soft charcoal background with bright warm text | Low ambient light when dark mode is preferred |
| `auto` | Dynamic | Smooth daylight -> evening twilight transition + optional bedtime guard | "Set and forget" full-day automatic curve |
| `custom` | Any | Your tuned sliders or Pareto-optimized settings | Personalized ergonomics in Parchment Studio |

---

## User Guide: Intermediate (Parchment Studio GUI Calibration)

Launch the 4-tab calibration studio (`paperscreen settings` or right-click tray -> **Settings...**):

### Tab 1 — `Display & Matrix`
1. **Preset Cards & Color Model**: Click any of the 10 live swatch cards. Switch **Color Model** between:
   - `classic`: Fast warm parchment toning (`#15120F` on `#EAC5A8`).
   - `bradford`: Hue-preserving CIE 1931 cone chromatic adaptation.
   - `cam16_hk`: Brightness-invariant Hellwig–Fairchild Helmholtz–Kohlrausch model so warm tones retain full perceived crispness.
2. **One-Click Night Optimization (`Pareto Min-mEDI`)**: Click **`Pareto Min-mEDI`** on the DX11 toolbar to compute the lowest circadian/melanopic stimulus settings on your 3-primary monitor that still guarantee readable contrast (`|APCA Lc| >= 70`).
3. **DX11 Spatial Shaders Bar** *(applied when `Live DX11 Overlay` is checked)*:
   - `LCA Blue Defocus`: Gently softens blue subpixels relative to crisp red/green (`Swiatczak–Schaeffel` Red-in-Focus cue).
   - `Smart Doc Dark`: Inverts bright white document pages dark while sparing photos, icons, and native dark-mode apps.
   - `ON-Pathway Boost`: Subtly lifts bright-glyph stroke legibility in dark mode (Poudel 2024 ON-channel compensation).
   - `VCD Optics (D)` / `Cyl` / `Axis`: Adds subtle optical sharpening (`-2.0 D` to `+2.0 D`) purely in luminance (`YCbCr`) space for presbyopia/mild refractive softness without colored halos.
4. **Live Reading Card & Telemetry**: Inspect the real-time simulated code/prose preview, swatch box, **APCA $L_c$** readability grade, **WCAG 2.x** ratio, **mDER**, and **Retinal mEDI (lux)** adjusted for your observer age.

### Tab 2 — `Circadian & Apps`
1. **Backlight & 24h Curve**: Drag day/night hardware brightness sliders, set `Night`, `End`, and `Bedtime` hours, and optionally enter `Lat / Lon` (e.g. `40.71`, `-74.01`) + check **NOAA Solar Elevation Twilight** so transitions track real astronomical sunset/sunrise.
2. **Biological Circadian Models**:
   - Switch `Circadian Model` to `dynamical` to track your real cumulative light-exposure history (`FJK99 + Komal 2026` daytime ipRGC block + `tristable melanopsin |M>` + `Process S` sleep pressure `%` drawn directly on the curve).
   - Enable `Brown 2022 <=10lx Melatonin Guard` for automatic 3-hour pre-bedtime evening dimming toward `2200 K`.
3. **Optical & Hardware Safeguards**:
   - `PWM-Safe Night Matrix Dimming`: Prevents monitor backlight PWM flicker below your hardware floor.
   - `Content-Adaptive Glare Guard (APL)`: Gently dims blazing white screens (`APL > 0.60`).
   - `Wilkins 3 cpd Pattern Glare Guard`: Monitors 2D desktop spatial frequencies (`glare --2d`) and tracks daily ON/OFF contrast polarity exposure (`polarity_stats`).
   - `Hardware DDC RGB Gain`: Sends warmth gains directly into compatible monitors' `0x16/0x18/0x1A` registers.
   - `Auto-match Brightness via ALS`: Uses Windows' Ambient Light Sensor on laptops/tablets.
4. **Focus & Per-App Automation**:
   - Check `Auto-pause when full-screen games or video players are focused`.
   - List color-critical apps in **Excluded Executables**: `photoshop.exe, figma.exe, davinci.exe`.
   - Assign app-specific profiles in **Per-App Presets**: `sumatrapdf.exe=eink_warm, code.exe=inverted_paper, explorer.exe=paper`.

### Tab 3 — `Breaks & Ergonomics`
1. **20-20-20 & TFOS DEWS III Breaks**: Set interval/duration sliders and enable slow complete blink cues. Breaks pause automatically during presentations/games and adapt conservatively (`12–20 min`) if ocular telemetry detects high evaporative load.
2. **Typography & Hotkeys**: Enable **Grayscale Font Smoothing** to eliminate rainbow ClearType subpixel fringes on warm backgrounds, and configure global hotkeys.
3. **Ocular Geometry, CIE 203 Age & Panel Flicker (IEEE 1789)**:
   - Enter your viewing distance (`Dist cm`), monitor size (`Diag in`), and **Age** (`CIE 203` lens transmittance shifts mEDI estimation accurately from age `5` to `100`).
   - Pick your monitor's **Panel Dimming Profile** (`dc_safe`, `high_freq_pwm`, `oled_pwm`, `low_freq_pwm`, `unknown`) to see the live **IEEE 1789 safe PWM floor** recommendation.
   - Enable **Contactless Ocular Telemetry (11.7mm Iris + EAR)** or click **`Probe / Demo`** to test UVC camera discovery and blink/distance telemetry.

### Tab 4 — `Hardware & Doctor`
1. **Per-Monitor Offsets (`-50%` to `+50%`)**: Click **`Scan Monitors & VCP`** to inspect live DDC/CI & WMI brightness/contrast/RGB registers and fine-tune asymmetric dual-monitor brightness trims.
2. **Windows 11 GPU `MHC2` ICC Profile Engine**: Generate and associate pure-Python ICC v4.3 + Microsoft `MHC2` (`3x4` XYZ + `1D` LUTs) profiles per display (`Apply MHC2 Profile` / `Export .icm...` / `Reset Display Profiles`) — ideal for WCG/ACM or HDR workflows.
3. **Diagnostics & One-Click Repair**: Run **`Run Diagnostics`** to audit Windows 11 SDR White Level (nits), ACM/HDR mode, Night Light conflicts, DX11 HLSL compiler status, 2D cortical stress tensor, ODE state, and IEEE 1789 TLM status. Click **`Repair Display & Restore`** at any time if an external crash ever left a setting out of sync.

---

## User Guide: Expert (CLI Automation, Shaders, Ocular Bio-Metrics & Multi-Monitor)

### Full CLI Command Reference

| Command | Purpose & Expert Flags |
|---|---|
| `paperscreen on [--preset P] [--no-backlight]` | Start resident daemon, tray, hotkeys, and optional DDC/WMI backlight sync |
| `paperscreen off` | Cleanly release matrix, restore hardware backlight/VCP gains/ClearType, exit daemon |
| `paperscreen toggle` / `cycle` / `next` | Instant scriptable on/off toggle or preset cycling via running daemon |
| `paperscreen status` | Full JSON telemetry (PID, APCA/mDER/mEDI, circadian ODE, TLM risk, 2D glare, polarity, ocular, breaks) |
| `paperscreen matrix [--preset P] [--science classic\|bradford\|cam16_hk] [--age Y]` | Inspect exact `5x5` matrix, APCA $L_c$, WCAG2, mDER, and retinal mEDI for any age |
| `paperscreen matrix --pareto [--min-apca 70] [--target-j 76]` | Solve minimum-mEDI 3-primary H–K Pareto parameters for current brightness & observer age |
| `paperscreen glare [--2d]` | Capture pre-Magnification desktop & compute `1–4.5 cpd` stripe score or `2D 1/f` cone stress + polarity |
| `paperscreen shader` | Compile HLSL `vs_5_0`/`ps_5_0` via `d3dcompiler_47.dll`, verify GPU creation & print 128B cbuffer constants |
| `paperscreen profile --list \| --apply [--target N] [--hdr] \| --export FILE \| --reset` | Manage Windows 11 CCD targets and pure-Python ICC v4.3 `MHC2` GPU profiles |
| `paperscreen monitors [--vcp]` | Enumerate DDC/CI + WMI displays and inspect VCP Contrast (`0x12`) & RGB Gains (`0x16/18/1A`) |
| `paperscreen circadian` / `ambient` | Print solar/ODE state JSON or query WinRT `LightSensor` lux |
| `paperscreen ocular [--list-cameras \| --demo \| --hippus \| --record-ear E --record-iris-px W]` | Discover UVC webcams, run deterministic blink/hippus traces, or push external camera metrics into journal |
| `paperscreen break [--interval M] [--duration S] [--detached] [--once]` | Run standalone timer or trigger immediate reminder |
| `paperscreen config --show \| --get KEY \| --set KEY=VALUE \| --gui` | Scriptable read/write access to validated config keys |
| `paperscreen autostart --enable \| --disable` | Register/unregister login launch in `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` |
| `paperscreen doctor [--repair]` | Full hardware/OS audit or transactional reset (`identity`, backlight, ClearType, MHC2, journal) |
| `paperscreen log [-n N] [--clear]` | Tail or truncate `%APPDATA%\PaperScreen\paperscreen.log` |

### Power-User Recipes

```powershell
# 1) Configure scientific dynamical evening protection + mild presbyopic VCD + OLED PWM safety
paperscreen config `
  --set color_science=cam16_hk `
  --set circadian_model=dynamical `
  --set solar_circadian=true `
  --set latitude=37.77 --set longitude=-122.42 `
  --set observer_age=48 `
  --set panel_dimming_type=oled_pwm `
  --set monitor_pwm_safe_floor=45 `
  --set vcd_diopters=-0.75 `
  --set shader_compositor=true `
  --set pattern_glare_guard=true

# 2) Compute optimal evening parameters for your exact geometry & age
paperscreen matrix --pareto --min-apca 72 --target-j 75 --age 48

# 3) Pair asymmetrical dual monitors (main laptop brighter, external 27" trimmed -15%) + GPU HDR profile
paperscreen monitors --vcp
paperscreen config --set 'monitor_offsets={"DELL U2720Q #1": -15, "Internal Display #1": 5}'
paperscreen profile --apply --target 0 --hdr

# 4) Measure if an IDE window is triggering 2D anisotropic 1/f visual discomfort right now
paperscreen glare --2d
```

---

## Complete Mathematical Models & Algorithms

All math below is implemented in pure Python (`stdlib`) and Windows inbox HLSL (`d3dcompiler_47.dll`), with zero external numeric libraries.

### 6.1 5x5 Color Transform, Bradford CAT & CIECAM16 H-K Lightness

#### Windows `MAGCOLOREFFECT` Transform (`color_matrix.py`)
Windows Magnification expects a 5x5 row-vector affine matrix transforming RGBA pixels $[r, g, b, a, 1] \cdot \mathbf{M}$:

1. **Paper-Balanced Luma** (avoiding broadcast Rec. 709 green weighting bias on colored syntax):
   $$L_{\text{paper}} = 0.34\,r + 0.36\,g + 0.30\,b$$

2. **Desaturation, Mid-Gray Contrast & Floor/Ceiling Compression**:
   For $d \in [0, 1]$ (desaturation), $s = 1 - d$, contrast $k \in [0.2, 2.0]$, luminance $\lambda \in [0.05, 1.0]$, black floor $f$, white ceiling $w$, and span $\Delta = w - f$:
   $$\mathbf{A}_{rc} = \lambda \cdot \Delta \cdot k \cdot \bigl(s\,\delta_{rc} + d \cdot w^{\text{luma}}_c\bigr), \qquad b_c = \lambda \cdot \Bigl(f + \Delta \cdot \frac{1 - k}{2}\Bigr)$$
   Giving standard defaults (`paper`: $4400\text{ K}, d=0.65, f=0.10, w=0.90, k=1.04$): `#000000` $\to$ `#15120F` and `#FFFFFF` $\to$ `#EAC5A8`.

3. **CIE 1931 Bradford Chromatic Adaptation (`color_science = "bradford"`)**:
   - Maps target CCT $T$ to CIE $(x, y)$ via the CIE D-series Daylight Locus ($T \ge 4000\text{ K}$) or Kang et al. (2002) Planckian cubic rational polynomial ($T < 4000\text{ K}$), then to $\text{XYZ}_{\text{dst}}$.
   - Transforms into Bradford cone response space ($\mathbf{M}_{\text{BFD}}$), scales $(L, M, S)$ ratios cleanly:
     $$\mathbf{M}_{\text{CAT}} = \mathbf{M}_{\text{BFD}}^{-1} \cdot \operatorname{diag}\!\left(\frac{L_{\text{dst}}}{L_{\text{D65}}},\, \frac{M_{\text{dst}}}{M_{\text{D65}}},\, \frac{S_{\text{dst}}}{S_{\text{D65}}}\right) \cdot \mathbf{M}_{\text{BFD}}$$
   - Converts back to sRGB and applies **IEC 61966-2-1 gamma pre-compensation** so applying the matrix in gamma-encoded DWM desktop composition yields the true physical chromaticity instead of square-law blue crush.

4. **CIECAM16 + Hellwig–Fairchild Helmholtz–Kohlrausch Model (`color_science = "cam16_hk"`)**:
   Computes CAM16 achromatic response $A$, lightness $J = 100 (A/A_w)^{c z}$, chroma $C$, hue angle $h$, and the Hellwig–Stolitzka–Fairchild (2022–2024) eccentricity factor $f_{\text{HK}}(h)$:
   $$f_{\text{HK}}(h) = -0.160\cos h + 0.132\cos 2h - 0.405\sin h + 0.080\sin 2h + 0.792$$
   $$J_{\text{HK}} = J + \max(0, f_{\text{HK}}(h)) \cdot C^{0.587}$$
   Iterative 10-step bisection adjusts white ceiling scaling until warm parchment paper matches the apparent lightness $J_{\text{HK}}$ of neutral gray parchment.

---

### 6.2 Perceptual Contrast (W3C APCA & WCAG 2.x)

Linearizes sRGB via piecewise IEC 61966-2-1 OETF ($c \le 0.04045 \implies c/12.92$, else $((c+0.055)/1.055)^{2.4}$), computes Rec. 709 luminance $Y = 0.2126 R_{\text{lin}} + 0.7152 G_{\text{lin}} + 0.0722 B_{\text{lin}}$ with soft black clamp ($Y < 0.022 \implies Y + (0.022 - Y)^{1.414}$), and evaluates W3C APCA (`0.0.98G-4g`):
$$L_c = \begin{cases} 100 \left[\,1.14\left(Y_{\text{bg}}^{0.56} - Y_{\text{txt}}^{0.57}\right) - 0.027\,\right] & Y_{\text{bg}} > Y_{\text{txt}} \text{ (BoW)} \\ 100 \left[\,1.14\left(Y_{\text{bg}}^{0.65} - Y_{\text{txt}}^{0.62}\right) + 0.027\,\right] & Y_{\text{bg}} < Y_{\text{txt}} \text{ (WoB)} \end{cases}$$
Flags $|L_c| < 45$ as `low_contrast`, $|L_c| \in [65, 95]$ as `optimal_reading`, and $|L_c| > 98$ as `halation_risk`.

---

### 6.3 CIE S 026 mDER, CIE 203 Observer Age, Ocular mEDI & 3-Primary Pareto Solver

1. **sRGB Melanopic Daylight Efficacy Ratio (`mDER`)**:
   Normalized against D65 (`mDER(1, 1, 1) = 1.000`):
   $$\text{mDER} = \frac{0.0080\,R_{\text{lin}} + 0.3400\,G_{\text{lin}} + 0.6520\,B_{\text{lin}}}{0.2126\,R_{\text{lin}} + 0.7152\,G_{\text{lin}} + 0.0722\,B_{\text{lin}}}$$

2. **CIE 203 / Pokorny–Smith–Lutze (1987) Crystalline Lens Transmittance (`age_melanopic_correction`)**:
   Evaluates spectral lens optical density $D(\lambda, \text{age})$ (`+0.12 OD/decade` for ages `20–60`, `+0.40 OD/decade` above age `60` at $400\text{ nm}$), integrating $10^{-D(\lambda, \text{age})}$ weighted by the $480\text{ nm}$ melanopsin action spectrum relative to the age-32 CIE reference observer:
   $$k_{\text{mel}}(\text{age}) = \frac{\sum_\lambda s_{\text{mel}}(\lambda)\,10^{-D(\lambda, \text{age})}}{\sum_\lambda s_{\text{mel}}(\lambda)\,10^{-D(\lambda, 32)}}$$

3. **Solid-Angle Ocular & Retinal mEDI (`estimate_ocular_medi`)**:
   Assuming 16:9 screen area $A_{\text{screen}} = \frac{144}{337}\,d_{\text{diag, m}}^2$, viewing distance $d_{\text{m}}$, backlight fraction $b$, peak luminance $L_{\text{peak}}$, and APL $\alpha$:
   $$E_{\text{eye}} = \frac{L_{\text{eff}} \cdot A_{\text{screen}}}{d_{\text{m}}^2}, \qquad \text{mEDI}_{\text{retinal}} = E_{\text{eye}} \cdot \text{mDER} \cdot k_{\text{mel}}(\text{age})$$
   Evaluates Brown et al. (2022) thresholds: `brown_evening_compliant` ($\le 10\text{ lx}$) and `brown_sleep_compliant` ($\le 1\text{ lx}$).

4. **3-Primary H–K Melanopic Pareto Optimizer (`optimize_melanopic_pareto`)**:
   On standard 3-primary $(R, G, B)$ monitors, exact metameric silent substitution has rank deficiency ($\le 3$ degrees of freedom cannot independently fix $(L, M, S)$ while varying melanopsin). Instead, `optimize_melanopic_pareto()` searches the `(kelvin, desaturation, white_ceiling)` space under `cam16_hk` to return the **exact minimum `retinal_medi_lux`** satisfying $|L_c| \ge L_{c,\min}$ and $J_{\text{HK}} \ge J_{\text{HK,target}} - 3.0$.

---

### 6.4 NOAA Solar Geometry & Dynamical FJK99 + Komal 2026 + Tristable Melanopsin + Process S ODE

1. **Offline Astronomical Solar Timing**:
   Implements Jean Meeus fractional-year equation of time and solar declination $\delta$, solving zenith sunrise/sunset hour angle $\arccos\bigl(\frac{\cos 90.833^\circ}{\cos\phi \cos\delta} - \tan\phi \tan\delta\bigr)$ with leap-year handling.

2. **$C^2$-Continuous Smootherstep Twilight Ramp**:
   Perlin's quintic spline transitions smoothly over the 60-minute dusk/dawn window:
   $$S_2(u) = u^3 \bigl(u (6u - 15) + 10\bigr), \qquad u \in [0, 1]$$

3. **4th-Order Runge–Kutta Circadian + Homeostatic ODE (`circadian_model = "dynamical"`)**:
   - **Process L (Retinal Phototransduction Drive)** with I-to-drive compression $\alpha(I) = 0.05\,\frac{(I/9500)^{0.5}}{1 + (I/9500)^{0.5}}$ and **Komal et al. (*Nature* 2026)** subjective daytime ipRGC depolarization block gating ($g_{\text{Komal}} = 0.20$ when $x > 0 \land n \ge 0.35$, else $1.0$):
     $$\frac{dn}{dt} = 60\bigl(\alpha(I)(1 - n) - 0.0075\,n\bigr), \qquad B = 33.75\,\alpha(I)(1 - n)(1 - 0.4x)(1 - 0.4x_c)\,g_{\text{Komal}}$$
   - **Process P (FJK99 Limit Cycle Van der Pol Pacemaker, $\tau_x = 24.2\text{ h}, \mu = 0.13$)**:
     $$\frac{dx}{dt} = \frac{\pi}{12}(x_c + B), \qquad \frac{dx_c}{dt} = \frac{\pi}{12}\left[\mu\!\left(x_c - \frac{4}{3}x_c^3\right) - x\!\left(\left(\frac{24}{0.99729\,\tau_x}\right)^2 + 0.55 B\right)\right]$$
   - **Emanuel & Do (2015) Tristable Melanopsin Photodynamics** ($R + M + E = 1$ across `11-cis`, active `all-trans` $|M\rangle$, `7-cis` $|E\rangle$ driven by short- vs long-wavelength ratio $w_{\text{long}}$):
     $$\frac{d}{dt}\begin{pmatrix}R \\ M \\ E\end{pmatrix} = \mathbf{K}(I_{\text{ret}}, w_{\text{long}})\begin{pmatrix}R \\ M \\ E\end{pmatrix}$$
   - **Skeldon & Dijk (2025) Process S Homeostatic Sleep Pressure** ($\tau_w = 18.2\text{ h}$ wake accumulation, $\tau_s = 4.2\text{ h}$ overnight clearance):
     $$\frac{dS}{dt} = \frac{1 - S}{\tau_w} \;\text{(wake)}, \qquad \frac{dS}{dt} = -\frac{S}{\tau_s} \;\text{(sleep)}$$
   - **Amber Photoreversal Assist & Melatonin Hill Suppression**: Pre-bedtime high sleep pressure ($S \ge 0.70$) combined with persistent active $|M\rangle \ge 0.35$ automatically reinforces evening `melatonin_blend`, while St. Hilaire suppression $S_{\text{mel}} = \frac{I^{1.5}}{25^{1.5} + I^{1.5}}$ quantifies circadian shielding.

---

### 6.5 1D & 2D FFT Cortical Pattern Glare (`1/f` Stress Tensor) & ON/OFF Polarity

1. **Visual Angular Resolution**:
   $$\text{ppd} = \frac{\sqrt{W^2 + H^2} / d_{\text{in}}}{2.54} \cdot d_{\text{cm}} \tan(1^\circ)$$

2. **Pure-Python Cooley–Tukey Radix-2 1D & Separable 2D FFT**:
   Captures pre-Magnification GDI desktop regions (`sample_vertical_scanlines` for 1D `256x8`; centered `256x256` -> `64x64` patch for 2D `analyze_2d_spectrum`), subtracts DC, applies a Hann window, and evaluates 2D spatial frequencies $f = \sqrt{f_x^2 + f_y^2} \in [0.75, 6.5]\text{ cpd}$:
   - Weighted least-squares intercept $\hat{c}$ fits the ideal isotropic $1/f$ cone $\log A_{\text{cone}}(f) = -\log f + \hat{c}$ weighted by $W_{\text{CSF}}(f) = \exp\!\bigl(-\frac{(f - 3.0)^2}{2 \cdot 1.4^2}\bigr)$.
   - Positive log excesses above the cone accumulate into 12 directional `15 deg` bins to determine `dominant_angle_deg`, `anisotropy_ratio`, and normalized `cone_residual_energy` $\in [0, 1]$, driving the GPU shader notch orthogonally.
   - Full-desktop `bright_off_fraction` ($Y \ge 0.70$) and `dark_on_fraction` ($Y \le 0.25$) accumulate daily `off_exposure_minutes` vs `on_exposure_minutes`.

---

### 6.6 DirectX 11 HLSL Spatial Pipeline & YUV-Luma Tikhonov Pre-Compensation

`PAPER_PIXEL_SHADER_HLSL` executes 7 deterministic stages per pixel using a `128`-byte `cbuffer PaperShaderParams`:

1. **YUV-Luma Tikhonov VCD Optical Pre-Compensation** (`build_tikhonov_luma_filter`):
   Computes geometric retinal blur radius for a $4\text{ mm}$ pupil ($\sigma_{\text{sph}} = 0.002 \cdot |D| \cdot 57.2958 \cdot \text{ppd}$, plus astigmatic directional radius from `vcd_cylinder` and `vcd_axis_deg`), normalizes $(w_x, w_y, w_d)$ surround weights, applies Tikhonov SNR bound $\frac{G^*}{|G|^2 + \lambda_{\text{reg}}}$ with soft headroom $h = \text{sat}(4 Y_0 (1 - Y_0) + 0.15)$, and adds scalar $\Delta Y$ equally to $(R, G, B)$ — guaranteeing **zero chroma fringing**.
2. **Swiatczak–Schaeffel Red-in-Focus LCA Blue Defocus**: Applies a 9-tap Gaussian blur ($\sigma_b \approx 0.045^\circ \cdot \text{ppd}$) strictly to the **Blue** channel while leaving Red and Green razor-sharp.
3. **Wilkins / Penacchio Steerable `3 cpd` Soft Notch**: Samples $\pm \frac{\text{ppd}}{6}$ px along `aniso_dir = (cos(theta), sin(theta))` and damps periodic luminance oscillation proportionally to `glare_damp`.
4. **Smart Document-Only Dark Inversion**: Uses a 5-tap `14 px` patch classifier (`patch_y >= 0.68`, low chroma saturation `sat`) to smoothly invert bright white text sheets dark while sparing photos and native dark UIs.
5. **Poudel (2024) ON-Pathway Bright Glyph Lift**: Applies smooth highlight lift `smoothstep(0.32, 0.86, y) * on_boost` to improve bright-stroke contrast in dark themes.
6. **5x5 Color Matrix Transform**: Applies the active calibrated tone-mapping & chromatic adaptation matrix.
7. **Static `8x8` Spatial Bayer Dithering**: Adds a fixed spatial threshold grid (`±dither_amp / 255`, zero frame-to-frame temporal oscillation) to eliminate 8-bit contour banding cleanly.

---

### 6.7 Contactless Ocular Bio-Metrics, Pupillary Hippus & TFOS DEWS III Break Adapter

- **11.7 mm Anatomical Iris Distance**: $D_{\text{cm}} = \frac{f_{\text{px}} \cdot 11.7}{10 \cdot w_{\text{iris,px}}}$.
- **Eye Aspect Ratio (EAR) Blink Completeness**: Classifies full blinks (`trough <= 0.13`) vs partial/incomplete blinks (`0.13 < trough <= 0.21`) driving tear-film instability.
- **Pupillary Hippus Spectral & Complexity Biomarker (`analyze_pupil_hippus`)**: Computes Hann-windowed FFT across **LF (`0.04–0.30 Hz`)** and **HF (`0.30–1.50 Hz`)** plus **Sample Entropy** ($\text{SampEn}(2, 0.2\sigma) = -\ln(A/B)$), enforced behind a strict **SNR gate** ($\text{var} \ge 4\times 10^{-4} \land \text{SNR}_{\text{dB}} \ge 4.0\text{ dB}$, otherwise `hippus_confidence = "low"` and `hippus_fatigue_index = None`).
- **TFOS DEWS III Evaporative Exposure Score (`evaporative_exposure_score`)**: Combines open palpebral fissure aperture (`open_ear`), inter-blink interval, and incomplete blink percentage into `evaporative_load` $\in [0, 1]$, smoothly bounding `BreakScheduler` intervals between `[12, 20]` minutes.

---

### 6.8 IEEE 1789 / CIE TLM Hardware Flicker Floor Splitting

`resolve_pwm_safe_split(target_level, pwm_floor)` enforces:
$$b_{\text{hw}} = \max(b_{\text{target}},\, b_{\text{floor}}), \qquad \lambda_{\text{matrix}} = \max\!\left(0.25,\, \min\!\left(1.0,\, \frac{b_{\text{target}}}{b_{\text{floor}}}\right)\right)$$
So when hardware dimming below `pwm_floor` would drop into sub-kilohertz PWM flicker territory, hardware stays at $b_{\text{floor}}$ while static spatial matrix scaling absorbs extra dimming cleanly. `assess_tlm_risk()` maps `panel_dimming_type` (`dc_safe`: `0%`, `high_freq_pwm`: `20%`, `oled_pwm`: `45%`, `low_freq_pwm`: `60%`) to IEEE 1789 / CIE SVM recommendations.

---

## Architecture, Hardware Compatibility & Troubleshooting

- **Full Technical Internals**: See [DOCUMENTATION.md](DOCUMENTATION.md) for module diagrams, `config.json` defaults, and Windows API structures; see [CHANGELOG.md](CHANGELOG.md) for release history.
- **Session-Bound Guarantees**: `%APPDATA%\PaperScreen\state.json` is guarded by Windows Named Mutex `Local\PaperScreenJournalMutex` with atomic `fsync()` swaps. Workstation locks (`WM_WTSSESSION_CHANGE`), sleep/wake (`WM_POWERBROADCAST`), and Explorer restarts (`TaskbarCreated`) restore display state safely.
- **Windows Night Light & HDR**: Disable Windows Night Light so warmth matrices never double-stack. Under HDR/WCG, prefer `paperscreen profile --apply --hdr` (`MHC2`).
- **DDC/CI External Monitors**: Ensure DDC/CI is enabled in your monitor OSD. USB-C/DisplayPort docks that strip I2C gracefully fall back to software luminance.
- **Emergency Recovery**: Run `paperscreen doctor --repair` at any time to reset Magnification matrix, hardware backlight, VCP RGB gains, ClearType smoothing, and MHC2 associations.

---

## Building & Testing

```powershell
# Run full automated test suite (pytest or stdlib unittest)
python -W default -m pytest -v
python -m unittest discover -s tests

# Test non-EXE package install
pip install --no-deps .
paperscreen --version

# Check Python 3.11 AST compatibility across all modules
python -c "import ast, glob; [ast.parse(open(p, encoding='utf-8').read(), filename=p, feature_version=(3, 11)) for p in glob.glob('paperscreen/*.py') + glob.glob('tests/*.py') + ['build_exe.py']]"

# Build & smoke-test single-file PaperScreen.exe before releasing (enforced in release.yml)
python build_exe.py
.\dist\PaperScreen.exe --version
.\dist\PaperScreen.exe doctor --repair
```

*143 automated tests covering colorimetry/APCA/CIE 203/CAM16 H-K metrology & 3-primary Pareto optimization, 1D & 2D anisotropic `1/f` Pattern Glare FFT & ON/OFF polarity, tristable melanopsin & Skeldon–Dijk Process S + FJK99/Komal circadian ODE, DirectX 11 HLSL shaders (YUV Tikhonov VCD, steerable notch, ON-boost, Bayer dither & DXGI overlay), SNR-gated hippus & DEWS III break adaptation, IEEE 1789 TLM profiling, cross-platform non-Windows fallbacks, Win32 struct layouts, DDC/WMI offsets, ICC/MHC2 generation, CLI flags, daemon lifecycle, and Parchment Studio GUI interactions.*

---

## License

Distributed under the [MIT License](LICENSE). Copyright (c) 2026 PaperScreen Contributors.
