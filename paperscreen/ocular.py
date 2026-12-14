"""Contactless Ocular Bio-Metrics Math Engine (Pure Python, Zero Dependencies).

Research Basis:
- Monocular Viewing Distance Estimation via Anatomical 11.7 mm Iris Constant:
  Because visible horizontal iris diameter (HVID) is near-constant in healthy
  adults (~11.7 mm +/- 0.4 mm, MediaPipe Iris / optometric standards), metric
  eye-to-camera viewing distance follows exact pinhole perspective:
      D_cm = (focal_length_px * 11.7) / (10.0 * iris_width_px)
- Incomplete (Partial) Blink Detection via Eye Aspect Ratio (EAR) Trough Depth:
  TFOS DEWS II / Lifestyle Report 2023 highlight that incomplete blinks (where
  the upper lid leaves the inferior cornea exposed) drive tear-film instability
  far more strongly than total blink rate drops alone.
"""

from __future__ import annotations

import math
import statistics
from collections import deque
from typing import Deque, Optional, Sequence, Tuple

ANATOMICAL_IRIS_DIAMETER_MM = 11.7


def distance_cm_from_iris(
    iris_width_px: float,
    focal_length_px: float,
    iris_mm: float = ANATOMICAL_IRIS_DIAMETER_MM,
) -> Optional[float]:
    """Compute metric viewing distance in centimeters using the 11.7 mm iris reference."""
    if iris_width_px <= 1e-3 or focal_length_px <= 1e-3 or iris_mm <= 0.0:
        return None
    d_cm = (float(focal_length_px) * float(iris_mm)) / (10.0 * float(iris_width_px))
    return round(max(15.0, min(250.0, d_cm)), 1)


def _dist2d(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def eye_aspect_ratio(landmarks_6: Sequence[Tuple[float, float]]) -> float:
    """Compute Eye Aspect Ratio (EAR) from 6 ordered periocular landmarks [p1..p6]."""
    if len(landmarks_6) < 6:
        raise ValueError("eye_aspect_ratio requires 6 landmarks (p1..p6)")
    p1, p2, p3, p4, p5, p6 = landmarks_6[:6]
    horiz = _dist2d(p1, p4)
    if horiz <= 1e-6:
        return 0.0
    v1 = _dist2d(p2, p6)
    v2 = _dist2d(p3, p5)
    return (v1 + v2) / (2.0 * horiz)


class BlinkCompletenessAnalyzer:
    """Stateful real-time EAR + iris-distance time-series analyzer.

    Distinguishes complete blinks (EAR <= `complete_threshold`, full corneal wipe)
    from incomplete/partial blinks (`complete_threshold < EAR <= close_threshold`)
    which strongly predict digital eye strain tear-film instability.
    """

    def __init__(
        self,
        window_sec: float = 60.0,
        close_threshold: float = 0.21,
        complete_threshold: float = 0.13,
        reopen_threshold: float = 0.23,
    ) -> None:
        self.window_sec = max(10.0, float(window_sec))
        self.close_threshold = float(close_threshold)
        self.complete_threshold = float(complete_threshold)
        self.reopen_threshold = max(self.close_threshold, float(reopen_threshold))

        self._closing = False
        self._trough_ear = 1.0
        self._blink_start_t = 0.0
        # Store (timestamp, is_complete)
        self._blinks: Deque[Tuple[float, bool]] = deque()
        self._distances: Deque[Tuple[float, float]] = deque()
        self._last_t: float = 0.0
        self._first_t: Optional[float] = None

    def update(
        self,
        timestamp: float,
        ear: float,
        distance_cm: Optional[float] = None,
    ) -> Optional[str]:
        """Ingest one timestamped EAR observation; returns 'complete' or 'incomplete' on blink end."""
        t = float(timestamp)
        if self._first_t is None:
            self._first_t = t
        self._last_t = t

        if distance_cm is not None and math.isfinite(distance_cm):
            self._distances.append((t, float(distance_cm)))

        event: Optional[str] = None
        if not self._closing:
            if ear < self.close_threshold:
                self._closing = True
                self._trough_ear = float(ear)
                self._blink_start_t = t
        else:
            if ear < self._trough_ear:
                self._trough_ear = float(ear)
            if ear >= self.reopen_threshold:
                dur = t - self._blink_start_t
                self._closing = False
                if 0.04 <= dur <= 1.2:
                    is_complete = self._trough_ear <= self.complete_threshold
                    self._blinks.append((t, is_complete))
                    event = "complete" if is_complete else "incomplete"

        cutoff = t - self.window_sec
        while self._blinks and self._blinks[0][0] < cutoff:
            self._blinks.popleft()
        while self._distances and self._distances[0][0] < cutoff:
            self._distances.popleft()

        return event

    def metrics(self) -> dict:
        """Compute rolling blink completeness, IBI, distance, and TFOS dry-eye risk."""
        total = len(self._blinks)
        complete = sum(1 for _, c in self._blinks if c)
        incomplete = total - complete
        inc_pct = (100.0 * incomplete / total) if total > 0 else 0.0

        span_min = 1.0
        if self._first_t is not None and self._last_t > self._first_t:
            elapsed = min(self.window_sec, self._last_t - self._first_t)
            span_min = max(1.0 / 6.0, elapsed / 60.0)
        bpm = total / span_min

        mean_ibi = 0.0
        if total >= 2:
            ts = [b[0] for b in self._blinks]
            intervals = [ts[i + 1] - ts[i] for i in range(len(ts) - 1)]
            mean_ibi = sum(intervals) / len(intervals)

        med_dist = (
            round(statistics.median(d for _, d in self._distances), 1)
            if self._distances
            else None
        )
        accommodative_alert = bool(med_dist is not None and med_dist < 40.0)

        if (bpm < 8.0 and total > 0) or inc_pct >= 35.0:
            risk = "high"
        elif (bpm < 12.0 and total > 0) or inc_pct >= 20.0:
            risk = "moderate"
        else:
            risk = "low"

        return {
            "blinks_per_min": round(bpm, 1),
            "complete_blinks": complete,
            "incomplete_blinks": incomplete,
            "incomplete_blink_pct": round(inc_pct, 1),
            "mean_ibi_sec": round(mean_ibi, 2),
            "distance_cm": med_dist,
            "accommodative_alert": accommodative_alert,
            "tfos_dry_eye_risk": risk,
        }


__all__ = [
    "ANATOMICAL_IRIS_DIAMETER_MM",
    "distance_cm_from_iris",
    "eye_aspect_ratio",
    "BlinkCompletenessAnalyzer",
]
