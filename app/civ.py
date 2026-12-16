"""Native Icom frequency, controls and spectrum transport."""

from collections import deque
import struct
import select
import time

from meters import Protection
from models import DEFAULT_PROFILE, MIN_HZ, MAX_HZ

CONTROLLER = 0xE0
SCOPE_DESTINATION = 0xE1


def decode_frequency(data):
    if any((value & 15) > 9 or (value >> 4) > 9 for value in data):
        return None
    return int("".join(f"{value:02x}" for value in reversed(data)))


def encode_frequency(hz):
    digits = 12 if hz >= 10_000_000_000 else 10
    return bytes.fromhex(f"{hz:0{digits}d}")[::-1]


class Scope:
    def __init__(self, profile=DEFAULT_PROFILE):
        self.profile = profile
        self.total = 0
        self.edges = None
        self.next_part = 0
        self.bins = bytearray()

    def parse(self, data):
        if len(data) < 2:
            return None
        part, total = (decode_frequency(bytes((v,))) for v in data[:2])
        if part is None or total is None or not 1 <= part <= total <= 99:
            self.next_part = 0
            return None
        if part == 1:
            self.bins.clear()
            self.next_part = 0
            size = (
                6 if self.profile["model"] == "IC-905" and len(data) in (16, 491) else 5
            )
            header_size = 4 + 2 * size
            if len(data) < header_size or data[header_size - 1]:
                return None
            start, end = decode_frequency(data[3 : 3 + size]), decode_frequency(
                data[3 + size : 3 + 2 * size]
            )
            if start is None or end is None:
                return None
            if data[2] == 0:  # Center mode reports the center and half-span.
                start, end = start - end, start + end
            if not 0 < start < end:
                return None
            self.edges = (start, end)
            self.total = total
            if total != 1:
                if len(data) == header_size:
                    self.next_part = 2
                return None
            self.bins.extend(data[header_size:])
        else:
            if total != self.total or part != self.next_part or not self.next_part:
                self.next_part = 0
                return None
            self.bins.extend(data[2:])
            self.next_part = 0 if part == total else part + 1
            if self.next_part:
                return None
        widths = {self.profile["scope_bins"]}
        if self.profile["model"] == "IC-R8600":
            widths.add(689)
        if len(self.bins) in widths:
            return (*self.edges, bytes(self.bins))
        return None


