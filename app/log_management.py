"""Local contact editing/import. Remote logs require explicit reconciliation."""

import json
from collections import defaultdict
from pathlib import Path

from contacts import imported_contact, manual_contact


class LogManagement:
    def get(self, qso_id):
        with self.db() as db:
            row = db.execute(
                "SELECT payload FROM qsos WHERE id=?", (qso_id,)
            ).fetchone()
        if not row:
            raise ValueError("Contact no longer exists")
        return json.loads(row[0])

    def edit(self, qso_id, form):
        from ft8log import adif

        with self.mutation_lock:
            prior = self.get(qso_id)
            qso = manual_contact(
                form, {"callsign": prior["own_call"], "grid": prior["own_grid"]}
            )
            # Keep identity and log number stable; do not rewrite remote contacts.
            qso.update(
                id=qso_id,
                source="edited",
                end=qso["start"] + max(0, prior["end"] - prior["start"]),
            )
            with self.db() as db:
                duplicate = db.execute(
                    "SELECT id FROM qsos WHERE id<>? AND json_extract(payload,'$.call')=? "
                    "AND json_extract(payload,'$.own_call')=? AND json_extract(payload,'$.start')=? "
                    "AND json_extract(payload,'$.dial')=? AND json_extract(payload,'$.mode')=?",
                    (
                        qso_id,
                        qso["call"],
                        qso["own_call"],
                        qso["start"],
                        qso["dial"],
                        qso["mode"],
                    ),
                ).fetchone()
                if duplicate:
                    raise ValueError("Another contact already has these details")
                db.execute(
                    "UPDATE qsos SET payload=?,adif=? WHERE id=?",
                    (json.dumps(qso), adif(qso), qso_id),
                )
                db.execute(
                    "UPDATE deliveries SET state='review',error='Edited locally' WHERE id=? AND state='pending'",
                    (qso_id,),
                )
            self.rebuild_local_history()
            self.status = "Contact updated locally; remote copies unchanged"
            return qso

    def delete(self, qso_id):
        with self.mutation_lock:
            self.get(qso_id)
            with self.db() as db:
                for table, column in (
                    ("deliveries", "id"),
                    ("delivery_accounts", "id"),
                    ("contact_sync_presence", "id"),
                    ("log_numbers", "qso_id"),
                    ("qsos", "id"),
                ):
                    db.execute(f"DELETE FROM {table} WHERE {column}=?", (qso_id,))
            self.rebuild_local_history()
            self.status = "Contact deleted locally; remote copies unchanged"

    def rebuild_local_history(self):
        history = self.worked_history
        with history.lock:
            with self.db() as db:
                rows = [
                    json.loads(row[0]) for row in db.execute("SELECT payload FROM qsos")
                ]
            with history.db() as db:
                db.execute("DELETE FROM worked WHERE account LIKE 'local:%'")
            for key in list(history.cache):
                if key[0].startswith("local:"):
                    del history.cache[key]
            history.revision += 1
            groups = defaultdict(list)
            for qso in rows:
                groups["local:" + qso["own_call"].upper()].append(
                    {
                        "CALL": qso["call"],
                        "_timestamp": qso.get("end") or qso.get("start"),
                        "BAND": qso["band"],
                        "MODE": qso.get("mode", "FT8"),
                    }
                )
            for account, records in groups.items():
                history.apply(account, records)

    def import_adif(self, path, settings=None):
        """Validate the whole file before one transaction. Imports never auto-upload."""
        from ft8history import adif_records
        from ft8log import adif, load_settings

        settings = settings or load_settings()
        with Path(path).open("rb") as stream:
            raw = stream.read(16 * 1024 * 1024 + 1)
        if len(raw) > 16 * 1024 * 1024:
            raise ValueError("ADIF import is limited to 16 MiB")
        text = raw.decode("utf-8-sig")
        contacts, skipped = [], 0
        for fields in adif_records(text, fields=None):
            if len(contacts) + skipped >= 50000:
                raise ValueError("ADIF import is limited to 50,000 contacts")
            try:
                contacts.append(imported_contact(fields, settings))
            except (ValueError, KeyError, TypeError):
                skipped += 1
        if not contacts and not skipped:
            raise ValueError("No ADIF contacts found")
        added = duplicates = 0
        with self.mutation_lock:
            with self.db() as db:
                for qso in contacts:
                    if self.contact_sync.match(db, qso):
                        duplicates += 1
                        continue
                    db.execute(
                        "INSERT INTO qsos VALUES (?,?,?)",
                        (qso["id"], json.dumps(qso), adif(qso)),
                    )
                    added += 1
            self.rebuild_local_history()
        self.status = f"Imported {added}; duplicates {duplicates}; skipped {skipped}"
        return added, duplicates, skipped
