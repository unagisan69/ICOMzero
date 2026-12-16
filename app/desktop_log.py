"""Desktop log screen and contact dialogs; independent of radio lifetime."""

from datetime import datetime, timezone
import threading
import time

from contacts import MODES, manual_contact
from countries import country, short_country
from ft8log import load_settings, report_text
from ft8qso import finalize_contact
from desktop_theme import BG, PANEL, MUTED, RED


class DesktopLog:
    def build_log(self):
        tk, ttk = self.tk, self.ttk
        frame = self.frames["log"]
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(0, 10))
        self.button(
            bar, "+ New entry", self.manual_dialog, style="Accent.TButton"
        ).pack(side="left")
        self.button(bar, "Edit", self.edit_contact).pack(side="left", padx=4)
        self.button(bar, "Delete", self.delete_contact).pack(side="left", padx=4)
        self.button(bar, "Import…", self.import_log).pack(side="left", padx=4)
        self.button(bar, "Export…", self.export_log).pack(side="left", padx=4)
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(0, 10))
        self.search = tk.StringVar()
        search = ttk.Entry(bar, textvariable=self.search, width=24)
        search.pack(side="left", padx=(16, 5))
        self.label(bar, "Search callsign", style="Muted.TLabel").pack(side="left")
        self.search.trace_add("write", lambda *_: self.search_log())
        self.log_service = tk.StringVar(value="Wavelog")
        ttk.Combobox(
            bar,
            textvariable=self.log_service,
            values=("Wavelog", "QRZ"),
            state="readonly",
            width=10,
        ).pack(side="right")
        self.button(bar, "Sync log", self.sync_log).pack(side="right", padx=8)
        self.log_tree = self.table(
            frame,
            (
                "number",
                "date",
                "call",
                "country",
                "band",
                "mode",
                "freq",
                "sent",
                "received",
            ),
            (
                "#",
                "UTC date / time",
                "Callsign",
                "Country",
                "Band",
                "Mode",
                "MHz",
                "Sent",
                "Received",
            ),
            (50, 180, 125, 150, 60, 60, 90, 55, 85),
        )
        self.style.configure(
            "Log.Horizontal.TScrollbar",
            background="#304b58",
            troughcolor=PANEL,
            bordercolor=PANEL,
            lightcolor="#304b58",
            darkcolor="#304b58",
            arrowcolor=MUTED,
        )
        self.style.map(
            "Log.Horizontal.TScrollbar",
            background=[("active", "#42616b"), ("!active", "#304b58")],
            arrowcolor=[("!active", MUTED)],
        )
        horizontal = ttk.Scrollbar(
            frame,
            orient="horizontal",
            command=self.log_tree.xview,
            style="Log.Horizontal.TScrollbar",
        )
        self.log_tree.configure(xscrollcommand=horizontal.set)
        horizontal.pack(fill="x")
        self.log_tree.bind("<Return>", lambda _: self.show_contact())
        self.log_tree.bind("<Double-1>", lambda _: self.show_contact())
        bottom = ttk.Frame(frame)
        bottom.pack(fill="x", pady=(10, 0))
        self.button(bottom, "Previous", lambda: self.page_log(-1)).pack(side="left")
        self.button(bottom, "Next", lambda: self.page_log(1)).pack(side="left", padx=6)
        self.log_count = self.label(bottom, "0 contacts", style="Muted.TLabel")
        self.log_count.pack(side="left", padx=12)
        self.button(bottom, "Retry uploads", self.book.sync).pack(side="right")
        self.log_status = self.label(frame, "", style="Muted.TLabel")
        self.log_status.pack(fill="x", pady=(8, 0))
        self.refresh_log(force=True)

    def selected_contact(self):
        selected = self.log_tree.selection()
        if not selected:
            raise ValueError("Select a log entry first")
        return self.log_rows[selected[0]]

    def edit_contact(self):
        self.manual_dialog(editing=self.selected_contact())

    def delete_contact(self):
        qso = self.selected_contact()
        if not self.messagebox.askyesno(
            "Delete onboard contact",
            "Delete "
            + qso["call"]
            + " from the onboard log? Remote copies stay unchanged.",
            parent=self.root,
        ):
            return

        def work():
            try:
                self.book.delete(qso["id"])
                self.root.after(0, lambda: self.refresh_log(force=True))
            except Exception as exc:
                message = "Delete failed: " + type(exc).__name__
                self.root.after(0, lambda: self.notify(message))

        threading.Thread(target=work, daemon=True).start()

    def import_log(self):
        from tkinter import filedialog

        filename = filedialog.askopenfilename(
            parent=self.root,
            title="Import ADIF to onboard log",
            filetypes=(("ADIF log", "*.adi *.adif"),),
        )
        if not filename:
            return
        settings = load_settings()

        def work():
            try:
                added, duplicate, skipped = self.book.import_adif(filename, settings)
                message = f"Imported {added:,} · duplicates {duplicate:,} · skipped {skipped:,}"
            except Exception as exc:
                message = "Import failed: " + type(exc).__name__

            def done():
                self.notify(message)
                self.refresh_log(force=True)

            self.root.after(0, done)

        threading.Thread(target=work, daemon=True).start()

    def search_log(self):
        self.log_offset = 0
        self.last_log = 0

    def page_log(self, direction):
        self.log_offset = max(
            0,
            min(
                max(0, (self.log_total - 1) // 100 * 100),
                self.log_offset + direction * 100,
            ),
        )
        self.refresh_log(force=True)

    def refresh_log(self, force=False):
        now = time.monotonic()
        if not force and now - self.last_log < 1:
            return
        self.last_log = now
        rows, total = self.book.page(self.log_offset, 100, self.search.get())
        key = (rows, total, self.log_offset)
        if not force and key == getattr(self, "log_key", None):
            return
        self.log_key = key
        self.log_total = total
        selected = self.log_tree.selection()
        self.log_tree.delete(*self.log_tree.get_children())
        self.log_rows = {}
        for position, q in enumerate(rows, self.log_offset + 1):
            iid = q["id"]
            self.log_rows[iid] = q
            self.log_tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    position,
                    datetime.fromtimestamp(q["start"], timezone.utc).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                    q["call"],
                    short_country(country(q["call"])),
                    q["band"],
                    q.get("mode", "FT8"),
                    f"{q['dial']/1e6:g}" if q["dial"] else "—",
                    report_text(q.get("sent")),
                    report_text(q.get("received")),
                ),
            )
        if selected and selected[0] in self.log_rows:
            self.log_tree.selection_set(selected[0])
        self.log_count.configure(
            text=f"{total:,} contacts  ·  {self.log_offset+1 if total else 0}–{min(total,self.log_offset+100)}"
        )

    def export_log(self):
        from tkinter import filedialog

        filename = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export complete onboard log",
            initialfile="ICOMzero-log.adi",
            defaultextension=".adi",
            filetypes=(
                ("ADIF log", "*.adi"),
                ("Unicode ADX log", "*.adx"),
                ("CSV spreadsheet", "*.csv"),
            ),
        )
        if not filename:
            return

        def work():
            try:
                path, count = self.book.export(
                    filename,
                    (
                        "csv"
                        if filename.lower().endswith(".csv")
                        else "adx" if filename.lower().endswith(".adx") else "adif"
                    ),
                )
                self.root.after(
                    0,
                    lambda: self.notify(f"Exported {count:,} contacts to {path.name}"),
                )
            except Exception as error:
                message = "Log export failed: " + str(error)
                self.root.after(0, lambda: self.notify(message))

        threading.Thread(target=work, daemon=True).start()

    def sync_log(self):
        service = self.log_service.get().lower()
        self.book.sync_contacts(service, load_settings())
        self.notify(f"{service.title()} sync started; the radio session continues")

    def show_contact(self):
        selected = self.log_tree.selection()
        if not selected:
            return "break"
        q = self.log_rows[selected[0]]
        dialog = self.dialog(q["call"])
        data = [
            (
                "UTC",
                datetime.fromtimestamp(q["start"], timezone.utc).strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
            ),
            ("Station", q["own_call"]),
            ("Country", country(q["call"])),
            ("Band / mode", q["band"] + " / " + q.get("mode", "FT8")),
            ("Frequency", f"{q['dial']/1e6:g} MHz" if q["dial"] else "Not recorded"),
            ("Grid", q.get("grid", "")),
            (
                "Reports",
                f"Sent {report_text(q.get('sent'))} · Received {report_text(q.get('received'))}",
            ),
            (
                "Uploads",
                " · ".join(
                    f"{k}: {v}" for k, v in self.book.delivery_states(q["id"]).items()
                )
                or "Onboard only",
            ),
            ("Notes", q.get("comment", "")),
        ]
        body = self.ttk.Frame(dialog, padding=20)
        body.pack(fill="both", expand=True)
        for row, (label, value) in enumerate(data):
            self.label(body, label, style="Muted.TLabel").grid(
                row=row, column=0, sticky="nw", padx=(0, 24), pady=6
            )
            self.label(body, str(value), wraplength=440).grid(
                row=row, column=1, sticky="w", pady=6
            )
        self.button(body, "Close", dialog.destroy).grid(
            row=len(data), column=1, sticky="e", pady=(18, 0)
        )
        self.decorate(dialog)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        return "break"

    def manual_dialog(self, draft=None, editing=None):
        settings = load_settings()
        if not settings.get("callsign") and not editing:
            raise ValueError("Set your callsign in Settings first")
        draft = editing or draft
        now = (
            datetime.now(timezone.utc)
            if draft is None
            else datetime.fromtimestamp(draft["start"], timezone.utc)
        )
        initial = dict(
            call="",
            grid="",
            date=now.strftime("%Y-%m-%d"),
            time=now.strftime("%H:%M:%S"),
            frequency="7.074",
            mode=getattr(self.sessions, "digital_mode", "FT8"),
            sent="",
            received="",
            comment="",
        )
        if draft:
            initial.update(
                mode=draft.get("mode", "FT8"),
                call=draft["call"],
                grid=draft.get("grid", ""),
                frequency=f"{draft['dial']/1e6:g}",
                sent="" if draft["sent"] is None else str(draft["sent"]),
                received="" if draft["received"] is None else str(draft["received"]),
            )
        dialog = self.dialog(
            "Edit contact · onboard only"
            if editing
            else "Record QSO" if draft else "New log entry"
        )
        body = self.ttk.Frame(dialog, padding=20)
        body.pack(fill="both", expand=True)
        variables = {k: self.tk.StringVar(value=v) for k, v in initial.items()}
        fields = (
            ("Callsign", "call"),
            ("Grid (optional)", "grid"),
            ("UTC date", "date"),
            ("UTC time", "time"),
            ("Frequency MHz", "frequency"),
            ("Mode", "mode"),
            ("Sent report", "sent"),
            ("Received report", "received"),
            ("Notes", "comment"),
        )
        first = None
        for row, (label, key) in enumerate(fields):
            self.label(body, label).grid(
                row=row, column=0, sticky="w", padx=(0, 18), pady=5
            )
            if key == "mode":
                widget = self.ttk.Combobox(
                    body,
                    textvariable=variables[key],
                    values=MODES,
                    state="disabled" if draft and not editing else "readonly",
                    width=33,
                )
            else:
                widget = self.ttk.Entry(
                    body,
                    textvariable=variables[key],
                    width=36,
                    state=(
                        "readonly"
                        if draft
                        and not editing
                        and key in ("date", "time", "frequency")
                        else "normal"
                    ),
                )
            widget.grid(row=row, column=1, sticky="ew", pady=5)
            if first is None:
                first = widget
        error = self.label(body, "", foreground=RED, wraplength=450)
        error.grid(row=9, column=0, columnspan=2, sticky="w", pady=8)

        def commit(form):
            try:
                q = (
                    finalize_contact(
                        {
                            **draft,
                            **{
                                k: form[k]
                                for k in ("call", "grid", "sent", "received", "comment")
                            },
                        }
                    )
                    if draft and not editing
                    else manual_contact(
                        form,
                        (
                            {
                                "callsign": editing["own_call"],
                                "grid": editing["own_grid"],
                            }
                            if editing
                            else load_settings()
                        ),
                    )
                )
                if editing:
                    q = self.book.edit(editing["id"], form)
                    added = False
                else:
                    added = self.book.add(q)
                if added:
                    self.alerts.send(
                        "QSO logged",
                        "Contact with " + q["call"] + " saved to the onboard log",
                    )
                message = (
                    "Updated locally "
                    if editing
                    else "Saved " if added else "Already logged "
                ) + q["call"]

                def done():
                    self.notify(message)
                    dialog.destroy()
                    self.refresh_log(force=True)

                self.root.after(0, done)
            except Exception as exc:
                message = str(exc)
                self.root.after(0, lambda: error.configure(text=message))

        def save():
            form = {k: v.get() for k, v in variables.items()}
            threading.Thread(target=commit, args=(form,), daemon=True).start()

        actions = self.ttk.Frame(body)
        actions.grid(row=10, column=0, columnspan=2, sticky="e")
        self.button(actions, "Cancel", dialog.destroy).pack(side="left", padx=6)
        self.button(actions, "Save contact", save, style="Accent.TButton").pack(
            side="left"
        )
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        self.decorate(dialog)
        first.focus_set()
