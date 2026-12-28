"""Receive-only FT8 capture. Network PCM is captured before speaker attenuation."""

from collections import deque
from dataclasses import dataclass
from pathlib import Path
import queue
import subprocess
import threading
import tempfile
import time

import numpy as np

from digital import protocol, FT8

BANDS = FT8.bands


def decoder_path():
    installed = Path(__file__).with_name("icomzero-ft8-decode")
    return (
        installed
        if installed.exists()
        else Path(__file__).resolve().parent.parent / "build/icomzero-ft8-decode"
    )


def decode(
    pcm,
    executable=None,
    details=False,
    mode="FT8",
    hash_cache=None,
    passes=2,
    timeout=12,
):
    spec = protocol(mode)
    if passes not in (1, 2):
        raise ValueError("Decoder passes must be 1 or 2")
    options = (["--hash-cache", str(hash_cache)] if hash_cache else []) + (
        ["--single-pass"] if passes == 1 else []
    )
    result = subprocess.run(
        [str(executable or decoder_path())]
        + (["FT4"] if spec.name == "FT4" else [])
        + options,
        input=pcm,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=True,
    )
    messages = []
    for line in result.stdout.decode("utf-8", errors="replace").splitlines():
        fields = line.split("\t", 3)
        if len(fields) == 4:
            item = (
                float(fields[0]),
                round(float(fields[1])),
                fields[3],
                int(fields[2]),
            )
            messages.append(item if details else item[:3])
    return messages


@dataclass(frozen=True)
class Message:
    slot: int
    hz: int
    text: str
    snr: int
    local_tx: bool = False

    @property
    def key(self):
        return (self.slot, self.hz, ("TX " if self.local_tx else "") + self.text)

    def involves(self, call):
        return (
            bool(call) and call in self.text.replace("<", "").replace(">", "").split()
        )


class History:
    """Keep a stable selected decode while incoming periods append new rows."""

    def __init__(self):
        self.messages = []
        self.selected = None
        self.start = 0
        self.fingerprint = None
        self.retained = set()

    def retain_contact(self, call, messages=None):
        """Keep the completed exchange until its rows age out of RX history."""
        from ft8qso import call_fields

        self.retained.update(
            m.key
            for m in (self.messages if messages is None else messages)
            if call_fields(m)[0] == call
        )
        self.fingerprint = None

    def update(self, messages, callsign, worked=(), partner="", show_all=False):
        fingerprint = (
            callsign,
            show_all,
            len(messages),
            messages[0].key if messages else None,
            messages[-1].key if messages else None,
            worked,
            partner,
        )
        if fingerprint == self.fingerprint:
            return
        self.fingerprint = fingerprint
        self.retained.intersection_update(m.key for m in messages)
        from ft8qso import call_fields

        self.messages = sorted(
            [
                m
                for m in messages
                if (
                    show_all
                    or m.local_tx
                    or m.text.startswith("CQ ")
                    or m.involves(callsign)
                )
                and (
                    m.local_tx
                    or m.involves(callsign)
                    or m.key in self.retained
                    or call_fields(m)[0] == partner
                    or call_fields(m)[0] not in worked
                )
            ],
            key=lambda m: m.slot,
        )
        keys = [m.key for m in self.messages]
        if self.selected is not None and self.selected not in keys:
            self.follow_bottom()

    def follow_bottom(self):
        self.selected = None

    def move(self, direction):
        if not self.messages:
            return
        index = next(
            (i for i, m in enumerate(self.messages) if m.key == self.selected),
            (len(self.messages) if direction < 0 else len(self.messages) - 1),
        )
        if direction > 0 and index + direction >= len(self.messages) - 1:
            self.follow_bottom()
            return
        index = max(0, min(len(self.messages) - 1, index + direction))
        self.selected = self.messages[index].key

    def current(self):
        return next((m for m in self.messages if m.key == self.selected), None)

    def visible(self, count=11):
        if self.selected is None:
            self.start = max(0, len(self.messages) - count)
        else:
            index = next(
                (i for i, m in enumerate(self.messages) if m.key == self.selected), 0
            )
            self.start = max(0, min(self.start, index))
            if index >= self.start + count:
                self.start = index - count + 1
        return self.messages[self.start : self.start + count]


