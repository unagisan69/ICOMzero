import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from diagnostics import report
from ft8 import Message, decode
from ft8log import Logbook, adif, DEFAULTS
from ft8qso import Sequencer, waveform
from contacts import manual_contact
import test_logbook as log_fixtures
from test_logbook import FORM, SETTINGS, record, remote
import test_ft8_setup as civ_fixtures


class AuditContacts(unittest.TestCase):
    def test_rr73_failure_never_logs_on_either_protocol(self):
        for mode in ("FT8", "FT4"):
            saved = []
            seq = Sequencer({**SETTINGS, "digital_mode": mode}, saved.append)
            with patch("time.time", return_value=100 * seq.protocol.period + 0.2):
                seq.reply(Message(100, 1500, "K1ABC W1AW R-12", -10), 7074000)
                pending = seq.next(101 * seq.protocol.period + 0.05)
                self.assertIsNotNone(pending)
                self.assertTrue(pending[2].endswith(" RR73"))
                seq.transmitted(pending, False)
            self.assertEqual(saved, [])

    def test_rr73_success_without_incoming_73_logs_once_on_both_protocols(self):
        for mode in ("FT8", "FT4"):
            saved = []
            seq = Sequencer({**SETTINGS, "digital_mode": mode}, saved.append)
            history = [Message(99, 1500, "W1AW K1ABC -10", 0, True)]
            with patch("time.time", return_value=100 * seq.protocol.period + 0.2):
                seq.reply(Message(100, 1500, "K1ABC W1AW R-12", -10), 7074000, history)
                pending = seq.next(101 * seq.protocol.period + 0.05)
                seq.transmitted(pending, True)
                seq.transmitted(pending, True)
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0]["received"], -12)


class AuditModes(unittest.TestCase):
    def test_all_offered_icom_modes_reach_wire_without_keying(self):
        fixture = civ_fixtures.DigitalSetup()
        for mode in (0, 1, 2, 3, 4, 5, 7, 8):
            fixture.setUp()
            fixture.civ.tx_enabled = False
            fixture.commands.append(("mode", mode))
            for i in range(20):
                fixture.civ.tick(1 + i * 0.04)
            self.assertIn(
                bytes((6, mode, 2 if mode in (3, 7) else 1)), fixture.channel.sent
            )
            self.assertNotIn(b"\x1c\x00\x01", fixture.channel.sent)


class AuditLog(unittest.TestCase):
    setUp = log_fixtures.FullLogSync.setUp

    def test_edit_preserves_identity_and_numbers_and_rebuilds_worked_index(self):
        q = manual_contact(FORM, SETTINGS)
        self.book.add(q)
        number = self.book.page()[0][0]["number"]
        self.book.edit(q["id"], {**FORM, "call": "W2XYZ", "comment": "Café 東京"})
        edited = self.book.get(q["id"])
        self.assertEqual(edited["call"], "W2XYZ")
        self.assertEqual(edited["comment"], "Café 東京")
        self.assertEqual(self.book.page()[0][0]["number"], number)
        calls = self.book.worked_calls("40m", SETTINGS)
        self.assertIn("W2XYZ", calls)
        self.assertNotIn("W1AW", calls)
        self.book.delete(q["id"])
        self.assertEqual(self.book.page()[1], 0)
        self.assertNotIn("W2XYZ", self.book.worked_calls("40m", SETTINGS))
        for table in (
            "deliveries",
            "delivery_accounts",
            "contact_sync_presence",
            "log_numbers",
        ):
            with self.book.db() as db:
                self.assertEqual(
                    db.execute("SELECT count(*) FROM " + table).fetchone()[0], 0
                )

    def test_adi_is_ascii_adx_and_csv_preserve_unicode_even_for_old_records(self):
        q = manual_contact({**FORM, "comment": "Café 東京 <EOR>"}, SETTINGS)
        self.book.add(q)
        with self.book.db() as db:
            db.execute("UPDATE qsos SET adif=?", ("<COMMENT:7>old bad",))
        path, _ = self.book.export()
        value = path.read_bytes()
        value.decode("ascii")
        from ft8history import adif_records

        fields = list(adif_records(value.decode(), fields=None))[0]
        self.assertEqual(fields["COMMENT"], "Cafe ?? <EOR>")
        path, _ = self.book.export(format="adx")
        self.assertEqual(
            ElementTree.parse(path).findtext("./RECORDS/RECORD/COMMENT_INTL"),
            q["comment"],
        )

    def test_import_deduplicates_and_never_queues_uploads(self):
        path = Path(self.root.name) / "import.adi"
        path.write_text(record(remote()) + record(remote()) + record(remote("W2XYZ")))
        self.assertEqual(self.book.import_adif(path, SETTINGS), (2, 1, 0))
        self.assertEqual(self.book.import_adif(path, SETTINGS), (0, 3, 0))
        with self.book.db() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM deliveries").fetchone()[0], 0
            )
        path.write_text(record(remote("W3XYZ")) + "<CALL:999>truncated")
        with self.assertRaises(ValueError):
            self.book.import_adif(path, SETTINGS)
        self.assertEqual(self.book.page()[1], 2)

    def test_invalid_edit_preserves_contact(self):
        q = manual_contact(FORM, SETTINGS)
        self.book.add(q)
        with self.assertRaises(ValueError):
            self.book.edit(q["id"], {**FORM, "call": "bad!"})
        self.assertEqual(self.book.get(q["id"]), q)


