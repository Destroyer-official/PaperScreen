# PaperScreen: Architecture & Technical Reference Manual

This document provides a comprehensive technical overview of PaperScreen's internals, Windows API bindings, color science formulas, and process architecture.

---

## 1. System Architecture

PaperScreen is structured into clear separation-of-concerns layers, maintaining a strict zero-dependency promise (pure Python standard library + ctypes):

```
paperscreen/
├── __init__.py             Package metadata
├── __main__.py             CLI / Executable entry point
├── cli.py                  Argparse command router
├── config.py               JSON configuration manager (atomic I/O)
├── signals.py              Cross-process journal manager (atomic I/O)
├── logger.py               Lightweight rotating file logger (< 2 MB)
├── ambient.py              Windows Ambient Light Sensor (WinRT LightSensor) & lux curve
├── circadian.py            NOAA solar geometry, FJK99 + Komal (Nature 2026) circadian ODE, twilight ramps
├── ocular.py               Contactless 11.7 mm iris distance & EAR incomplete-blink bio-metrics
├── pattern_glare.py        2D radix-2 FFT 1/f cortical stress tensor, Wilkins 1-4 cpd glare & ON/OFF polarity
├── shader_engine.py        DirectX 11 HLSL compiler (YUV Tikhonov VCD, steerable notch, ON-boost), offscreen GPU & DXGI overlay
├── winlib.py               Raw Win32 ctypes bindings (Magnification, DXVA2, GDI, DWM, User32, CCD/ACM)
├── mhc2.py                 Pure-Python ICC v4.3 + Microsoft MHC2 GPU calibration & WCS associator
├── color_matrix.py         Pure-Python 5x5 matrix math, Bradford CAT, APCA & CIE S 026 metrics
├── paper_engine.py         High-level engine orchestration (apply, release, status)
├── backlight.py           Dual hardware backlight sync (DDC/CI + WMI)
├── cleartype.py            SystemParametersInfo font smoothing control
├── breaks.py               20-20-20 micro-break watchdog with idle tracking
├── toasts.py               Windows notification dispatcher (Balloon / WinRT)
├── tray.py                 Zero-dependency Win32 system tray & context menu
├── settings_gui.py         Native Tkinter display preferences & calibration GUI
├── spawn.py                Detached console-free process launcher
├── daemon.py               Resident background daemon holding the magnification effect
└── autostart_helper.py     Login launcher for Windows HKCU Run entry
```

---

## 2. Windows Magnification API Mechanics

### Fullscreen Color Transforms
The Desktop Window Manager (DWM) in Windows 8, 10, and 11 exposes hardware-accelerated color transformations via `Magnification.dll`:
- `MagInitialize()`: Initializes the magnification runtime. Must be called before setting effects.
- `MagSetFullscreenColorEffect(pEffect)`: Applies a 5x5 transformation matrix to the entire virtual desktop.
- `MagGetFullscreenColorEffect(pEffect)`: Queries the currently active color matrix.
- `MagUninitialize()`: Closes the magnification context.

### Session-Bound Lifecycle
A key architectural trait of `MagSetFullscreenColorEffect` is that the color transform is **session-bound to the applying process**:
1. When `paperscreen on` is executed, it spawns a detached resident daemon process (`paperscreen.daemon`).
2. The daemon applies the matrix and holds the magnification session open.
3. When the daemon process is gracefully stopped (`paperscreen off`), it restores the neutral identity matrix and exits cleanly. If the process terminates unexpectedly, DWM typically unloads the fullscreen magnifier effect; in addition, PaperScreen provides an independent emergency repair command (`paperscreen doctor --repair`) to clear any lingering driver transforms.
4. In addition, persistent hardware changes (such as DDC/WMI backlight and ClearType smoothing) are recorded transactionally in `%APPDATA%/PaperScreen/state.json`, guarded by a cross-process Windows Named Mutex (`Local\PaperScreenJournalMutex`) that fails closed if acquisition is blocked or times out. If an operation is interrupted or a monitor is temporarily offline, the record is retained until restoration succeeds, or can be repaired at any time via `paperscreen doctor --repair`.

---

## 3. Color Science & Math Pipeline

### 5x5 Matrix Convention
In the Windows Magnification API (`MAGCOLOREFFECT`), pixel transformations follow the row-vector convention:

$$\mathbf{P}_{\text{out}} = \begin{pmatrix} r & g & b & a & 1 \end{pmatrix} \cdot \mathbf{M}$$

