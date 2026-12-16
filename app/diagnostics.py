"""Shareable allow-listed diagnostics: never profiles, accounts or raw logs."""

import json
import math
import platform
from datetime import datetime, timezone
from pathlib import Path

from version import VERSION


def report(receiver=None, model=None):
    state = dict(getattr(receiver, "radio_state", {}) or {})
    profile = state.get("profile", {})
    from models import PROFILES

    model = profile.get("model", model)
    data = {
        "application": "ICOMzero",
        "version": VERSION,
        "utc": datetime.now(timezone.utc).isoformat(),
        "system": platform.system(),
        "system_release": platform.release(),
        "architecture": platform.machine(),
        "radio_model": model if model in PROFILES else "Auto / not identified",
        "session_present": receiver is not None,
        "telemetry": {},
    }
    for key in (
        "mode",
        "ptt",
        "tuner",
        "tx_ready",
        "power_ready",
        "swr",
        "alc",
        "watts",
        "watts_display",
        "requested_power",
    ):
        value = state.get(key)
        if type(value) is bool or type(value) in (int, float) and math.isfinite(value):
            data["telemetry"][key] = value
    hz = getattr(receiver, "frequency", None)
    if type(hz) is int and 0 < hz < 100_000_000_000:
        data["frequency_hz"] = hz
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def export(receiver=None, model=None):
    from ft8log import directory

    root = directory() / "diagnostics"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = root / (
        "ICOMzero-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f") + ".json"
    )
    with path.open("x", encoding="utf-8") as stream:
        path.chmod(0o600)
        stream.write(report(receiver, model))
    return path
