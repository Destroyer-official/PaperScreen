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


__all__ = [
    "fft_1d_magnitude",
    "pixels_per_degree",
    "analyze_scanlines",
    "measure_desktop_pattern_glare",
]
