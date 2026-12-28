#!/usr/bin/python3 -I
"""Startup Wi-Fi latency policy; fixed no-argument privileged helper on Linux."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

HELPER = Path("/usr/libexec/icomzero-wifi-power")
NET = Path("/sys/class/net")
WARNING = "Wi-Fi power saving could not be disabled. Check system permissions and Wi-Fi driver support."


def interfaces():
    return sorted(
        p.name
        for p in NET.iterdir()
        if (p / "phy80211").exists()
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}", p.name)
    )


def tool(name):
    # The privileged path must never resolve commands through a caller's PATH.
    for root in ("/usr/sbin", "/usr/bin", "/sbin", "/bin"):
        p = Path(root) / name
        if p.is_file():
            return str(p)
    return None


def run(args):
    return subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=1.5,
        check=False,
    )


def apply_policy():
    """Only change power saving. Never reconnect, restart NM or alter radio state."""
    names = interfaces()
    result = {"ok": True, "disabled": [], "profile_saved": [], "failed": []}
    iw, nm = tool("iw"), tool("nmcli")
    for name in names:
        try:
            if not iw:
                raise OSError("iw unavailable")
            # A real driver readback is required; command success alone is not proof.
            run([iw, "dev", name, "set", "power_save", "off"])
            readback = run([iw, "dev", name, "get", "power_save"])
            if readback.returncode or not re.search(
                r"^\s*Power save:\s*off\s*$", readback.stdout, re.I | re.M
            ):
                raise OSError("Power saving remains enabled or unsupported")
            result["disabled"].append(name)
        except (OSError, subprocess.SubprocessError):
            result["failed"].append(name)
            result["ok"] = False
            continue
        if nm:
            try:
                current = run([nm, "-g", "GENERAL.CON-UUID", "device", "show", name])
                connection = str(uuid.UUID(current.stdout.strip()))
                saved = run(
                    [
                        nm,
                        "connection",
                        "modify",
                        "uuid",
                        connection,
                        "802-11-wireless.powersave",
                        "2",
                    ]
                )
                if saved.returncode == 0:
                    result["profile_saved"].append(name)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass  # Live setting is verified; unmanaged/disconnected Wi-Fi is valid.
    return result


def ensure_disabled():
    """Called before either Linux UI starts; return a visible warning on failure."""
    if sys.platform != "linux":
        return None
    try:
        if not interfaces():
            return None
        if os.geteuid() == 0:
            report = apply_policy()
        else:
            info = HELPER.lstat()
            parent = HELPER.parent.stat()
            if (
                HELPER.is_symlink()
                or info.st_uid != 0
                or info.st_mode & 0o022
                or parent.st_uid != 0
                or parent.st_mode & 0o022
            ):
                return WARNING
            response = run_helper()
            if response.returncode:
                return WARNING
            report = json.loads(response.stdout)
        if not isinstance(report, dict) or report.get("ok") is not True:
            return WARNING
        return None
    except (OSError, ValueError, subprocess.SubprocessError):
        return WARNING


def run_helper():
    return subprocess.run(
        ["/usr/bin/sudo", "-n", "--", str(HELPER)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=8,
        check=False,
    )


def main():
    # sudoers permits precisely this root-owned operation, without arguments.
    if len(sys.argv) != 1 or sys.platform != "linux" or os.geteuid() != 0:
        return 2
    try:
        report = apply_policy()
    except (OSError, subprocess.SubprocessError):
        report = {
            "ok": False,
            "disabled": [],
            "profile_saved": [],
            "failed": ["unavailable"],
        }
    print(json.dumps(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