class UploadResilience(unittest.TestCase):
    def test_main_database_lock_does_not_end_upload_worker(self):
        book = Logbook.__new__(Logbook)
        book.closed = Mock()
        book.closed.is_set.side_effect = [False, False, True]
        book.wake = Mock()
        book.wake.wait.return_value = True
        book.mutation_lock = threading.RLock()
        connection = Mock()
        connection.execute.return_value.fetchall.return_value = []
        attempts = []

        @contextmanager
        def db():
            attempts.append(1)
            if len(attempts) == 1:
                raise sqlite3.OperationalError("database is locked")
            yield connection

        book.db = db
        book.work()
        self.assertEqual(len(attempts), 2)
        self.assertEqual(book.status, "Local log busy; uploads will retry")

    def test_failure_to_record_upload_error_does_not_kill_worker(self):
        book = Logbook.__new__(Logbook)
        book.closed = Mock()
        book.closed.is_set.side_effect = [False, False, False, True]
        book.wake = Mock()
        book.wake.wait.return_value = True
        book.mutation_lock = threading.RLock()
        connection = Mock()
        connection.execute.return_value.fetchall.return_value = [
            ("id", "qrz", "record", None)
        ]
        connection.execute.return_value.fetchone.return_value = (
            json.dumps(manual_contact(FORM, SETTINGS)),
        )
        attempts = []

        @contextmanager
        def db():
            attempts.append(1)
            if len(attempts) == 3:
                raise sqlite3.OperationalError("locked while recording error")
            if len(attempts) > 3:
                connection.execute.return_value.fetchall.return_value = []
            yield connection

        book.db = db
        with patch("ft8log.load_settings", return_value=SETTINGS), patch(
            "ft8log.request", side_effect=OSError("secret url")
        ):
            book.work()
        self.assertEqual(len(attempts), 4)
        self.assertNotIn("secret", book.status)


class SafeDiagnostics(unittest.TestCase):
    def test_only_known_fields_are_shareable(self):
        rx = SimpleNamespace(
            frequency=14074000,
            radio_state={
                "ptt": False,
                "swr": 1.2,
                "alc": float("nan"),
                "password": "secret",
                "profile": {"model": "IC-705", "hostname": "private"},
                "tx_fault": "https://secret@private",
            },
        )
        data = report(rx)
        self.assertNotIn("secret", data)
        self.assertNotIn("private", data)
        self.assertNotIn("NaN", data)
        self.assertEqual(json.loads(data)["radio_model"], "IC-705")
