"""20-20-20 break reminder with toasts and idle-awareness.

Evidence: regular breaks are the best-supported digital-eye-strain
mitigation (TFOS Lifestyle 2023, PMID 37062428); adherence is the
bottleneck (PMID 41322997) -> gentle escalating toasts, idle-aware.

Console fallback when toasts are unavailable. Detachable via
`paperscreen break --detached` so the timer survives closing the terminal.
"""

from __future__ import annotations

import datetime
import os
import subprocess
import sys
import time
from typing import Optional

from . import config, signals, toasts

GENTLE = "Look at something ~6 m (20 ft) away for 20 seconds."
ESCALATING = [
    GENTLE,
    "Still here? Your eyes need a focus change - glance out a window.",
    "Break skipped. Blink 10 times slowly, then look far away for 20 s.",
]
ESCALATING_BLINK = [
    "Look ~6 m (20 ft) away for 20 s, and take 5 slow complete blinks to reset tear film.",
    "Still focused close? Relax focus + neck: look far away 20 s, roll shoulders, + 8 full blinks.",
    "Break skipped. Close eyes 3 s, blink 10 times fully, rotate neck gently, and look 20 ft away.",
]


_BREAKS_MUTEX_NAME = "Local\\PaperScreenBreaksMutex"
_breaks_mutex_handle = None


def _lock_path() -> str:
    return os.path.join(config.config_dir(), "breaks.lock")