class Decoder:
    def __init__(self, rate=48000, mode="FT8"):
        self.protocol = protocol(mode)
        if rate not in (12000, 48000):
            raise ValueError("Unsupported capture rate")
        self.rate = rate
        self.messages = deque(maxlen=2000)
        self.status = "Waiting for radio"
        self.progress = 0
        self.last_result = ""
        self.last_decoded_slot = None
        self.last_decode_seconds = 0.0
        self.last_decode_passes = 0
        self.deadline_skips = 0
        self.decode_timeouts = 0
        self.lock = threading.Lock()
        self.jobs = queue.Queue(maxsize=1)
        self.capture_jobs = queue.Queue(maxsize=48)
        self.capture_dropped = 0
        self.closed = threading.Event()
        self.generation = 0
        self.active = False
        self.anchor = None
        self.count = 0
        self.slot = None
        self.parts = []
        self.complete = False
        self.early_sent = False
        # 129-tap low-pass rejects frequencies above the 12 kHz Nyquist limit.
        n = np.arange(129) - 64
        self.kernel = np.sinc(2 * 5000 / self.rate * n) * np.hamming(129)
        self.kernel /= self.kernel.sum()
        self.tail = np.zeros(128)
        self.capture_thread = threading.Thread(target=self.capture_work, daemon=True)
        self.capture_thread.start()
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()

    def activate(self, active=True, clear=False):
        with self.lock:
            if clear:
                self.messages.clear()
            self.generation += 1
            self.active = active
            self.anchor = self.slot = None
            self.parts = []
            self.early_sent = False
            self.progress = 0
            self.last_result = ""
            self.last_decoded_slot = None
            self.status = (
                f"Waiting for complete {self.protocol.period:g}s cycle"
                if active
                else "Waiting for radio"
            )

    def feed(self, pcm, now=None):
        # Network callbacks must never wait on filtering, decoder or UI locks.
        # Explicit timestamps retain deterministic synchronous offline injection.
        if now is not None:
            return self.capture(pcm, now)
        item = (self.generation, time.time(), pcm, False)
        try:
            self.capture_jobs.put_nowait(item)
        except queue.Full:
            dropped = 0
            while True:
                try:
                    self.capture_jobs.get_nowait()
                    dropped += 1
                except queue.Empty:
                    break
            self.capture_dropped += dropped
            self.capture_jobs.put_nowait((item[0], item[1], pcm, True))

    def capture_work(self):
        while not self.closed.is_set():
            try:
                generation, stamp, pcm, reset = self.capture_jobs.get(timeout=0.1)
            except queue.Empty:
                continue
            self.capture(pcm, stamp, generation=generation, reset=reset)

    def capture(self, pcm, now, generation=None, reset=False):
        samples = np.frombuffer(pcm, dtype="<i2")
        with self.lock:
            if generation is not None and generation != self.generation:
                return
            if reset:
                self.anchor = None
                self.status = "RX capture overrun; resynchronizing"
            if not self.active or not len(samples):
                return
            duration = len(samples) / self.rate
            if (
                self.anchor is None
                or abs(now - (self.anchor + (self.count + len(samples)) / self.rate))
                > 0.5
            ):
                self.anchor = now - duration
                self.count = 0
                self.slot = None
                self.parts = []
                self.early_sent = False
                self.tail = np.zeros(128)
            start = self.anchor + self.count / self.rate
            if self.rate == 12000:
                reduced = samples
                times = start + np.arange(len(samples)) / self.rate
            else:
                filtered = np.convolve(
                    np.concatenate((self.tail, samples)), self.kernel, mode="valid"
                )
                self.tail = np.concatenate((self.tail, samples))[-128:]
                phase = (-self.count) % 4
                reduced = np.clip(filtered[phase::4], -32768, 32767).astype("<i2")
                times = start + (phase + np.arange(len(reduced)) * 4) / self.rate
            self.count += len(samples)
            for slot in np.unique((times // self.protocol.period).astype(np.int64)):
                selected = reduced[
                    (times >= slot * self.protocol.period)
                    & (times < (slot + 1) * self.protocol.period)
                ]
                if self.slot != slot:
                    if self.slot is not None and self.complete and self.parts:
                        data = b"".join(self.parts)
                        if len(data) >= round(self.protocol.period * 12000 - 100) * 2:
                            try:
                                self.jobs.put_nowait((self.generation, self.slot, data))
                            except queue.Full:
                                self.status = "Decoder busy; skipped cycle"
                    self.slot = int(slot)
                    self.parts = []
                    self.early_sent = False
                    self.complete = start <= slot * self.protocol.period + 0.02
                if self.complete:
                    self.parts.append(selected.tobytes())
                    captured = sum(map(len, self.parts))
                    self.progress = min(1, captured / (self.protocol.period * 24000))
                    if not self.early_sent and captured >= round(
                        self.protocol.early_decode * 24000
                    ):
                        try:
                            self.jobs.put_nowait(
                                (
                                    self.generation,
                                    self.slot,
                                    b"".join(self.parts)[
                                        : round(self.protocol.early_decode * 24000)
                                    ],
                                )
                            )
                            self.early_sent = True
                        except queue.Full:
                            pass
                    self.status = (
                        self.last_result or f"Receiving {self.protocol.period:g}s cycle"
                    )

    def work(self):
        # Session-private cache survives helper subprocesses and early/full passes.
        with tempfile.TemporaryDirectory(prefix="icomzero-calls-") as cache:
            self.decode_work(Path(cache) / "calls")

    def decode_work(self, cache):
        while not self.closed.is_set():
            try:
                generation, slot, pcm = self.jobs.get(timeout=0.2)
            except queue.Empty:
                continue
            with self.lock:
                if generation != self.generation or not self.active:
                    continue
            # The early capture is the reply-critical pass. Never put expensive
            # cancellation in front of its transmit-boundary readiness result.
            full_capture = len(pcm) >= round(self.protocol.period * 12000 - 100) * 2
            passes, budget = 1, 12.0
            if full_capture:
                # Finish/kill background work before the following early capture
                # is due, including FT4's shorter cycle. Preserve early results.
                next_early = (
                    slot + 1
                ) * self.protocol.period + self.protocol.early_decode
                budget = min(12.0, next_early - time.time() - 0.5)
                if budget < 0.25:
                    with self.lock:
                        self.deadline_skips += 1
                    continue
                passes = 2
            started = time.monotonic()
            try:
                found = decode(
                    pcm,
                    details=True,
                    hash_cache=cache,
                    passes=passes,
                    timeout=budget,
                    **({"mode": "FT4"} if self.protocol.name == "FT4" else {}),
                )
                with self.lock:
                    if generation == self.generation and self.active:
                        self.last_decoded_slot = slot
                        self.last_decode_seconds = time.monotonic() - started
                        self.last_decode_passes = passes
                        existing = {
                            (message.slot, message.text) for message in self.messages
                        }
                        for _, hz, text, snr in found:
                            identity = (slot, text)
                            if identity not in existing:
                                self.messages.append(Message(slot, hz, text, snr))
                                existing.add(identity)
                        self.last_result = f"Last cycle: {len(found)} decoded"
                        self.status = self.last_result
            except (OSError, subprocess.SubprocessError, ValueError) as error:
                with self.lock:
                    if generation == self.generation:
                        if isinstance(error, subprocess.TimeoutExpired):
                            self.decode_timeouts += 1
                        self.status = "Decoder error: " + type(error).__name__

    def record_tx(self, slot, hz, text):
        with self.lock:
            self.messages.append(Message(slot, hz, text, 0, local_tx=True))

    def snapshot(self):
        with self.lock:
            return list(self.messages), self.status, self.progress

    def close(self):
        self.activate(False)
        self.closed.set()
        self.capture_thread.join(timeout=1)
        self.thread.join(timeout=13)
