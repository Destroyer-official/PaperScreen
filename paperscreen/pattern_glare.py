"""Wilkins Pattern Glare & 1/f Spatial Frequency Comfort Analyzer (Pure Python).

Research Basis:
- Wilkins A. J. et al. (through 2026 visual stress studies): Repetitive horizontal
  text stripes concentrated near ~3 cycles per degree (1.0 - 4.0 cpd) deviate from
  natural 1/f amplitude statistics and evoke hyperexcitable cortical responses,
  asthenopia, and perceptual illusions.
- Converts screen height, resolution, diagonal size, and viewing distance into
  exact angular pixels-per-degree (px/deg), runs a pure-Python Cooley-Tukey radix-2
  1D FFT over vertical desktop scanlines, and scores aversive 1-4 cpd stripe energy.
"""

from __future__ import annotations

import cmath
import math
from typing import List, Optional, Sequence

from . import winlib


def _next_pow2(n: int) -> int:
    p = 1
    while p < n:
        p <<= 1
    return p


def _fft_complex(x: Sequence[complex]) -> List[complex]:
    """Pure-Python Cooley-Tukey radix-2 FFT (zero dependencies)."""
    n = len(x)
    if n <= 1:
        return list(x)
    even = _fft_complex(x[0::2])
    odd = _fft_complex(x[1::2])
    half = n // 2
    out = [0j] * n
    for k in range(half):
        twiddle = cmath.exp(-2j * math.pi * k / n) * odd[k]
        out[k] = even[k] + twiddle
        out[k + half] = even[k] - twiddle
    return out


