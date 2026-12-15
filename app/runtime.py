"""Small platform boundary shared by playback and release installation."""

import os
import sys
from pathlib import Path
import platform as host_platform
import struct


def is_macos():
    return sys.platform == "darwin"


def config_directory():
    if os.environ.get("XDG_CONFIG_HOME"):
        return Path(os.environ["XDG_CONFIG_HOME"]) / "icomzero"
    return Path.home() / (
        "Library/Application Support/ICOMzero" if is_macos() else ".config/icomzero"
    )


def cache_directory():
    if os.environ.get("XDG_CACHE_HOME"):
        return Path(os.environ["XDG_CACHE_HOME"]) / "icomzero-updates"
    return Path.home() / (
        "Library/Caches/ICOMzero" if is_macos() else ".cache/icomzero-updates"
    )


def target():
    # Installed desktop marker also survives sudo's environment filtering.
    return (
        "desktop"
        if (
            is_macos()
            or Path(__file__).with_name("desktop-platform").exists()
            or os.environ.get("ICOMZERO_PLATFORM") == "desktop"
        )
        else "cardputer"
    )


def audio_device():
    return os.environ.get("ICOMZERO_AUDIO_DEVICE", "pulse")


def playback_env():
    env = dict(os.environ)
    if target() == "cardputer":
        env["PULSE_SINK"] = "alsa_output.platform-sound.stereo-fallback"
    return env


def package_architecture(platform=None):
    """Return the supported native Debian package architecture."""
    if (platform or target()) != "desktop":
        return "arm64"
    machine = host_platform.machine().lower()
    architecture = {
        "aarch64": "arm64",
        "arm64": "arm64",
        "x86_64": "amd64",
        "amd64": "amd64",
    }.get(machine)
    if not architecture or struct.calcsize("P") != 8:
        raise ValueError("No desktop Debian package for this architecture")
    return architecture


def release_asset(version, platform=None):
    platform = platform or target()
    if is_macos() and platform == "desktop":
        if host_platform.machine().lower() not in ("arm64", "aarch64"):
            raise ValueError("This macOS preview supports Apple Silicon")
        return f"ICOMzero_{version}_macos_arm64.dmg"
    prefix = "icomzero-desktop" if platform == "desktop" else "icomzero"
    return f"{prefix}_{version}-1_{package_architecture(platform)}.deb"


KEYBOARD_PATHS = (
    "/dev/input/by-path/platform-3f804000.i2c-event",
    "/dev/input/cardputer-zero-internal",
)


def open_keyboard():
    """Prefer the shared keyboard when a remote service grabs physical input.

    Stable symlinks avoid depending on event numbers. Never grab either node;
    callers use the same selected descriptor for key events and held-key state.
    """
    last_error = None
    for path in KEYBOARD_PATHS:
        try:
            return open(path, "rb", buffering=0)
        except OSError as error:
            last_error = error
    raise OSError(
        "Unable to open Cardputer keyboard: " + ", ".join(KEYBOARD_PATHS)
    ) from last_error
