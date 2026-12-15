"""Hold-to-talk microphone capture and paced, receive-confirmed voice sessions."""

from array import array
from collections import deque
from dataclasses import dataclass
from pathlib import Path
import os
import fcntl
import re
import subprocess
import threading
import time

from runtime import target, is_macos
from profiles import ProfileStore

LEASE_SECONDS = 1.0
MAX_TX_SECONDS = 180
CARDPUTER_SOURCE = "alsa_input.platform-sound.stereo-fallback"


def physical_key_held(fd, code):
    keys = bytearray(96)
    try:
        fcntl.ioctl(
            fd, (2 << 30) | (len(keys) << 16) | (ord("E") << 8) | 0x18, keys, True
        )
        return bool(keys[code // 8] & (1 << (code % 8)))
    except OSError:
        return False


@dataclass(frozen=True)
class CaptureDevice:
    device: str
    label: str
    usb: bool
    numeric: str


def capture_devices():
    """Enumerate hardware capture PCMs only, not desktop monitor/default sinks."""
    if is_macos():
        from macos_audio import capture_devices as mac_devices

        return mac_devices()
    try:
        result = subprocess.run(
            ["arecord", "-l"],
            capture_output=True,
            text=True,
            timeout=3,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("Could not list hardware microphones") from error
    if result.returncode:
        return []
    devices = []
    for line in result.stdout.splitlines():
        match = re.match(r"card (\d+):\s*([A-Za-z0-9_-]+)\s.*device (\d+):", line)
        if not match or any(
            name in line.lower() for name in ("dummy", "loopback", "monitor")
        ):
            continue
        card, card_id, device = match.groups()
        usb = (Path("/proc/asound") / ("card" + card) / "usbid").exists()
        devices.append(
            CaptureDevice(
                f"plughw:CARD={card_id},DEV={device}",
                line.strip(),
                usb or "usb" in line.lower(),
                f"plughw:{card},{device}",
            )
        )
    return devices


def capture_device(platform=None, selected=None):
    """Fail closed on a missing selected microphone; never use a monitor."""
    platform = platform or target()
    devices = capture_devices()
    if platform == "desktop":
        if selected is None:
            selected = ProfileStore().read().get("voice_device", "")
        if selected:
            for device in devices:
                if device.device == selected:
                    return device.device
            raise ValueError("Selected microphone unavailable; check Audio settings")
        # Preserve the uConsole's USB preference; other desktops may have
        # a real internal microphone. Use the ALSA card ID, not its index.
        if devices:
            return next((d.device for d in devices if d.usb), devices[0].device)
    elif devices:
        # The stock PipeWire session owns the ES8389. Never capture its
        # speaker monitor or choose an attached USB dongle ahead of it.
        if any("es8389" in d.label.lower() for d in devices):
            return "pulse"
        return devices[0].numeric
    raise ValueError(
        "Connect or select a microphone before using PTT"
        if platform == "desktop"
        else "Built-in microphone unavailable"
    )


class Microphone:
    def __init__(self, rate, frame_ms=10):
        self.rate = rate
        self.frame_ms = frame_ms
        self.frames = deque(maxlen=24)
        self.lock = threading.Lock()
        self.error = ""
        self.process = None
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            device = capture_device()
            if self.stopped.is_set():
                return
            env = None
            if device == "pulse":
                env = {**os.environ, "PULSE_SOURCE": CARDPUTER_SOURCE}
            self.process = subprocess.Popen(
                [
                    "arecord",
                    "-q",
                    "-D",
                    device,
                    "-t",
                    "raw",
                    "-f",
                    "S16_LE",
                    "-r",
                    str(self.rate),
                    "-c",
                    "1",
                    "--period-time=10000",
                    "--buffer-time=100000",
                ],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
            )
            size = self.rate * self.frame_ms // 1000 * 2
            pending = bytearray()
            settled_at = time.monotonic() + 0.25
            while not self.stopped.is_set():
                chunk = self.process.stdout.read(size - len(pending))
                if not chunk:
                    raise ValueError("Microphone unavailable or disconnected")
                pending.extend(chunk)
                if len(pending) == size:
                    if time.monotonic() >= settled_at:
                        with self.lock:
                            self.frames.append((time.monotonic(), bytes(pending)))
                    pending.clear()
        except Exception as error:
            if not self.stopped.is_set():
                self.error = (
                    str(error)
                    if isinstance(error, ValueError)
                    else "Microphone unavailable"
                )
        finally:
            self.stop()
            if self.process:
                try:
                    self.process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
                self.process.stdout.close()

    def ready(self):
        with self.lock:
            return len(self.frames) >= 3

    def trim(self):
        with self.lock:
            while len(self.frames) > 3:
                self.frames.popleft()

    def take(self, now):
        with self.lock:
            while self.frames and now - self.frames[0][0] > 0.16:
                self.frames.popleft()
            return self.frames.popleft()[1] if self.frames else None

    def stop(self):
        self.stopped.set()
        if self.process and self.process.poll() is None:
            try:
                self.process.terminate()
            except ProcessLookupError:
                pass


class Control:
    """UI lease: a stuck UI/focus loss must not leave the radio keyed."""

    def __init__(self):
        self.lock = threading.Lock()
        self.wanted = False
        self.cancelled = False
        self.touched = 0
        self.state = "idle"
        self.status = "Hold P to talk"
        self.level = 50
        self.pause_playback = lambda: True

    def press(self, now=None):
        with self.lock:
            if self.state in ("stopping", "draining"):
                return False
            self.wanted = True
            self.cancelled = False
            self.touched = time.monotonic() if now is None else now
            return True

    def heartbeat(self, now=None):
        with self.lock:
            if self.wanted:
                self.touched = time.monotonic() if now is None else now

    def release(self):
        with self.lock:
            self.wanted = False

    def cancel(self):
        with self.lock:
            self.wanted = False
            self.cancelled = True

    def held(self, now):
        with self.lock:
            return self.wanted and now - self.touched <= LEASE_SECONDS


class Pacer:
    def __init__(
        self,
        control,
        prepare,
        restore,
        ptt,
        packet,
        ready,
        keyed,
        off_confirmed,
        restored,
        eligible,
        protection,
        fault,
        publish=lambda *_: None,
        rate=48000,
        microphone=None,
        drain_seconds=0.15,
        frame_ms=10,
    ):
        self.control, self.prepare, self.restore = control, prepare, restore
        self.ptt, self.packet, self.ready, self.keyed = ptt, packet, ready, keyed
        self.off_confirmed, self.restored, self.eligible = (
            off_confirmed,
            restored,
            eligible,
        )
        self.protection, self.fault, self.publish = protection, fault, publish
        self.rate = rate
        self.period = frame_ms / 1000
        if is_macos() and microphone is None:
            from macos_audio import Microphone as MacMicrophone

            microphone = lambda rate: MacMicrophone(rate, frame_ms)
        self.microphone = microphone or (lambda rate: Microphone(rate, frame_ms))
        self.drain_seconds = drain_seconds
        self.drain_until = None
        self.capture = None
        self.phase = "idle"
        self.since = self.next_audio = self.last_audio = self.off_retry = 0

    def status(self, phase, message):
        self.phase = self.control.state = phase
        self.control.status = message
        self.publish("voice_status", message)
        self.publish("voice_active", phase in ("tx", "draining"))

    def emit(self, pcm, now):
        samples = array("h", pcm)
        level = max(0, min(100, int(self.control.level)))
        samples = array("h", (int(v * level / 100) for v in samples))
        self.packet(samples.tobytes())
        self.last_audio = now

    def advance_audio(self, now):
        # Recover from a late scheduler tick without bursting queued frames.
        self.next_audio = max(self.next_audio + self.period, now + self.period / 2)

    def finish(self, now, reason=""):
        self.control.release()
        self.ptt(False)
        self.restore()
        if self.capture:
            self.capture.stop()
        self.since, self.off_retry = now, now + 0.2
        self.status("stopping", reason or "Returning to receive")

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        held = self.control.held(now)
        if self.phase == "draining":
            if self.control.cancelled:
                self.finish(now)
                return
            reason = self.protection()
            if reason or not self.keyed() or now - self.since > 0.5:
                self.finish(now, reason or "Voice transmission stopped")
                return
            if self.drain_until is not None:
                if now >= self.drain_until:
                    self.finish(now)
            elif now >= self.next_audio:
                pcm = self.capture.take(now)
                if pcm is None:
                    self.drain_until = now + self.drain_seconds
                else:
                    self.emit(pcm, now)
                    self.advance_audio(now)
            return
        if self.phase == "stopping":
            if self.off_confirmed() and self.restored():
                message = self.control.status
                self.status(
                    "idle",
                    "Hold P to talk" if message == "Returning to receive" else message,
                )
            elif now >= self.off_retry:
                self.ptt(False)
                self.off_retry = now + 0.2
                if now - self.since > 2:
                    self.fault(
                        "Voice PTT-off not confirmed"
                        if not self.off_confirmed()
                        else "Voice receive settings not restored"
                    )
            return
        if self.phase == "idle":
            if not held:
                return
            if not self.eligible():
                self.control.release()
                self.status("idle", "Voice PTT requires a connected voice mode")
                return
            self.since = now
            self.status("pausing", "Pausing receive audio")
        if self.phase == "pausing":
            if not held or now - self.since > 1:
                self.control.release()
                self.status("idle", "Audio output busy" if held else "Hold P to talk")
                return
            if not self.control.pause_playback():
                return
            self.capture = self.microphone(self.rate)
            self.since = now
            self.status("microphone", "Opening microphone")
        if not held:
            if (
                self.phase == "tx"
                and not self.control.wanted
                and not self.control.cancelled
                and not self.capture.error
            ):
                self.capture.stop()
                self.since, self.drain_until = now, None
                self.status("draining", "Finishing voice audio")
            else:
                self.finish(now)
            return
        if self.capture.error:
            self.finish(now, self.capture.error)
            return
        if self.phase in ("microphone", "preparing") and now - self.since > 8:
            self.finish(now, "Voice microphone/setup timed out")
            return
        if self.phase == "microphone" and self.capture.ready():
            if not self.eligible():
                self.finish(now, "Radio no longer ready for voice")
                return
            self.prepare()
            self.status("preparing", "Preparing voice audio")
        if self.phase == "preparing" and self.ready():
            if not self.eligible():
                self.finish(now, "Radio no longer ready for voice")
                return
            self.ptt(True)
            self.since = now
            self.status("keying", "Confirming PTT")
        if self.phase == "keying":
            if self.keyed():
                if hasattr(self.capture, "trim"):
                    self.capture.trim()
                self.next_audio = self.last_audio = now
                self.status("tx", "TX · release P to receive")
            elif now - self.since > 1:
                self.finish(now, "Voice PTT not confirmed")
                return
        if self.phase == "tx":
            reason = self.protection()
            if reason or not self.keyed() or now - self.since > MAX_TX_SECONDS:
                self.finish(now, reason or "Voice transmission stopped")
                return
            if now - self.last_audio > 0.15 or now - self.next_audio > max(
                0.04, 3 * self.period
            ):
                self.finish(now, "Microphone stream stalled")
                return
            if now >= self.next_audio:
                pcm = self.capture.take(now)
                if pcm is not None:
                    self.emit(pcm, now)
                self.advance_audio(now)

    def close(self):
        self.control.release()
        self.ptt(False)
        self.restore()
        if self.capture:
            self.capture.stop()
        self.status("idle", "Hold P to talk")
