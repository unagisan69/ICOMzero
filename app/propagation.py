"""Bounded reception map data. No radio commands and no spot uploads."""

from collections import OrderedDict
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import threading
import time
import uuid

from bandplan import band_at
from runtime import config_directory
from urllib.request import Request, urlopen
from urllib.parse import urlencode
import xml.etree.ElementTree as ET

CALL = re.compile(r"[A-Z0-9]+(?:/[A-Z0-9]+)*")
GRID = re.compile(r"[A-R]{2}(?:[0-9]{2}(?:[A-X]{2}(?:[0-9]{2})?)?)?")
MAX_SPOTS = 3000
MAX_AGE = 86400
AGES = (15, 30, 60, 360, 1440)
SOURCES = ("Heard me", "I heard", "QSOs")
CREDIT = "PSK Reporter: Philip Gladstone · Live MQTT: Tom Fanning M0LTE"


def locator(value):
    """Center of a 2/4/6/8-character Maidenhead square, in degrees."""
    value = str(value).upper()
    if not GRID.fullmatch(value):
        return None
    lon, lat, dx, dy = (
        (ord(value[0]) - 65) * 20 - 180,
        (ord(value[1]) - 65) * 10 - 90,
        20,
        10,
    )
    if len(value) >= 4:
        dx, dy = 2, 1
        lon += int(value[2]) * dx
        lat += int(value[3]) * dy
    if len(value) >= 6:
        dx, dy = 2 / 24, 1 / 24
        lon += (ord(value[4]) - 65) * dx
        lat += (ord(value[5]) - 65) * dy
    if len(value) == 8:
        dx, dy = dx / 10, dy / 10
        lon += int(value[6]) * dx
        lat += int(value[7]) * dy
    return lat + dy / 2, lon + dx / 2


def distance(a, b):
    if a is None or b is None:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    q = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return round(12742 * math.asin(math.sqrt(min(1, max(0, q)))))


def callsign(value):
    value = str(value).strip().upper()
    return value if 3 <= len(value) <= 20 and CALL.fullmatch(value) else ""


def topics(call):
    call = callsign(call)
    if not call:
        return ()
    call = call.replace("/", ".")
    return (f"pskr/filter/v2/+/+/{call}/#", f"pskr/filter/v2/+/+/+/{call}/#")


@dataclass(frozen=True)
class Spot:
    sender: str
    receiver: str
    sender_grid: str
    receiver_grid: str
    frequency: int
    mode: str
    snr: int | None
    stamp: float
    key: str
    source: str = "PSK Reporter"

    @property
    def band(self):
        found = band_at(self.frequency)
        return found[0] if found else "Other"

    def remote(self, own):
        return (
            (self.receiver, self.receiver_grid)
            if self.sender == own
            else (self.sender, self.sender_grid)
        )

    def km(self, own, home):
        return distance(locator(home), locator(self.remote(own)[1]))


def parse_spot(payload, own, now=None):
    now = time.time() if now is None else now
    if len(payload) > 4096:
        return None
    try:
        data = json.loads(payload)
        if not isinstance(data, dict):
            return None
        sender, receiver = callsign(data.get("sc", "")), callsign(data.get("rc", ""))
        if not sender or not receiver or own not in (sender, receiver):
            return None
        stamp = float(data.get("t_tx", data.get("t")))
        frequency = int(data["f"])
        snr = int(data["rp"]) if data.get("rp") is not None else None
        mode = str(data["md"]).upper()
        if not (now - MAX_AGE <= stamp <= now + 300 and 0 < frequency < 10**12):
            return None
        if snr is not None and not -100 <= snr <= 100:
            return None
        if not re.fullmatch(r"[A-Z0-9-]{2,12}", mode):
            return None
        grids = [str(data.get(k, "")).upper() for k in ("sl", "rl")]
        grids = [g if locator(g) else "" for g in grids]
        # Canonical fields also deduplicate overlapping sender/receiver topics.
        key = f"{sender}|{receiver}|{stamp}|{frequency}|{mode}"
        return Spot(sender, receiver, *grids, frequency, mode, snr, stamp, key)
    except (TypeError, ValueError, KeyError, OverflowError):
        return None


