"""Bounded Core Audio streams for macOS; imported only on the Mac path."""

from collections import deque
from dataclasses import dataclass
import threading
import subprocess
import tempfile
import wave
from pathlib import Path
import time


@dataclass(frozen=True)
class Device:
    device: str
    label: str
    usb: bool
    numeric: str


def _audio():
    import sounddevice

    return sounddevice


def capture_devices():
    audio = _audio()
    result = []
    seen = set()
    for item in audio.query_devices():
        name = item["name"]
        if item["max_input_channels"] < 1 or any(
            x in name.lower()
            for x in ("loopback", "monitor", "blackhole", "soundflower")
        ):
            continue
        key = "coreaudio:" + name
        if key in seen:
            continue
        seen.add(key)
        result.append(Device(key, name, "usb" in name.lower(), key))
    return result


def device_index(selected, input=True):
    audio = _audio()
    if not selected or selected in ("default", "pulse"):
        return None
    if input and selected not in {d.device for d in capture_devices()}:
        raise ValueError(
            "Selected hardware microphone unavailable; check Audio settings"
        )
    if not selected.startswith("coreaudio:"):
        raise ValueError("Select a Mac audio device in Settings → Audio")
    matches = [
        i
        for i, d in enumerate(audio.query_devices())
        if d["name"] == selected[len("coreaudio:") :]
        and d["max_input_channels" if input else "max_output_channels"] > 0
    ]
    if len(matches) != 1:
        raise ValueError(
            "Selected audio device unavailable or ambiguous; check Audio settings"
        )
    return matches[0]


class Playback:
    """A bounded mono S16 receive queue; callbacks never wait for network data."""

    def __init__(self, rate=48000, device=None):
        self.rate = rate
        self.pending = bytearray()
        self.lock = threading.Lock()
        self.closed = False
        self.dropped = 0
        self.limit = rate * 2 * 3 // 10
        self.stream = _audio().RawOutputStream(
            samplerate=rate,
            channels=1,
            dtype="int16",
            blocksize=rate // 50,
            device=device_index(device, input=False),
            callback=self.callback,
        )
        self.stream.start()

    def callback(self, output, frames, timing, status):
        size = frames * 2
        with self.lock:
            available = min(size, len(self.pending))
            chunk = bytes(self.pending[:available])
            del self.pending[:available]
        output[:] = chunk + bytes(size - available)

    def write(self, pcm):
        with self.lock:
            if self.closed or not self.stream.active:
                raise OSError("Audio output closed or disconnected")
            if len(self.pending) + len(pcm) > self.limit:
                self.dropped += 1
                return 0
            self.pending.extend(pcm)
        return len(pcm)

    def close(self):
        if not self.closed:
            with self.lock:
                self.closed = True
                self.pending.clear()
            self.stream.abort()
            self.stream.close()


class Microphone:
    """Matches voice.Microphone without shelling out to Linux ALSA tools."""

    def __init__(self, rate, frame_ms=10):
        self.rate, self.frame_ms = rate, frame_ms
        self.frames = deque(maxlen=24)
        self.lock = threading.Lock()
        self.error = ""
        self.stream = None
        self.stopped = False
        self.settled_at = time.monotonic() + 0.25
        self.thread = threading.Thread(target=self.open, daemon=True)
        self.thread.start()

    def open(self):
        from profiles import ProfileStore

        stream = None
        try:
            selected = ProfileStore().read().get("voice_device", "")
            if not selected:
                devices = capture_devices()
                if not devices:
                    raise ValueError("No hardware microphone")
                selected = next((d.device for d in devices if d.usb), devices[0].device)
            stream = _audio().RawInputStream(
                samplerate=self.rate,
                channels=1,
                dtype="int16",
                blocksize=self.rate * self.frame_ms // 1000,
                device=device_index(selected),
                callback=self.callback,
            )
            if not self.stopped:
                stream.start()
            with self.lock:
                if not self.stopped:
                    self.stream = stream
                    stream = None
        except Exception as error:
            if not self.stopped:
                self.error = (
                    str(error)
                    if isinstance(error, ValueError)
                    else "Microphone unavailable; check Audio settings and macOS Privacy & Security → Microphone"
                )
        finally:
            if stream is not None:
                stream.close()

    def callback(self, data, frames, timing, status):
        now = time.monotonic()
        if status.input_overflow:
            self.error = "Microphone stream overflow; TX stopped"
            return
        if now >= self.settled_at and not self.stopped:
            with self.lock:
                self.frames.append((now, bytes(data)))

    def ready(self):
        if self.stream is not None and not self.stream.active and not self.stopped:
            self.error = "Microphone disconnected"
        with self.lock:
            return not self.error and len(self.frames) >= 3

    def trim(self):
        with self.lock:
            while len(self.frames) > 3:
                self.frames.popleft()

    def take(self, now):
        if self.stream is not None and not self.stream.active and not self.stopped:
            self.error = "Microphone disconnected"
        with self.lock:
            while self.frames and now - self.frames[0][0] > 0.16:
                self.frames.popleft()
            return self.frames.popleft()[1] if self.frames else None

    def stop(self):
        with self.lock:
            self.stopped = True
            stream, self.stream = self.stream, None
        if stream is not None:
            stream.abort()
            stream.close()


def play_tone(pcm, rate=48000, stop=None):
    """Play a local beep outside PortAudio; cancel/reap it before shutdown.

    Core Audio can deadlock when a short-lived stream stops in a daemon thread
    while sounddevice's atexit handler terminates PortAudio on the main thread.
    afplay isolates that device lifecycle from the application process.
    """
    stop = stop if stop is not None else threading.Event()
    if stop.is_set():
        return
    with tempfile.TemporaryDirectory(prefix="icomzero-tone-") as root:
        path = Path(root) / "tone.wav"
        with wave.open(str(path), "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(rate)
            stream.writeframes(pcm)
        if stop.is_set():
            return
        process = subprocess.Popen(
            ["/usr/bin/afplay", str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 2
            while process.poll() is None:
                if stop.wait(0.02) or time.monotonic() >= deadline:
                    break
        finally:
            if process.poll() is None:
                try:
                    process.terminate()
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=0.3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=0.3)
