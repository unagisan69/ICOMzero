import json
import math
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from ft8 import Message
from map_view import draw_map, route, compact_key
from propagation import (
    MapState,
    Reports,
    Spot,
    distance,
    locator,
    parse_spot,
    topics,
    parse_history,
)


class ReceptionMap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.reports = Reports(
            cache=Path(self.tmp.name) / "spots.json", history_fetcher=lambda _: []
        )
        self.reports.identity = ("K1ABC", "FN42AB")
        self.now = time.time()

    def payload(self, **extra):
        return json.dumps(
            dict(
                sc="K1ABC",
                rc="W1AW",
                sl="FN42AB",
                rl="FN31",
                f=14075000,
                md="FT8",
                rp=-12,
                t=self.now,
                sq=123,
                **extra,
            )
        )

    def test_validated_own_call_feed_and_portable_topics(self):
        p = parse_spot(self.payload(), "K1ABC", self.now)
        self.assertEqual((p.band, p.mode, p.snr), ("20m", "FT8", -12))
        self.assertIsNone(parse_spot(self.payload(), "K2ZZZ", self.now))
        for field, value in (
            ("t", float("nan")),
            ("t", self.now - 90000),
            ("f", -1),
            ("rc", "W1AW/#"),
            ("rp", 120),
        ):
            data = json.loads(self.payload())
            data[field] = value
            self.assertIsNone(parse_spot(json.dumps(data), "K1ABC", self.now))
        self.assertEqual(topics("EA/K1ABC/P")[0], "pskr/filter/v2/+/+/EA.K1ABC.P/#")
        self.assertEqual(topics("K1ABC/#"), ())

    def test_history_xml_loads_own_call_both_directions_and_deduplicates_live(self):
        xml = f'<receptionReports><receptionReport senderCallsign="K1ABC" receiverCallsign="W1AW" senderLocator="FN42AB" receiverLocator="FN31" frequency="14075000" mode="FT8" sNR="-12" flowStartSeconds="{self.now}"/><receptionReport senderCallsign="W2ZZ" receiverCallsign="K1ABC" senderLocator="EM85" receiverLocator="FN42" frequency="7074000" mode="FT8" flowStartSeconds="{self.now}"/></receptionReports>'.encode()
        rows = parse_history(xml, "K1ABC", self.now)
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.reports.add(row)
        self.reports.add(parse_spot(self.payload(), "K1ABC", self.now))
        self.assertEqual(len(self.reports.spots), 2)
        self.assertEqual(len(self.reports.snapshot(source="I heard")), 1)
        self.assertEqual(
            len(draw_map(304, 104, MapState(self.reports, "K1ABC", "FN42"), rows)[1]), 2
        )
        for invalid in (
            b"<!DOCTYPE x><receptionReports/>",
            b"<error/>",
            b"x" * (4 * 1024 * 1024 + 1),
        ):
            with self.assertRaises(ValueError):
                parse_history(invalid, "K1ABC")

    def test_history_load_is_background_and_attempt_limit_survives_restart(self):
        entered, release = threading.Event(), threading.Event()

        def history(call):
            entered.set()
            release.wait(2)
            return [parse_spot(self.payload(), call, self.now)]

        r = self.reports
        r.history_fetcher = history
        with patch.object(r, "_run", return_value=None):
            started = time.monotonic()
            r.configure("K1ABC", "FN42AB")
            self.assertLess(time.monotonic() - started, 0.1)
            self.assertTrue(entered.wait(1))
            release.set()
            deadline = time.monotonic() + 1
            while not r.spots and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(len(r.snapshot()), 1)
        r.close()
        other = Reports(cache=r.cache, history_fetcher=Mock())
        self.assertIn("K1ABC", other.last_history)
        with patch.object(other, "_run", return_value=None):
            other.configure("K1ABC", "FN42AB")
            time.sleep(0.03)
            other.history_fetcher.assert_not_called()
        other.close()

    def test_dedup_direction_band_mode_and_expiry(self):
        p = parse_spot(self.payload(), "K1ABC", self.now)
        self.reports.add(p)
        self.reports.add(p)
        self.assertEqual(len(self.reports.spots), 1)
        self.assertEqual(self.reports.snapshot(now=self.now), [p])
        self.assertEqual(self.reports.snapshot(source="I heard", now=self.now), [])
        self.assertEqual(self.reports.snapshot(band="40m", now=self.now), [])
        self.assertEqual(self.reports.snapshot(mode="FT4", now=self.now), [])
        self.assertEqual(self.reports.snapshot(now=self.now + 1900), [])

    def test_local_ft4_reports_use_slot_period_and_never_include_own_tx(self):
        slot = int(self.now / 7.5)
        messages = [
            Message(slot, 1300, "CQ W1AW FN31", -10),
            Message(slot + 1, 1300, "W1AW K1ABC -10", 0, True),
        ]
        self.reports.add_decodes(messages, 7075000, "FT4")
        self.reports.add_decodes(messages, 7075000, "FT4")
        rows = self.reports.snapshot("I heard", mode="FT4", now=self.now + 10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].stamp, slot * 7.5)
        self.assertEqual(rows[0].sender_grid, "FN31")
        self.assertEqual(rows[0].frequency, 7076300)
        self.assertEqual(rows[0].source, "Local decode")

    def test_bounded_private_cache_and_offline_reload(self):
        with patch("propagation.MAX_SPOTS", 3):
            for i in range(5):
                data = json.loads(self.payload())
                data["rc"] = f"W{i}AW"
                self.reports.add(parse_spot(json.dumps(data), "K1ABC", self.now))
        self.assertEqual(len(self.reports.spots), 3)
        self.reports.close()
        self.assertEqual(self.reports.cache.stat().st_mode & 0o777, 0o600)
        other = Reports(cache=self.reports.cache)
        self.assertEqual(len(other.spots), 3)

    def test_grid_centers_distance_and_dateline_paths(self):
        self.assertAlmostEqual(locator("EM85RN")[0], 35.5625)
        self.assertAlmostEqual(locator("EM85RN")[1], -82.5416667)
        for grid in ("", "ZZ99", "FN421", "FN42YY", "FN42ABXX"):
            self.assertIsNone(locator(grid))
        self.assertEqual(distance(locator("FN42AB"), locator("FN42AB")), 0)
        self.assertGreater(distance(locator("FN42"), locator("QM05")), 9000)
        segments = route((40, 170), (40, -170), 600, 300)
        self.assertGreaterEqual(len(segments), 2)
        for points in segments:
            self.assertTrue(
                all(abs(a[0] - b[0]) < 300 for a, b in zip(points, points[1:]))
            )

    def test_map_geometry_and_keyboard_filters_do_not_touch_radio(self):
        state = MapState(self.reports, "K1ABC", "FN42AB")
        s = parse_spot(self.payload(), "K1ABC", self.now)
        state.selected = s.key
        image, markers = draw_map(304, 104, state, [s])
        self.assertEqual(image.size, (304, 104))
        self.assertEqual(len(markers), 1)
        compact_key(state, 47, [s])
        self.assertEqual(state.source, "I heard")
        compact_key(state, 48, [s])
        self.assertEqual(state.band, "160m")
        compact_key(state, 45, [s])
        self.assertEqual(state.selected, s.key)
        self.assertIsNone(self.reports.worker)

    def test_worker_uses_tls_and_only_callsign_filtered_subscriptions(self):
        emitted = threading.Event()
        reports = self.reports
        client = Mock()

        def connect(host, port, keepalive):
            self.assertEqual(
                (host, port, keepalive), ("mqtt.pskreporter.info", 1884, 60)
            )
            client.on_connect(client, None, None, 0, None)

        def loop(timeout):
            client.on_message(
                client,
                None,
                type("Message", (), {"payload": self.payload().encode()})(),
            )
            reports.stop.set()
            emitted.set()
            return 0

        client.connect.side_effect = connect
        client.loop.side_effect = loop
        reports.client_factory = lambda *_args, **_kwargs: client
        reports.configure("K1ABC", "FN42AB")
        self.assertTrue(emitted.wait(2))
        reports.close()
        client.tls_set.assert_called_once_with()
        client.subscribe.assert_called_once_with(
            [(topic, 0) for topic in topics("K1ABC")]
        )
        client.disconnect.assert_called_once_with()
        self.assertEqual(len(reports.spots), 1)

    def test_debian_paho_v1_callbacks_remain_supported(self):
        from types import SimpleNamespace
        import sys

        emitted = threading.Event()
        client = Mock()
        reports = self.reports

        def connect(*args, **kwargs):
            client.on_connect(
                client, None, {}, 0
            )  # Paho 1.x has no properties argument

        def loop(**kwargs):
            client.on_message(
                client, None, SimpleNamespace(payload=self.payload().encode())
            )
            reports.stop.set()
            emitted.set()
            return 0

        client.connect.side_effect = connect
        client.loop.side_effect = loop
        factory = Mock(return_value=client)
        legacy = SimpleNamespace(Client=factory, MQTT_ERR_SUCCESS=0)
        import paho.mqtt

        with patch.dict(sys.modules, {"paho.mqtt.client": legacy}), patch.object(
            paho.mqtt, "client", legacy, create=True
        ):
            reports.configure("K1ABC", "FN42AB")
            self.assertTrue(emitted.wait(2))
            reports.close()
        self.assertEqual(factory.call_args.args, ())
        self.assertIn("client_id", factory.call_args.kwargs)
        self.assertEqual(len(reports.spots), 1)

    def test_slow_log_read_cannot_block_map_or_digital_ui(self):
        state = MapState(self.reports, "K1ABC", "FN42AB")
        state.source = "QSOs"
        entered, release = threading.Event(), threading.Event()

        def read(*args):
            entered.set()
            release.wait(2)
            return (
                [
                    dict(
                        own_call="K1ABC",
                        call="W1AW",
                        grid="FN31",
                        dial=14074000,
                        mode="FT8",
                        end=self.now,
                        id="fixture",
                    )
                ],
                1,
            )

        book = Mock()
        book.page.side_effect = read
        started = time.monotonic()
        self.assertEqual(state.rows(book), [])
        self.assertLess(time.monotonic() - started, 0.2)
        self.assertTrue(entered.wait(1))
        state.rows(book)
        book.page.assert_called_once_with(0, 100)
        release.set()
        state.qso_worker.join(1)
        self.assertEqual(state.rows(book)[0].receiver, "W1AW")