def parse_history(payload, own, now=None):
    if (
        len(payload) > 4 * 1024 * 1024
        or b"<!DOCTYPE" in payload.upper()
        or b"<!ENTITY" in payload.upper()
    ):
        raise ValueError("Invalid history response")
    root = ET.fromstring(payload)
    if root.tag != "receptionReports":
        raise ValueError("Invalid history response")
    rows = []
    for item in root.findall("receptionReport")[:MAX_SPOTS]:
        a = item.attrib
        spot = parse_spot(
            json.dumps(
                dict(
                    sc=a.get("senderCallsign"),
                    rc=a.get("receiverCallsign"),
                    sl=a.get("senderLocator", ""),
                    rl=a.get("receiverLocator", ""),
                    f=a.get("frequency"),
                    md=a.get("mode"),
                    rp=a.get("sNR"),
                    t=a.get("flowStartSeconds"),
                )
            ),
            own,
            now,
        )
        if spot is not None:
            rows.append(spot)
    return rows


def fetch_history(call):
    query = urlencode(
        dict(
            callsign=call,
            flowStartSeconds=-MAX_AGE,
            rptlimit=MAX_SPOTS,
            rronly=1,
            noactive=1,
        )
    )
    request = Request(
        "https://retrieve.pskreporter.info/query?" + query,
        headers={"User-Agent": "ICOMzero-map"},
    )
    with urlopen(request, timeout=10) as response:
        if not response.url.startswith("https://"):
            raise ValueError("Insecure history response")
        payload = response.read(4 * 1024 * 1024 + 1)
    return parse_history(payload, call)


