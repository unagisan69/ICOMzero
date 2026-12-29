"""Non-blocking station controller; UI actions explicitly arm a contact/CQ."""

import queue
import csv
import math
import shutil
import json
import re
import os
import subprocess
import threading
import time
from radio import FT8_RATE
from digital import protocol, Protocol
from ft8qso import Sequencer, waveform, finalize_contact, call_fields, tx_frequency
from ft8log import load_settings, directory
from ft8auto import AutoCQ, SessionLog
from notifications import Sounds
from telemetry_recovery import Recovery, telemetry_fault


def tuner_result(state, issued, now):
    """Use one confirmed cycle, never cached RX from an earlier transmission."""
    started = state.get("tune_started")
    if (
        started is None
        or started < issued
        or now - started <= 0.8
        or state.get("tuner_at", 0) <= started
        or state.get("ptt")
        or state.get("ptt_pending")
    ):
        return None
    if state.get("profile", {}).get("manufacturer", 0) == 0:
        if (
            state.get("ptt_readback_at", 0) <= started
            or (state.get("tune_completed_at") or 0) < started
        ):
            return None
    if state.get("tuner") == 1:
        return "ready"
    if state.get("tuner") == 0 and state.get("tune_seen_active"):
        return "failed"
    return None


def chrony_health(report, now=None):
    """Check current remaining correction, not a historical NTP sample."""
    fields = next(csv.reader([report.strip()]))
    if len(fields) == 14:
        # Current chronyc CSV includes a reference-name column after its ID.
        fields = [fields[0]] + fields[2:]
    if len(fields) != 13:
        raise ValueError("Invalid chrony tracking report")
    reference, stratum = fields[0], int(fields[1])
    stamp, correction = float(fields[2]), float(fields[3])
    skew, delay, dispersion, interval = map(float, fields[8:12])
    if not all(
        math.isfinite(v) for v in (stamp, correction, skew, delay, dispersion, interval)
    ):
        raise ValueError("Invalid chrony tracking values")
    if (
        fields[12] not in ("Normal", "Insert second", "Delete second")
        or not 1 <= stratum <= 15
        or reference.upper() in ("00000000", "7F7F0101")
    ):
        return False, "Clock not synchronized"
    age = (time.time() if now is None else now) - stamp
    # Update interval describes the last two updates, not a promised deadline.
    # Chrony may retain a good reference through delayed/rejected NTP samples.
    # Allow bounded holdover only while its error bound remains suitable for TX.
    max_age = max(900, min(3600, interval * 4))
    if not -5 <= age <= max_age:
        return False, f"Clock reference stale ({age:.0f}s); TX blocked"
    # Include network uncertainty and drift since the last accepted sample.
    uncertainty = (
        abs(correction)
        + abs(delay) / 2
        + abs(dispersion)
        + max(0, age) * abs(skew) / 1e6
    )
    if abs(correction) > 0.250:
        return False, f"Clock correction {correction*1000:+.0f}ms; TX blocked"
    if uncertainty > 0.250:
        return False, f"Clock uncertainty {uncertainty*1000:.0f}ms; TX blocked"
    if age > max(180, interval * 3):
        return True, f"Clock holdover ({age:.0f}s; ±{uncertainty*1000:.0f}ms)"
    return True, f"Clock synced ({correction*1000:+.1f}ms)"


def _clock_query(command):
    """Retry a missing reply once within the original two-second budget."""
    deadline = time.monotonic() + 2
    for attempt in range(2):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                timeout=remaining if attempt else min(1, remaining),
                env={**os.environ, "LC_ALL": "C"},
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.decode(errors="replace").strip()
        except (OSError, subprocess.SubprocessError):
            pass
        if not attempt:
            time.sleep(0.1)
    return None


