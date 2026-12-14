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

import importlib
import importlib.util
import math
import statistics
import sys
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, List, Optional, Sequence, Tuple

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
        proximity_alert_cm: float = 40.0,
    ) -> None:
        self.window_sec = max(10.0, float(window_sec))
        self.close_threshold = float(close_threshold)
        self.complete_threshold = float(complete_threshold)
        self.reopen_threshold = max(self.close_threshold, float(reopen_threshold))
        self.proximity_alert_cm = max(20.0, float(proximity_alert_cm))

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
        accommodative_alert = bool(med_dist is not None and med_dist < self.proximity_alert_cm)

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


def list_cameras() -> List[Dict[str, object]]:
    """Enumerate Windows UVC/video capture interfaces quickly via pure stdlib winreg."""
    if sys.platform != "win32":
        return []
    import winreg

    classes = [
        ("video_camera", r"SYSTEM\CurrentControlSet\Control\DeviceClasses\{E5323777-F976-4F5B-9B55-B94699C46E44}"),
        ("capture", r"SYSTEM\CurrentControlSet\Control\DeviceClasses\{65E8773D-8F56-11D0-A3B9-00A0C9223196}"),
    ]
    cameras: List[Dict[str, object]] = []
    seen = set()
    for dev_cls, reg_path in classes:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path) as k:
                idx = 0
                while True:
                    try:
                        sub = winreg.EnumKey(k, idx)
                        idx += 1
                    except OSError:
                        break
                    # Skip non-device metadata subkeys (e.g. 'Properties') and virtual audio nodes
                    low = sub.lower()
                    if not sub.startswith("##?#") or "root#amdsafd" in low:
                        continue
                    friendly = sub
                    try:
                        with winreg.OpenKey(k, sub) as sk:
                            fn, _ = winreg.QueryValueEx(sk, "FriendlyName")
                            if fn:
                                friendly = str(fn).strip()
                    except OSError:
                        pass
                    key = friendly.lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    cameras.append({
                        "index": len(cameras),
                        "name": friendly,
                        "device_class": dev_cls,
                    })
        except OSError:
            continue
    return cameras


def has_camera_backend() -> bool:
    """Return True if optional OpenCV backend is available for raw camera capture."""
    return bool(importlib.util.find_spec("cv2"))


def publish_metrics(metrics: dict, source: str = "live") -> dict:
    """Persist rolling ocular bio-metrics to signals.json for cross-process & daemon loop sharing."""
    from . import signals

    payload = dict(metrics)
    payload["source"] = source
    payload["updated_at"] = round(time.time(), 2)
    signals.update(ocular_metrics=payload)
    return payload


_SHARED_ANALYZER = BlinkCompletenessAnalyzer(window_sec=60.0)


def record_ocular_sample(
    ear: float,
    iris_width_px: Optional[float] = None,
    distance_cm: Optional[float] = None,
    focal_length_px: float = 600.0,
    proximity_alert_cm: float = 40.0,
    timestamp: Optional[float] = None,
    publish: bool = True,
) -> dict:
    """Ingest one timestamped ocular observation and return/publish updated rolling metrics."""
    ts = float(timestamp) if timestamp is not None else time.monotonic()
    dist = distance_cm
    if dist is None and iris_width_px is not None:
        dist = distance_cm_from_iris(float(iris_width_px), float(focal_length_px))
    _SHARED_ANALYZER.proximity_alert_cm = max(20.0, float(proximity_alert_cm))
    event = _SHARED_ANALYZER.update(ts, float(ear), dist)
    metrics = _SHARED_ANALYZER.metrics()
    if event:
        metrics["last_blink_event"] = event
    if publish:
        metrics = publish_metrics(metrics, source="sensor")
    return metrics


def simulate_demo_session(
    focal_length_px: float = 600.0,
    iris_width_px: float = 10.5,
    incomplete_ratio: float = 0.20,
    publish: bool = False,
) -> dict:
    """Run a deterministic 60-second ocular blink + iris-distance trace for calibration & testing."""
    dist_cm = distance_cm_from_iris(iris_width_px, focal_length_px) or 60.0
    ana = BlinkCompletenessAnalyzer(window_sec=60.0)
    t = 0.0
    for idx in range(12):
        # 12 blinks across 60s (12 bpm baseline)
        is_inc = (idx / 12.0) < max(0.0, min(1.0, incomplete_ratio))
        trough = 0.165 if is_inc else 0.09
        for dt, ear in ((0.0, 0.31), (0.08, 0.19), (0.16, trough), (0.26, 0.29)):
            ana.update(t + dt, ear, dist_cm)
        t += 5.0
    ana.update(t, 0.31, dist_cm)
    metrics = ana.metrics()
    if publish:
        metrics = publish_metrics(metrics, source="demo")
    return metrics