class Reports:
    def __init__(self, cache=None, client_factory=None, history_fetcher=None):
        self.lock = threading.RLock()
        self.save_lock = threading.Lock()
        self.history_changed = threading.Event()
        self.history_worker = None
        self.history_fetcher = history_fetcher or fetch_history
        self.last_history = {}
        self.history_status = ""
        self.spots = OrderedDict()
        self.revision = 0
        self.status = "Open Map to connect"
        self.identity = ("", "")
        self.stop = threading.Event()
        self.changed = threading.Event()
        self.worker = None
        self.client_factory = client_factory
        self.cache = Path(cache) if cache else config_directory() / "map-spots.json"
        self.decode_key = None
        self.grids = OrderedDict()
        self._load()

    @property
    def status(self):
        return self._status + (
            " · " + self.history_status if self.history_status else ""
        )

    @status.setter
    def status(self, value):
        self._status = value

    def configure(self, call, grid):
        identity = (callsign(call), str(grid).upper())
        with self.lock:
            if identity != self.identity:
                self.identity = identity
                self.decode_key = None
                self.grids.clear()
                self.changed.set()
                self.history_changed.set()
                self.revision += 1
            if self.worker is None and identity[0] and not self.stop.is_set():
                self.worker = threading.Thread(
                    target=self._run, daemon=True, name="icomzero-map"
                )
                self.worker.start()
            if self.history_worker is None and identity[0] and not self.stop.is_set():
                self.history_worker = threading.Thread(
                    target=self._history_run, daemon=True, name="icomzero-map-history"
                )
                self.history_worker.start()
            if not identity[0]:
                self.status = "Set your callsign in Settings"

    def add(self, spot):
        if spot is None:
            return
        with self.lock:
            if spot.key in self.spots:
                return
            self.spots[spot.key] = spot
            while len(self.spots) > MAX_SPOTS:
                self.spots.popitem(last=False)
            self.revision += 1

    def add_decodes(self, messages, dial, mode):
        from ft8qso import call_fields

        if not messages or not dial or not self.identity[0]:
            return
        fingerprint = (dial, mode, len(messages), messages[0].key, messages[-1].key)
        if fingerprint == self.decode_key:
            return
        self.decode_key = fingerprint
        own, home = self.identity
        for m in messages:
            if m.local_tx:
                continue
            call, grid = call_fields(m)
            call = callsign(call)
            if not call or call == own:
                continue
            if locator(grid):
                self.grids[call] = grid.upper()
                while len(self.grids) > MAX_SPOTS:
                    self.grids.popitem(last=False)
            grid = self.grids.get(call, "")
            from digital import protocol

            stamp = float(m.slot) * protocol(mode).period
            key = f"local|{own}|{mode}|{m.key}"
            self.add(
                Spot(
                    call,
                    own,
                    grid,
                    home,
                    int(dial + m.hz),
                    mode,
                    m.snr,
                    stamp,
                    key,
                    "Local decode",
                )
            )

    def snapshot(self, source="Heard me", band="All", mode="All", minutes=30, now=None):
        now = time.time() if now is None else now
        own = self.identity[0]
        with self.lock:
            values = tuple(self.spots.values())
        latest = {}
        for s in values:
            if not now - minutes * 60 <= s.stamp <= now + 300:
                continue
            belongs = s.sender == own if source == "Heard me" else s.receiver == own
            if not belongs:
                continue
            if (band != "All" and band != s.band) or (mode != "All" and mode != s.mode):
                continue
            key = (s.remote(own)[0], s.band, s.mode)
            if key not in latest or s.stamp > latest[key].stamp:
                latest[key] = s
        return sorted(latest.values(), key=lambda s: s.stamp, reverse=True)[:500]

    def _load(self):
        try:
            if self.cache.stat().st_size > 2_000_000:
                return
            now = time.time()
            cached = json.loads(self.cache.read_text())
            if isinstance(cached, dict):
                self.last_history = {
                    k: float(v)
                    for k, v in cached.get("history_attempts", {}).items()
                    if callsign(k) and now - 300 <= float(v) <= now
                }
                cached = cached.get("spots", [])
            for item in cached[:MAX_SPOTS]:
                spot = Spot(**item)
                if now - MAX_AGE <= spot.stamp <= now + 300:
                    self.add(spot)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return

    def _save(self):
        with self.save_lock:
            self._write_cache()

    def _write_cache(self):
        try:
            with self.lock:
                values = [
                    vars(s)
                    for s in self.spots.values()
                    if time.time() - s.stamp <= MAX_AGE
                ]
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(
                    dict(spots=values, history_attempts=self.last_history),
                    f,
                    separators=(",", ":"),
                )
            os.replace(tmp, self.cache)
        except OSError:
            pass

    def _history_run(self):
        while not self.stop.is_set():
            self.history_changed.clear()
            call = self.identity[0]
            now = time.time()
            due = self.last_history.get(call, 0) + 300 - now
            if not call or due > 0:
                self.history_changed.wait(min(300, max(1, due)) if call else 2)
                continue
            # Persist attempts too: restarts/errors must not hammer the API.
            self.last_history = {
                k: v for k, v in self.last_history.items() if now - v < 300
            }
            self.last_history[call] = now
            self._save()
            self.history_status = "Loading recent reports…"
            try:
                rows = self.history_fetcher(call)
                if self.stop.is_set():
                    break
                if call == self.identity[0]:
                    for spot in rows:
                        self.add(spot)
                    self.history_status = f"History: {len(rows)} reports loaded"
                    self._save()
            except Exception as error:
                self.history_status = (
                    "History unavailable (" + type(error).__name__ + "); retry in 5m"
                )
            self.history_changed.wait(300)

    def _run(self):
        delay, saved = 5, time.monotonic()
        while not self.stop.is_set():
            identity = self.identity
            self.changed.clear()
            client = None
            try:
                if not identity[0]:
                    self.changed.wait(2)
                    continue
                import paho.mqtt.client as mqtt

                self.status = "Connecting to live reports…"
                factory = self.client_factory or mqtt.Client
                client_id = (
                    "ICOMzero-"
                    + identity[0].replace("/", ".")
                    + "-"
                    + uuid.uuid4().hex[:8]
                )
                # Debian 12 ships Paho 1.x; newer desktops/Mac use 2.x.
                api = getattr(mqtt, "CallbackAPIVersion", None)
                client = (
                    factory(api.VERSION2, client_id=client_id)
                    if api is not None
                    else factory(client_id=client_id)
                )
                client.connect_timeout = 8
                client.tls_set()

                def connected(c, _userdata, _flags, reason, _properties=None):
                    nonlocal delay
                    if reason == 0:
                        delay = 5
                        c.subscribe([(topic, 0) for topic in topics(identity[0])])
                        self.status = "Live · reports arrive after receivers upload"
                    else:
                        self.status = "Live service refused connection"

                def message(_client, _userdata, msg):
                    self.add(parse_spot(msg.payload, identity[0]))

                client.on_connect, client.on_message = connected, message
                client.connect("mqtt.pskreporter.info", 1884, keepalive=60)
                while not self.stop.is_set() and identity == self.identity:
                    if client.loop(timeout=0.2) != mqtt.MQTT_ERR_SUCCESS:
                        raise OSError("Feed disconnected")
                    if time.monotonic() - saved > 60:
                        self._save()
                        saved = time.monotonic()
            except ImportError:
                self.status = "Install python3-paho-mqtt for live reports"
                self.changed.wait(120)
            except Exception:
                self.status = "Feed offline · cached/local reports available"
                self.changed.wait(delay)
                delay = min(120, delay * 2)
            finally:
                if client is not None:
                    try:
                        client.disconnect()
                    except Exception:
                        pass
        self._save()

    def close(self):
        self.stop.set()
        self.changed.set()
        self.history_changed.set()
        if self.history_worker:
            self.history_worker.join(timeout=0.5)
        if self.worker:
            self.worker.join(timeout=2)
        else:
            self._save()