def clock_health():
    from runtime import is_macos
    if is_macos():
        from macos_clock import monitor_health
        return monitor_health()
    # Never retry an explicit negative health report or reuse an old result.
    unavailable = "Clock sync could not be verified"
    sync = _clock_query(["timedatectl", "show", "-p", "NTPSynchronized", "--value"])
    if sync is None:
        return False, f"{unavailable} (timedatectl show)"
    if sync != "yes":
        return False, "Clock not synchronized"
    chrony = shutil.which("chronyc")
    if chrony:
        tracking = _clock_query(["chronyc", "-n", "-c", "tracking"])
        if tracking is not None:
            try:
                return chrony_health(tracking)
            except (ValueError, csv.Error):
                return False, f"{unavailable} (invalid chronyc report)"
    report = _clock_query(["timedatectl", "timesync-status"])
    if report is None:
        source = "chronyc and timesync-status" if chrony else "timesync-status"
        return False, f"{unavailable} ({source})"
    match = re.search(r"Offset:\s*([+-]?[0-9.]+)(us|ms|s)", report)
    if match:
        try:
            offset = float(match[1]) * {"us": 0.001, "ms": 1, "s": 1000}[match[2]]
        except ValueError:
            return False, f"{unavailable} (invalid timesync-status offset)"
        if abs(offset) > 250:
            return False, f"Clock offset {offset:+.0f}ms; TX blocked"
        return True, f"Clock synced ({offset:+.1f}ms)"
    return True, "Clock synchronized"


def clock_synced():
    return clock_health()[0]


def record_fault(receiver, reason, job=None, **details):
    """Private, bounded diagnostics; never store credentials or decoded traffic."""
    try:
        state = receiver.radio_state
        now = time.monotonic()
        data = {
            "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "fault": reason,
            "fault_kind": state.get("tx_fault_kind"),
            **details,
            "model": state.get("profile", {}).get("model"),
            "frequency": receiver.frequency,
            "power_control": state.get("tx_power"),
            "readiness": {
                name: state.get(name)
                for name in (
                    "tx_ready",
                    "civ_recovering",
                    "mod_source",
                    "data_mode",
                    "data_filter",
                    "mode",
                    "power_ready",
                    "split",
                    "rit",
                    "xit",
                )
            },
            "transport_gap_ms": state.get("transport_gap_ms"),
            "transport_gap_age_s": (
                round(now - state["transport_gap_at"], 3)
                if state.get("transport_gap_at") is not None
                else None
            ),
            "ptt": state.get("ptt"),
            "ptt_pending": state.get("ptt_pending"),
            "ptt_on_attempts": state.get("ptt_on_attempts"),
            "tuner": state.get("tuner"),
        }
        current = job if job is not None else receiver.tx_current
        data["audio_started"] = bool(
            current
            and current.started.is_set()
            and (job is not None or not current.done.is_set())
        )
        for name in ("ptt_on_sent", "ptt_readback"):
            stamp = state.get(name + "_at")
            data[name + "_age_s"] = round(now - stamp, 3) if stamp is not None else None
        for name in ("control_rx", "cat_rx", "audio_rx", "civ_reply"):
            stamp = state.get(name + "_at")
            data[name + "_age_s"] = round(now - stamp, 3) if stamp is not None else None
        for name in ("swr", "alc", "watts"):
            data[name] = state.get(name)
            stamp = state.get(name + "_at")
            data[name + "_age_s"] = round(now - stamp, 3) if stamp is not None else None
        directory().mkdir(parents=True, exist_ok=True, mode=0o700)
        path = directory() / "rf-diagnostics.jsonl"
        if path.exists() and path.stat().st_size > 131072:
            path.replace(directory() / "rf-diagnostics.previous.jsonl")
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(json.dumps(data) + "\n")
    except (OSError, TypeError, ValueError):
        pass


def record_power_summary(receiver, summary):
    try:
        root = directory()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = root / "rf-power.jsonl"
        if path.exists() and path.stat().st_size > 131072:
            path.replace(root / "rf-power.previous.jsonl")
        data = {
            **summary,
            "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "frequency": receiver.frequency,
            "model": receiver.radio_state.get("profile", {}).get("model"),
            "power_control": receiver.radio_state.get("tx_power"),
        }
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(json.dumps(data) + "\n")
    except (OSError, TypeError, ValueError):
        pass