- Rows 0, 1, 2 index the input Red, Green, and Blue channels.
- Columns 0, 1, 2 index the output Red, Green, and Blue channels.
- Row 4 represents the **translation row** (constant per-channel offsets).
- Row 3 and Column 3 represent the Alpha channel (identity: `M[3][3] = 1.0`).

### Tone Mapping & Paper Simulation Formulas
For each output channel $c \in \{R, G, B\}$, with white-point chromaticity gains $g_c$ derived from Correlated Color Temperature ($K$):

1. **Luminance Calculation (Paper-Balanced Weights)**:
   $$L = 0.34 \cdot r + 0.36 \cdot g + 0.30 \cdot b$$
   *(Contrasting with broadcast Rec. 709 weights $0.2126, 0.7152, 0.0722$, which skew 71.5% to green; PaperScreen's balanced weights provide uniform perceived contrast across colored text and code syntax without green glare).*

2. **Desaturation towards Luma**:
   $$x_c = (1 - d) \cdot \text{in}_c + d \cdot L$$
   where $d \in [0.0, 1.0]$ is the desaturation factor.

3. **Contrast Scaling around Mid-Gray**:
   $$y_c = k \cdot x_c + (1 - k) \cdot 0.5$$
   where $k$ is the contrast multiplier.

4. **Paper Tone Mapping (Black Floor & White Ceiling)**:
   $$\text{out}_c = g_c \cdot \lambda \cdot \left[ \text{floor} + (\text{ceiling} - \text{floor}) \cdot y_c \right]$$
   where:
   - For standard `paper` ($\text{floor} = 0.10, \text{ceiling} = 0.90, k = 1.04, 4400\text{ K}$):
     - Pure digital black (`#000000`) maps to soft charcoal (`#15120F`, RGB 21, 18, 15).
     - Pure digital white (`#FFFFFF`) maps to warm tinted parchment (`#EAC5A8`, RGB 234, 197, 168).
   - $\lambda \in [0.05, 1.0]$ scales overall matrix output luminance without altering the monitor backlight's physical duty cycle (actual temporal modulation depends on panel firmware and hardware).
   - When neutral E-Ink (`eink`) is selected (100% desaturation, 6500 K), gains $g_c$ are strictly equal $(1.0, 1.0, 1.0)$, ensuring mathematically achromatic grayscale output ($R_{\text{out}} = G_{\text{out}} = B_{\text{out}}$).

### Inverted Paper Matrix
For dark-mode paper rendering, the transform applies cross-channel coupling designed to invert background and foreground luminance while maintaining primary chromatic dominance:
- Input pure black $(0, 0, 0)$ maps to warm parchment text ($\approx 0.90, 0.78, 0.68$).
- Input pure white $(1, 1, 1)$ maps to charcoal background ($\approx 0.10, 0.09, 0.08$).
- Red and blue hues maintain chromatic distinction rather than flipping into cyan/yellow complementary negatives.

---

## 4. Hardware Backlight Control Architecture

### Dual-Engine Synchronization
Different display hardware requires distinct control channels:

```
[Backlight Request]
       │
       ▼
[External Monitor?] ─── YES ───► [dxva2.dll: DDC/CI over HDMI/DP]
       │
       NO (Internal Laptop Panel)
       ▼
[WMI: root\wmi: WmiMonitorBrightnessMethods]
```

1. **External Monitors (DDC/CI via `dxva2.dll`)**:
   - Uses `GetNumberOfPhysicalMonitorsFromHMONITOR` and `GetPhysicalMonitorsFromHMONITOR`, managed via scoped context managers (`open_physical_monitors`) to guarantee cleanup.
   - Queries hardware min/max brightness via `GetMonitorBrightness` and normalizes the logical percentage $0..100$ onto the monitor's native hardware range:
     $$\text{raw} = \text{lo} + \frac{\text{level}}{100} \cdot (\text{hi} - \text{lo})$$
   - Remembers previous brightness in `state.json` keyed by unique compound ID (`name #index`). Restoration is transactional: failed or disconnected monitors remain in the recovery journal for retry.
2. **Internal Laptop Panels (WMI)**:
   - Queries `root\wmi: WmiMonitorBrightness.CurrentBrightness`.
   - Sets brightness via `root\wmi: WmiMonitorBrightnessMethods.WmiSetBrightness`.

---

## 5. Desktop Integration & Reliability

### Win32 System Tray (`tray.py`)
- Creates a hidden message-only window (`HWND_MESSAGE`).
- Adds a tray icon via `Shell_NotifyIconW` with flags `NIF_ICON | NIF_MESSAGE | NIF_TIP`.
- Handles `WM_RBUTTONUP` by setting foreground focus (`SetForegroundWindow`) and displaying a Win32 popup menu via `TrackPopupMenuEx`.
- Matrix transitions are serialized with internal re-entrant locking to prevent concurrent collision between tray menu actions and background timer polling.

### Windows Explorer Recovery (`TaskbarCreated`)
When `explorer.exe` restarts, all notification tray icons are lost. PaperScreen registers the system-wide message:
```python
self.taskbar_created_msg = user32.RegisterWindowMessageW("TaskbarCreated")
```
When intercepted in `_wnd_proc`, PaperScreen immediately re-registers the tray icon (`NIM_ADD`), ensuring the icon never disappears permanently.

### Sleep / Wake Synchronization (`WM_POWERBROADCAST`)
When the operating system resumes from sleep or hibernation (`PBT_APMRESUMEAUTOMATIC`), DWM presentation buffers and graphics drivers may reset. PaperScreen intercepts the power broadcast and re-applies the active color matrix and backlight levels.

### OS-Level Single Instance Mutex
To prevent multiple background daemons from running concurrently, PaperScreen creates a Windows Named Mutex on launch:
```python
h_mutex = kernel32.CreateMutexW(None, True, "Local\\PaperScreenDaemonSingleInstanceMutex")
if kernel32.GetLastError() == 183: # ERROR_ALREADY_EXISTS
    return 0 # Exit gracefully
```

### Re-Entrant Transition Architecture
Matrix transitions run on the main thread via `_lerp_apply()` to comply with the Windows Magnification API thread affinity constraint. Win32 messages are pumped during the transition loop (`PeekMessageW` / `DispatchMessageW`) to keep the UI and tray menu responsive:
- Transitions are protected by a re-entrant `threading.RLock()`.
- A monotonic generation counter (`_transition_generation`) detects when a newer command is issued while an earlier transition is animating, allowing the earlier transition to yield immediately without race conditions or target collisions.

### Idle Wait & Message Dispatching
Rather than busy-polling with frequent sleep intervals, the daemon waits using `MsgWaitForMultipleObjects(..., QS_ALLINPUT)`:
- Consumes **0% CPU** during idle periods.
- Wakes with sub-millisecond latency when global hotkeys, tray interactions, or power broadcast messages arrive.

### Cross-Process State Journal Locking
All updates to `state.json` are synchronized using the Windows Named Mutex `Local\PaperScreenJournalMutex` with explicit 64-bit handle types. Mutex acquisition fails closed (raising `TimeoutError` if another process holds the mutex beyond the 5.0-second safety deadline), and disk writes use atomic file replacement (`os.replace` after `f.flush()` and `os.fsync()`), preventing state file corruption or unsynchronized writes.

---

## 6. Configuration Schema Reference

Configuration is stored in `%APPDATA%\PaperScreen\config.json`:

```json
{
  "preset": "paper",
  "color_science": "classic",
  "observer_age": 32,
  "kelvin": 4400,
  "desaturation": 0.65,
  "black_floor": 0.10,
  "white_ceiling": 0.90,
  "contrast": 1.04,
  "backlight_day": 60,
  "backlight_night": 30,
  "night_start_hour": 19,
  "night_end_hour": 7,
  "invert_luminance": false,
  "grayscale_smoothing": false,
  "restore_backlight_on_exit": true,
  "breaks_enabled": true,
  "break_interval_minutes": 20,
  "break_duration_seconds": 20,
  "break_blink_prompts": true,
  "smooth_transition_ms": 1000,
  "hotkey_toggle": true,
  "night_dim_matrix": false,
  "auto_pause_fullscreen": false,
  "excluded_apps": [],
  "app_presets": {},
  "solar_circadian": false,
  "circadian_continuous": true,
  "bedtime_hour": 23,
  "melanopic_guard": true,
  "viewing_distance_cm": 60,
  "screen_diagonal_in": 24.0,
  "hardware_rgb_gain": false,
  "content_adaptive_dimming": false,
  "pattern_glare_guard": false,
  "lca_blue_defocus": false,
  "smart_document_dark": false,
  "shader_compositor": false,
  "circadian_model": "classic",
  "ocular_telemetry": false,
  "ocular_camera_index": 0,
  "ocular_focal_length_px": 600.0,
  "ocular_proximity_alert_cm": 40,
  "ambient_auto_brightness": false,
  "monitor_pwm_safe_floor": 20,
  "panel_dimming_type": "unknown",
  "vcd_diopters": 0.0,
  "vcd_cylinder": 0.0,
  "vcd_axis_deg": 90,
  "on_pathway_boost": false,
  "monitor_offsets": {},
  "latitude": null,
  "longitude": null,
  "utc_offset_hours": null
}
```

---

## 7. Next-Gen Vision Science & GPU Modules

### CIECAM16 Helmholtz–Kohlrausch & CIE 203 Observer Age (`color_matrix.py`)
- **`cam16_hk`** computes XYZ-D65 -> CAM16 cone responses & H–K $J_{hk}$ brightness adaptation so saturated warm text keeps natural apparent luminance.
- **CIE 203 / Pokorny lens density**: `age_melanopic_correction(age)` scales effective retinal mEDI around the 32-year CIE standard observer ($< 0.90\times$ at age $\ge 65$).

### Dynamical FJK99 + Komal (*Nature* 2026) + Tristable Melanopsin & Process S ODE (`circadian.py`, `daemon.py`)
- Integrates retinal light adaptation $n$ (Process L), master pacemaker coordinates $(x, x_c)$ (Process P), Skeldon–Dijk Process S sleep pressure ($\tau_w = 18.2\text{ h}$, $\tau_s = 4.2\text{ h}$; *npj Biol. Timing Sleep* 2025), and Emanuel–Do tristable melanopsin photodynamics $(R \leftrightarrow M \leftrightarrow E$, long-wave $>580\text{ nm}$ photoreversal $M \to E/R$; *Neuron* 2015) via 4th-order Runge–Kutta, applying Komal et al. (*Nature* 2026) daytime ipRGC depolarization-block gating (`0.20x` drive when subjective day $x > 0 \land n \ge 0.35$) and St. Hilaire Hill melatonin suppression ($I_{50} = 25\text{ lx}$). Persisted across daemon ticks in `state.json` (`ode_state`).

### DirectX 11 HLSL Spatial Pipeline, YUV Tikhonov VCD & 2D Cortical Stress Tensor (`shader_engine.py`, `pattern_glare.py`)
- **2D $1/f$ Cortical Stress Tensor (`pattern_glare.py`)**: Computes 2D radix-2 FFT on captured 64x64 desktop luminance patches (`analyze_2d_spectrum`, `measure_desktop_2d_stress`), evaluates radial/anisotropic $1/f^\alpha$ deviation (Penacchio et al. 2023; Hibbard et al. *Vision* 2026), extracts `dominant_angle_deg`, `cone_residual_energy`, and scores retinal ON/OFF polarity (`bright_off_fraction`, `dark_on_fraction`).
- **DX11 HLSL Stage Stack (`shader_engine.py`)**: `d3dcompiler_47.dll` compiles `vs_5_0`/`ps_5_0` shaders (`128B` `cbuffer`) executed offscreen (`GpuShaderProcessor`) or fullscreen (`Dx11OverlayEngine` via `IDXGIOutputDuplication` + `WDA_EXCLUDEFROMCAPTURE`): (1) **Vision-Correcting Display YUV-Luma Tikhonov pre-compensation** (`vcd_diopters`, `vcd_cylinder`, `vcd_axis_deg`, clamped `[-2.0, +2.0]` D, zero chroma fringing), (2) Swiatczak–Schaeffel blue LCA blur, (3) steerable 2D `aniso_dir` 3 cpd soft notch, (4) smart doc-only dark inversion, (5) Poudel (*J. Neurosci.* 2024) ON-pathway bright glyph lift (`on_pathway_boost`), (6) 5x5 color matrix, and (7) static 8x8 Bayer dithering.

### Contactless Ocular Bio-Metrics, DEWS III Adaptation & 3-Primary Pareto / IEEE 1789 (`ocular.py`, `breaks.py`, `color_matrix.py`, `backlight.py`)
- **Autonomic Hippus & DEWS III (`ocular.py`, `breaks.py`)**: Computes `0.04–2.0 Hz` spectral LF/HF power + `SampleEntropy` (`analyze_pupil_hippus`, strictly SNR-gated so noisy traces stay `hippus_confidence='low'`), plus TFOS DEWS III (*AJO* 2025) evaporative tear-film load (`evaporative_exposure_score`) that smoothly bounds break intervals between `[12, 20]` minutes.
- **3-Primary H–K Melanopic Pareto Optimizer & TLM/SVM Risk (`color_matrix.py`, `backlight.py`)**: `optimize_melanopic_pareto()` finds the minimum eye-level mEDI matrix satisfying `|APCA Lc| >= min_apca_lc` and CAM16 H–K lightness `J_hk` bounds (explicitly noting the 3-primary silent-substitution mathematical rank bound vs >=4-primary lab hardware). `assess_tlm_risk()` maps `panel_dimming_type` and brightness to IEEE 1789 / CIE SVM flicker risk and safe `monitor_pwm_safe_floor`.
