"""Read-only macOS SNTP verification. Never set or slew the system clock."""

import math
import os
import re
import subprocess
import time

# A missed UDP reply is not evidence that a recently verified clock is wrong.
# Permit two minutes with a conservative 100 ppm drift allowance, but never
# extend the original sample's age on a failed query or ignore a clock jump.
_sample = None


def _holdover():
    global _sample
    if _sample is not None:
        wall, mono, bound = _sample
        age = time.monotonic() - mono
        jump = abs((time.time() - wall) - age)
        if 0 <= age <= 120 and jump <= 0.050 and bound + age * 0.0001 + jump <= 0.250:
            return True, f"Clock verified (holdover {age:.0f}s)"
    _sample = None
    return False, "Mac clock could not be verified; TX blocked"


SERVERS = ("time.apple.com", "time.cloudflare.com", "time.google.com")


def _query(server):
    try:
        result = subprocess.run(
            ["/usr/bin/sntp", "-t", "2", "-n", "1", server],
            capture_output=True,
            timeout=3,
            env={**os.environ, "LC_ALL": "C"},
        )
        if result.returncode:
            return None
        matches = re.findall(
            r"^([+-]\d+(?:\.\d+)?)\s+\+/-\s+(\d+(?:\.\d+)?)\s+",
            result.stdout.decode(errors="replace"),
            re.M,
        )
        if not matches:
            return (server, None, None)
        offset, uncertainty = map(float, matches[-1])
        if not math.isfinite(offset) or not math.isfinite(uncertainty):
            return (server, None, None)
        return server, offset, uncertainty
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def health():
    global _sample
    from concurrent.futures import ThreadPoolExecutor
    from itertools import combinations

    if _sample is not None:
        wall, mono, _ = _sample
        if abs((time.time() - wall) - (time.monotonic() - mono)) > 0.050:
            _sample = None
            return False, "Mac clock changed; TX blocked"
    # Independent sources in parallel: a single slow/noisy server must not
    # interrupt a contact when two precise sources agree within their errors.
    with ThreadPoolExecutor(max_workers=3) as pool:
        reports = list(pool.map(_query, SERVERS))
    numeric = [r for r in reports if r is not None and r[1] is not None]
    safe = [r for r in numeric if abs(r[1]) + r[2] <= 0.250]
    pairs = [
        pair
        for pair in combinations(safe, 2)
        if abs(pair[0][1] - pair[1][1]) <= pair[0][2] + pair[1][2] + 0.020
    ]
    if pairs:
        pair = min(pairs, key=lambda p: max(abs(r[1]) + r[2] for r in p))
        bound = max(abs(r[1]) + r[2] for r in pair)
        best = min(pair, key=lambda r: r[2])
        _sample = (time.time(), time.monotonic(), bound)
        return (
            True,
            f"Clock verified ({best[1]*1000:+.1f}ms ±{best[2]*1000:.0f}ms; 2 sources)",
        )
    if any(r is not None for r in reports):
        # No agreeing pair: do not let holdover override measured disagreement
        # or a genuine error. A lone safe source plus timeouts is inconclusive.
        if len(numeric) == 1 and safe and all(r is None or r in safe for r in reports):
            return _holdover()
        _sample = None
        values = ", ".join(
            f"{r[0]} {r[1]*1000:+.0f}±{r[2]*1000:.0f}ms" for r in numeric
        )
        return False, "Mac clock not verified within 250ms; TX blocked" + (
            " (" + values + ")" if values else " (invalid reports)"
        )
    return _holdover()


class ClockMonitor:
    """Refresh network evidence in the background, never in the TX sequencer."""

    def __init__(self):
        import threading

        self.lock = threading.Lock()
        self.worker = None
        self.checked_at = float("-inf")
        self.result = (False, "Checking Mac clock; TX blocked")

    def _refresh(self):
        result = health()
        with self.lock:
            self.result = result
            self.checked_at = time.monotonic()

    def check(self):
        import threading

        with self.lock:
            if (
                self.worker is None or not self.worker.is_alive()
            ) and time.monotonic() - self.checked_at >= 45:
                self.worker = threading.Thread(
                    target=self._refresh, daemon=True, name="icomzero-clock"
                )
                self.worker.start()
            result = self.result
        if result[0]:
            valid, status = _holdover()
            return result if valid else (False, status)
        return result


_monitor = ClockMonitor()


def monitor_health():
    return _monitor.check()