class Station:
    def __init__(self, receiver, decoder, logbook):
        self.receiver = receiver
        self.decoder = decoder
        self.audio_rate = getattr(decoder, "rate", FT8_RATE)
        self.protocol = (
            decoder.protocol
            if isinstance(getattr(decoder, "protocol", None), Protocol)
            else protocol("FT8")
        )
        self.logbook = logbook
        self.commands = queue.Queue()
        self.selection_result = None
        self.offset_override = None
        self.tx_job = None
        self.closed = threading.Event()
        self.version = 0
        self.status = "Receive only"
        self.active = False
        self.tuning = False
        self.tune_phase = None
        self.tune_issued = None
        self.tune_deadline = 0
        self.clock_status = "Checking clock"
        self.clock_ok = False
        self.qso_revision = 0
        self.saved_qso = None
        self.sequence = Sequencer(
            {**load_settings(), "digital_mode": self.protocol.name},
            self.complete_contact,
        )
        self.journal = None
        self.auto = AutoCQ(self.sequence, self.audit, self.previously_worked)
        self.recovery = Recovery(receiver, self.sequence, self.recovery_event)
        self.sounds = Sounds(
            lambda: receiver.radio_state.get("ptt") is False
            and not receiver.radio_state.get("ptt_pending")
        )
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    @property
    def current_partner(self):
        s = self.sequence
        return s.partner if s.enabled and s.stage not in ("cq", "monitor") else ""

    def previously_worked(self, call, dial=None):
        if (
            not self.sequence.settings.get("hide_worked", False)
            or call == self.current_partner
        ):
            return False
        from ft8 import BANDS

        band = next(
            (
                name
                for name, hz in self.protocol.bands
                if hz == (self.sequence.dial if dial is None else dial)
            ),
            "",
        )
        return call in self.logbook.worked_calls(band, self.sequence.settings)

    @property
    def auto_active(self):
        return self.auto.active

    @property
    def recovering(self):
        return self.recovery.paused

    @property
    def automation_action(self):
        if self.auto.active:
            return {"pota": "pota_hunt", "pota_cq": "auto_cq_pota"}.get(
                self.auto.mode, "auto_cq"
            )
        return "cq" if self.sequence.enabled and self.sequence.stage == "cq" else None

    def recovery_event(self, event, **fields):
        record_fault(
            self.receiver, fields.get("reason", event), event=event, recovery=fields
        )
        if self.auto.active:
            try:
                self.auto.record(event, **fields)
            except OSError:
                self.receiver.stop_tx()
                self.sequence.stop("Recovery diagnostics failed; TX stopped")
                self.recovery.cancel()

    def recover_ptt_confirmation(self, job):
        from telemetry_recovery import ptt_confirmation_lost

        if not (
            ptt_confirmation_lost(job)
            and self.sequence.enabled
            and self.clock_ok
            and self.receiver.busy()
            and not self.receiver.stop.is_set()
            and not self.receiver.radio_state.get("tx_fault")
        ):
            return False
        record_fault(self.receiver, job.error, job, event="ptt_confirmation_lost")
        # Preserve the exchange but do not credit the failed frame or log it.
        # Recovery forces RX and requires fresh RX/meters/readiness before a
        # retry on a later normal transmit period. Never start audio late.
        self.recovery.start(job.error)
        self.tuning = False
        return self.recovery.paused

    @property
    def automation_label(self):
        return {"pota": "POTA", "pota_cq": "CQ POTA"}.get(self.auto.mode, "AUTO")

    @property
    def queued_count(self):
        return len(self.auto.queue)

    def audit(self, event, **fields):
        if self.journal is None:
            raise OSError("Auto CQ journal unavailable")
        self.journal.emit(event, **fields)

    def settle_auto(self):
        try:
            self.auto.synchronize()
            if self.journal is not None:
                if self.auto.active:
                    self.journal.flush()
                else:
                    self.journal.close()
                    self.journal = None
                    if self.auto.finished_no_response:
                        self.sounds.play("auto_stop")
        except OSError:
            self.receiver.stop_tx()
            self.sequence.stop("Auto CQ log failed; TX stopped")
            self.auto.active = False
            self.sequence.repeat_limit = 5
            self.sequence.timeout_seconds = 180
            if self.journal is not None:
                try:
                    self.journal.close()
                except OSError:
                    pass
                self.journal = None

    def complete_contact(self, qso):
        added = self.logbook.add(qso)
        if added is not False:
            self.saved_qso = dict(qso)
            self.qso_revision += 1
            if getattr(self, "sounds", None):
                self.sounds.play("qso")
        if getattr(self, "auto", None) and self.auto.active:
            self.auto.record("qso_saved", qso=dict(qso), newly_saved=added is not False)
        return added

    @property
    def offset_locked(self):
        state = self.receiver.radio_state
        return bool(
            self.closed.is_set() or self.tuning or self.recovering
            or state.get("ptt") or state.get("ptt_pending")
            or state.get("tuner") == 2 or state.get("tx_fault")
            or (self.tx_job is not None and not self.tx_job.done.is_set())
        )

    def select_offset(self, value):
        """Session only. Never interrupt or arm a transmission to move the marker."""
        if value != "Auto" and (type(value) is not int or not 200 <= value <= 2800):
            raise ValueError("TX audio must be 200–2800 Hz")
        if self.offset_locked:
            return False
        self.commands.put((self.version, "desktop_offset", value, self.receiver.frequency))
        return True

    def apply_offset(self, value):
        seq = self.sequence
        self.offset_override = str(value)
        seq.settings["tx_hz"] = self.offset_override
        partner = self.current_partner
        source = None
        if value == "Auto" and partner:
            source = next(
                (m for m in reversed(self.decoder.snapshot()[0])
                 if not m.local_tx and call_fields(m)[0] == partner and 200 <= m.hz <= 2800),
                None,
            )
        seq.hz = tx_frequency(seq.settings, source)
        if seq.ack_resume is not None:
            resume = seq.ack_resume
            resume["settings"]["tx_hz"] = self.offset_override
            resume["hz"] = seq.hz

    def action(self, action, value=None, dial=7074000):
        if (
            action in ("cq", "reply", "call_selected", "auto_cq", "auto_cq_pota", "pota_hunt")
            and self.tuning
        ):
            self.status = "Wait for automatic tuning"
            return False
        self.version += 1
        self.recovery.cancel()
        self.receiver.stop_tx()
        if action in ("stop", "tune", "record_qso"):
            self.receiver.command("tuner_stop")
        self.commands.put((self.version, action, value, dial))
        if action == "tune":
            self.tuning = True
        if action == "stop":
            self.active = False
            self.tuning = False
            self.status = "Transmit stopped"
        elif action in ("cq", "reply", "call_selected", "auto_cq", "auto_cq_pota", "pota_hunt"):
            self.active = True
        if action in ("reply", "call_selected"):
            return self.version

    def run(self):
        version = 0
        job = None
        pending = None
        cache = {}
        prepared_at = 0
        setup_confirmed = False
        clock_at = 0
        clearing_at = None
        logged_fault = None
        deferred_tx = []
        power_summary_at = 0
        audit_at = 0
        last_wall, last_mono = time.time(), time.monotonic()
        while not self.closed.wait(0.03):
            wall, mono = time.time(), time.monotonic()
            if abs((wall - last_wall) - (mono - last_mono)) > 0.15:
                self.receiver.stop_tx()
                self.sequence.stop("Clock changed; transmit stopped")
            last_wall, last_mono = wall, mono
            if time.monotonic() >= clock_at:
                self.clock_ok, self.clock_status = clock_health()
                clock_at = time.monotonic() + 15
                if not self.clock_ok and self.sequence.enabled:
                    record_fault(self.receiver, self.clock_status, event="clock_block")
                    self.receiver.stop_tx()
                    self.sequence.stop(self.clock_status)
            if (
                job is not None
                and job.started.is_set()
                and not getattr(job, "listed", False)
            ):
                deferred_tx.append(
                    (pending[3] + 1, pending[3], self.sequence.hz, pending[2])
                )
                job.listed = True
                if self.auto.active:
                    try:
                        self.auto.record(
                            "tx_audio_started",
                            text=pending[2],
                            tx_slot=pending[3],
                            observed_wall=time.time(),
                        )
                    except OSError:
                        self.receiver.stop_tx()
            for item in deferred_tx[:]:
                if time.time() >= item[0] * self.protocol.period:
                    self.decoder.record_tx(item[1], item[2], item[3])
                    deferred_tx.remove(item)
            try:
                while True:
                    current, action, value, dial = self.commands.get_nowait()
                    if action == "desktop_offset":
                        # Preserve FIFO order with a CQ clicked immediately afterwards.
                        if job is None and not self.offset_locked and dial == self.receiver.frequency:
                            self.apply_offset(value)
                        continue
                    if current != self.version:
                        continue
                    version = current
                    self.recovery.cancel()
                    if self.auto.active:
                        self.auto.stop("Operator action: " + action)
                    self.settle_auto()
                    self.sequence.stop()
                    job = pending = None
                    cache.clear()
                    if action == "stop":
                        self.tuning = False
                        continue
                    if action == "clear_fault":
                        self.receiver.command("clear_fault")
                        clearing_at = time.monotonic()
                        self.status = "Waiting for confirmed RX"
                        self.sequence.status = self.status
                        continue
                    if action == "record_qso":
                        qso = finalize_contact(value)
                        qso["manual"] = True
                        added = self.complete_contact(qso)
                        self.sequence.status = (
                            "Already logged " if added is False else "Logged "
                        ) + qso["call"]
                        self.tuning = False
                        continue
                    if self.receiver.radio_state.get("tx_fault"):
                        raise ValueError("Press Enter to clear the RF warning first")
                    if action == "tune":
                        self.tuning = False
                        profile = self.receiver.radio_state.get("profile", {})
                        if not (profile.get("tuner") and profile.get("transmit")):
                            self.sequence.status = "Automatic tuner unavailable"
                            continue
                        if self.receiver.frequency != dial:
                            raise ValueError("Wait for band readback")
                        self.receiver.command(
                            "ft8_power", int(load_settings()["tx_power_w"])
                        )
                        self.tuning = True
                        self.tune_phase = "power"
                        self.tune_issued = None
                        self.tune_deadline = time.monotonic() + 25
                        self.sequence.status = "Preparing automatic tuner"
                        continue
                    self.clock_ok, self.clock_status = clock_health()
                    if not self.clock_ok:
                        raise ValueError(self.clock_status)
                    profile = self.receiver.radio_state.get("profile", {})
                    if not profile.get("transmit"):
                        raise ValueError("This radio cannot transmit")
                    if not self.receiver.busy() or self.receiver.frequency != dial:
                        raise ValueError("Wait for the radio connection")
                    self.sequence.settings = {
                        **load_settings(),
                        "digital_mode": self.protocol.name,
                    }
                    if self.offset_override is not None:
                        self.sequence.settings["tx_hz"] = self.offset_override
                    if action in ("auto_cq", "auto_cq_pota", "pota_hunt"):
                        self.journal = SessionLog()
                        self.auto.start(
                            dial,
                            mode={"pota_hunt": "pota", "auto_cq_pota": "pota_cq"}.get(
                                action, "auto"
                            ),
                        )
                        self.auto.record(
                            "radio_ready",
                            model=profile.get("model"),
                            clock=self.clock_status,
                        )
                    elif action == "cq":
                        self.sequence.cq(dial)
                    elif action in ("reply", "call_selected"):
                        # Worked filtering is a discovery preference. An explicit
                        # operator selection may call a worked station or resume it.
                        self.sequence.reply(value, dial, self.decoder.snapshot()[0])
                    self.receiver.command(
                        "ft8_power", int(self.sequence.settings["tx_power_w"])
                    )
                    self.receiver.command("ft8_prepare")
                    if action in ("reply", "call_selected"):
                        self.selection_result = (current, True, self.sequence.message)
                    prepared_at = time.monotonic()
                    setup_confirmed = False
            except queue.Empty:
                pass
            except (ValueError, OSError) as error:
                if action in ("reply", "call_selected"):
                    self.selection_result = (current, False, str(error))
                self.sequence.stop(str(error))
                self.status = str(error)
            if version != self.version:
                continue
            fault = self.receiver.radio_state.get("tx_fault")
            if not fault and not self.recovering:
                self.recovery.blocked = False
            link_gap = (
                self.sequence.enabled
                and self.receiver.busy()
                and not self.receiver.stop.is_set()
                and (
                    self.receiver.frequency is None
                    or (
                        self.receiver.radio_state.get("civ_recovering")
                        and not self.receiver.radio_state.get("tx_ready")
                    )
                    or str(getattr(self.receiver, "status", "")).startswith(
                        "Reconnecting"
                    )
                )
            )
            if (
                not self.recovering
                and not self.recovery.blocked
                and (telemetry_fault(fault) or (link_gap and not fault))
            ):
                self.recovery.start(fault or "Radio control link interrupted")
                if job is not None:
                    record_fault(self.receiver, fault or "Control link recovery", job)
                    if self.auto.active and pending:
                        self.recovery_event(
                            "tx_interrupted",
                            text=pending[2],
                            tx_slot=pending[3],
                            reason=fault or "Control link recovery",
                        )
                job = pending = None
                self.tuning = False
                prepared_at = time.monotonic()
            if self.recovering:
                result = self.recovery.tick(self.clock_ok)
                self.sequence.status = self.recovery.status
                self.status = self.sequence.status
                self.active = self.sequence.enabled
                if result == "recovered":
                    prepared_at = time.monotonic()
                    setup_confirmed = bool(self.receiver.radio_state.get("tx_ready"))
                self.settle_auto()
                continue
            if (
                not self.receiver.busy()
                or self.receiver.stop.is_set()
                or (self.sequence.enabled and self.receiver.frequency is None)
            ):
                self.receiver.stop_tx()
                self.sequence.stop("Radio disconnected")
            summary = self.receiver.radio_state.get("power_summary")
            if summary and summary.get("at", 0) > power_summary_at:
                power_summary_at = summary["at"]
                record_power_summary(self.receiver, summary)
            fault = self.receiver.radio_state.get("tx_fault")
            if fault and fault != logged_fault:
                record_fault(self.receiver, fault)
            logged_fault = fault
            if clearing_at is not None:
                if not fault:
                    self.sequence.status = "Warning cleared"
                    clearing_at = None
                elif time.monotonic() - clearing_at > 5:
                    self.sequence.status = "Cannot clear: waiting for radio RX"
                    clearing_at = None
            if fault:
                self.receiver.stop_tx()
                self.sequence.stop(
                    "Waiting for confirmed RX" if clearing_at is not None else fault
                )
                self.tuning = False
            if self.tuning:
                now = time.monotonic()
                if (
                    self.tune_phase == "power"
                    and self.receiver.radio_state.get("power_ready")
                    and not self.receiver.radio_state.get("ptt")
                    and not self.receiver.radio_state.get("ptt_pending")
                ):
                    self.receiver.command("tuner")
                    self.tune_issued = now
                    self.tune_phase = "running"
                    self.sequence.status = "Auto-tuning antenna"
                elif self.tune_phase == "running":
                    started = self.receiver.radio_state.get("tune_started", 0)
                    result = tuner_result(
                        self.receiver.radio_state, self.tune_issued, now
                    )
                    if result == "ready":
                        self.tuning = False
                        self.sequence.status = "Antenna tuner ready"
                    elif result == "failed":
                        self.receiver.command("tx_fault", "Automatic tuner failed")
                        self.tuning = False
                        self.sequence.status = "Automatic tuner failed"
                    elif not started and now - self.tune_issued > 5:
                        self.receiver.command("tuner_stop")
                        self.receiver.command("tx_fault", "Tuner start not confirmed")
                        self.tuning = False
                if self.tuning and now > self.tune_deadline:
                    self.receiver.command("tuner_stop")
                    self.receiver.command("tx_fault", "Automatic tuner timed out")
                    self.tuning = False
                    self.sequence.stop("Automatic tuner timed out")
            self.settle_auto()
            if (
                self.sequence.enabled
                and not self.auto.active
                and time.time() - self.sequence.start > 180
            ):
                self.receiver.stop_tx()
                self.sequence.stop("Contact timed out")
            if self.sequence.enabled:
                try:
                    for message in self.decoder.snapshot()[0]:
                        (
                            self.auto.receive
                            if self.auto.active
                            else self.sequence.receive
                        )(message)
                except Exception as error:
                    self.receiver.stop_tx()
                    self.sequence.stop("Contact/log error: " + type(error).__name__)
                if job is not None and job.done.is_set():
                    if self.recover_ptt_confirmation(job):
                        job = pending = None
                        prepared_at = time.monotonic()
                        continue
                    try:
                        if self.auto.active:
                            self.auto.transmitted(pending, job.success, job.error)
                        else:
                            self.sequence.transmitted(pending, job.success)
                    except OSError:
                        self.receiver.stop_tx()
                    if not job.success:
                        self.sequence.status = job.error or "Transmit stopped"
                        record_fault(self.receiver, self.sequence.status, job)
                    job = pending = None
                if job is None:
                    self.sequence.prepare_ack()
                if self.auto.active and job is None:
                    try:
                        self.auto.prepare(decoded_slot=self.decoder.last_decoded_slot)
                    except OSError:
                        self.receiver.stop_tx()
                # This deadline measures a continuous loss of readiness, not
                # the age of the CQ session. Brief CI-V recovery must not trip
                # an already-expired startup timer after successful frames.
                if self.receiver.radio_state.get("tx_ready"):
                    prepared_at = time.monotonic()
                    setup_confirmed = True
                # Encode during RX, not after entering the small key-up window.
                if self.sequence.enabled and self.sequence.stage != "monitor":
                    key = (
                        self.sequence.message,
                        self.sequence.hz,
                        self.audio_rate,
                        int(self.sequence.settings.get("tx_level", "50")),
                    )
                    if key not in cache:
                        try:
                            cache[key] = waveform(
                                *key,
                                **(
                                    {"mode": "FT4"}
                                    if self.protocol.name == "FT4"
                                    else {}
                                ),
                            )
                            if len(cache) > 12:
                                # Auto CQ may resume from next() at the slot
                                # boundary. Keep its prebuilt CQ across partners.
                                cache = {
                                    k: pcm
                                    for k, pcm in cache.items()
                                    if k == key or k[0].startswith("CQ ")
                                }
                        except Exception as error:
                            self.receiver.stop_tx()
                            self.sequence.stop("Encoder error: " + type(error).__name__)
                if (
                    self.sequence.enabled
                    and self.receiver.radio_state.get("tx_ready")
                    and job is None
                ):
                    previous_decoded = self.decoder.last_decoded_slot
                    phase_ready = (
                        previous_decoded == int(time.time() // self.protocol.period) - 1
                        or self.sequence.last_sent_slot is None
                    )
                    try:
                        pending = (
                            (
                                self.auto.next
                                if self.auto.active
                                else self.sequence.next
                            )()
                            if phase_ready
                            else None
                        )
                    except OSError:
                        self.receiver.stop_tx()
                        pending = None
                    if pending:
                        try:
                            key = (
                                pending[2],
                                self.sequence.hz,
                                self.audio_rate,
                                int(self.sequence.settings.get("tx_level", "50")),
                            )
                            if version != self.version or self.closed.is_set():
                                continue
                            job = self.tx_job = self.receiver.queue_tx(
                                cache[key],
                                pending[3] * self.protocol.period
                                + self.protocol.tx_offset,
                                self.sequence.dial,
                                message=pending[2],
                            )
                        except Exception as error:
                            self.receiver.stop_tx()
                            self.sequence.stop(
                                "Transmit error: " + type(error).__name__
                            )
                elif (
                    not self.receiver.radio_state.get("tx_ready")
                    and time.monotonic() - prepared_at > 8
                ):
                    reason = (
                        "Radio TX settings not confirmed"
                        if setup_confirmed
                        else "LAN modulation setup not confirmed"
                    )
                    self.receiver.stop_tx()
                    self.sequence.stop(reason)
                    record_fault(self.receiver, reason)
            if self.auto.active and mono >= audit_at:
                audit_at = mono + 1
                try:
                    state = self.receiver.radio_state
                    self.auto.record(
                        "station_status",
                        clock_ok=self.clock_ok,
                        frequency_hz=self.receiver.frequency,
                        status=self.sequence.status,
                        radio={
                            k: state.get(k)
                            for k in (
                                "ptt",
                                "ptt_pending",
                                "tx_ready",
                                "tx_fault",
                                "swr",
                                "alc",
                                "watts",
                                "tx_power",
                                "transport_gap_ms",
                                "transport_gap_at",
                            )
                        },
                        decoder={
                            name: value
                            for name in (
                                "last_decoded_slot", "last_decode_seconds",
                                "last_decode_passes", "deadline_skips",
                                "decode_timeouts", "capture_dropped", "status",
                            )
                            if type(value := getattr(self.decoder, name, None)) in (int, float, str)
                        },
                        logging_status=self.logbook.status,
                    )
                except (OSError, AttributeError):
                    self.receiver.stop_tx()
                    self.sequence.stop("Auto CQ diagnostics failed; TX stopped")
            self.settle_auto()
            self.active = self.sequence.enabled
            self.status = self.sequence.status
        self.receiver.stop_tx()
        if self.auto.active:
            self.sequence.stop("Application closed")
        self.settle_auto()

    def close(self):
        self.action("stop")
        self.closed.set()
        self.thread.join(timeout=1)
        self.sounds.close()
