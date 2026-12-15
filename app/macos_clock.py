"""Read-only macOS SNTP verification. Never set or slew the system clock."""

import math
import os
import re
import subprocess


def health():
    try:
        result = subprocess.run(
            ["/usr/bin/sntp", "-t", "2", "-n", "1", "time.apple.com"],
            capture_output=True,
            timeout=3,
            env={**os.environ, "LC_ALL": "C"},
        )
        if result.returncode:
            return False, "Mac clock could not be verified; TX blocked"
        text = result.stdout.decode(errors="replace")
        matches = re.findall(
            r"^([+-]\d+(?:\.\d+)?)\s+\+/-\s+(\d+(?:\.\d+)?)\s+", text, re.M
        )
        if not matches:
            return False, "Mac clock report invalid; TX blocked"
        offset, uncertainty = map(float, matches[-1])
        if (
            not math.isfinite(offset)
            or not math.isfinite(uncertainty)
            or abs(offset) + uncertainty > 0.250
        ):
            return False, "Mac clock error exceeds 250ms; TX blocked"
        return True, f"Clock verified ({offset*1000:+.1f}ms ±{uncertainty*1000:.0f}ms)"
    except (OSError, ValueError, subprocess.SubprocessError):
        return False, "Mac clock could not be verified; TX blocked"
