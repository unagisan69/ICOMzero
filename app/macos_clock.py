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


def health():
    global _sample
    # Check continuity before accepting another network measurement too.
    if _sample is not None:
        wall, mono, _ = _sample
        if abs((time.time() - wall) - (time.monotonic() - mono)) > 0.050:
            _sample = None
            return False, "Mac clock changed; TX blocked"
    try:
        result = subprocess.run(
            ["/usr/bin/sntp", "-t", "2", "-n", "1", "time.apple.com"],
            capture_output=True,
            timeout=3,
            env={**os.environ, "LC_ALL": "C"},
        )
        if result.returncode:
            return _holdover()
        text = result.stdout.decode(errors="replace")
        matches = re.findall(
            r"^([+-]\d+(?:\.\d+)?)\s+\+/-\s+(\d+(?:\.\d+)?)\s+", text, re.M
        )
        if not matches:
            _sample = None
            return False, "Mac clock report invalid; TX blocked"
        offset, uncertainty = map(float, matches[-1])
        if (
            not math.isfinite(offset)
            or not math.isfinite(uncertainty)
            or abs(offset) + uncertainty > 0.250
        ):
            _sample = None
            return False, "Mac clock error exceeds 250ms; TX blocked"
        _sample = (time.time(), time.monotonic(), abs(offset) + uncertainty)
        return True, f"Clock verified ({offset*1000:+.1f}ms ±{uncertainty*1000:.0f}ms)"
    except (OSError, ValueError, subprocess.SubprocessError):
        return _holdover()
