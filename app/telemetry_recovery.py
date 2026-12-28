"""Receive-only, bounded recovery of missing meters; never clears RF trips."""

import time
from collections import deque


def telemetry_fault(reason):
    return isinstance(reason, str) and reason.startswith(
        ("SWR telemetry lost", "ALC telemetry lost")
    )


def ptt_confirmation_lost(job):
    """Only acknowledgement failures qualify; an interrupted frame is not logged."""
    return (
        job is not None
        and job.done.is_set()
        and job.success is False
        and job.error in ("PTT not confirmed", "PTT-off not confirmed")
    )


class Recovery:
    def __init__(self, receiver, sequence, emit=lambda *_args, **_kwargs: None):
        self.rx, self.sequence, self.emit = receiver, sequence, emit
        self.paused = False
        self.blocked = False
        self.since = 0
        self.last_request = 0
        self.attempts = 0
        self.clear_at = None
        self.last_stop = 0
        self.last_read = 0
        self.model = None
        self.status = ""
        self.prepared = False
        self.history = deque(maxlen=8)

    def cancel(self):
        self.paused = False
        self.blocked = True
        self.clear_at = None
        self.prepared = False

    def start(self, reason, now=None):
        now = time.monotonic() if now is None else now
        if self.paused:
            return
        self.paused = True
        self.since = now
        self.last_request = -100
        self.last_stop = -100
        self.last_read = -100
        self.attempts = 0
        self.clear_at = None
        self.prepared = False
        self.model = self.rx.radio_state.get("profile", {}).get("model")
        self.status = "Recovering radio telemetry · TX paused"
        self.history.append(now)
        self.emit("telemetry_recovery_start", reason=reason)
        self.rx.stop_tx()
        self.rx.command("force_rx")
        # An interrupted frame is not a completed send or a logged QSO.
        # Keep stage, partner, parity, queued callers, and last sent message.
        if self.sequence.pending:
            self.sequence.pending = None
            self.sequence.repeats = max(0, self.sequence.repeats - 1)
            self.sequence.serial += 1

    def fail(self, reason):
        self.rx.stop_tx()
        self.rx.command("force_rx")
        self.sequence.stop(reason)
        self.status = reason
        self.paused = False
        self.blocked = True
        self.emit("telemetry_recovery_failed", reason=reason)
        return "failed"

    def tick(self, clock_ok, now=None):
        now = time.monotonic() if now is None else now
        if not self.paused:
            return None
        s = self.rx.radio_state
        fault = s.get("tx_fault")
        if fault and not telemetry_fault(fault):
            return self.fail(fault)
        if self.rx.stop.is_set() or not self.rx.busy():
            return self.fail("Radio disconnected; TX stopped")
        if not clock_ok:
            return self.fail("Clock not synchronized; TX stopped")
        model = s.get("profile", {}).get("model")
        if model and self.model and model != self.model:
            return self.fail("Radio changed during recovery; TX stopped")
        if (
            self.rx.frequency is not None
            and self.sequence.enabled
            and self.rx.frequency != self.sequence.dial
        ):
            return self.fail("Frequency changed during recovery; TX stopped")
        if now - self.since > 30 or sum(now - t < 300 for t in self.history) > 5:
            return self.fail("Telemetry recovery failed; TX stopped")
        if now - self.last_stop >= 0.5:
            self.rx.stop_tx()
            self.last_stop = now
        # Start/retry a control-link refresh. Never send PTT-on or tuner start.
        if self.attempts < 3 and now - self.last_request >= (
            10 if self.attempts else 0
        ):
            self.last_request = now
            self.attempts += 1
            self.clear_at = None
            self.prepared = False
            self.rx.command(
                "refresh_control" if self.attempts == 1 else "reconnect_control"
            )
            self.emit("telemetry_recovery_refresh", attempt=self.attempts)
            return "waiting"
        if now - self.last_read >= 1:
            self.rx.command("telemetry_read")
            self.last_read = now
        fresh_rx = (
            s.get("ptt") is False
            and not s.get("ptt_pending")
            and s.get("tuner") in (0, 1)
            and (s.get("ptt_readback_at") or 0) >= self.last_request
            and (s.get("tuner_at") or 0) >= self.last_request
            and 0 <= now - s["ptt_readback_at"] <= 2
            and 0 <= now - s["tuner_at"] <= 2
        )
        meters = all(
            isinstance(s.get(name), (int, float))
            and (s.get(name + "_at") or 0) >= self.last_request
            and 0 <= now - s[name + "_at"] <= 2
            for name in ("swr", "alc")
        )
        safe = meters and 0 <= s["swr"] <= 2.0 and 0 <= s["alc"] <= 0.2
        if meters and (s["swr"] > 2 or s["alc"] >= 1):
            reason = (
                f"SWR {s['swr']:.2f} > 2.0 — TX stopped"
                if s["swr"] > 2
                else "ALC too high — reduce TX audio"
            )
            self.rx.command("tx_fault", reason)
            return self.fail(reason)
        if fresh_rx and safe and fault and self.clear_at is None:
            self.clear_at = now
            self.rx.command("clear_telemetry_fault")
            self.emit("telemetry_recovery_clear", attempt=self.attempts)
        if fresh_rx and safe and not fault:
            if self.sequence.enabled:
                if not s.get("tx_ready"):
                    if not self.prepared:
                        self.prepared = True
                        self.rx.command(
                            "ft8_power", int(self.sequence.settings["tx_power_w"])
                        )
                        self.rx.command("ft8_prepare")
                    return "waiting"
                current = getattr(self.rx, "tx_current", None)
                if current is not None and not current.done.is_set():
                    return "waiting"
                self.sequence.start += now - self.since
            self.paused = False
            self.status = (
                "Telemetry recovered · waiting for next transmit period"
                if self.sequence.enabled
                else "Telemetry recovered · receive only"
            )
            self.emit(
                "telemetry_recovery_complete",
                seconds=round(now - self.since, 3),
                attempts=self.attempts,
            )
            return "recovered"
        return "waiting"