class MapState:
    def __init__(self, reports, call="", grid="", mode="All"):
        self.reports = reports
        self.call, self.grid = callsign(call), str(grid).upper()
        self.source, self.band, self.mode, self.minutes = SOURCES[0], "All", mode, 30
        self.selected = None
        self.qso_rows = ()
        self.qso_at = -10
        self.qso_worker = None
        self.qso_status = "Recent 100 onboard contacts"

    def refresh_qsos(self, book):
        if (
            book is None
            or time.monotonic() - self.qso_at < 5
            or (self.qso_worker and self.qso_worker.is_alive())
        ):
            return
        self.qso_at = time.monotonic()
        self.qso_status = "Reading recent contacts…"

        def read():
            try:
                self.qso_rows = tuple(book.page(0, 100)[0])
                self.qso_status = "Recent 100 onboard contacts"
            except Exception:
                self.qso_status = "Log temporarily unavailable · retrying"

        self.qso_worker = threading.Thread(
            target=read, daemon=True, name="icomzero-map-log"
        )
        self.qso_worker.start()

    def rows(self, book=None):
        if self.source != "QSOs":
            return self.reports.snapshot(
                self.source, self.band, self.mode, self.minutes
            )
        self.refresh_qsos(book)
        rows = []
        for q in self.qso_rows:
            if q.get("own_call") != self.call:
                continue
            s = Spot(
                self.call,
                q["call"],
                q.get("own_grid") or self.grid,
                q.get("grid", ""),
                int(q.get("dial") or 0),
                q.get("mode", ""),
                None,
                float(q["end"]),
                "qso|" + str(q["id"]),
                "Logged QSO",
            )
            if (
                s.stamp >= time.time() - self.minutes * 60
                and (self.band == "All" or s.band == self.band)
                and (self.mode == "All" or s.mode == self.mode)
            ):
                rows.append(s)
        return rows

    def move(self, delta, rows):
        if not rows:
            self.selected = None
            return
        keys = [s.key for s in rows]
        index = keys.index(self.selected) if self.selected in keys else -1
        self.selected = keys[max(0, min(len(keys) - 1, index + delta))]