def _acquire_lock() -> bool:
    """Acquire single-instance lock via OS Named Mutex and write PID file."""
    global _breaks_mutex_handle
    if sys.platform == "win32":
        try:
            from . import winlib
            k32 = winlib.kernel32()
            ERROR_ALREADY_EXISTS = 183
            h = k32.CreateMutexW(None, True, _BREAKS_MUTEX_NAME)
            if not h or k32.GetLastError() == ERROR_ALREADY_EXISTS:
                if h:
                    k32.CloseHandle(h)
                return False
            _breaks_mutex_handle = h
        except Exception:
            pass

    # Record PID file for diagnostic/management tools
    try:
        os.makedirs(config.config_dir(), exist_ok=True)
        with open(_lock_path(), "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass
    return True


def _release_lock() -> None:
    """Release OS Named Mutex and clean up PID file."""
    global _breaks_mutex_handle
    if _breaks_mutex_handle:
        try:
            from . import winlib
            winlib.kernel32().ReleaseMutex(_breaks_mutex_handle)
            winlib.kernel32().CloseHandle(_breaks_mutex_handle)
        except Exception:
            pass
        _breaks_mutex_handle = None
    try:
        os.remove(_lock_path())
    except OSError:
        pass


def _user_idle_seconds() -> float:
    """Seconds since last user keyboard/mouse input (0 if unavailable)."""
    try:
        from . import winlib
        import ctypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        info = LASTINPUTINFO()
        info.cb = ctypes.sizeof(LASTINPUTINFO)
        if winlib.user32().GetLastInputInfo(ctypes.byref(info)):
            # dwTime is 32-bit tick count from GetTickCount; compare modulo 2^32 or with tick64
            now_tick = winlib.get_tick_count_64() & 0xFFFFFFFF
            millis = (now_tick - info.dwTime) & 0xFFFFFFFF
            return max(0.0, millis / 1000.0)
    except Exception:
        pass
    return 0.0


def record_event(event: str = "prompted") -> dict:
    """Persist a daily break adherence event ('prompted', 'taken', or 'skipped')."""
    today = datetime.date.today().isoformat()
    try:
        j = signals.load()
        stats = dict(j.get("break_stats") or {})
        if stats.get("date") != today:
            stats = {"date": today, "taken": 0, "skipped": 0, "prompted": 0}
        stats["prompted"] = int(stats.get("prompted", 0)) + 1
        if event == "taken":
            stats["taken"] = int(stats.get("taken", 0)) + 1
        elif event == "skipped":
            stats["skipped"] = int(stats.get("skipped", 0)) + 1
        signals.update(break_stats=stats)
        return stats
    except Exception:
        return {"date": today, "taken": 0, "skipped": 0, "prompted": 0}


def _record_adherence(taken: bool) -> dict:
    """Persist daily break adherence counters in signals journal."""
    return record_event("taken" if taken else "skipped")


def get_stats() -> dict:
    """Return today's break adherence stats."""
    today = datetime.date.today().isoformat()
    try:
        stats = dict((signals.load().get("break_stats") or {}))
        if stats.get("date") == today:
            return stats
    except Exception:
        pass
    return {"date": today, "taken": 0, "skipped": 0, "prompted": 0}


class BreakScheduler:
    """Non-blocking, presentation-aware, idle-aware 20-20-20 + Blink break scheduler.

    Designed to be ticked directly inside the resident Daemon poll loop (~0.5 s).
    - Resets timer automatically if the user takes a natural break (idle >= 45s).
    - Defers reminders during presentations, exclusive fullscreen games, or Quiet Time.
    - Evaluates break compliance after `duration_seconds` and records adherence stats.
    """

    def __init__(self, start_mono: Optional[float] = None):
        now = time.monotonic() if start_mono is None else start_mono
        self.last_reset_mono: float = now
        self.snooze_until_mono: float = 0.0
        self.break_end_mono: Optional[float] = None
        self.consecutive_skips: int = 0
        self.deferred_for_presentation: bool = False

    def snooze(self, minutes: int = 30, now_mono: Optional[float] = None) -> None:
        now = time.monotonic() if now_mono is None else now_mono
        self.snooze_until_mono = now + max(1, int(minutes)) * 60.0
        self.break_end_mono = None
        self.deferred_for_presentation = False

    def reset(self, now_mono: Optional[float] = None) -> None:
        now = time.monotonic() if now_mono is None else now_mono
        self.last_reset_mono = now
        self.break_end_mono = None
        self.deferred_for_presentation = False

    def remaining_seconds(self, interval_minutes: int = 20, now_mono: Optional[float] = None) -> int:
        now = time.monotonic() if now_mono is None else now_mono
        if now < self.snooze_until_mono:
            return max(0, int(round(self.snooze_until_mono - now)))
        target = self.last_reset_mono + max(1, int(interval_minutes)) * 60.0
        return max(0, int(round(target - now)))

    def tick(
        self,
        now_mono: Optional[float] = None,
        idle_seconds: Optional[float] = None,
        enabled: bool = True,
        interval_minutes: int = 20,
        duration_seconds: int = 20,
        presentation_blocked: bool = False,
        blink_prompts: bool = True,
        evaporative_load: float = 0.0,
        hippus_fatigue_index: Optional[float] = None,
    ) -> Optional[dict]:
        """Advance scheduler state. Returns an event dict if a reminder or completion occurred."""
        if not enabled:
            return None

        now = time.monotonic() if now_mono is None else now_mono
        idle = _user_idle_seconds() if idle_seconds is None else float(idle_seconds)

        # 1. Check if a break window just finished -> evaluate adherence
        if self.break_end_mono is not None:
            if now >= self.break_end_mono:
                took_break = idle >= max(5.0, float(duration_seconds) * 0.4)
                if took_break:
                    self.consecutive_skips = 0
                else:
                    self.consecutive_skips += 1
                self.break_end_mono = None
                self.last_reset_mono = now
                stats = _record_adherence(taken=took_break)
                return {"event": "break_evaluated", "taken": took_break, "stats": stats}
            return None

        # 2. Natural rest detection: if user stepped away >= max(duration, 45s), reset work clock
        if idle >= max(float(duration_seconds), 45.0):
            self.last_reset_mono = now
            self.consecutive_skips = 0
            self.deferred_for_presentation = False
            return None

        # 3. Respect snooze
        if now < self.snooze_until_mono:
            return None

        # 4. Check if work interval has elapsed (bounded DEWS III / hippus adaptive tightening)
        base_min = max(1, int(interval_minutes))
        stress = max(0.0, min(1.0, float(evaporative_load or 0.0)))
        if hippus_fatigue_index is not None:
            stress = max(stress, max(0.0, min(1.0, float(hippus_fatigue_index))))
        dews_adapted = False
        eff_min = base_min
        if stress > 0.35 and base_min > 8:
            # Conservative linear compression up to 40%, clamped >= 12 min (for 20 min default)
            floor_min = min(base_min, max(8, int(round(base_min * 0.60))))
            factor = max(0.0, min(1.0, (stress - 0.35) / 0.65))
            eff_min = max(floor_min, int(round(base_min - factor * (base_min - floor_min))))
            dews_adapted = eff_min < base_min

        interval_sec = eff_min * 60.0
        if (now - self.last_reset_mono) < interval_sec:
            return None

        # 5. Defer politely if user is in fullscreen/presentation/D3D/Quiet Hours
        if presentation_blocked:
            self.deferred_for_presentation = True
            return None

        # 6. Trigger reminder
        pool = ESCALATING_BLINK if blink_prompts else ESCALATING
        msg = pool[min(self.consecutive_skips, len(pool) - 1)]
        self.break_end_mono = now + max(5, int(duration_seconds))
        self.deferred_for_presentation = False
        return {
            "event": "break_prompt",
            "title": "PaperScreen Eye Break (20-20-20)",
            "message": msg,
            "skip_level": self.consecutive_skips,
            "duration_seconds": int(duration_seconds),
            "effective_interval_minutes": eff_min,
            "dews_iii_adapted": dews_adapted,
        }


def _notify(index: int, console: bool, blink_prompts: bool = True) -> None:
    pool = ESCALATING_BLINK if blink_prompts else ESCALATING
    msg = pool[min(index, len(pool) - 1)]
    if console:
        now = datetime.datetime.now().strftime("%H:%M:%S")
        print(f"[{now}] BREAK: {msg}", flush=True)
    else:
        toasts.show("PaperScreen break", msg, reminder=True)


def run(interval_minutes: int = 20, duration_seconds: int = 20,
        console: bool = False, escalate_after: int = 2) -> int:
    """Blocking reminder loop with monotonic wall-clock timing. Ctrl+C to stop."""
    if not _acquire_lock():
        print("Another break timer is already running.", file=sys.stderr)
        return 1
    if not console:
        print(f"Break timer running (reminders every {interval_minutes} min). Ctrl+C to stop.",
              flush=True)
    skipped = 0
    interval_sec = interval_minutes * 60
    try:
        while True:
            # Monotonic wall-clock wait (resilient to sleep/wake)
            deadline = time.monotonic() + interval_sec
            while time.monotonic() < deadline:
                time.sleep(1.0)

            # Idle > 2 min likely means user is already resting/away
            if _user_idle_seconds() > 120:
                continue

            blink_prompts = bool(config.load().get("break_blink_prompts", True))
            _notify(skipped, console, blink_prompts=blink_prompts)

            # Break window
            was_active = _user_idle_seconds() < 10
            break_deadline = time.monotonic() + duration_seconds
            while time.monotonic() < break_deadline:
                time.sleep(1.0)

            if was_active and _user_idle_seconds() < 10:
                skipped += 1
                _record_adherence(taken=False)
            else:
                skipped = 0
                _record_adherence(taken=True)
    except KeyboardInterrupt:
        if not console:
            print("\nBreak timer stopped.")
        return 0
    finally:
        _release_lock()


def run_detached(interval_minutes: int, duration_seconds: int) -> int:
    """Spawn a detached break timer via pythonw or frozen executable (no console flash)."""
    from . import spawn

    pkg_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = spawn.clean_subprocess_env(pkg_root)
    if getattr(sys, "frozen", False):
        exe = sys.executable
        args = [
            exe, "break",
            "--interval", str(interval_minutes),
            "--duration", str(duration_seconds),
            "--console-quiet",
        ]
        cwd = os.path.dirname(sys.executable)
    else:
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        exe = pythonw if os.path.isfile(pythonw) else sys.executable
        args = [
            exe, "-m", "paperscreen", "break",
            "--interval", str(interval_minutes),
            "--duration", str(duration_seconds),
            "--console-quiet",
        ]
        cwd = pkg_root

    try:
        subprocess.Popen(
            args,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            cwd=cwd,
            close_fds=True,
        )
        return 0
    except OSError:
        return 1


__all__ = [
    "BreakScheduler",
    "get_stats",
    "run",
    "run_detached",
    "GENTLE",
    "ESCALATING",
    "ESCALATING_BLINK",
]


if __name__ == "__main__":
    a = sys.argv[1:]
    quiet = "--console-quiet" in a
    a = [x for x in a if x != "--console-quiet"]
    interval = int(a[0]) if a else 20
    duration = int(a[1]) if len(a) > 1 else 20
    sys.exit(run(interval, duration, console=quiet))
