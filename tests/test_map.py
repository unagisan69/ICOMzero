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
from propagation import MapState, Reports, Spot, distance, locator, parse_spot, topics


class ReceptionMap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.reports = Reports(cache=Path(self.tmp.name) / "spots.json")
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