class Civ:
    def __init__(
        self,
        channel,
        address,
        on_frequency,
        on_scope,
        take_tune,
        take_commands=lambda: (),
        on_state=lambda *_: None,
        profile=DEFAULT_PROFILE,
        tx_enabled=False,
        wake_on_connect=False,
        voice_enabled=False,
    ):
        self.profile = profile
        from cwtx import Keyer

        self.cw_keyer = Keyer(self)
        self.channel = channel
        self.address = address
        self.on_frequency = on_frequency
        self.on_scope = on_scope
        self.take_tune = take_tune
        self.take_commands = take_commands
        self.on_state = on_state
        self.tx_enabled = (
            (tx_enabled or voice_enabled)
            and profile.get("transmit", False)
            and "tx_source" in profile
        )
        self.voice_enabled = voice_enabled and self.tx_enabled
        self.voice_restore = False
        self.voice_restore_retry = 0
        self.protection = Protection(profile, on_state)
        self.fault_applied = False
        self.auto_clear_pending = False
        self.clear_requested = None
        self.ptt_at = self.tuner_at = 0
        self.stop_retry = 0
        self.tune_seen_active = False
        self.tuning_requested = False
        self.tuner_state = None
        self.tune_started = None
        self.original_power = self.current_power = None
        self.requested_power = self.power_target = None
        self.power_applied = False
        self.power_changed = False
        self.tx_source = bytes.fromhex(
            profile.get("tx_source", "")
            if self.voice_enabled
            else profile.get("ft8_tx_source", profile.get("tx_source", ""))
        )
        self.tx_controls = {
            name: bytes.fromhex(value)
            for name, value in profile.get("tx_controls", {}).items()
        }
        self.controls = {}
        self.original_controls = {}
        self.created = time.monotonic()
        self.started_at = None
        self.wake_on_connect = wake_on_connect
        self.wake_until = None
        self.last_control = None
        self.recovering = False
        self.recovery_fields = set()
        self.source = self.data_mode = self.frequency = self.mode = None
        self.original_source = self.original_data = None
        self.preparing = self.prepared = False
        self.prepare_retry = 0
        self.prepare_writes = set()
        self.rx_preparing = self.data_changed = False
        self.data_filter = None
        self.ptt_state = False
        self.ptt_wanted = None
        self.ptt_pending = False
        self.ptt_expected = None
        self.ptt_query_at = 0
        self.ptt_retry_at = self.ptt_retry_until = 0
        self.ptt_on_attempts = 0
        self.tx_poll = 0
        self.meter_poll = 0
        self.meter_index = 0
        self.nr = None
        self.toggle_nr = False
        self.scope = Scope(profile)
        self.seq = 0
        self.next_poll = 0
        self.next_command = 0
        self.pending = deque()
        self.poll_index = 0
        self.tune_target = None
        self.tune_until = 0
        self.retry_tune = 0
        self.next_open = 0
        self.next_scope = 0
        self.open = self.started = False
        self.scope_settings = {}
        self.changed_scope = set()
        self.last_scope = 0

    def send(self, command):
        frame = bytes((0xFE, 0xFE, self.address, CONTROLLER)) + command + b"\xfd"
        body = (
            struct.pack("<BH", 0xC1, len(frame)) + struct.pack(">H", self.seq) + frame
        )
        self.channel.send(0, body=body, tracked=True)
        if command == b"\x1c\x01\x02":
            self.channel.history.pop((self.channel.seq - 1) & 0xFFFF, None)
            self.tune_started = time.monotonic()
            self.tune_seen_active = False
            self.on_state("tune_seen_active", False)
            self.on_state("tune_completed_at", None)
            self.protection.begin(tuning=True)
            self.on_state("tune_started", self.tune_started)
        if command.startswith(b"\x17"):
            self.channel.history.pop((self.channel.seq - 1) & 0xFFFF, None)
            self.next_command = max(self.next_command, time.monotonic() + 0.03)
        self.seq = (self.seq + 1) & 0xFFFF

    def open_close(self, flag):
        body = b"\xc0\x01\x00" + struct.pack(">HB", self.seq, flag)
        self.channel.send(0, body=body, tracked=True)
        self.seq = (self.seq + 1) & 0xFFFF

    def schedule(self, command, urgent=False):
        if urgent:
            if command in self.pending:
                self.pending.remove(command)
            self.pending.appendleft(command)
        elif command not in self.pending:
            self.pending.append(command)

    def ptt(self, enabled):
        if self.tx_enabled or not enabled:
            # PTT preempts tuning and polls but shares the radio's command pace.
            # An off request replaces an on request that has not been sent yet.
            self.ptt_wanted = bool(enabled)
            if not enabled:
                self.ptt_retry_until = 0

    def tx_ready(self, dial):
        return (
            self.tx_enabled
            and self.prepared
            and not any(cmd in self.prepare_writes for cmd in self.pending)
            and not self.recovering
            and not self.protection.fault
            and not self.tuning_requested
            and self.tuner_state != 2
            and (self.power_target is None or self.current_power == self.power_target)
            and self.source == self.profile["tx_lan"]
            and self.data_mode
            == (0 if self.voice_enabled else self.profile.get("ft8_data_mode", 0))
            and (
                self.voice_enabled
                or not self.profile.get("ft8_data_mode")
                or self.data_filter == 1
            )
            and (self.mode in (0, 1, 2, 5) if self.voice_enabled else self.mode == 1)
            and self.frequency == dial
            and all(self.controls.get(name) == 0 for name in self.tx_controls)
        )

    def voice_eligible(self):
        return (
            self.voice_enabled
            and self.open
            and self.mode in (0, 1, 2, 5)
            and self.frequency is not None
            and not self.ptt_state
            and not self.ptt_pending
            and not self.tuning_requested
            and self.tuner_state != 2
            and not self.protection.fault
            and not self.recovering
        )

    def prepare_voice(self):
        # Read fresh snapshots on each press; idle Radio need not poll all TX
        # settings continuously, and front-panel changes must be preserved.
        self.original_source = self.original_data = None
        self.source = self.data_mode = self.data_filter = None
        self.original_controls = {}
        self.controls.clear()
        self.preparing = True
        self.prepared = False
        self.prepare_retry = 0
        self.tx_poll = 0

    def release_voice(self):
        self.preparing = False
        self.pending = deque(
            cmd for cmd in self.pending if cmd not in self.prepare_writes
        )
        self.prepare_writes.clear()
        self.voice_restore = True
        self.voice_restore_retry = 0

    def voice_restored(self):
        return not self.voice_restore and not any(
            cmd in self.prepare_writes for cmd in self.pending
        )

    def recovered_field(self, name):
        if self.recovering:
            self.recovery_fields.discard(name)
            if not self.recovery_fields:
                self.recovering = False
                self.on_state("civ_recovering", False)
                self.on_state("civ_recovered_at", time.monotonic())

    def finish_tuner_if_idle(self):
        # A real tuner cycle can finish in less than 600 ms. Both tuner and
        # PTT must have replied since this start; cached RX cannot end a carrier.
        if (
            self.tuning_requested
            and self.tune_started is not None
            and self.tuner_at >= self.tune_started
            and self.ptt_at >= self.tune_started
            and not self.ptt_state
            and not self.ptt_pending
            and self.tuner_state in (0, 1)
            and (self.tune_seen_active or time.monotonic() - self.tune_started > 0.6)
            and (self.tuner_state == 1 or self.tune_seen_active)
        ):
            self.tuning_requested = False
            self.protection.end()
            self.on_state("tune_completed_at", time.monotonic())

    def cancel_tuner(self):
        active = self.tuner_state == 2 or (
            self.tuning_requested and self.tune_started is not None
        )
        self.pending = deque(cmd for cmd in self.pending if cmd != b"\x1c\x01\x02")
        self.tuning_requested = False
        if active:
            self.schedule(b"\x1c\x01", urgent=True)
            self.schedule(b"\x1c\x01\x00", urgent=True)

    def tick(self, now):
        if not self.channel.ready:
            return
        if self.wake_until is not None:
            if now < self.wake_until:
                return
            self.wake_until = None
            self.started_at = now
            self.on_state("radio_waking", False)
        if self.wake_on_connect and self.started_at is not None:
            if self.frequency is not None and self.mode is not None:
                self.wake_on_connect = False
            elif now - self.started_at >= 0.5:
                # Standby still exposes the LAN/serial bridge, but ordinary
                # frequency/mode queries cannot power up the receiver. Send
                # CI-V power-on once, then leave its boot interval quiet.
                self.wake_on_connect = False
                self.send(b"\x18\x01")
                self.wake_until = now + 3.0
                self.next_open = self.wake_until
                self.next_command = self.wake_until
                self.on_state("radio_waking", True)
                return
        if self.tx_enabled:
            if (
                self.ptt_state
                or self.tuning_requested
                or self.tuner_state == 2
                or self.cw_keyer.active
            ):
                self.protection.check()
            if self.protection.fault and (
                not self.fault_applied
                or (
                    (self.ptt_state or self.ptt_pending or self.tuner_state == 2)
                    and now >= self.stop_retry
                )
            ):
                self.fault_applied = True
                self.ptt(False)
                self.cancel_tuner()
                self.stop_retry = now + 0.25
            if self.auto_clear_pending and self.protection.fault_kind not in (
                None,
                "telemetry",
            ):
                self.clear_requested = None
                self.auto_clear_pending = False
            if (
                self.clear_requested is not None
                and self.ptt_at >= self.clear_requested
                and self.tuner_at >= self.clear_requested
                and not self.ptt_state
                and not self.ptt_pending
                and self.tuner_state != 2
            ):
                self.protection.clear()
                self.fault_applied = False
                self.clear_requested = None
                self.on_state("fault_clear_status", "Warning cleared")
        # Reopen a stalled serial bridge before the transport's five-second
        # deadline. UDP audio/pings alone do not establish live CI-V control.
        if (
            self.open
            and not self.recovering
            and self.last_control is not None
            and now - self.last_control
            > (5 if self.protection.started is not None else 2)
        ):
            self.open = False
            self.recovering = True
            self.recovery_fields = {"frequency", "mode"}
            self.next_open = 0
            self.on_state("civ_recovering", True)
            self.on_state("civ_recovery_at", now)
        if self.ptt_pending and now >= self.ptt_query_at:
            self.schedule(b"\x1c\x00", urgent=True)
            self.ptt_query_at = now + 0.1
        if not self.open and now >= self.next_open:
            self.open_close(4)
            self.schedule(b"\x04", urgent=True)
            self.schedule(b"\x03", urgent=True)
            self.started = True
            if self.started_at is None:
                self.started_at = now
            self.next_open = now + 0.5
            self.next_command = max(self.next_command, now + 0.03)
        if self.open:
            if (
                self.voice_restore
                and now >= self.voice_restore_retry
                and not self.ptt_state
                and not self.ptt_pending
                and self.tuner_state != 2
            ):
                restore = []
                if self.prepared:
                    if (
                        self.original_source is not None
                        and self.source != self.original_source
                    ):
                        restore.extend(
                            (
                                self.tx_source + bytes((self.original_source,)),
                                self.tx_source,
                            )
                        )
                    if (
                        self.original_data is not None
                        and bytes((self.data_mode or 0, self.data_filter or 0))
                        != self.original_data
                    ):
                        restore.extend((b"\x1a\x06" + self.original_data, b"\x1a\x06"))
                    for name, value in self.original_controls.items():
                        if self.controls.get(name) != value:
                            restore.extend(
                                (
                                    self.tx_controls[name] + bytes((value,)),
                                    self.tx_controls[name],
                                )
                            )
                self.prepare_writes.update(restore[::2])
                for command in reversed(restore):
                    self.schedule(command, urgent=True)
                if not restore and not any(
                    cmd in self.prepare_writes for cmd in self.pending
                ):
                    self.prepared = False
                    self.voice_restore = False
                self.voice_restore_retry = now + 0.5
            target = self.take_tune()
            if target is not None and MIN_HZ <= target <= MAX_HZ:
                if self.cw_keyer.active:
                    self.cw_keyer.abort(now, "CW stopped: frequency change")
                self.tune_target = target
                self.tune_until = now + 3
                self.retry_tune = now
            if self.tx_enabled and self.mode is not None and self.frequency is not None:
                if now >= self.tx_poll:
                    self.schedule(b"\x1c\x00")
                    if not (
                        self.ptt_state
                        or self.ptt_pending
                        or self.tuning_requested
                        or self.tuner_state == 2
                    ) and (
                        not self.voice_enabled or self.preparing or self.voice_restore
                    ):
                        self.schedule(self.tx_source)
                        self.schedule(b"\x1a\x06")
                        self.schedule(b"\x14\x0a")
                        for query in self.tx_controls.values():
                            self.schedule(query)
                    self.tx_poll = now + (
                        0.15
                        if self.preparing and not self.prepared
                        else (
                            2
                            if self.ptt_state
                            or self.ptt_pending
                            or self.tuning_requested
                            else (
                                0.75
                                if self.voice_enabled and not self.preparing
                                else 2.0
                            )
                        )
                    )
                if (
                    self.ptt_state
                    or self.tuning_requested
                    or self.tuner_state == 2
                    or self.protection.fault
                    or self.clear_requested is not None
                    or self.cw_keyer.active
                ) and now >= self.meter_poll:
                    queries = (
                        b"\x15\x12",
                        b"\x15\x13",
                        b"\x15\x11",
                        b"\x1c\x00",
                        b"\x1c\x01",
                    )
                    if self.protection.waiting:
                        # Let a delayed bridge drain: omit nonessential power/
                        # tuner reads rather than flooding it with retries.
                        queries = (b"\x15\x12", b"\x15\x13", b"\x1c\x00")
                    # One query per 100 ms: each meter is read every 500 ms.
                    # FIFO deduplication avoids moving older queries backwards.
                    self.schedule(queries[self.meter_index % len(queries)])
                    self.meter_index = (self.meter_index + 1) % len(queries)
                    self.meter_poll = now + (0.2 if self.protection.waiting else 0.1)
                if (
                    self.requested_power is not None
                    and self.original_power is not None
                    and not self.power_applied
                    and not self.ptt_state
                    and not self.ptt_pending
                    and not self.tuning_requested
                    and self.tuner_state != 2
                ):
                    rated = self.profile.get("rated_power_w", 100)
                    if not 1 <= self.requested_power <= rated:
                        self.protection.trip(f"Power limit is {rated} W")
                    else:
                        self.power_target = round(self.requested_power / rated * 255)
                        self.schedule(b"\x14\x0a", urgent=True)
                        self.schedule(
                            b"\x14\x0a" + bytes.fromhex(f"{self.power_target:04d}"),
                            urgent=True,
                        )
                        self.power_applied = True
                        self.power_changed = True
                self.on_state(
                    "power_ready",
                    self.power_target is not None
                    and self.current_power == self.power_target,
                )
            if (
                self.rx_preparing
                and len(self.original_controls) == len(self.tx_controls)
                and self.original_data is not None
                and self.mode is not None
                and not self.ptt_state
                and not self.ptt_pending
                and self.tuner_state != 2
            ):
                wanted = self.profile.get("ft8_data_mode", 0)
                for query in self.tx_controls.values():
                    self.schedule(query + b"\x00", urgent=True)
                self.schedule(
                    b"\x1a\x06" + bytes((wanted, 1 if wanted else 0)), urgent=True
                )
                self.schedule(b"\x06\x01\x01", urgent=True)
                self.rx_preparing = False
                self.data_changed = True
            if (
                self.preparing
                and now >= self.prepare_retry
                and self.original_source is not None
                and self.original_data is not None
                and len(self.original_controls) == len(self.tx_controls)
                and not self.ptt_state
                and not self.ptt_pending
                and not self.tuning_requested
                and self.tuner_state != 2
                and not self.protection.fault
            ):
                # Mode/band changes can clear DATA after an earlier successful
                # setup. Reconcile actual readbacks, with bounded retries for
                # lost writes, instead of treating queued writes as permanent.
                repairs = []
                if not self.voice_enabled and self.mode != 1:
                    repairs.extend((b"\x06\x01\x01", b"\x04"))
                if self.source != self.profile["tx_lan"]:
                    repairs.extend(
                        (
                            self.tx_source + bytes((self.profile["tx_lan"],)),
                            self.tx_source,
                        )
                    )
                wanted = (
                    0 if self.voice_enabled else self.profile.get("ft8_data_mode", 0)
                )
                if (
                    (not self.voice_enabled and self.mode != 1)
                    or self.data_mode != wanted
                    or (wanted and self.data_filter != 1)
                ):
                    repairs.extend(
                        (b"\x1a\x06" + bytes((wanted, 1 if wanted else 0)), b"\x1a\x06")
                    )
                for name, query in self.tx_controls.items():
                    if self.controls.get(name) != 0:
                        repairs.extend((query + b"\x00", query))
                # USB must be set before DATA: a mode write can clear DATA.
                self.prepare_writes.update(repairs[::2])
                for command in reversed(repairs):
                    self.schedule(command, urgent=True)
                self.prepared = True
                self.prepare_retry = now + 0.75
            (
                self.on_state("tx_ready", self.tx_ready(self.frequency))
                if self.tx_enabled
                else None
            )
            for action, value in self.take_commands():
                if action == "cw_send":
                    try:
                        self.cw_keyer.start(value, now)
                    except (ValueError, KeyError, TypeError) as error:
                        self.on_state("cw_status", str(error))
                elif action == "cw_stop":
                    self.cw_keyer.abort(now)
                elif (
                    action in ("clear_fault", "clear_telemetry_fault")
                    and self.tx_enabled
                ):
                    if (
                        action == "clear_telemetry_fault"
                        and self.protection.fault_kind != "telemetry"
                    ):
                        continue
                    self.auto_clear_pending = action == "clear_telemetry_fault"
                    self.clear_requested = time.monotonic()
                    self.on_state("fault_clear_status", "Waiting for confirmed RX")
                    self.ptt(False)
                    self.cancel_tuner()
                    self.schedule(b"\x1c\x01", urgent=True)
                    self.schedule(b"\x1c\x00", urgent=True)
                elif action == "telemetry_read" and self.tx_enabled:
                    for query in (b"\x1c\x00", b"\x1c\x01", b"\x15\x12", b"\x15\x13"):
                        self.schedule(query)
                elif action == "refresh_control" and self.tx_enabled:
                    # Recovery runs receive-only. Reopen only the serial bridge
                    # first, avoiding needless radio login/session churn.
                    self.ptt(False)
                    self.cancel_tuner()
                    self.open = False
                    self.recovering = True
                    self.recovery_fields = {"frequency", "mode"}
                    self.next_open = 0
                    self.last_control = now
                    self.source = self.data_mode = self.data_filter = None
                    self.controls.clear()
                    self.tx_poll = self.meter_poll = 0
                    self.on_state("tx_ready", False)
                    self.on_state("civ_recovering", True)
                    self.on_state("civ_recovery_at", now)
                    for query in (
                        b"\x03",
                        b"\x04",
                        b"\x1c\x00",
                        b"\x1c\x01",
                        b"\x15\x12",
                        b"\x15\x13",
                    ):
                        self.schedule(query)
                elif action == "reconnect_control" and self.tx_enabled:
                    from radio import ConnectionLost

                    raise ConnectionLost("Refreshing radio telemetry connection")
                elif action == "tx_fault" and self.tx_enabled:
                    reason = str(value)
                    self.protection.trip(
                        reason,
                        kind=(
                            "telemetry"
                            if reason.startswith(
                                ("SWR telemetry lost", "ALC telemetry lost")
                            )
                            else "rf"
                        ),
                    )
                elif action == "ft8_power" and self.tx_enabled:
                    self.requested_power = int(value)
                    self.power_target = None
                    self.on_state("power_ready", False)
                    self.power_applied = False
                elif action in ("tuner_stop", "force_rx"):
                    self.cw_keyer.abort(now)
                    self.cancel_tuner()
                    if action == "force_rx" or self.ptt_state or self.ptt_pending:
                        self.ptt(False)
                elif action == "ft8_receive" and self.tx_enabled:
                    self.rx_preparing = True
                elif action == "ft8_prepare" and self.tx_enabled:
                    self.preparing = True
                    self.prepare_retry = 0
                elif (
                    action == "tx_power"
                    and self.tx_enabled
                    and (value is None or type(value) is int and 0 <= value <= 255)
                ):
                    self.schedule(
                        b"\x14\x0a"
                        + (b"" if value is None else bytes.fromhex(f"{value:04d}")),
                        urgent=True,
                    )
                elif action == "mode" and value in (0, 1, 2, 3, 4, 5, 7, 8):
                    self.cw_keyer.abort(now, "CW stopped: mode change")
                    self.schedule(b"\x04", urgent=True)
                    self.schedule(
                        bytes((6, value, 2 if value in (3, 7) else 1)), urgent=True
                    )
                elif action == "nr" and self.profile["nr"]:
                    if self.nr is None:
                        self.toggle_nr = not self.toggle_nr
                        self.schedule(b"\x16\x40", urgent=True)
                    else:
                        self.nr = not self.nr
                        self.schedule(bytes((0x16, 0x40, self.nr)), urgent=True)
                elif (
                    action == "tuner"
                    and self.profile["tuner"]
                    and self.profile["transmit"]
                ):
                    if self.cw_keyer.active:
                        self.cw_keyer.abort(
                            now, "CW stopped: tune requested; retry after RX"
                        )
                        continue
                    if not self.tx_enabled or not self.protection.fault:
                        self.tuning_requested = self.tx_enabled
                        self.tune_started = None
                        self.protection.end()
                        self.schedule(b"\x1c\x01\x02", urgent=True)
            if self.tune_target is not None and self.cw_keyer.active:
                self.tune_until = now + 3
            if self.tune_target is not None and now >= self.tune_until:
                self.tune_target = None
            if (
                now >= self.next_poll
                and self.tune_target is None
                and not (self.tx_enabled and self.ptt_pending)
            ):
                queries = [b"\x03", b"\x04"]
                if self.profile["nr"]:
                    queries.append(b"\x16\x40")
                if self.profile["tuner"]:
                    queries.append(b"\x1c\x01")
                self.schedule(queries[self.poll_index % len(queries)])
                self.poll_index += 1
                self.next_poll = now + (
                    0.5 if self.ptt_state or self.tuning_requested else 0.15
                )
            if (
                self.profile["scope_bins"]
                and not (self.tx_enabled and self.ptt_pending)
                and now >= self.next_scope
                and now - self.last_scope > 2
            ):
                for setting in (
                    (0x11,)
                    if self.tx_enabled and not self.voice_enabled
                    else (0x10, 0x11)
                ):
                    self.schedule(bytes((0x27, setting)), urgent=self.tx_enabled)
                self.next_scope = now + 2
        if now >= self.next_command:
            self.cw_keyer.tick(now)
        if now < self.next_command:
            return
        if self.ptt_wanted is not None:
            enabled = self.ptt_wanted and not self.protection.fault
            self.ptt_wanted = None
            self.send(bytes((0x1C, 0, int(enabled))))
            self.ptt_pending = True
            self.ptt_expected = enabled
            self.ptt_query_at = now + 0.1
            self.on_state("ptt_pending", True)
            if enabled:
                self.on_state("ptt_on_sent_at", time.monotonic())
                self.ptt_on_attempts = 1
                self.ptt_retry_at = now + 0.18
                self.ptt_retry_until = now + 0.4
                self.on_state("ptt_on_attempts", self.ptt_on_attempts)
                self.protection.begin(voice=self.voice_enabled)
                self.meter_poll = 0
                self.meter_index = 0
                # Never replay an expired PTT-on in response to a late repair.
                self.channel.history.pop((self.channel.seq - 1) & 0xFFFF, None)
            self.schedule(b"\x1c\x00", urgent=True)
            self.next_command = now + 0.025
            return
        if (
            self.ptt_pending
            and self.ptt_expected is True
            and self.ptt_retry_at <= now < self.ptt_retry_until
            and self.tx_ready(self.frequency)
        ):
            # A lost key-up datagram cannot be repaired later: late PTT-on
            # replay is deliberately excluded from transport history. Retry
            # only during the existing initial confirmation window. Pacer
            # cancellation/PTT-off clears this window before the next tick.
            self.send(b"\x1c\x00\x01")
            self.channel.history.pop((self.channel.seq - 1) & 0xFFFF, None)
            self.ptt_on_attempts += 1
            self.on_state("ptt_on_attempts", self.ptt_on_attempts)
            self.on_state("ptt_last_retry_at", now)
            self.ptt_retry_at = now + 0.18
            self.schedule(b"\x1c\x00", urgent=True)
            self.next_command = now + 0.025
            return
        # Coalesce tuning to the latest target, ahead of routine state polls.
        if b"\x1c\x01\x00" in self.pending:
            self.pending.remove(b"\x1c\x01\x00")
            self.send(b"\x1c\x01\x00")
        elif (
            self.tune_target is not None
            and now >= self.retry_tune
            and not (
                self.tx_enabled
                and (
                    self.ptt_state
                    or self.ptt_pending
                    or self.tuning_requested
                    or self.tuner_state == 2
                    or self.cw_keyer.active
                )
            )
        ):
            self.send(b"\x05" + encode_frequency(self.tune_target))
            self.schedule(b"\x03", urgent=True)
            self.retry_tune = now + 0.2
        elif self.pending:
            blocked = (
                self.ptt_state
                or self.ptt_pending
                or self.tuning_requested
                or self.tuner_state == 2
                or self.protection.fault
            )
            command = next(
                (
                    cmd
                    for cmd in self.pending
                    if not blocked
                    or cmd not in self.prepare_writes
                    or (
                        self.voice_restore
                        and not self.ptt_state
                        and not self.ptt_pending
                        and not self.tuning_requested
                        and self.tuner_state != 2
                    )
                    if not (self.ptt_pending and self.open and not self.recovering)
                    or cmd
                    in (
                        b"\x1c\x00",
                        b"\x1c\x01",
                        b"\x1c\x01\x00",
                        b"\x15\x12",
                        b"\x15\x13",
                        b"\x15\x11",
                    )
                ),
                None,
            )
            if command is None:
                return
            self.pending.remove(command)
            self.send(command)
            self.prepare_writes.discard(command)
        else:
            return
        self.next_command = now + 0.025

    def receive(self, packet):
        if (
            len(packet) < 27
            or struct.unpack_from("<H", packet, 17)[0] != len(packet) - 21
        ):
            return
        for frame in packet[21:].split(b"\xfd")[:-1]:
            if len(frame) < 5 or frame[:2] != b"\xfe\xfe":
                continue
            command = frame[4:]
            destinations = (
                (0, CONTROLLER, SCOPE_DESTINATION)
                if command.startswith(b"\x27\x00")
                else (0, CONTROLLER)
            )
            if frame[2] not in destinations or frame[3] != self.address:
                continue
            if (
                self.started
                and frame[2] == CONTROLLER
                and not command.startswith(b"\x27\x00")
            ):
                self.open = True
                self.last_control = time.monotonic()
            stamp = time.monotonic()
            observed = {
                "speed": b"\x14\x0c",
                "breakin": b"\x16\x47",
                "power": b"\x14\x0a",
                "ptt": b"\x1c\x00",
                **self.tx_controls,
            }
            for name, prefix in observed.items():
                if command.startswith(prefix) and len(command) == len(prefix) + (
                    2 if name in ("speed", "power") else 1
                ):
                    try:
                        value = (
                            int(command[len(prefix) :].hex())
                            if name in ("speed", "power")
                            else command[-1]
                        )
                        self.cw_keyer.observe(name, value, stamp)
                    except ValueError:
                        pass
            if len(command) in (6, 7) and command[0] in (0, 3, 5):
                self.cw_keyer.observe("frequency", decode_frequency(command[1:]), stamp)
            elif len(command) in (2, 3) and command[0] in (1, 4):
                self.cw_keyer.observe("mode", command[1], stamp)
            for name, prefix in self.tx_controls.items():
                if command.startswith(prefix) and len(command) == len(prefix) + 1:
                    self.controls[name] = command[-1]
                    self.original_controls.setdefault(name, command[-1])
                    self.on_state(name, command[-1])
            if len(command) in (6, 7) and command[0] in (0, 3, 5):
                frequency = decode_frequency(command[1:])
                if frequency is not None:
                    if frequency == self.tune_target:
                        self.tune_target = None
                    self.frequency = frequency
                    self.on_frequency(frequency)
                    self.recovered_field("frequency")
            elif len(command) in (2, 3) and command[0] in (1, 4):
                self.mode = command[1]
                self.on_state("mode", command[1])
                self.recovered_field("mode")
            elif (
                self.tx_enabled
                and command.startswith(self.tx_source)
                and len(command) == len(self.tx_source) + 1
            ):
                self.source = command[-1]
                self.on_state("mod_source", self.source)
                if self.original_source is None:
                    self.original_source = self.source
            elif self.tx_enabled and command[:2] == b"\x1a\x06" and len(command) == 4:
                self.data_mode = command[2]
                self.data_filter = command[3]
                self.on_state("data_mode", self.data_mode)
                self.on_state("data_filter", self.data_filter)
                if self.original_data is None:
                    self.original_data = command[2:]
            elif self.tx_enabled and len(command) == 4 and command[:2] == b"\x14\x0a":
                self.current_power = decode_frequency(command[2:][::-1])
                if self.original_power is None:
                    self.original_power = self.current_power
                self.on_state("tx_power", self.current_power)
            elif (
                self.tx_enabled
                and len(command) == 4
                and command[:2] in (b"\x15\x11", b"\x15\x13", b"\x15\x12")
            ):
                value = decode_frequency(command[2:][::-1])
                self.on_state(
                    {0x11: "rf_meter", 0x12: "swr_meter", 0x13: "alc_meter"}[
                        command[1]
                    ],
                    value,
                )
                self.protection.update(
                    {0x11: "watts", 0x12: "swr", 0x13: "alc"}[command[1]], value
                )
            elif len(command) == 3 and command[:2] == b"\x1c\x00":
                self.ptt_state = bool(command[2])
                self.ptt_at = time.monotonic()
                if (
                    self.tuning_requested
                    and self.tune_started is not None
                    and self.ptt_state
                ):
                    self.tune_seen_active = True
                if self.ptt_expected is None or self.ptt_state == self.ptt_expected:
                    self.ptt_pending = False
                    self.ptt_retry_until = 0
                elif self.ptt_pending:
                    self.ptt_query_at = 0
                if (
                    not self.ptt_state
                    and not self.ptt_pending
                    and not self.tuning_requested
                    and not self.cw_keyer.active
                    and self.tuner_state != 2
                ):
                    self.protection.end()
                self.finish_tuner_if_idle()
                self.on_state("ptt_readback_at", self.ptt_at)
                self.on_state("ptt_pending", self.ptt_pending)
                self.on_state("ptt", self.ptt_state)
            elif (
                len(command) == 3
                and command[:2] == b"\x16\x40"
                and command[2] in (0, 1)
            ):
                self.nr = bool(command[2])
                if self.toggle_nr:
                    self.toggle_nr = False
                    self.nr = not self.nr
                    self.schedule(bytes((0x16, 0x40, self.nr)), urgent=True)
                self.on_state("nr", self.nr)
            elif len(command) == 3 and command[:2] == b"\x1c\x01":
                self.tuner_state = command[2]
                self.tuner_at = time.monotonic()
                if (
                    command[2] == 2
                    and self.tuning_requested
                    and self.tune_started is not None
                ):
                    self.tune_seen_active = True
                self.on_state("tuner", command[2])
                self.on_state("tuner_at", self.tuner_at)
                self.on_state("tune_seen_active", self.tune_seen_active)
                self.finish_tuner_if_idle()
            elif command.startswith(b"\x27\x00\x00") and (
                not self.tx_enabled or self.voice_enabled
            ):
                result = self.scope.parse(command[3:])
                if result:
                    self.last_scope = time.monotonic()
                    start, end, bins = result
                    maximum = self.profile["scope_max"]
                    self.on_scope(
                        start, end, bytes(min(160, v * 160 // maximum) for v in bins)
                    )
            elif (
                len(command) == 3 and command[0] == 0x27 and command[1] in (0x10, 0x11)
            ):
                setting, value = command[1:]
                if value in (0, 1):
                    self.scope_settings.setdefault(setting, value)
                    wanted = (
                        0
                        if self.tx_enabled
                        and not self.voice_enabled
                        and setting == 0x11
                        else 1
                    )
                    if value != wanted:
                        self.schedule(
                            bytes((0x27, setting, wanted)), urgent=self.tx_enabled
                        )
                        self.changed_scope.add(setting)

    def close(self):
        if self.cw_keyer.active:
            self.send(b"\x17\xff")
            self.send(b"\x16\x47\x00")
            self.cw_keyer.abort(time.monotonic(), "CW stopped: disconnect")
        commands = []
        if (
            self.tx_enabled
            or self.ptt_state
            or self.tuning_requested
            or self.tuner_state == 2
        ):
            self.ptt_wanted = None
            if (self.tuning_requested or self.tuner_state == 2) and hasattr(
                self.channel, "sock"
            ):
                self.send(b"\x1c\x01\x00")
                time.sleep(0.03)
                self.send(b"\x1c\x01")
                time.sleep(0.03)
                self.tuning_requested = False
            if hasattr(self.channel, "sock"):
                # Confirm the final unkey before restoring inputs or split.
                # Repeated PTT-off requests may still be awaiting readback.
                deadline = time.monotonic() + 0.4
                retry = 0
                self.ptt_pending = True
                self.ptt_expected = False
                while time.monotonic() < deadline:
                    now = time.monotonic()
                    if now >= retry:
                        time.sleep(max(0, self.next_command - now))
                        self.send(b"\x1c\x00\x00")
                        time.sleep(0.03)
                        self.send(b"\x1c\x00")
                        self.next_command = time.monotonic() + 0.03
                        retry = time.monotonic() + 0.1
                    if select.select([self.channel.sock], [], [], 0.02)[0]:
                        for kind, packet in self.channel.drain():
                            if kind == 0:
                                self.receive(packet)
                    if (
                        not self.ptt_state
                        and not self.ptt_pending
                        and self.tuner_state != 2
                    ):
                        break
            else:
                commands.append(b"\x1c\x00\x00")
            if (
                (self.prepared or self.power_changed or self.data_changed)
                and not self.ptt_state
                and not self.ptt_pending
                and self.tuner_state != 2
            ):
                if self.original_power is not None and self.power_changed:
                    commands.append(
                        b"\x14\x0a" + bytes.fromhex(f"{self.original_power:04d}")
                    )
                if self.original_source is not None:
                    commands.append(self.tx_source + bytes((self.original_source,)))
                if self.original_data is not None:
                    commands.append(b"\x1a\x06" + self.original_data)
                for name, value in self.original_controls.items():
                    commands.append(self.tx_controls[name] + bytes((value,)))
        if (
            self.cw_keyer.changed
            and not self.ptt_state
            and not self.ptt_pending
            and time.monotonic() >= self.cw_keyer.chunk_until + 1
        ):
            for name, prefix in (
                ("speed", b"\x14\x0c"),
                ("breakin", b"\x16\x47"),
                ("power", b"\x14\x0a"),
            ):
                if name in self.cw_keyer.original:
                    value = self.cw_keyer.original[name]
                    commands.append(
                        prefix
                        + (
                            bytes((value,))
                            if name == "breakin"
                            else bytes.fromhex(f"{value:04d}")
                        )
                    )
        for setting in (0x11, 0x10):
            if setting in self.changed_scope:
                commands.append(bytes((0x27, setting, self.scope_settings[setting])))
        for command in commands:
            time.sleep(max(0, self.next_command - time.monotonic()))
            self.send(command)
            self.next_command = time.monotonic() + 0.03
        if self.started:
            time.sleep(max(0, self.next_command - time.monotonic()))
            self.open_close(0)