def fft_1d_magnitude(signal: Sequence[float]) -> List[float]:
    """Compute one-sided Hann-windowed normalized FFT magnitude spectrum."""
    n_raw = len(signal)
    if n_raw < 8:
        return [0.0]
    n = _next_pow2(n_raw)
    mean_v = sum(signal) / float(n_raw)
    # Apply Hann window after DC removal so edge wrap-around doesn't pollute low cpd bins
    windowed = []
    for i in range(n_raw):
        w = 0.5 * (1.0 - math.cos(2.0 * math.pi * i / float(max(1, n_raw - 1))))
        windowed.append(complex((signal[i] - mean_v) * w, 0.0))
    while len(windowed) < n:
        windowed.append(0j)

    spec = _fft_complex(windowed)
    scale = 2.0 / float(max(1, n_raw))
    return [abs(spec[k]) * scale for k in range(n // 2)]


def pixels_per_degree(
    screen_width_px: int = 1920,
    screen_height_px: int = 1080,
    screen_diagonal_in: float = 24.0,
    viewing_distance_cm: float = 60.0,
) -> float:
    """Compute display angular sampling density in pixels per visual degree."""
    diag_px = math.hypot(max(1, screen_width_px), max(1, screen_height_px))
    ppi = diag_px / max(5.0, float(screen_diagonal_in))
    px_per_cm = ppi / 2.54
    cm_per_deg = max(20.0, float(viewing_distance_cm)) * math.tan(math.radians(1.0))
    return max(5.0, px_per_cm * cm_per_deg)


def analyze_scanlines(
    row_luma: Sequence[float],
    viewing_distance_cm: float = 60.0,
    screen_diagonal_in: float = 24.0,
    screen_width_px: int = 1920,
    screen_height_px: int = 1080,
) -> dict:
    """Evaluate Wilkins Pattern Glare (1.0 - 4.0 cpd stripe concentration) on scanlines."""
    n_rows = len(row_luma)
    if n_rows < 16:
        return {
            "pattern_glare_index": 0.0,
            "aversive_band_ratio": 0.0,
            "peak_cpd": 0.0,
            "peak_amplitude": 0.0,
            "risk_level": "low",
            "px_per_deg": 0.0,
        }

    mags = fft_1d_magnitude(row_luma)
    ppd = pixels_per_degree(screen_width_px, screen_height_px, screen_diagonal_in, viewing_distance_cm)
    # Effective vertical spacing between downsampled rows
    row_step_px = float(max(1, screen_height_px)) / float(n_rows)
    fs_cpd = ppd / row_step_px  # samples per visual degree along sampled scanlines

    n_fft = _next_pow2(n_rows)
    total_energy = 0.0
    band_energy = 0.0
    peak_cpd = 0.0
    peak_amp = 0.0
    in_band_peaks: List[float] = []

    for k in range(1, len(mags)):
        cpd = (k / float(n_fft)) * fs_cpd
        amp = mags[k]
        e = amp * amp
        total_energy += e
        if 1.0 <= cpd <= 4.5:
            # Peak sensitivity weight centered near Wilkins 3.0 cpd
            w = math.exp(-0.5 * ((cpd - 3.0) / 1.15) ** 2)
            band_energy += e * w
            in_band_peaks.append(amp)
            if amp > peak_amp:
                peak_amp = amp
                peak_cpd = cpd

    band_ratio = (band_energy / total_energy) if total_energy > 1e-9 else 0.0
    # Combine spectral concentration in 1-4 cpd with absolute modulation contrast
    glare_index = min(1.0, max(0.0, (band_ratio * 0.55) + min(1.0, peak_amp * 4.5) * 0.45))

    if glare_index >= 0.55:
        risk = "high"
    elif glare_index >= 0.28:
        risk = "moderate"
    else:
        risk = "low"

    return {
        "pattern_glare_index": round(glare_index, 3),
        "aversive_band_ratio": round(band_ratio, 3),
        "peak_cpd": round(peak_cpd, 2),
        "peak_amplitude": round(peak_amp, 4),
        "risk_level": risk,
        "px_per_deg": round(ppd, 1),
    }


def measure_desktop_pattern_glare(
    viewing_distance_cm: float = 60.0,
    screen_diagonal_in: float = 24.0,
) -> Optional[dict]:
    """Sample pre-Magnification desktop scanlines and compute live Wilkins Pattern Glare telemetry."""
    sample = winlib.sample_vertical_scanlines(rows=256, cols=8)
    if not sample:
        return None
    rows, sw, sh = sample
    return analyze_scanlines(
        rows,
        viewing_distance_cm=viewing_distance_cm,
        screen_diagonal_in=screen_diagonal_in,
        screen_width_px=sw,
        screen_height_px=sh,
    )


def _fft_2d_magnitude(grid: Sequence[float], size: int) -> List[List[float]]:
    """Separable 2D Cooley-Tukey radix-2 FFT magnitude spectrum (unshifted [0..N-1])."""
    n = _next_pow2(max(8, int(size)))
    if len(grid) != n * n:
        raise ValueError("grid length must equal n * n for 2D FFT")

    mean_v = sum(grid) / float(len(grid))
    hann = [0.5 * (1.0 - math.cos(2.0 * math.pi * i / float(max(1, n - 1)))) for i in range(n)]

    # Row FFTs with separable 2D Hann window after DC removal
    row_spec: List[List[complex]] = []
    for y in range(n):
        wy = hann[y]
        row = [complex((grid[y * n + x] - mean_v) * wy * hann[x], 0.0) for x in range(n)]
        row_spec.append(_fft_complex(row))

    # Column FFTs
    scale = 2.0 / float(n * n)
    mags = [[0.0] * n for _ in range(n)]
    for x in range(n):
        col = [row_spec[y][x] for y in range(n)]
        cs = _fft_complex(col)
        for y in range(n):
            mags[y][x] = abs(cs[y]) * scale
    return mags


def analyze_2d_spectrum(
    luma_grid: Sequence[float],
    grid_size: int,
    viewing_distance_cm: float = 60.0,
    screen_diagonal_in: float = 24.0,
    screen_width_px: int = 1920,
    screen_height_px: int = 1080,
    step_px: Optional[float] = None,
) -> dict:
    """Evaluate 2D Fourier 1/f circular-cone residuals, orientation tensor, and ON/OFF polarity balance.

    Implements Penacchio, Otazu, Wilkins & Haigh (2023) / Hibbard et al. (Vision 2026)
    1/f cone residual cortical stress scoring plus Aleman/Poudel ON/OFF histogram metrics.
    """
    n = max(8, int(grid_size))
    if len(luma_grid) != n * n:
        raise ValueError("luma_grid length must match grid_size^2")

    # Trim or pad to power-of-2 cleanly
    n2 = _next_pow2(n)
    if n2 != n:
        padded = [0.0] * (n2 * n2)
        mean_fill = sum(luma_grid) / float(len(luma_grid))
        for y in range(n2):
            for x in range(n2):
                padded[y * n2 + x] = luma_grid[y * n + x] if (x < n and y < n) else mean_fill
        work_grid, n = padded, n2
    else:
        work_grid = list(luma_grid)

    mags = _fft_2d_magnitude(work_grid, n)
    ppd = pixels_per_degree(screen_width_px, screen_height_px, screen_diagonal_in, viewing_distance_cm)
    step = float(step_px) if step_px is not None else 1.0
    fs_x = ppd / max(0.5, step)
    fs_y = ppd / max(0.5, step)

    # Collect log-cone samples in CSF stress band (0.75..6.5 cpd)
    samples = []
    sector_excess = [0.0] * 12  # 15 deg orientation bins over [0, 180)
    sector_counts = [0] * 12
    total_band_e = 0.0
    max_amp = 0.0

    half = n // 2
    for ky in range(-half + 1, half):
        fy = (ky / float(n)) * fs_y
        iy = ky % n
        for kx in range(-half + 1, half):
            if kx == 0 and ky == 0:
                continue
            fx = (kx / float(n)) * fs_x
            f_rad = math.hypot(fx, fy)
            if 0.75 <= f_rad <= 6.5:
                ix = kx % n
                amp = mags[iy][ix]
                total_band_e += amp * amp
                if amp > max_amp:
                    max_amp = amp
                w_csf = math.exp(-0.5 * ((f_rad - 3.0) / 1.4) ** 2)
                log_a = math.log(max(1e-7, amp))
                target_base = -math.log(f_rad)
                theta_deg = math.degrees(math.atan2(fy, fx)) % 180.0
                sec = min(11, int(theta_deg // 15.0))
                samples.append((w_csf, log_a, target_base, amp, sec))

    if not samples:
        cone_residual = 0.0
        dominant_angle = 90.0
        anisotropy_ratio = 1.0
    else:
        # Weighted least-squares intercept c for ideal 2D circular cone: log A(fx, fy) = -log f + c
        sum_w = sum(s[0] for s in samples)
        c_cone = sum(s[0] * (s[1] - s[2]) for s in samples) / max(1e-9, sum_w)
        # Positive log residuals above the fitted cone reflect hyperexcitable narrowband grating spikes
        weighted_exc = 0.0
        for w_csf, log_a, target_base, amp, sec in samples:
            diff = log_a - (target_base + c_cone)
            if diff > 0.0 and amp > 0.008:
                exc = w_csf * (diff * diff)
                weighted_exc += exc
                sector_excess[sec] += exc
                sector_counts[sec] += 1

        mean_exc = weighted_exc / max(1e-9, sum_w)
        total_sec = sum(sector_excess)
        mean_sec = total_sec / 12.0
        best_sec = max(range(12), key=lambda i: sector_excess[i])
        dominant_angle = best_sec * 15.0 + 7.5 if total_sec > 1e-6 else 90.0
        anisotropy_ratio = (sector_excess[best_sec] / mean_sec) if mean_sec > 1e-9 else 1.0
        # Normalize 1/f cone residual excess to [0..1] combining excess MSE & directional anisotropy
        cone_residual = min(
            1.0,
            max(0.0, (mean_exc * 0.45) + min(1.0, max(0.0, anisotropy_ratio - 1.5) / 5.0) * 0.35 + min(1.0, max_amp * 4.0) * 0.20),
        )

    # P4 Retinal ON vs OFF polarity surface distribution
    bright_cnt = sum(1 for v in luma_grid if v >= 0.70)
    dark_cnt = sum(1 for v in luma_grid if v <= 0.25)
    inv_len = 1.0 / float(max(1, len(luma_grid)))
    bright_frac = bright_cnt * inv_len
    dark_frac = dark_cnt * inv_len
    mean_luma = sum(luma_grid) * inv_len

    if cone_residual >= 0.55:
        risk = "high"
    elif cone_residual >= 0.28:
        risk = "moderate"
    else:
        risk = "low"

    return {
        "cone_residual_energy": round(cone_residual, 3),
        "dominant_angle_deg": round(dominant_angle, 1),
        "anisotropy_ratio": round(anisotropy_ratio, 2),
        "peak_amplitude": round(max_amp, 4),
        "px_per_deg": round(ppd, 1),
        "risk_level": risk,
        "bright_off_fraction": round(bright_frac, 3),
        "dark_on_fraction": round(dark_frac, 3),
        "mean_luma": round(mean_luma, 3),
    }


def measure_desktop_2d_stress(
    viewing_distance_cm: float = 60.0,
    screen_diagonal_in: float = 24.0,
    grid_size: int = 64,
) -> Optional[dict]:
    """Capture a crisp central 2D patch (for 1/f cone FFT) + full-desktop grid (for ON/OFF polarity)."""
    patch = winlib.sample_desktop_luma_grid(size=grid_size, crop_px=256)
    if not patch:
        return None
    grid, n, sw, sh, step_px = patch
    res = analyze_2d_spectrum(
        grid,
        grid_size=n,
        viewing_distance_cm=viewing_distance_cm,
        screen_diagonal_in=screen_diagonal_in,
        screen_width_px=sw,
        screen_height_px=sh,
        step_px=step_px,
    )
    full = winlib.sample_desktop_luma_grid(size=32, crop_px=0)
    if full:
        flumas = full[0]
        inv_l = 1.0 / float(max(1, len(flumas)))
        res["bright_off_fraction"] = round(sum(1 for v in flumas if v >= 0.70) * inv_l, 3)
        res["dark_on_fraction"] = round(sum(1 for v in flumas if v <= 0.25) * inv_l, 3)
        res["mean_luma"] = round(sum(flumas) * inv_l, 3)
    return res


__all__ = [
    "fft_1d_magnitude",
    "pixels_per_degree",
    "analyze_scanlines",
    "measure_desktop_pattern_glare",
    "analyze_2d_spectrum",
    "measure_desktop_2d_stress",
]
