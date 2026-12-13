"""Model-calibrated telemetry and latched RF protection in the transport thread."""

import time
from collections import deque
from statistics import median

# Meter replies can stall for several polling rounds while LAN audio continues.
# Fresh high readings still trip immediately; only missing data gets a grace.
METER_FRESH_SECONDS = 2.0
FT8_TELEMETRY_TIMEOUT = 5.0


def interpolate(points, value):
    points = sorted(points)
    if not points or value is None:
        return None
    if value <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if value <= x1:
            return y0 + (value - x0) * (y1 - y0) / (x1 - x0)
    return points[-1][1]


class Protection:
    def __init__(self, profile, publish=lambda *_: None):
        self.curves = profile.get("meters", {})
        self.publish = publish
        self.samples = {}
        self.started = None
        self.tuning = False
        self.voice = False
        self.alc_since = None
        self.fault = None
        self.fault_kind = None
        self.waiting = ()
        self.power_window = deque(maxlen=3)
        self.power_display = None
        self.power_trace = []

    def begin(self, tuning=False, now=None, voice=False):
        self.started = time.monotonic() if now is None else now
        self.tuning = tuning
        self.voice = voice
        self.samples.clear()
        self.alc_since = None
        self.power_window.clear()
        self.power_display = None
        self.power_trace = []
        self.waiting = ()
        self.publish("telemetry_wait", ())
        self.publish("watts_display", None)
        for name in ("swr", "alc", "watts"):
            self.publish(name, None)
            self.publish(name + "_at", None)

    def update(self, name, raw, now=None):
        now = time.monotonic() if now is None else now
        points = self.curves.get(name, [])
        if not points:
            return
        if raw is None or not 0 <= raw <= 255:
            self.trip("Invalid " + name.upper() + " telemetry")
            return
        value = interpolate(points, raw)
        self.samples[name] = (value, now)
        self.publish(name, value)
        self.publish(name + "_at", now)
        if name == "watts":
            if self.power_display is None or (self.power_display == 0 and value > 0):
                self.power_window.clear()
                self.power_display = value
            self.power_window.append(value)
            target = median(self.power_window)
            self.power_display += 0.4 * (target - self.power_display)
            self.publish("watts_display", self.power_display)
            if self.started is not None:
                self.power_trace.append((now, value))
                self.power_trace = self.power_trace[-128:]

    def trip(self, reason, kind="rf"):
        if not self.fault or (self.fault_kind == "telemetry" and kind != "telemetry"):
            self.fault = reason
            self.fault_kind = kind
            self.publish("tx_fault_kind", kind)
            self.publish("tx_fault", reason)
        return self.fault

    def end(self):
        """Confirmed RX ends this RF episode; keep any fault latched."""
        if self.started is not None and self.power_trace and not self.tuning:
            now = time.monotonic()
            steady = [
                v for t, v in self.power_trace if self.started + 1 <= t <= now - 0.6
            ]
            if steady:
                self.publish(
                    "power_summary",
                    {
                        "at": now,
                        "samples": len(steady),
                        "min_w": min(steady),
                        "max_w": max(steady),
                        "median_w": median(steady),
                    },
                )
        self.started = None
        self.alc_since = None
        self.waiting = ()
        self.publish("telemetry_wait", ())

    def clear(self):
        self.fault = None
        self.fault_kind = None
        self.started = None
        self.alc_since = None
        self.samples.clear()
        self.publish("tx_fault", None)
        self.publish("tx_fault_kind", None)
        self.waiting = ()
        self.publish("telemetry_wait", ())

    def check(self, now=None):
        now = time.monotonic() if now is None else now
        if self.started is None:
            return self.fault
        swr = self.samples.get("swr")
        if (
            swr
            and swr[1] >= self.started
            and now - swr[1] <= METER_FRESH_SECONDS
            and swr[0] > 2.0
        ):
            return self.trip(f"SWR {swr[0]:.2f} > 2.0 — TX stopped")
        # Tuner carriers are generated/regulated inside the radio, not by our
        # audio encoder. The external-audio ALC guard applies to FT8 frames.
        alc = self.samples.get("alc")
        if (
            not self.tuning
            and alc
            and alc[1] >= self.started
            and now - alc[1] <= METER_FRESH_SECONDS
        ):
            if alc[0] >= 1.0:
                return self.trip("ALC too high — reduce TX audio")
            if alc[0] > 0.2 and not self.voice:
                if self.alc_since is None:
                    self.alc_since = now
                if now - self.alc_since >= 0.3:
                    return self.trip("ALC sustained — reduce TX audio")
            else:
                self.alc_since = None
        if self.fault:
            return self.fault
        required = ("swr",) if self.tuning else ("swr", "alc")
        waiting = tuple(
            name
            for name in required
            if not self.samples.get(name)
            or self.samples[name][1] < self.started
            or now - self.samples[name][1] > METER_FRESH_SECONDS
        )
        # Do not flash a pending indicator during normal key-up acquisition.
        waiting = waiting if now - self.started > METER_FRESH_SECONDS else ()
        if waiting != self.waiting:
            self.waiting = waiting
            self.publish("telemetry_wait", waiting)
        telemetry_timeout = (
            3.0 if self.tuning else (2.0 if self.voice else FT8_TELEMETRY_TIMEOUT)
        )
        if now - self.started > telemetry_timeout:
            for name in required:
                sample = self.samples.get(name)
                if (
                    not sample
                    or sample[1] < self.started
                    or now - sample[1] > telemetry_timeout
                ):
                    return self.trip(
                        name.upper() + " telemetry lost — TX stopped", kind="telemetry"
                    )
        return None
