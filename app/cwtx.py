"""Native text keyer, paced in short non-replayable chunks on the transport thread."""

import time
from cw import MORSE

ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 /?.-,:'()=+\"@")


def text_line(value):
    text = " ".join(str(value).upper().split())
    if not text or len(text) > 240:
        raise ValueError("Enter 1–240 CW characters")
    if any(c not in ALLOWED for c in text):
        raise ValueError("Use letters, numbers and standard CW punctuation")
    return text


def seconds(text, wpm):
    units = 0
    for c in text:
        if c == " ":
            units += 4  # Previous character already contributes three units.
        else:
            code = MORSE[c]
            units += sum(1 if s == "." else 3 for s in code) + len(code) - 1 + 3
    return units * 1.2 / wpm


def chunks(text, wpm):
    result, part = [], ""
    for c in text:
        if part and (len(part) >= 30 or seconds(part + c, wpm) > 2.5):
            result.append(part)
            part = ""
        part += c
    if part:
        result.append(part)
    return result


def cq(callsign):
    call = str(callsign).strip().upper()
    if (
        not call
        or not any(c.isdigit() for c in call)
        or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/" for c in call)
    ):
        raise ValueError("Enter your callsign in Settings first")
    return text_line(f"CQ CQ DE {call} {call} K")


class Keyer:
    # Enable models only after their command mapping is verified.
    MODELS = ("IC-7300MK2",)

    def __init__(self, radio):
        self.r = radio
        self.phase = "idle"
        self.values = {}
        self.original = {}
        self.changed = False
        self.last_send = self.chunk_until = self.restore_after = 0
        self.last_query = self.last_abort = 0
        self.status = "CW text ready"

    @property
    def active(self):
        return self.phase != "idle"

    def publish(self, status):
        self.status = status
        self.r.on_state("cw_status", status)
        self.r.on_state("cw_active", self.active)

    def observe(self, name, value, now=None):
        self.values[name] = (value, time.monotonic() if now is None else now)

    def start(self, request, now):
        r = self.r
        if self.active:
            raise ValueError("Wait for CW to finish or press Stop TX")
        if r.profile.get("model") not in self.MODELS or not r.tx_enabled:
            raise ValueError("Text CW transmission currently supports IC-7300MK2")
        text = text_line(request["text"])
        wpm, power = request["wpm"], request["power"]
        if type(wpm) is not int or not 10 <= wpm <= 40:
            raise ValueError("CW speed must be 10–40 WPM")
        if type(power) is not int or not 1 <= power <= r.profile.get(
            "rated_power_w", 100
        ):
            raise ValueError("Choose a valid CW power")
        if (
            r.protection.fault
            or r.mode not in (3, 7)
            or r.frequency is None
            or r.recovering
            or r.ptt_state
            or r.ptt_pending
            or r.tuning_requested
            or r.tuner_state == 2
        ):
            raise ValueError(
                "Connect in CW/CW-R, confirm RX and clear the TX warning first"
            )
        self.text, self.wpm, self.dial = text, wpm, r.frequency
        self.mode = r.mode
        self.parts = chunks(text, wpm)
        self.index = 0
        self.saw_tx = False
        self.started = now
        self.deadline = now + 180
        self.expected = {
            "speed": round((wpm - 6) * 255 / 42),
            "breakin": 1,
            "power": round(power / r.profile.get("rated_power_w", 100) * 255),
        }
        self.original = {}
        self.changed = False
        self.phase = "read"
        self.last_send = self.chunk_until = 0
        self.last_query = now - 1
        self.r.on_state("cw_text", text)
        self.publish("Preparing CW keyer")

    def query(self):
        r = self.r
        for command in (
            b"\x03",
            b"\x04",
            b"\x14\x0c",
            b"\x16\x47",
            b"\x14\x0a",
            b"\x1c\x00",
            *r.tx_controls.values(),
        ):
            r.schedule(command)

    def abort(self, now, reason="CW stopped"):
        if not self.active:
            return
        self.phase = "stop"
        self.r.pending = type(self.r.pending)(
            cmd
            for cmd in self.r.pending
            if not (
                (cmd.startswith(b"\x14\x0c") or cmd.startswith(b"\x14\x0a"))
                and len(cmd) > 2
                or cmd.startswith(b"\x16\x47")
                and len(cmd) > 2
            )
        )
        self.parts = []
        self.restore_after = max(now + 0.5, self.chunk_until + 1)
        self.last_abort = now - 1
        self.publish(reason)

    def restore(self):
        r = self.r
        if self.changed:
            for name, prefix in (
                ("speed", b"\x14\x0c"),
                ("breakin", b"\x16\x47"),
                ("power", b"\x14\x0a"),
            ):
                if name in self.original:
                    v = self.original[name]
                    r.schedule(
                        prefix
                        + (
                            bytes((v,))
                            if name == "breakin"
                            else bytes.fromhex(f"{v:04d}")
                        )
                    )
        self.changed = False
        r.protection.end()
        self.phase = "idle"
        self.publish(self.status)

    def tick(self, now):
        if not self.active:
            return
        r = self.r
        if self.phase != "stop" and (
            r.protection.fault
            or r.recovering
            or r.frequency != self.dial
            or r.mode != self.mode
            or r.tuning_requested
            or r.tuner_state == 2
            or now > self.deadline
        ):
            self.abort(now, r.protection.fault or "CW stopped: radio state changed")
        if self.phase == "stop":
            if now - self.last_abort >= 0.2:
                r.send(b"\x17\xff")
                if self.changed:
                    r.schedule(b"\x16\x47\x00", urgent=True)
                r.ptt(False)
                self.last_abort = now
            if (
                now >= self.restore_after
                and not r.ptt_state
                and not r.ptt_pending
                and r.ptt_at > self.last_send
            ):
                self.restore()
            return
        if now - self.last_query >= 0.75:
            self.query()
            self.last_query = now
        required = {
            "speed",
            "breakin",
            "power",
            "frequency",
            "mode",
            "ptt",
            *r.tx_controls,
        }
        if self.phase in ("read", "prepare"):
            if now - self.started > 8:
                self.abort(now, "CW setup not confirmed")
                return
            if not all(
                k in self.values and self.values[k][1] >= self.started for k in required
            ):
                return
            if (
                self.values["frequency"][0] != self.dial
                or self.values["mode"][0] != self.mode
                or self.values["ptt"][0] != 0
            ):
                return
            if any(self.values[k][0] != 0 for k in r.tx_controls):
                self.abort(now, "CW blocked: turn split/RIT/XIT off")
                return
            if self.phase == "read":
                self.original = {k: self.values[k][0] for k in self.expected}
                self.changed = True
                self.phase = "prepare"
                self.applied = now
                for name, prefix in (
                    ("speed", b"\x14\x0c"),
                    ("breakin", b"\x16\x47"),
                    ("power", b"\x14\x0a"),
                ):
                    v = self.expected[name]
                    r.schedule(
                        prefix
                        + (
                            bytes((v,))
                            if name == "breakin"
                            else bytes.fromhex(f"{v:04d}")
                        )
                    )
                    r.schedule(prefix)
                return
            if not all(
                self.values[k][0] == v and self.values[k][1] > self.applied
                for k, v in self.expected.items()
            ):
                return
            if r.ptt_state or r.ptt_pending:
                return
            self.phase = "send"
            r.protection.begin(tuning=True, now=now)
        if self.phase == "send" and r.ptt_state:
            self.saw_tx = True
        if self.phase == "send" and (
            any(self.values[k][0] != 0 for k in r.tx_controls)
            or any(self.values[k][0] != v for k, v in self.expected.items())
        ):
            self.abort(now, "CW stopped: keyer settings changed")
            return
        if self.phase == "send":
            # Refill before the radio's buffer empties so chunk boundaries add no
            # extra letter/word gaps. Pending keying remains below three seconds.
            if self.index < len(self.parts) and now >= self.chunk_until - 0.2:
                part = self.parts[self.index]
                r.send(b"\x17" + part.encode("ascii"))
                self.index += 1
                self.last_send = now
                self.chunk_until = max(now, self.chunk_until) + seconds(part, self.wpm)
                self.publish(f"Sending CW · {self.index}/{len(self.parts)}")
            elif (
                self.index == len(self.parts)
                and now >= self.chunk_until + 0.3
                and not r.ptt_state
                and not r.ptt_pending
                and r.ptt_at > self.last_send
            ):
                self.status = (
                    "CW text complete"
                    if self.saw_tx
                    else "CW text finished · RF not observed"
                )
                self.restore()