class OcularCameraSession:
    """Background contactless ocular telemetry session (~8-10 Hz).

    Supports optional `cv2` UVC camera frame capture (using Haar cascades + dark-pupil
    iris span / eyelid aspect estimation when OpenCV is installed) or a custom sample
    provider callable cleanly for zero-dep testability.
    """

    def __init__(
        self,
        camera_index: int = 0,
        focal_length_px: float = 600.0,
        proximity_alert_cm: float = 40.0,
        sample_provider: Optional[Callable[[], Optional[Tuple[float, Optional[float]]]]] = None,
    ) -> None:
        self.camera_index = int(camera_index)
        self.focal_length_px = float(focal_length_px)
        self.proximity_alert_cm = float(proximity_alert_cm)
        self.sample_provider = sample_provider
        self.analyzer = BlinkCompletenessAnalyzer(window_sec=60.0, proximity_alert_cm=self.proximity_alert_cm)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_error: Optional[str] = None
        self._latest_metrics: Optional[dict] = None
        self._samples_processed: int = 0

    @property
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def latest_metrics(self) -> Optional[dict]:
        return dict(self._latest_metrics) if self._latest_metrics else None

    def start(self) -> bool:
        if self.is_running:
            return True
        if self.sample_provider is None and (not has_camera_backend() or not list_cameras()):
            self._last_error = "No UVC webcam or OpenCV backend detected"
            return False
        self._stop.clear()
        self._last_error = None
        self._thread = threading.Thread(target=self._worker_loop, name="PaperScreenOcularSession", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

    def _worker_loop(self) -> None:
        cap = None
        eye_cascade = None
        face_cascade = None
        cv2_mod = None
        try:
            if self.sample_provider is None:
                cv2_mod = importlib.import_module("cv2")
                cap = cv2_mod.VideoCapture(self.camera_index, getattr(cv2_mod, "CAP_DSHOW", 0))
                if not cap or not cap.isOpened():
                    self._last_error = f"Camera index {self.camera_index} failed to open"
                    return
                data_dir = getattr(getattr(cv2_mod, "data", None), "haarcascades", "")
                if data_dir:
                    face_cascade = cv2_mod.CascadeClassifier(data_dir + "haarcascade_frontalface_default.xml")
                    eye_cascade = cv2_mod.CascadeClassifier(data_dir + "haarcascade_eye.xml")

            last_pub = 0.0
            while not self._stop.is_set():
                sample: Optional[Tuple[float, Optional[float]]] = None
                if self.sample_provider is not None:
                    sample = self.sample_provider()
                elif cap is not None and cv2_mod is not None:
                    ok_f, frame = cap.read()
                    if not ok_f or frame is None:
                        time.sleep(0.12)
                        continue
                    sample = self._estimate_from_cv2_frame(cv2_mod, frame, face_cascade, eye_cascade)

                if sample is not None:
                    ear, dist_or_iris = sample
                    dist_cm = None
                    if dist_or_iris is not None:
                        dist_cm = distance_cm_from_iris(dist_or_iris, self.focal_length_px)
                    now_m = time.monotonic()
                    self.analyzer.update(now_m, float(ear), dist_cm)
                    self._samples_processed += 1
                    self._latest_metrics = self.analyzer.metrics()
                    if (now_m - last_pub) >= 2.0:
                        last_pub = now_m
                        publish_metrics(self._latest_metrics, source="camera")
                time.sleep(0.10)
        except Exception as exc:
            self._last_error = str(exc)
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass

    @staticmethod
    def _estimate_from_cv2_frame(cv2_mod, frame, face_cascade, eye_cascade) -> Optional[Tuple[float, Optional[float]]]:
        """Lightweight anthropometric EAR + dark-iris diameter estimate from a BGR frame."""
        gray = cv2_mod.cvtColor(frame, cv2_mod.COLOR_BGR2GRAY)
        roi = gray
        if face_cascade is not None and not face_cascade.empty():
            faces = face_cascade.detectMultiScale(gray, 1.2, 4, minSize=(80, 80))
            if len(faces) > 0:
                fx, fy, fw, fh = max(faces, key=lambda r: r[2] * r[3])
                roi = gray[fy : fy + int(fh * 0.55), fx : fx + fw]
        if eye_cascade is None or eye_cascade.empty():
            return None
        eyes = eye_cascade.detectMultiScale(roi, 1.15, 4, minSize=(20, 20))
        if len(eyes) == 0:
            # Eyes temporarily occluded during blink frame -> low EAR trough
            return (0.11, None)
        ex, ey, ew, eh = max(eyes, key=lambda r: r[2] * r[3])
        patch = roi[ey + eh // 4 : ey + (3 * eh) // 4, ex + ew // 5 : ex + (4 * ew) // 5]
        if patch.size == 0:
            return None
        # Dark iris / pupil horizontal run + vertical eyelid contrast proxy
        col_means = patch.mean(axis=0)
        thr = float(col_means.min()) + 0.35 * float(col_means.max() - col_means.min())
        iris_px = float((col_means <= thr).sum())
        row_contrast = float(patch.std(axis=0).mean())
        ear_proxy = max(0.08, min(0.38, row_contrast / 75.0))
        return (ear_proxy, iris_px if iris_px >= 4.0 else None)


def status() -> dict:
    """Return camera hardware discovery, backend availability, and latest persisted metrics."""
    from . import signals

    cams = list_cameras()
    persisted = signals.load().get("ocular_metrics")
    return {
        "cameras": cams,
        "camera_count": len(cams),
        "cv2_backend_available": has_camera_backend(),
        "ready_for_camera": bool(cams and has_camera_backend()),
        "latest_metrics": persisted,
    }


__all__ = [
    "ANATOMICAL_IRIS_DIAMETER_MM",
    "distance_cm_from_iris",
    "eye_aspect_ratio",
    "BlinkCompletenessAnalyzer",
    "OcularCameraSession",
    "list_cameras",
    "has_camera_backend",
    "publish_metrics",
    "record_ocular_sample",
    "simulate_demo_session",
    "status",
]
