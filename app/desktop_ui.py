"""Native desktop widgets and independent, persistent application tabs."""

from digital import protocol
from runtime import is_macos
from telemetry_recovery import telemetry_fault

from datetime import datetime, timezone
import hashlib
import json
import threading
import time
import numpy as np
from PIL import Image

from contacts import MODES, manual_contact
from countries import activation_cq, country, message_country, short_country
from desktop_session import Sessions
from desktop_notifications import DesktopAlerts
from ft8log import (
    Logbook,
    load_settings,
    save_settings,
    validate_station,
    validate_digital,
    DIGITAL_LIMITS,
    report_text,
    test_service,
)
from ft8qso import contact_draft, finalize_contact
from models import DEFAULT_PROFILE, RADIO_CHOICES, presets
from bandplan import visible_edges, band_at, cw_segment
from profiles import FIELDS, STEPS, ProfileStore
from update_session import UpdateSession
from propagation import Reports
from map_view import DesktopMap
from voice import capture_devices

BG = "#0a1117"
PANEL = "#101b23"
CARD = "#172832"
TEXT = "#e4eff2"
MUTED = "#94aab3"
GREEN = "#70edbb"
RED = "#f07979"


def fresh_meter(state, name, now):
    """TX resets meters/timestamps to None until fresh telemetry arrives."""
    stamp = state.get(name + "_at")
    value = (
        state.get("watts_display", state.get(name))
        if name == "watts"
        else state.get(name)
    )
    if not isinstance(stamp, (int, float)) or not 0 <= now - stamp <= 1.2:
        return None
    return value if isinstance(value, (int, float)) and np.isfinite(value) else None


def radio_plot_layout(width, height, cw=False):
    return (
        max(20, width - 32),
        max(30, height - (33 if cw else 125)),
        (8 if cw else 100),
    )


class Spectrum:
    """Native-width data pixels only; all labels are Tk text, never enlarged."""

    def __init__(self):
        self.image = None
        self.key = None
        self.edges = None
        self.zoom = None
        self.levels = None
        stops = np.array(
            (
                (5, 10, 29),
                (20, 40, 119),
                (14, 118, 168),
                (69, 209, 148),
                (255, 191, 69),
                (255, 246, 207),
            )
        )
        points = np.linspace(0, 160, len(stops))
        self.palette = np.stack(
            [np.interp(np.arange(256), points, stops[:, c]) for c in range(3)], axis=1
        ).astype("uint8")

    def update(self, scope, frequency, width, height, zoom, bounds=None):
        if not scope or width < 20 or height < 20:
            return False
        _, lo, hi, bins = scope
        if hi <= lo or not bins:
            return False
        left, right = lo, hi
        if bounds:
            left, right = max(lo, bounds[0]), min(hi, bounds[1])
            if right <= left:
                return False
        span = min(right - left, max(1, (hi - lo) // zoom))
        center = frequency if frequency is not None else (lo + hi) // 2
        start = max(left, min(right - span, center - span // 2))
        end = start + span
        key = (scope[0], start, end, width, height)
        if key == self.key:
            return False
        edges = (start, end)
        if (
            self.image is None
            or self.image.size != (width, height)
            or self.zoom != zoom
        ):
            self.image = Image.new("RGB", (width, height), "#080f20")
        elif self.edges != edges:
            old_start, old_end = self.edges
            scale = (end - start) / (old_end - old_start)
            shift = (start - old_start) * width / (old_end - old_start)
            self.image = self.image.transform(
                (width, height),
                Image.Transform.AFFINE,
                (scale, 0, shift, 0, 1, 0),
                resample=Image.Resampling.BILINEAR,
                fillcolor="#080f20",
            )
        positions = np.linspace(
            (start - lo) * len(bins) / (hi - lo),
            (end - lo) * len(bins) / (hi - lo),
            width,
            endpoint=False,
        )
        self.levels = np.interp(
            positions, np.arange(len(bins)), np.frombuffer(bytes(bins), dtype=np.uint8)
        )
        row = self.palette[np.clip(self.levels.astype(int), 0, 255)]
        self.image.paste(self.image.crop((0, 0, width, height - 1)), (0, 1))
        self.image.paste(Image.fromarray(row[None, :, :]), (0, 0))
        self.key = key
        self.edges = edges
        self.zoom = zoom
        return True


class DesktopApp:
    def __init__(self, app, fullscreen=False, *, book=None, sessions=None):
        import tkinter as tk
        from tkinter import ttk, messagebox
        from PIL import ImageTk

        self.tk, self.ttk, self.messagebox, self.ImageTk = tk, ttk, messagebox, ImageTk
        self.app = app
        self.root = tk.Tk(className="ICOMzero")
        self.root.title(
            "ICOMzero · " + app["VERSION"] + (" · macOS Preview" if is_macos() else "")
        )
        if is_macos():
            self.root.createcommand("tk::mac::Quit", self.close)
        self.root.geometry(
            f"{min(1240,self.root.winfo_screenwidth()-40)}x{min(680,self.root.winfo_screenheight()-50)}"
        )
        # XWayland can report 96 DPI even when KDE scales fonts via Xft.
        # Size the fixed canvas artwork and window from actual text metrics.
        line_height = self.root.tk.call(
            "font",
            "metrics",
            (("Helvetica Neue" if is_macos() else "DejaVu Sans"), 10),
            "-linespace",
        )
        self.nav_scale = max(1.0, line_height / 20)
        self.root.minsize(
            min(round(900 * self.nav_scale), self.root.winfo_screenwidth() - 40),
            min(round(560 * self.nav_scale), self.root.winfo_screenheight() - 50),
        )
        self.root.configure(bg=BG)
        self.root.attributes("-fullscreen", fullscreen)
        if not fullscreen:
            self.root.after_idle(self.maximize_window)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.store = ProfileStore(app["CONFIG"])
        self.book = book or Logbook()
        self.sessions = sessions or Sessions(app, self.book)
        self.map_reports = Reports()
        self.map_ingest_at = 0
        self.alerts = DesktopAlerts()
        self.alert_error = ""
        self.qso_source = None
        self.update = UpdateSession()
        self.closing = False
        self.stop_worker = None
        self.zoom = 1
        self.spectrum = Spectrum()
        self.scope_photo = None
        self.decode_rows = {}
        self.log_rows = {}
        self.log_offset = 0
        self.log_total = 0
        self.last_log = 0
        self.last_decodes = None
        self.cw_revision = None
        self.saved_revision = 0
        self.toast_until = 0
        self.last_tune = 0
        self.held = {}
        self.ptt_inputs = set()
        self.releases = {}
        self.refreshing = False
        self.last_tick_error = None
        self.last_summary = 0
        self.style = ttk.Style(self.root)
        self.style.theme_use("clam")
        self.style.configure(
            "TSpinbox",
            fieldbackground=CARD,
            background=CARD,
            foreground=TEXT,
            arrowcolor=TEXT,
            bordercolor=CARD,
            insertcolor=TEXT,
            font=(("Helvetica Neue" if is_macos() else "DejaVu Sans"), 11),
        )
        self.style.map(
            "TSpinbox",
            fieldbackground=[("readonly", CARD)],
            foreground=[("readonly", TEXT)],
        )
        self.style.configure(
            ".",
            font=(("Helvetica Neue" if is_macos() else "DejaVu Sans"), 11),
            background=BG,
            foreground=TEXT,
        )
        self.style.configure("TFrame", background=BG)
        self.style.configure("Card.TFrame", background=PANEL)
        self.style.configure("TLabel", background=BG, foreground=TEXT)
        self.style.configure("Muted.TLabel", foreground=MUTED)
        self.style.configure(
            "TButton", background=CARD, foreground=TEXT, padding=(10, 6)
        )
        self.style.map(
            "TButton",
            background=[("active", "#31505b")],
            foreground=[("disabled", "#657781")],
        )
        self.style.configure("Accent.TButton", foreground=GREEN)
        self.style.configure("Danger.TButton", foreground=RED)
        self.style.configure(
            "TEntry", fieldbackground="#14232d", foreground=TEXT, padding=5
        )
        self.style.configure(
            "TCombobox",
            fieldbackground=CARD,
            background=CARD,
            foreground=TEXT,
            padding=4,
            selectbackground=GREEN,
            selectforeground=BG,
        )
        self.style.map(
            "TCombobox",
            fieldbackground=[("readonly", CARD)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", GREEN)],
            selectforeground=[("readonly", BG)],
        )
        self.style.configure("TNotebook", background=BG, borderwidth=0)
        self.style.configure(
            "TNotebook.Tab",
            padding=(22, 10),
            font=(("Helvetica Neue" if is_macos() else "DejaVu Sans"), 11),
        )
        self.style.map(
            "TNotebook.Tab",
            background=[("selected", CARD)],
            foreground=[("selected", GREEN)],
        )
        self.style.configure(
            "Treeview",
            background=PANEL,
            fieldbackground=PANEL,
            foreground=TEXT,
            rowheight=max(21, line_height + 4),
            font=(("Helvetica Neue" if is_macos() else "DejaVu Sans"), 10),
            borderwidth=0,
            bordercolor=PANEL,
            lightcolor=PANEL,
            darkcolor=PANEL,
            focuscolor="#29414c",
            relief="flat",
        )
        self.style.configure(
            "Treeview.Heading",
            background=CARD,
            foreground=MUTED,
            font=(("Helvetica Neue" if is_macos() else "DejaVu Sans"), 10, "bold"),
            padding=4,
        )
        self.style.map(
            "Treeview",
            background=[("selected", "#315666")],
            foreground=[("selected", TEXT)],
        )
        self.style.configure(
            "Horizontal.TProgressbar", background=GREEN, troughcolor=CARD
        )
        self.style.configure(
            "TX.Horizontal.TProgressbar", background=RED, troughcolor=CARD
        )
        self.style.configure(
            "TButton",
            bordercolor="#34505e",
            lightcolor="#34505e",
            darkcolor="#34505e",
            relief="flat",
            borderwidth=1,
        )
        self.style.configure(
            "Accent.TButton",
            background="#1c4039",
            bordercolor="#2d6c56",
            lightcolor="#2d6c56",
            darkcolor="#2d6c56",
        )
        self.style.configure(
            "Danger.TButton",
            background="#3b2b30",
            bordercolor="#644049",
            lightcolor="#644049",
            darkcolor="#644049",
        )
        self.style.configure("TNotebook", bordercolor=BG, lightcolor=BG, darkcolor=BG)
        self.style.configure(
            "TNotebook.Tab",
            background=PANEL,
            bordercolor=PANEL,
            lightcolor=PANEL,
            darkcolor=PANEL,
            padding=(9, 8),
        )
        self.style.configure(
            "Treeview.Heading",
            bordercolor=CARD,
            lightcolor=CARD,
            darkcolor=CARD,
            relief="flat",
        )
        self.style.configure(
            "TEntry", bordercolor="#35505e", lightcolor="#35505e", darkcolor="#35505e"
        )
        self.style.configure(
            "TCombobox",
            bordercolor="#35505e",
            lightcolor="#35505e",
            darkcolor="#35505e",
            arrowcolor=MUTED,
        )
        self.style.configure(
            "Vertical.TScrollbar",
            background="#304b58",
            troughcolor=PANEL,
            bordercolor=PANEL,
            lightcolor=PANEL,
            darkcolor=PANEL,
            arrowcolor=MUTED,
        )
        self.style.configure(
            "Horizontal.TProgressbar", bordercolor=CARD, lightcolor=CARD, darkcolor=CARD
        )
        self.root.option_add("*TCombobox*Listbox.background", CARD)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", GREEN)
        self.root.option_add("*TCombobox*Listbox.selectForeground", BG)
        self.root.option_add("*TCombobox*Listbox.selectBorderWidth", 0)
        self.header = ttk.Frame(self.root, padding=(16, 10))
        self.header.pack(fill="x")
        ttk.Label(
            self.header,
            text="ICOMzero",
            font=(("Helvetica Neue" if is_macos() else "DejaVu Sans"), 17, "bold"),
        ).pack(side="left")
        self.version_button = ttk.Button(
            self.header,
            text=app["VERSION"] + " · Updates",
            command=self.show_updates,
        )
        self.version_button.pack(side="left", padx=12)
        self.global_stop = ttk.Button(
            self.header,
            text="■ Stop TX",
            style="Danger.TButton",
            command=lambda: self.safe(self.sessions.stop_tx),
        )
        self.global_stop.pack(side="right")
        self.session_label = ttk.Label(
            self.header, text="No radio session", style="Muted.TLabel"
        )
        self.session_label.pack(side="right", padx=18)
        footer = ttk.Frame(self.root, padding=(16, 7))
        footer.pack(side="bottom", fill="x")
        self.notice = ttk.Label(
            footer,
            text="Ctrl+1–7 tabs · Ctrl+Space stop TX · Ctrl+Q quit",
            style="Muted.TLabel",
        )
        self.notice.pack(side="left")
        self.state_label = ttk.Label(footer, text="Ready", style="Muted.TLabel")
        self.state_label.pack(side="right")
        self.style.layout("Pages.TNotebook", [("Notebook.client", {"sticky": "nswe"})])
        self.style.layout("Pages.TNotebook.Tab", [])
        self.style.configure("Pages.TNotebook.Tab", padding=0, borderwidth=0)
        self.workspace = ttk.Frame(self.root)
        self.workspace.pack(fill="both", expand=True)
        self.nav = ttk.Frame(self.workspace, padding=(12, 8))
        self.nav.pack(side="left", fill="y")
        self.nav_items = {}
        self.ft8_alert = False
        self.tabs = ttk.Notebook(self.workspace, style="Pages.TNotebook")
        self.tabs.pack(side="left", fill="both", expand=True, padx=(0, 12))
        self.frames = {}
        for key, title in (
            ("radio", "Radio"),
            ("cw", "CW"),
            ("ft8", "FT8"),
            ("ft4", "FT4"),
            ("map", "Map"),
            ("log", "Log"),
            ("settings", "Settings"),
        ):
            frame = ttk.Frame(self.tabs, padding=12)
            self.frames[key] = frame
            self.tabs.add(frame, text=title)
            item = tk.Canvas(
                self.nav,
                width=round(138 * self.nav_scale),
                height=round(42 * self.nav_scale),
                background=BG,
                highlightthickness=0,
                takefocus=True,
                cursor="hand2",
            )
            item.pack(fill="x", pady=(0, 9))
            item.tab_key = key
            item.bind(
                "<Button-1>", lambda _, key=key: self.tabs.select(self.frames[key])
            )
            item.bind("<Enter>", lambda _, key=key: self.draw_tab(key, hover=True))
            item.bind("<Leave>", lambda _, key=key: self.draw_tab(key, hover=False))
            item.bind("<FocusIn>", lambda _, key=key: self.draw_tab(key))
            item.bind("<FocusOut>", lambda _, key=key: self.draw_tab(key))
            self.nav_items[key] = item
        self.build_radio()
        self.build_ft8()
        self.map_view = DesktopMap(self.frames["map"], self.map_reports, self.book)
        self.build_log()
        self.build_settings()
        self.tabs.bind("<<NotebookTabChanged>>", self.tab_changed)
        self.tag = "ICOMzeroKeys" + str(id(self))
        self.root.bind_class(self.tag, "<KeyPress>", self.key_press)
        self.root.bind_class(self.tag, "<KeyRelease>", self.key_release)
        self.decorate(self.root)
        self.root.bind("<FocusOut>", lambda _: self.root.after_idle(self.check_focus))
        self.next_tick = self.root.after(80, self.tick)
        self.radio_canvas.focus_set()
        if self.store.read().get("check_updates", True):
            self.update.check(startup=True)

    def maximize_window(self):
        if is_macos():
            self.root.state("zoomed")
            return
        try:
            self.root.attributes("-zoomed", True)
        except self.tk.TclError:
            self.root.state("zoomed")

    def decorate(self, widget):
        widget.bindtags(
            (self.tag,) + tuple(t for t in widget.bindtags() if t != self.tag)
        )
        for child in widget.winfo_children():
            self.decorate(child)

    def show_updates(self):
        self.tabs.select(self.frames["settings"])
        self.settings_tabs.select(3)

    def refresh_update_status(self):
        state = self.update.state
        release = self.update.updater.release
        text = {
            "checking": "Checking updates…",
            "current": "Up to date",
            "offline": "Update check unavailable",
            "error": "Update check failed",
            "available": "Update " + (release[0] if release else "available"),
            "downloading": "Downloading update…",
            "ready": "Update ready to install",
            "installing": "Installing update…",
            "done": "Restart to update",
        }.get(state, "Updates")
        badge = (
            self.app["VERSION"] + " · " + text,
            "Accent.TButton" if state in ("available", "ready", "done") else "TButton",
        )
        if badge != getattr(self, "update_badge", None):
            self.version_button.configure(text=badge[0], style=badge[1])
            self.update_badge = badge

    def label(self, parent, text, **kwargs):
        return self.ttk.Label(parent, text=text, **kwargs)

    def button(self, parent, text, command, **kwargs):
        return self.ttk.Button(
            parent, text=text, command=lambda: self.safe(command), **kwargs
        )

    def safe(self, command):
        try:
            return command()
        except Exception as error:
            self.notify(
                (
                    str(error)
                    if isinstance(
                        error, (ValueError, self.app.get("RadioError", ValueError))
                    )
                    else type(error).__name__
                ),
                error=True,
            )

    def notify(self, text, error=False):
        self.notice.configure(text=text, foreground=RED if error else GREEN)
        self.toast_until = time.monotonic() + 5
        if error:
            self.alerts.send("ICOMzero error", text, error=True)

    def current(self):
        selected = self.tabs.select()
        return next(
            (name for name, frame in self.frames.items() if str(frame) == selected),
            "radio",
        )

    def tab_changed(self, _=None):
        view = self.current()
        if view in ("radio", "cw"):
            self.radio_panel.pack_forget()
            self.radio_panel.pack(in_=self.frames[view], fill="both", expand=True)
            self.spectrum = Spectrum()
            self.plot_geometry = None
            if view == "cw":
                self.voice_bar.pack_forget()
                self.cw_tx_bar.pack(
                    side="bottom", fill="x", pady=5, before=self.radio_panes
                )
                self.cw_input_bar.pack(
                    side="bottom", fill="x", pady=5, before=self.radio_panes
                )
                self.cw_on.set(True)
                self.cw_pending = True
                self.cw_changed()
            else:
                self.sessions.rx.command("cw_stop") if self.sessions.rx else None
                self.cw_tx_bar.pack_forget()
                self.cw_input_bar.pack_forget()
                self.voice_bar.pack(
                    side="bottom", fill="x", pady=(7, 0), before=self.radio_panes
                )
                self.cw_on.set(False)
                self.cw_changed()
        if view != "radio":
            self.voice_release(immediate=True)
        if view in ("ft8", "ft4"):
            self.digital_panel.pack_forget()
            self.digital_panel.pack(in_=self.frames[view], fill="both", expand=True)
            if view.upper() != getattr(self.sessions, "digital_mode", "FT8"):
                self.decode_tree.delete(*self.decode_tree.get_children())
                self.decode_rows = {}
                self.last_decodes = None
        self.safe(lambda: self.sessions.select_view(view))
        self.refresh_tabs()
        {
            "radio": self.radio_canvas,
            "cw": self.radio_canvas,
            "ft8": self.decode_tree,
            "ft4": self.decode_tree,
            "map": self.map_view.canvas,
            "log": self.log_tree,
            "settings": self.settings_tabs,
        }[view].focus_set()
        if view == "log":
            self.refresh_log(force=True)
        if view == "map":
            self.map_view.invalidate()
            self.map_view.refresh(load_settings())

    def draw_tab(self, key, hover=None):
        canvas = self.nav_items[key]
        if hover is not None:
            canvas.hover = hover
        hover = getattr(canvas, "hover", False)
        selected = self.current() == key
        render_key = (
            selected,
            hover,
            self.focus_path(),
            self.ft8_alert,
            getattr(self.sessions, "digital_mode", "FT8"),
        )
        if getattr(canvas, "render_key", None) == render_key:
            return
        canvas.render_key = render_key
        canvas.delete("all")
        fill = "#17362e" if selected else ("#1c2c36" if hover else "#111e27")
        edge = (
            GREEN
            if selected
            else ("#657e89" if str(canvas) == self.focus_path() else fill)
        )
        # Rounded native vector pill; text stays at system resolution.
        canvas.create_polygon(
            14,
            2,
            124,
            2,
            136,
            2,
            136,
            14,
            136,
            28,
            136,
            40,
            124,
            40,
            14,
            40,
            2,
            40,
            2,
            28,
            2,
            14,
            2,
            2,
            smooth=True,
            splinesteps=24,
            fill=fill,
            outline=edge,
            width=1,
        )
        color = GREEN if selected else TEXT
        x, y = 22, 21
        if key == "radio":
            canvas.create_oval(x - 6, y - 6, x + 6, y + 6, outline=color, width=2)
            canvas.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="")
        elif key == "cw":
            for dx, width in ((-9, 3), (-2, 8), (9, 3)):
                canvas.create_line(x + dx, y, x + dx + width, y, fill=color, width=3)
        elif key in ("ft8", "ft4"):
            for dx, height in ((-6, 5), (-2, 10), (2, 7), (6, 12)):
                canvas.create_line(
                    x + dx, y - height / 2, x + dx, y + height / 2, fill=color, width=2
                )
        elif key == "map":
            canvas.create_oval(x - 8, y - 8, x + 8, y + 8, outline=color, width=1.5)
            canvas.create_oval(x - 4, y - 8, x + 4, y + 8, outline=color)
            canvas.create_line(x - 8, y, x + 8, y, fill=color)
        elif key == "log":
            canvas.create_rectangle(
                x - 7, y - 8, x + 6, y + 8, outline=color, width=1.5
            )
            for dy in (-4, 0, 4):
                canvas.create_line(x - 4, y + dy, x + 3, y + dy, fill=color)
        else:
            canvas.create_oval(x - 7, y - 7, x + 7, y + 7, outline=color, width=2)
            canvas.create_oval(x - 2, y - 2, x + 2, y + 2, outline=color)
            for dx, dy in ((0, -10), (0, 10), (-10, 0), (10, 0)):
                canvas.create_line(
                    x + dx * 0.65, y + dy * 0.65, x + dx, y + dy, fill=color, width=2
                )
        canvas.create_text(
            42,
            21,
            text={
                "radio": "Radio",
                "cw": "CW",
                "ft8": "FT8",
                "ft4": "FT4",
                "map": "Map",
                "log": "Log",
                "settings": "Settings",
            }[key],
            anchor="w",
            fill=color,
            font=(
                ("Helvetica Neue" if is_macos() else "DejaVu Sans"),
                11,
                "bold" if selected else "normal",
            ),
        )
        if (
            key in ("ft8", "ft4")
            and self.ft8_alert
            and key.upper() == getattr(self.sessions, "digital_mode", "FT8")
        ):
            canvas.create_oval(117, 17, 125, 25, fill="#ff656f", outline="")

        # Canvas.scale moves text anchors while preserving native font sizes.
        canvas.scale("all", 0, 0, self.nav_scale, self.nav_scale)

    def refresh_tabs(self):
        rx = self.sessions.rx
        self.ft8_alert = bool(
            self.sessions.mode == "ft8"
            and (
                self.sessions.armed
                or (
                    rx
                    and (rx.radio_state.get("ptt") or rx.radio_state.get("ptt_pending"))
                )
            )
        )
        for key in self.nav_items:
            self.draw_tab(key)

    def connect(self, mode):
        self.voice_release(immediate=True)
        if self.sessions.mode == mode and self.sessions.rx and self.sessions.rx.busy():
            self.sessions.switch(None)
        else:
            self.sessions.switch(mode)

    def build_radio(self):
        tk, ttk = self.tk, self.ttk
        self.radio_panel = ttk.Frame(self.workspace)
        self.radio_panel.pack(in_=self.frames["radio"], fill="both", expand=True)
        frame = self.radio_panel
        top = ttk.Frame(frame)
        top.pack(fill="x", pady=(0, 10))
        self.frequency = self.label(
            top,
            "—.——— MHz",
            font=(("Menlo" if is_macos() else "DejaVu Sans Mono"), 23, "bold"),
        )
        self.frequency.pack(side="left")
        self.radio_mode = tk.StringVar(value="USB")
        self.mode_combo = ttk.Combobox(
            top,
            textvariable=self.radio_mode,
            values=("LSB", "USB", "AM", "CW", "RTTY", "FM", "CW-R", "RTTY-R"),
            width=7,
            state="readonly",
        )
        self.mode_combo.pack(side="left", padx=14)
        self.mode_combo.bind("<<ComboboxSelected>>", lambda _: self.safe(self.set_mode))
        self.step = tk.StringVar(value=str(self.store.config().get("step", 1000)))
        self.step_combo = ttk.Combobox(
            top, textvariable=self.step, values=STEPS, width=6, state="readonly"
        )
        self.step_combo.pack(side="left")
        self.step_combo.bind("<<ComboboxSelected>>", lambda _: self.safe(self.set_step))
        self.label(top, "Hz step", style="Muted.TLabel").pack(side="left", padx=6)
        self.radio_connect = self.button(
            top, "Connect Radio", lambda: self.connect("radio"), style="Accent.TButton"
        )
        self.radio_connect.pack(side="right")
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(0, 8))
        self.radio_band = tk.StringVar()
        self.radio_band_combo = ttk.Combobox(
            bar,
            textvariable=self.radio_band,
            values=[name for name, _ in presets(DEFAULT_PROFILE)],
            width=9,
            state="readonly",
        )
        self.radio_band_combo.pack(side="left")
        self.radio_band_combo.bind(
            "<<ComboboxSelected>>", lambda _: self.safe(self.change_radio_band)
        )
        self.button(bar, "− Tune", lambda: self.tune(-1)).pack(side="left", padx=5)
        self.button(bar, "+ Tune", lambda: self.tune(1)).pack(side="left")
        self.button(bar, "Zoom −", lambda: self.change_zoom(-1)).pack(
            side="left", padx=(20, 5)
        )
        self.zoom_label = self.label(bar, "1×")
        self.zoom_label.pack(side="left")
        self.button(bar, "Zoom +", lambda: self.change_zoom(1)).pack(
            side="left", padx=5
        )
        self.cw_on = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            bar, text="CW decode", variable=self.cw_on, command=self.cw_changed
        ).pack(side="left", padx=12)
        self.button(bar, "NR", lambda: self.radio_command("nr")).pack(side="left")
        self.button(bar, "Tune antenna", lambda: self.radio_command("tuner")).pack(
            side="left", padx=6
        )
        audio = ttk.Frame(frame)
        audio.pack(side="bottom", fill="x", pady=(6, 0))
        talk = self.voice_bar = ttk.Frame(frame)
        talk.pack(side="bottom", fill="x", pady=(7, 0))
        self.ptt_button = self.button(
            talk, "● Hold P · Talk", lambda: None, style="Accent.TButton"
        )
        self.ptt_button.pack(side="left")
        self.ptt_button.bind(
            "<ButtonPress-1>", lambda _: self.safe(lambda: self.voice_press("pointer"))
        )
        self.ptt_button.bind(
            "<ButtonRelease-1>", lambda _: self.voice_release("pointer")
        )
        self.voice_label = self.label(talk, "Microphone required", style="Muted.TLabel")
        self.voice_label.pack(side="left", padx=12)
        self.mic_level = tk.DoubleVar(value=self.store.read().get("voice_level", 50))
        ttk.Scale(
            talk,
            from_=0,
            to=100,
            variable=self.mic_level,
            length=110,
            command=lambda _: self.set_mic_level(),
        ).pack(side="right")
        self.label(talk, "Mic", style="Muted.TLabel").pack(side="right", padx=6)
        self.mic_save = None
        self.radio_panes = ttk.Panedwindow(frame, orient="vertical")
        self.radio_panes.pack(fill="both", expand=True)
        self.scope_frame = ttk.Frame(self.radio_panes, height=200)
        self.scope_frame.pack_propagate(False)
        self.radio_panes.add(self.scope_frame, weight=3)
        self.cw_frame = ttk.Frame(self.radio_panes, height=160)
        self.cw_frame.pack_propagate(False)
        self.cw_expanded = False
        self.radio_canvas = tk.Canvas(
            self.scope_frame,
            bg="#080f20",
            highlightthickness=0,
            takefocus=True,
            height=320,
        )
        self.radio_canvas.pack(fill="both", expand=True)
        self.radio_canvas.bind("<Button-1>", self.click_spectrum)
        self.radio_canvas.bind(
            "<Configure>", lambda _: setattr(self.spectrum, "key", None)
        )
        cwbar = ttk.Frame(self.cw_frame)
        cwbar.pack(fill="x", pady=(7, 0))
        self.cw_label = self.label(cwbar, "CW decoder off", style="Muted.TLabel")
        self.cw_label.pack(side="left")
        self.cw_tone = tk.StringVar(value="Auto")
        tone = ttk.Combobox(
            cwbar,
            textvariable=self.cw_tone,
            values=["Auto"] + list(range(200, 2801, 100)),
            width=7,
            state="readonly",
        )
        tone.pack(side="left", padx=12)
        tone.bind("<<ComboboxSelected>>", lambda _: self.cw_changed())
        self.cw_tx_bar = ttk.Frame(frame)
        self.cw_wpm = tk.StringVar(value="20")
        self.cw_power = tk.StringVar(value="10")
        self.label(self.cw_tx_bar, "WPM").pack(side="left")
        ttk.Spinbox(
            self.cw_tx_bar, from_=10, to=40, width=3, textvariable=self.cw_wpm
        ).pack(side="left", padx=5)
        self.label(self.cw_tx_bar, "Power W").pack(side="left")
        ttk.Spinbox(
            self.cw_tx_bar, from_=1, to=100, width=4, textvariable=self.cw_power
        ).pack(side="left", padx=5)
        self.button(
            self.cw_tx_bar,
            "Call CQ",
            lambda: self.safe(lambda: self.send_cw(calling=True)),
            style="Accent.TButton",
        ).pack(side="left", padx=6)
        self.button(
            self.cw_tx_bar, "■ Stop CW", self.sessions.stop_tx, style="Danger.TButton"
        ).pack(side="right")
        self.cw_input_bar = ttk.Frame(frame)
        self.cw_send_text = tk.StringVar()
        self.cw_entry = ttk.Entry(self.cw_input_bar, textvariable=self.cw_send_text)
        self.cw_entry.pack(side="left", fill="x", expand=True)
        self.cw_entry.bind("<Return>", lambda _: self.cw_submit())
        self.button(
            self.cw_input_bar, "Send line", lambda: self.safe(self.send_cw)
        ).pack(side="right", padx=(8, 0))
        self.cw_tx_status = self.label(
            self.cw_tx_bar, "Text keyer · IC-7300MK2", style="Muted.TLabel"
        )
        self.cw_tx_status.pack(side="left", padx=8)
        self.cw_expand_button = self.button(cwbar, "Expand CW", self.expand_cw)
        self.cw_expand_button.pack(side="right")
        self.button(cwbar, "Close CW", self.disable_cw).pack(side="right", padx=6)
        text_frame = ttk.Frame(self.cw_frame)
        text_frame.pack(fill="both", expand=True, pady=(4, 5))
        self.cw_text = tk.Text(
            text_frame,
            height=7,
            font=(("Menlo" if is_macos() else "DejaVu Sans Mono"), 13),
            bg=PANEL,
            fg=TEXT,
            relief="flat",
            wrap="word",
            state="disabled",
            takefocus=True,
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=CARD,
            highlightcolor=GREEN,
        )
        scroll = ttk.Scrollbar(
            text_frame, orient="vertical", command=self.cw_text.yview
        )
        self.cw_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.cw_text.pack(side="left", fill="both", expand=True)
        self.volume = tk.DoubleVar(value=self.store.config().get("volume", 60))
        self.muted = tk.BooleanVar(value=self.store.config().get("muted", False))
        ttk.Checkbutton(
            audio, text="Mute", variable=self.muted, command=self.set_audio
        ).pack(side="left")
        self.label(audio, "Volume", style="Muted.TLabel").pack(
            side="left", padx=(15, 6)
        )
        ttk.Scale(
            audio,
            from_=0,
            to=100,
            variable=self.volume,
            command=lambda _: self.set_audio(),
        ).pack(side="left", fill="x", expand=True)
        self.audio_level = self.label(audio, f"{int(self.volume.get())}%")
        self.audio_level.pack(side="left", padx=10)
        self.audio_save = None

    def set_mic_level(self):
        level = int(self.mic_level.get())
        if self.sessions.mode == "radio" and self.sessions.rx:
            self.sessions.rx.voice.level = level
        if self.mic_save:
            self.root.after_cancel(self.mic_save)
        self.mic_save = self.root.after(
            350, lambda: self.store.preference("voice_level", level)
        )

    def voice_press(self, source):
        rx = self.sessions.rx
        if (
            self.current() != "radio"
            or self.sessions.mode != "radio"
            or not rx
            or not rx.busy()
        ):
            raise ValueError("Connect Radio before using PTT")
        if not rx.radio_state.get("profile", DEFAULT_PROFILE).get("transmit"):
            raise ValueError("This radio is receive-only")
        if rx.radio_state.get("mode") not in (0, 1, 2, 5):
            raise ValueError("Choose LSB, USB, AM or FM for voice PTT")
        rx.voice.level = int(self.mic_level.get())
        if rx.press_voice():
            self.ptt_inputs.add(source)

    def voice_release(self, source=None, immediate=False):
        if not hasattr(self, "ptt_inputs"):
            self.ptt_inputs = set()
        if source is None:
            self.ptt_inputs.clear()
        else:
            self.ptt_inputs.discard(source)
        sessions = getattr(self, "sessions", None)
        if (
            not self.ptt_inputs
            and sessions
            and sessions.mode == "radio"
            and sessions.rx
        ):
            voice = getattr(sessions.rx, "voice", None)
            if voice:
                voice.cancel() if immediate else voice.release()

    def radio_command(self, action):
        self.voice_release(immediate=True)
        if self.sessions.mode != "radio" or not self.sessions.rx:
            raise ValueError("Connect Radio first")
        self.sessions.rx.command(action)

    def set_mode(self):
        self.voice_release(immediate=True)
        modes = {
            "LSB": 0,
            "USB": 1,
            "AM": 2,
            "CW": 3,
            "RTTY": 4,
            "FM": 5,
            "CW-R": 7,
            "RTTY-R": 8,
        }
        if self.sessions.mode == "radio" and self.sessions.rx:
            self.sessions.rx.command("mode", modes[self.radio_mode.get()])
            if self.radio_mode.get() in ("CW", "CW-R"):
                self.cw_on.set(True)
                self.cw_changed()

    def set_step(self):
        value = int(self.step.get())
        self.store.update(self.store.active()["id"], step=value)
        if self.sessions.rx:
            self.sessions.rx.step = value

    def change_radio_band(self):
        self.voice_release(immediate=True)
        rx = self.sessions.rx
        if self.sessions.mode != "radio" or not rx:
            raise ValueError("Connect Radio first")
        bands = presets(
            rx.radio_state.get("profile", DEFAULT_PROFILE),
            cw=self.current() == "cw" or rx.radio_state.get("mode") in (3, 7),
        )
        hz = next(hz for name, hz in bands if name == self.radio_band.get())
        self.sessions.set_band(hz)

    def tune(self, direction):
        self.voice_release(immediate=True)
        if (
            self.sessions.mode == "radio"
            and self.sessions.rx
            and not self.sessions.switching
        ):
            self.sessions.rx.tune(steps=direction)

    def change_zoom(self, direction):
        self.zoom = min(8, self.zoom * 2) if direction > 0 else max(1, self.zoom // 2)
        self.zoom_label.configure(text=f"{self.zoom}×")
        self.spectrum.key = None

    def cw_submit(self):
        self.safe(self.send_cw)
        return "break"

    def send_cw(self, calling=False):
        from cwtx import cq, text_line

        rx = self.sessions.rx
        if self.sessions.mode != "radio" or not rx or not rx.busy():
            raise ValueError("Connect CW before sending")
        if rx.radio_state.get("profile", {}).get("model") != "IC-7300MK2":
            raise ValueError("Text CW transmission currently supports IC-7300MK2")
        if (
            rx.radio_state.get("mode") not in (3, 7)
            or rx.radio_state.get("tx_fault")
            or rx.radio_state.get("cw_active")
        ):
            raise ValueError("Wait for CW/CW-R receive and clear any TX warning")
        text = (
            cq(load_settings()["callsign"])
            if calling
            else text_line(self.cw_send_text.get())
        )
        wpm, power = int(self.cw_wpm.get()), int(self.cw_power.get())
        if not 10 <= wpm <= 40 or not 1 <= power <= 100:
            raise ValueError("Choose 10–40 WPM and 1–100 W")
        rx.command("cw_send", {"text": text, "wpm": wpm, "power": power})
        if not calling:
            self.cw_send_text.set("")
        self.cw_tx_status.configure(text="CW requested · " + text[:35])

    def disable_cw(self):
        self.tabs.select(self.frames["radio"])
        self.cw_on.set(False)
        self.cw_changed()

    def expand_cw(self):
        self.cw_expanded = not self.cw_expanded
        panes = self.radio_panes.panes()
        if self.cw_expanded:
            if str(self.scope_frame) in panes:
                self.radio_panes.forget(self.scope_frame)
        elif str(self.scope_frame) not in panes:
            self.radio_panes.insert(0, self.scope_frame, weight=3)
            self.root.after(100, self.layout_cw_split)
        self.cw_expand_button.configure(
            text="Split view" if self.cw_expanded else "Expand CW"
        )
        self.spectrum.key = None

    def layout_cw_split(self):
        if (
            not self.closing
            and not self.cw_expanded
            and len(self.radio_panes.panes()) == 2
        ):
            self.radio_panes.sashpos(0, max(150, self.radio_panes.winfo_height() // 2))

    def cw_changed(self):
        if self.cw_on.get() and hasattr(self, "tabs") and self.current() == "radio":
            self.tabs.select(self.frames["cw"])
            return
        rx = self.sessions.rx
        if self.cw_on.get() and self.sessions.mode == "radio" and rx:
            rx.play_audio = True
            rx.muted = False
            self.muted.set(False)
        panes = self.radio_panes.panes()
        if self.cw_on.get() and str(self.cw_frame) not in panes:
            self.radio_panes.add(self.cw_frame, weight=2)
            self.root.after(100, self.layout_cw_split)
        elif not self.cw_on.get():
            if str(self.cw_frame) in panes:
                self.radio_panes.forget(self.cw_frame)
            if str(self.scope_frame) not in self.radio_panes.panes():
                self.radio_panes.insert(0, self.scope_frame, weight=3)
            self.cw_expanded = False
            self.cw_expand_button.configure(text="Expand CW")
            if self.current() == "radio":
                self.radio_canvas.focus_set()
        self.sessions.cw_enabled = self.cw_on.get()
        self.sessions.cw_tone = (
            None if self.cw_tone.get() == "Auto" else int(self.cw_tone.get())
        )

    def set_audio(self):
        level = int(self.volume.get())
        self.audio_level.configure(text=f"{level}%")
        rx = self.sessions.rx
        if rx:
            rx.volume = level
            rx.muted = self.muted.get()
        if self.audio_save:
            self.root.after_cancel(self.audio_save)
        self.audio_save = self.root.after(400, self.save_audio)

    def save_audio(self):
        self.audio_save = None
        self.app["save"](self.app["load"](), int(self.volume.get()), self.muted.get())

    def build_ft8(self):
        tk, ttk = self.tk, self.ttk
        self.digital_panel = frame = ttk.Frame(self.workspace)
        frame.pack(in_=self.frames["ft8"], fill="both", expand=True)
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(0, 10))
        self.ft8_connect = self.button(
            bar, "Connect FT8", lambda: self.connect("ft8"), style="Accent.TButton"
        )
        self.ft8_connect.pack(side="left")
        self.ft8_band = tk.StringVar(value="40m")
        self.ft8_bands = ttk.Combobox(
            bar,
            textvariable=self.ft8_band,
            values=[name for name, _ in self.sessions.bands()],
            state="readonly",
            width=8,
        )
        self.ft8_bands.pack(side="left", padx=10)
        self.ft8_bands.bind(
            "<<ComboboxSelected>>", lambda _: self.safe(self.change_ft8_band)
        )
        self.automation_buttons = {}
        self.style.configure(
            "ActiveMode.TButton", background="#285c43", foreground="#e0ffe9"
        )
        self.style.configure(
            "RecoveryMode.TButton", background="#715522", foreground="#fff0bd"
        )
        for label, action in (
            ("Auto CQ", "auto_cq"),
            ("POTA Hunt", "pota_hunt"),
            ("Auto CQ POTA", "auto_cq_pota"),
            ("Call CQ", "cq"),
            ("Tune antenna", "tune"),
        ):
            button = self.button(
                bar, label, lambda action=action: self.ft8_action(action)
            )
            button.pack(side="left", padx=3)
            self.automation_buttons[action] = (button, label)
        self.ft8_info = self.label(
            frame,
            "Connect to receive. Antenna tuning may briefly transmit after band selection.",
            style="Muted.TLabel",
        )
        self.ft8_info.pack(fill="x", pady=(0, 8))
        self.decode_tree = self.table(
            frame,
            ("utc", "hz", "message", "snr", "country"),
            ("UTC", "Audio Hz", "Message", "dB", "Country / state"),
            (85, 85, 510, 55, 170),
        )
        self.decode_tree.tag_configure(
            "own", background="#e6cc73", foreground="#132b43"
        )
        self.decode_tree.tag_configure("tx", background="#152a38", foreground="#8ba6b5")
        self.decode_tree.tag_configure(
            "activation", background="#174d36", foreground="#a4eed0"
        )
        self.decode_tree.tag_configure("alternate", background="#14232d")
        self.decode_tree.bind(
            "<Return>", lambda _: self.safe(lambda: self.ft8_action("call_selected")) or "break"
        )
        self.decode_tree.bind("<Down>", self.decode_down)
        self.decode_tree.bind("<Up>", self.decode_up)
        self.decode_tree.bind("<Control-End>", lambda _: self.follow_decodes())
        footer = ttk.Frame(frame)
        footer.pack(fill="x", pady=(8, 0))
        self.button(footer, "Call Selected", lambda: self.ft8_action("call_selected")).pack(
            side="left", padx=(0, 6)
        )
        self.button(footer, "Reply / continue", lambda: self.ft8_action("reply")).pack(
            side="left"
        )
        self.button(footer, "Record selected QSO", self.record_decode).pack(
            side="left", padx=6
        )
        self.button(footer, "Follow newest", self.follow_decodes).pack(side="left")
        self.button(
            footer, "Clear warning", lambda: self.sessions.action("clear_fault")
        ).pack(side="right")
        self.ft8_progress = ttk.Progressbar(frame, maximum=1)
        self.ft8_progress.pack(fill="x", pady=(9, 0))

    def table(self, parent, columns, titles, widths):
        box = self.ttk.Frame(parent)
        box.pack(fill="both", expand=True)
        tree = self.ttk.Treeview(
            box, columns=columns, show="headings", selectmode="browse"
        )
        scroll = self.ttk.Scrollbar(box, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        for key, title, width in zip(columns, titles, widths):
            tree.heading(key, text=title)
            tree.column(
                key,
                width=width,
                minwidth=min(width, 70),
                stretch=key in ("message", "call"),
            )
        return tree

    def change_ft8_band(self):
        hz = next(
            hz for name, hz in self.sessions.bands() if name == self.ft8_band.get()
        )
        self.sessions.set_band(hz)

    def selected_decode(self):
        selected = self.decode_tree.selection()
        return self.decode_rows.get(selected[0]) if selected else None

    def ft8_action(self, action):
        message = self.selected_decode() if action in ("reply", "call_selected") else None
        if action in ("reply", "call_selected") and message is None:
            raise ValueError("Select a received CQ or message first")
        if (
            action in ("auto_cq", "auto_cq_pota", "pota_hunt")
            and self.sessions.station
            and self.sessions.station.auto_active
            and self.sessions.station.automation_action == action
        ):
            self.sessions.stop_tx()
            return
        self.sessions.action(action, message)
        if action in ("reply", "call_selected"):
            self.follow_decodes()

    def follow_decodes(self):
        self.decode_tree.selection_remove(*self.decode_tree.selection())
        children = self.decode_tree.get_children()
        if children:
            self.decode_tree.see(children[-1])
            self.decode_tree.focus(children[-1])
        return "break"

    def decode_down(self, _):
        children = self.decode_tree.get_children()
        selected = self.decode_tree.selection()
        if children and selected and selected[0] == children[-1]:
            return self.follow_decodes()

    def decode_up(self, _):
        children = self.decode_tree.get_children()
        if children and not self.decode_tree.selection():
            self.decode_tree.selection_set(children[-1])
            self.decode_tree.focus(children[-1])
            self.decode_tree.see(children[-1])
            return "break"

    def record_decode(self):
        message = self.selected_decode()
        if not message:
            raise ValueError("Select a decode first")
        draft = contact_draft(
            {
                **load_settings(),
                "digital_mode": getattr(self.sessions, "digital_mode", "FT8"),
            },
            self.sessions.decoder.snapshot()[0],
            message,
            self.sessions.dial,
        )
        self.manual_dialog(draft)

    def build_log(self):
        tk, ttk = self.tk, self.ttk
        frame = self.frames["log"]
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(0, 10))
        self.button(
            bar, "+ New entry", self.manual_dialog, style="Accent.TButton"
        ).pack(side="left")
        self.button(bar, "Export…", self.export_log).pack(side="left", padx=8)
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
            filetypes=(("ADIF log", "*.adi"), ("CSV spreadsheet", "*.csv")),
        )
        if not filename:
            return

        def work():
            try:
                path, count = self.book.export(
                    filename, "csv" if filename.lower().endswith(".csv") else "adif"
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

    def dialog(self, title):
        dialog = self.tk.Toplevel(self.root)
        dialog.title(title)
        dialog.configure(bg=BG)
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.grab_set()
        return dialog

    def manual_dialog(self, draft=None):
        settings = load_settings()
        if not settings.get("callsign"):
            raise ValueError("Set your callsign in Settings first")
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
        dialog = self.dialog("Record QSO" if draft else "New log entry")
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
                    state="disabled" if draft else "readonly",
                    width=33,
                )
            else:
                widget = self.ttk.Entry(
                    body,
                    textvariable=variables[key],
                    width=36,
                    state=(
                        "readonly"
                        if draft and key in ("date", "time", "frequency")
                        else "normal"
                    ),
                )
            widget.grid(row=row, column=1, sticky="ew", pady=5)
            if first is None:
                first = widget
        error = self.label(body, "", foreground=RED, wraplength=450)
        error.grid(row=9, column=0, columnspan=2, sticky="w", pady=8)

        def save():
            try:
                form = {k: v.get() for k, v in variables.items()}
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
                    if draft
                    else manual_contact(form, load_settings())
                )
                added = self.book.add(q)
                if added:
                    self.alerts.send(
                        "QSO logged",
                        "Contact with " + q["call"] + " saved to the onboard log",
                    )
                self.notify(("Saved " if added else "Already logged ") + q["call"])
                dialog.destroy()
                self.refresh_log(force=True)
            except (ValueError, OSError) as exc:
                error.configure(text=str(exc))

        actions = self.ttk.Frame(body)
        actions.grid(row=10, column=0, columnspan=2, sticky="e")
        self.button(actions, "Cancel", dialog.destroy).pack(side="left", padx=6)
        self.button(actions, "Save contact", save, style="Accent.TButton").pack(
            side="left"
        )
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        self.decorate(dialog)
        first.focus_set()

    def toggle_switch(self, parent, text, variable, command=None):
        """Keyboard-first switch with a visible on/off track and focus ring."""
        frame = self.ttk.Frame(parent)
        switch = self.tk.Canvas(
            frame,
            width=56,
            height=28,
            background=BG,
            highlightthickness=0,
            takefocus=True,
            cursor="hand2",
        )
        switch.pack(side="left", padx=(0, 10))
        label = self.label(frame, text)
        label.pack(side="left")

        def draw(*_):
            enabled = bool(variable.get())
            switch.delete("all")
            switch.create_line(
                13,
                14,
                41,
                14,
                width=20,
                capstyle="round",
                fill=GREEN if enabled else "#40515b",
            )
            x = 41 if enabled else 13
            switch.create_oval(
                x - 8, 6, x + 8, 22, fill=BG if enabled else TEXT, outline=""
            )
            if switch.focus_get() is switch:
                switch.create_rectangle(1, 1, 54, 26, outline=TEXT)

        def flip(_=None):
            variable.set(not variable.get())
            if command:
                self.safe(command)
            return "break"

        switch.bind("<Button-1>", lambda event: (switch.focus_set(), flip(event))[-1])
        label.bind("<Button-1>", flip)
        for key in ("<space>", "<Return>"):
            switch.bind(key, flip)
        switch.bind("<FocusIn>", draw)
        switch.bind("<FocusOut>", draw)
        variable.trace_add("write", draw)
        draw()
        return frame

    def save_digital(self, notify=True):
        settings = load_settings()
        settings.update({key: var.get() for key, var in self.digital_vars.items()})
        validate_digital(settings)
        save_settings(settings)
        if notify:
            self.notify("Digital preferences saved · automation applies next start")

    def build_settings(self):
        tk, ttk = self.tk, self.ttk
        frame = self.frames["settings"]
        self.settings_tabs = ttk.Notebook(frame)
        self.settings_tabs.pack(fill="both", expand=True)
        radio = ttk.Frame(self.settings_tabs, padding=16)
        station = ttk.Frame(self.settings_tabs, padding=16)
        digital = ttk.Frame(self.settings_tabs, padding=16)
        logging = ttk.Frame(self.settings_tabs, padding=16)
        audio = ttk.Frame(self.settings_tabs, padding=16)
        for child, title in (
            (radio, "Radio profiles"),
            (station, "Station"),
            (digital, "FT8 / FT4"),
            (logging, "Logging & updates"),
            (audio, "Audio"),
        ):
            self.settings_tabs.add(child, text=title)
        self.build_audio_settings(audio)
        top = ttk.Frame(radio)
        top.pack(fill="x")
        self.profile_choice = tk.StringVar()
        self.profile_combo = ttk.Combobox(
            top, textvariable=self.profile_choice, width=35, state="readonly"
        )
        self.profile_combo.pack(side="left")
        self.profile_combo.bind("<<ComboboxSelected>>", lambda _: self.load_profile())
        self.button(top, "New", lambda: self.new_profile(False)).pack(
            side="left", padx=8
        )
        self.button(top, "Clone", lambda: self.new_profile(True)).pack(side="left")
        self.profile_fields = {key: tk.StringVar() for key in ("Name",) + FIELDS}
        form = ttk.Frame(radio)
        form.pack(fill="x", pady=14)
        for row, (key, var) in enumerate(self.profile_fields.items()):
            self.label(form, key, style="Muted.TLabel").grid(
                row=row, column=0, sticky="w", pady=4, padx=(0, 24)
            )
            if key in ("Radio", "Login"):
                widget = ttk.Combobox(
                    form,
                    textvariable=var,
                    values=RADIO_CHOICES if key == "Radio" else ("User", "Admin"),
                    width=36,
                    state="readonly",
                )
            else:
                widget = ttk.Entry(
                    form,
                    textvariable=var,
                    width=39,
                    show="•" if key == "Password" else "",
                )
            widget.grid(row=row, column=1, sticky="w", pady=4)
        buttons = ttk.Frame(radio)
        buttons.pack(fill="x")
        self.save_profile_button = self.button(
            buttons, "Save connection", self.save_profile, style="Accent.TButton"
        )
        self.save_profile_button.pack(side="left")
        self.use_profile_button = self.button(buttons, "Use profile", self.use_profile)
        self.use_profile_button.pack(side="left", padx=8)
        self.delete_profile_button = self.button(buttons, "Delete", self.delete_profile)
        self.delete_profile_button.pack(side="left")
        self.label(
            radio,
            "Connection changes require disconnecting. Viewing this tab never interrupts a session.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=12)
        self.refresh_profiles()
        settings = load_settings()
        self.station_vars = {}
        fields = (
            ("Call sign", "callsign"),
            ("Maidenhead grid", "grid"),
            ("TX audio Hz", "tx_hz"),
            ("TX level %", "tx_level"),
            ("TX power W", "tx_power_w"),
            ("CQ period", "cq_period"),
        )
        for row, (label, key) in enumerate(fields):
            self.label(station, label, style="Muted.TLabel").grid(
                row=row, column=0, sticky="w", pady=7, padx=(0, 24)
            )
            var = tk.StringVar(value=str(settings[key]))
            self.station_vars[key] = var
            widget = (
                ttk.Combobox(
                    station,
                    textvariable=var,
                    values=("Even", "Odd"),
                    state="readonly",
                    width=29,
                )
                if key == "cq_period"
                else ttk.Entry(station, textvariable=var, width=32)
            )
            widget.grid(row=row, column=1, sticky="w", pady=7)
        for row, key, label in ((6, "qso_beep", "QSO saved beep"),):
            var = tk.BooleanVar(value=settings[key])
            self.station_vars[key] = var
            self.toggle_switch(station, label, var).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=6
            )
        self.save_station_button = self.button(
            station, "Save station settings", self.save_station, style="Accent.TButton"
        )
        self.save_station_button.grid(
            row=8, column=0, columnspan=2, sticky="w", pady=15
        )
        self.label(
            station,
            "Stop TX before changing identity or transmit parameters. Drafts stay here while you switch tabs.",
            style="Muted.TLabel",
            wraplength=780,
        ).grid(row=9, column=0, columnspan=3, sticky="w")
        self.digital_vars = {}
        display_options = ttk.Frame(digital)
        display_options.grid(row=0, column=0, sticky="nw", padx=(0, 36))
        automation = ttk.Frame(digital)
        automation.grid(row=0, column=1, sticky="nw")
        self.label(display_options, "Decode visibility", style="Muted.TLabel").pack(
            anchor="w", pady=(0, 12)
        )
        for key, label in (
            ("hide_worked", "Hide previous contacts on this band/mode"),
            ("show_all_decodes", "Show all decodes"),
            ("auto_indefinite", "Auto CQ indefinitely"),
        ):
            variable = tk.BooleanVar(value=settings[key])
            self.digital_vars[key] = variable
            self.toggle_switch(
                display_options,
                label,
                variable,
                lambda: self.save_digital(notify=False),
            ).pack(anchor="w", pady=8)
        self.label(
            display_options,
            "All decodes OFF: show CQs, your conversations and local TX.\nDirect callers remain eligible even when previous contacts are hidden.",
            style="Muted.TLabel",
            wraplength=410,
        ).pack(anchor="w", pady=14)
        self.label(automation, "Automation attempts", style="Muted.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 12)
        )
        for row, (key, (label, low, high)) in enumerate(DIGITAL_LIMITS.items(), 1):
            self.label(automation, label).grid(
                row=row, column=0, sticky="w", pady=7, padx=(0, 16)
            )
            variable = tk.StringVar(value=str(settings[key]))
            self.digital_vars[key] = variable
            ttk.Spinbox(
                automation, from_=low, to=high, textvariable=variable, width=5
            ).grid(row=row, column=1, pady=7)
        self.button(
            digital, "Save digital settings", self.save_digital, style="Accent.TButton"
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=18)
        self.label(
            digital,
            "Shared by FT8 and FT4. Visibility switches apply immediately; automation changes apply when next started.\nIndefinite Auto CQ repeats CQ/target rounds until stopped. RF and clock protections still apply. Zero targets means CQ-only rounds.",
            style="Muted.TLabel",
            wraplength=1000,
        ).grid(row=2, column=0, columnspan=2, sticky="w")
        self.logging_vars = {}
        fields = (
            ("Wavelog API URL", "wavelog_url"),
            ("Wavelog API key", "wavelog_key"),
            ("Wavelog Station ID", "wavelog_station"),
            ("QRZ API key", "qrz_key"),
        )
        for row, (label, key) in enumerate(fields):
            self.label(logging, label, style="Muted.TLabel").grid(
                row=row, column=0, sticky="w", padx=(0, 20), pady=5
            )
            var = tk.StringVar(value=settings[key])
            self.logging_vars[key] = var
            ttk.Entry(
                logging,
                textvariable=var,
                width=52,
                show="•" if key.endswith("_key") else "",
            ).grid(row=row, column=1, sticky="w", pady=5)
        toggles = ttk.Frame(logging)
        toggles.grid(row=4, column=0, columnspan=2, sticky="w", pady=7)
        for key, label in (
            ("wavelog_enabled", "Wavelog enabled"),
            ("qrz_enabled", "QRZ enabled"),
        ):
            var = tk.BooleanVar(value=settings[key])
            self.logging_vars[key] = var
            ttk.Checkbutton(toggles, text=label, variable=var).pack(
                side="left", padx=(0, 20)
            )
        actions = ttk.Frame(logging)
        actions.grid(row=5, column=0, columnspan=2, sticky="w", pady=8)
        self.button(
            actions, "Save logging settings", self.save_logging, style="Accent.TButton"
        ).pack(side="left")
        self.button(
            actions, "Test Wavelog", lambda: self.test_provider("wavelog")
        ).pack(side="left", padx=8)
        self.button(actions, "Test QRZ", lambda: self.test_provider("qrz")).pack(
            side="left"
        )
        self.provider_status = self.label(logging, "", style="Muted.TLabel")
        self.provider_status.grid(row=6, column=0, columnspan=2, sticky="w")
        updates = ttk.Frame(logging)
        updates.grid(row=0, column=2, rowspan=11, sticky="nw", padx=(30, 0))
        self.label(
            updates,
            "Application updates",
            font=(("Helvetica Neue" if is_macos() else "DejaVu Sans"), 12, "bold"),
        ).pack(anchor="w", pady=(0, 12))
        updatebar = ttk.Frame(updates)
        updatebar.pack(fill="x")
        self.button(updatebar, "Check for updates", self.update.check).pack(
            fill="x", pady=4
        )
        self.download_button = self.button(updatebar, "Download", self.update.download)
        self.download_button.pack(fill="x", pady=4)
        self.install_button = self.button(
            updatebar, "Install / restart", self.install_update
        )
        if is_macos():
            self.install_button.configure(text="Open downloaded DMG")
        self.install_button.pack(fill="x", pady=4)
        self.check_launch = tk.BooleanVar(
            value=self.store.read().get("check_updates", True)
        )
        ttk.Checkbutton(
            updates,
            text="Check for updates at launch",
            variable=self.check_launch,
            command=lambda: self.store.preference(
                "check_updates", self.check_launch.get()
            ),
        ).pack(anchor="w", pady=10)
        self.update_label = self.label(
            updates, "", style="Muted.TLabel", wraplength=260
        )
        self.update_label.pack(anchor="w", pady=8)
        self.update_progress = ttk.Progressbar(updates, maximum=1, length=260)
        self.update_progress.pack(fill="x")

    def build_audio_settings(self, frame):
        automatic = "Automatic (prefer USB)"
        self.mic_choices = {automatic: ""}
        saved = self.store.read().get("voice_device", "")
        if saved:
            self.mic_choices[saved] = saved
        self.mic_choice = self.tk.StringVar(value=saved or automatic)
        self.label(frame, "Voice microphone").pack(anchor="w")
        self.mic_combo = self.ttk.Combobox(
            frame,
            textvariable=self.mic_choice,
            state="readonly",
            values=list(self.mic_choices),
            width=54,
        )
        self.mic_combo.pack(anchor="w", pady=8, fill="x")
        self.mic_combo.configure(
            postcommand=lambda: self.safe(self.refresh_microphones)
        )
        buttons = self.ttk.Frame(frame)
        buttons.pack(anchor="w")
        self.button(buttons, "Refresh microphones", self.refresh_microphones).pack(
            side="left", padx=(0, 8)
        )
        self.button(
            buttons, "Save microphone", self.save_microphone, style="Accent.TButton"
        ).pack(side="left")
        self.label(
            frame,
            "Choose a connected internal or USB microphone. Disconnect before saving. "
            "Automatic prefers USB; a missing selected microphone prevents PTT.",
            style="Muted.TLabel",
            wraplength=540,
        ).pack(anchor="w", pady=12)

    def refresh_microphones(self):
        selected = self.mic_choices.get(self.mic_choice.get(), "")
        devices = capture_devices()
        choices = {"Automatic (prefer USB)": ""}
        choices.update({d.label: d.device for d in devices})
        if selected and selected not in choices.values():
            choices[selected + " (unavailable)"] = selected
        self.mic_choices = choices
        self.mic_combo.configure(values=list(choices))
        self.mic_choice.set(next(k for k, v in choices.items() if v == selected))
        self.notify(
            f"{len(devices)} microphone device(s) found"
            if devices
            else "No hardware microphones found"
        )

    def save_microphone(self):
        self.require_disconnected()
        selected = self.mic_choices[self.mic_choice.get()]
        if selected and selected not in {d.device for d in capture_devices()}:
            raise ValueError("Selected microphone unavailable; refresh microphones")
        self.store.preference("voice_device", selected)
        self.notify("Microphone saved")

    def refresh_profiles(self, select=None):
        data = self.store.read()
        self.profiles = {r["name"]: r for r in data["radios"]}
        self.profile_combo.configure(values=list(self.profiles))
        chosen = next(
            (r for r in data["radios"] if r["id"] == select), self.store.active(data)
        )
        self.profile_choice.set(chosen["name"])
        self.load_profile()

    def load_profile(self):
        radio = self.profiles[self.profile_choice.get()]
        self.edit_profile_id = radio["id"]
        self.profile_fields["Name"].set(radio["name"])
        for key in FIELDS:
            self.profile_fields[key].set(radio["connection"][key])

    def require_disconnected(self):
        if self.sessions.switching or self.sessions.mode is not None:
            raise ValueError(
                "Disconnect the radio session before changing its connection"
            )

    def new_profile(self, clone):
        new = self.store.add(self.edit_profile_id if clone else None)
        self.refresh_profiles(new)
        self.notify("Profile draft created; save it, then use it while disconnected")

    def save_profile(self):
        self.require_disconnected()
        values = [
            (
                self.profile_fields[key].get().strip()
                if key != "Password"
                else self.profile_fields[key].get()
            )
            for key in FIELDS
        ]
        self.app["connection"](values)
        self.store.update(
            self.edit_profile_id,
            name=self.profile_fields["Name"].get(),
            connection=dict(zip(FIELDS, values)),
        )
        self.refresh_profiles(self.edit_profile_id)
        self.notify("Radio profile saved")

    def use_profile(self):
        self.require_disconnected()
        self.store.select(self.edit_profile_id)
        self.notify("Active radio profile changed")

    def delete_profile(self):
        self.require_disconnected()
        if self.messagebox.askyesno(
            "Delete radio profile", "Delete this connection profile?", parent=self.root
        ):
            self.store.delete(self.edit_profile_id)
            self.refresh_profiles()

    def save_station(self):
        if self.sessions.armed:
            raise ValueError("Stop TX and tuning before saving station settings")
        settings = load_settings()
        settings.update({k: v.get() for k, v in self.station_vars.items()})
        settings["callsign"] = settings["callsign"].strip().upper()
        settings["grid"] = settings["grid"].strip().upper()
        validate_station(settings)
        save_settings(settings)
        self.notify("Station settings saved")

    def save_logging(self):
        if self.book.contact_sync.busy:
            raise ValueError("Wait for log sync before changing accounts")
        settings = load_settings()
        settings.update(
            {
                k: v.get().strip() if isinstance(v.get(), str) else v.get()
                for k, v in self.logging_vars.items()
            }
        )
        if settings["wavelog_url"] and not settings["wavelog_url"].startswith(
            "https://"
        ):
            raise ValueError("Wavelog URL must use HTTPS")
        save_settings(settings)
        self.notify("Logging settings saved; current radio session continues")

    def test_provider(self, service):
        self.provider_status.configure(text="Checking " + service.title() + "…")
        values = load_settings()
        self.provider_result = None

        def work():
            try:
                self.provider_result = test_service(service, values)
            except Exception as error:
                self.provider_result = (
                    type(error).__name__ + " · check settings/subscription"
                )

        threading.Thread(target=work, daemon=True).start()

    def install_update(self):
        if self.update.state == "done":
            self.restart = True
            self.close()
            return
        self.require_disconnected()
        if is_macos():
            if not self.update.updater.path:
                raise ValueError("Download a macOS update first")
            import subprocess

            subprocess.run(["/usr/bin/open", str(self.update.updater.path)], check=True)
            self.notify("Quit ICOMzero before replacing the app from the DMG")
            return
        from tkinter import simpledialog

        password = simpledialog.askstring(
            "Install update",
            "Linux administrator password:",
            show="•",
            parent=self.root,
        )
        if password is not None:
            self.update.install(password)

    def click_spectrum(self, event):
        rx = self.sessions.rx
        if (
            not rx
            or self.sessions.mode != "radio"
            or self.sessions.switching
            or not rx.busy()
            or not self.spectrum.edges
            or rx.radio_state.get("ptt")
            or rx.radio_state.get("ptt_pending")
            or rx.radio_state.get("tuner") == 2
        ):
            return
        width, height, waterfall_y = radio_plot_layout(
            self.radio_canvas.winfo_width(),
            self.radio_canvas.winfo_height(),
            self.current() == "cw",
        )
        if not (16 <= event.x < 16 + width and 8 <= event.y <= waterfall_y + height):
            return
        start, end = self.spectrum.edges
        step = rx.step
        target = start + (event.x - 16) * (end - start) / (width - 1)
        hz = int((target + step / 2) // step) * step
        self.safe(lambda: rx.tune(hz))
        self.radio_canvas.focus_set()

    def draw_spectrum(self):
        rx = self.sessions.rx
        if not rx or self.sessions.mode != "radio":
            return
        canvas = self.radio_canvas
        cw_view = self.current() == "cw"
        width, height, waterfall_y = radio_plot_layout(
            canvas.winfo_width(), canvas.winfo_height(), cw_view
        )
        scope = rx.scope if rx.scope and time.monotonic() - rx.scope[0] < 2 else None
        if scope is None:
            return
        hz = rx.displayed_frequency()
        segment = cw_segment(hz) if self.current() == "cw" else None
        zoom = (
            max(1, (scope[2] - scope[1] + 9999) // 10000) * self.zoom
            if segment
            else self.zoom
        )
        updated = self.spectrum.update(
            scope, hz, width, height, zoom, bounds=segment[1:] if segment else None
        )
        if self.spectrum.image is None:
            return
        # Keep data history running behind other tabs, without painting hidden widgets.
        if self.current() not in ("radio", "cw") or self.cw_expanded:
            self.plot_geometry = None
            return
        geometry = (width, height, cw_view)
        rebuilt = getattr(self, "plot_geometry", None) != geometry
        if rebuilt:
            canvas.delete("all")
            self.plot_geometry, self.plot_axis = geometry, None
            if not cw_view:
                for frac in (0, 0.25, 0.5, 0.75, 1):
                    x = 16 + frac * (width - 1)
                    canvas.create_line(x, 8, x, 94, fill="#29414e")
                for y in (24, 48, 72, 94):
                    canvas.create_line(16, y, 16 + width, y, fill="#20323e")
            self.scope_photo = self.ImageTk.PhotoImage(
                self.spectrum.image, master=self.root
            )
            self.plot_image = canvas.create_image(
                16, waterfall_y, image=self.scope_photo, anchor="nw"
            )
            self.plot_curve = canvas.create_line(
                0,
                0,
                1,
                1,
                fill=GREEN,
                width=1.3,
                state="hidden" if cw_view else "normal",
            )
            self.plot_marker = canvas.create_line(0, 0, 0, 0, fill="#edbf79", width=1)
        elif updated:
            self.scope_photo.paste(self.spectrum.image)
        if (rebuilt or updated) and not cw_view:
            levels = self.spectrum.levels
            # Received scope bins do not contain one independent sample per screen pixel.
            indices = np.linspace(0, width - 1, min(width, 512)).astype(int)
            coords = [
                v
                for x in indices
                for v in (16 + int(x), 94 - min(float(levels[x]), 160) * 0.52)
            ]
            canvas.coords(self.plot_curve, *coords)
        start, end = self.spectrum.edges
        current_band = segment or band_at(hz)
        axis = (start, end, current_band)
        if self.plot_axis != axis:
            self.plot_axis = axis
            canvas.delete("axis")
            for frac, anchor in ((0, "w"), (0.5, "center"), (1, "e")):
                text = f"{(start+frac*(end-start))/1e6:.4f} MHz"
                if frac == 0.5 and current_band:
                    name, low, high = current_band
                    text = f"{name}{' CW' if segment else ''} · {low/1e6:g}–{high/1e6:g} MHz · Region 2"
                canvas.create_text(
                    16 + frac * (width - 1),
                    waterfall_y + 8 + height,
                    text=text,
                    anchor=anchor,
                    fill=MUTED,
                    font=(("Helvetica Neue" if is_macos() else "DejaVu Sans"), 10),
                    tags="axis",
                )
            guides = (
                tuple(
                    (segment[0], edge, kind)
                    for edge, kind in ((segment[1], "start"), (segment[2], "end"))
                    if start <= edge <= end
                )
                if segment
                else visible_edges(start, end)
            )
            for name, edge, kind in guides:
                x = 16 + (edge - start) * (width - 1) / (end - start)
                color = "#62d6ab" if kind == "start" else "#ef8a86"
                canvas.create_line(
                    x,
                    8,
                    x,
                    waterfall_y + height,
                    fill=color,
                    width=2,
                    dash=(4, 3),
                    tags="axis",
                )
                canvas.create_text(
                    x + (4 if kind == "start" else -4),
                    10,
                    text=f"{name} {kind}",
                    anchor="nw" if kind == "start" else "ne",
                    fill=color,
                    font=(
                        ("Helvetica Neue" if is_macos() else "DejaVu Sans"),
                        10,
                        "bold",
                    ),
                    tags="axis",
                )
        if hz and start <= hz <= end:
            x = 16 + (hz - start) * (width - 1) / (end - start)
            canvas.coords(self.plot_marker, x, 8, x, waterfall_y + height)
            canvas.itemconfigure(self.plot_marker, state="normal")
        else:
            canvas.itemconfigure(self.plot_marker, state="hidden")

    def refresh_cw(self):
        if not self.sessions.cw or not self.cw_on.get():
            return
        from cw import Scrollback

        if not hasattr(self, "cw_history"):
            self.cw_history = Scrollback(columns=120, rows=5)
        state = self.sessions.cw.snapshot()
        self.cw_history.update(
            state.get("text", ""),
            (id(self.sessions.cw), state.get("revision")),
            state.get("offset", 0),
        )
        text = self.cw_history.text
        if text != getattr(
            self, "cw_contents", None
        ) or self.cw_history.start != getattr(self, "cw_text_start", None):
            old = getattr(self, "cw_contents", "")
            drop = self.cw_history.start - getattr(
                self, "cw_text_start", self.cw_history.start
            )
            self.cw_contents, self.cw_text_start = text, self.cw_history.start
            bottom = self.cw_text.yview()[1] >= 0.98
            position = self.cw_text.yview()[0]
            self.cw_text.configure(state="normal")
            if 0 < drop <= len(old):
                self.cw_text.delete("1.0", f"1.0+{drop}c")
                old = old[drop:]
            elif drop:
                old = ""
                self.cw_text.delete("1.0", "end")
            prefix = len(old) if text.startswith(old) else 0
            if not prefix:
                while prefix < min(len(old), len(text)) and old[prefix] == text[prefix]:
                    prefix += 1
            if prefix < len(old):
                self.cw_text.delete(f"1.0+{prefix}c", "end-1c")
            if prefix < len(text):
                self.cw_text.insert("end-1c", text[prefix:])
            self.cw_text.configure(state="disabled")
            self.cw_text.see("end") if bottom else self.cw_text.yview_moveto(position)
        label = (
            f"CW · {state.get('pitch') or '—'} Hz · {state.get('wpm') or '—'} WPM"
            if self.cw_on.get()
            else "CW decoder off"
        )
        self.cw_label.configure(text=label)

    def refresh_decodes(self):
        s = self.sessions
        if not s.decoder:
            return
        messages = s.history.messages
        key = tuple((m.key, m.snr) for m in messages)
        if key != self.last_decodes:
            self.last_decodes = key
            selected = self.decode_tree.selection()
            following = not selected and self.decode_tree.yview()[1] >= 0.98
            position = self.decode_tree.yview()[0]
            wanted = []
            new = {}
            settings = load_settings()
            own = settings["callsign"]
            for i, m in enumerate(messages):
                iid = "d" + hashlib.sha1(repr(m.key).encode()).hexdigest()
                wanted.append(iid)
                new[iid] = m
                tag = (
                    "tx"
                    if m.local_tx
                    else (
                        "own"
                        if m.involves(own)
                        else (
                            "activation"
                            if activation_cq(m)
                            else ("alternate" if i % 2 else "")
                        )
                    )
                )
                values = (
                    datetime.fromtimestamp(
                        m.slot * protocol(getattr(s, "digital_mode", "FT8")).period,
                        timezone.utc,
                    ).strftime("%H:%M:%S"),
                    m.hz,
                    m.text,
                    "TX" if m.local_tx else f"{m.snr:+d}",
                    short_country(message_country(m)),
                )
                if self.decode_tree.exists(iid):
                    self.decode_tree.item(iid, values=values, tags=(tag,))
                else:
                    self.decode_tree.insert(
                        "", "end", iid=iid, values=values, tags=(tag,)
                    )
            for iid in set(self.decode_rows) - set(new):
                if self.decode_tree.exists(iid):
                    self.decode_tree.delete(iid)
            for i, iid in enumerate(wanted):
                self.decode_tree.move(iid, "", i)
            self.decode_rows = new
            if selected and selected[0] in new:
                self.decode_tree.selection_set(selected[0])
                self.decode_tree.yview_moveto(position)
            elif following:
                self.follow_decodes()
            else:
                self.decode_tree.yview_moveto(position)
        _, status, progress = s.decoder.snapshot()
        self.ft8_progress.configure(
            value=progress,
            style=(
                "TX.Horizontal.TProgressbar"
                if s.rx.radio_state.get("ptt")
                else "Horizontal.TProgressbar"
            ),
        )
        if s.band_required:
            info = (
                "Choose a designated "
                + getattr(s, "digital_mode", "FT8")
                + " band above before receive setup or tuning"
            )
        elif s.station:
            info = (
                s.station.status + "  ·  " + s.station.clock_status + "  ·  " + status
            )
        else:
            info = status
        recovering = bool(s.station and getattr(s.station, "recovering", False))
        active_action = getattr(s.station, "automation_action", None)
        for action, (button, label) in getattr(self, "automation_buttons", {}).items():
            active = action == active_action
            button.configure(
                text=(("⟳ " if recovering else "● ") if active else "") + label,
                style=(
                    ("RecoveryMode.TButton" if recovering else "ActiveMode.TButton")
                    if active
                    else "TButton"
                ),
            )
        if s.rx.radio_state.get("telemetry_wait") and not recovering:
            info += "  ·  Waiting for meter replies"
        self.ft8_info.configure(text=info)
        if s.dial:
            name = next((name for name, hz in s.bands() if hz == s.dial), "")
            if name:
                self.ft8_band.set(name)
        self.ft8_bands.configure(values=[name for name, _ in s.bands()])
        if self.qso_source is not s.station:
            self.qso_source = s.station
            self.saved_revision = 0
        if s.station and s.station.qso_revision != self.saved_revision:
            self.saved_revision = s.station.qso_revision
            if s.station.saved_qso:
                self.notify("✓ QSO saved · " + s.station.saved_qso["call"])
                self.alerts.send(
                    "QSO logged",
                    "Contact with "
                    + s.station.saved_qso["call"]
                    + " saved to the onboard log",
                )

    def tick(self):
        try:
            if self.closing:
                return
            s = self.sessions
            s.tick()
            if time.monotonic() - self.map_ingest_at >= 1:
                self.map_ingest_at = time.monotonic()
                if self.map_reports.worker and s.mode == "ft8" and s.decoder:
                    self.map_reports.add_decodes(
                        s.decoder.snapshot()[0], s.dial, s.digital_mode
                    )
            if self.current() == "map":
                self.map_view.refresh(load_settings())
            rx = s.rx
            if self.ptt_inputs:
                if self.current() == "radio" and s.mode == "radio" and rx:
                    rx.voice.heartbeat()
                else:
                    self.voice_release()
            voice = rx.voice if rx and s.mode == "radio" else None
            voice_ui = (
                voice.status if voice else "Microphone required",
                bool(voice and voice.state == "tx"),
                bool(
                    rx
                    and s.mode == "radio"
                    and not s.switching
                    and rx.busy()
                    and rx.radio_state.get("profile", DEFAULT_PROFILE).get("transmit")
                ),
            )
            if voice_ui != getattr(self, "last_voice_ui", None):
                self.voice_label.configure(
                    text=voice_ui[0], foreground=RED if voice_ui[1] else MUTED
                )
                self.ptt_button.configure(
                    text=(
                        "● Transmitting · release" if voice_ui[1] else "● Hold P · Talk"
                    ),
                    style="Danger.TButton" if voice_ui[1] else "Accent.TButton",
                    state="normal" if voice_ui[2] else "disabled",
                )
                self.last_voice_ui = voice_ui
            self.refresh_tabs()
            if s.switching:
                label = "Switching radio session…"
            elif rx:
                label = (
                    (
                        getattr(s, "digital_mode", "FT8")
                        if s.mode == "ft8"
                        else s.mode.upper()
                    )
                    + " · "
                    + rx.status
                )
            else:
                label = "No radio session · " + self.store.active()["name"]
            self.session_label.configure(text=label)
            self.radio_connect.configure(
                text="Disconnect" if s.mode == "radio" else "Connect Radio",
                state="disabled" if s.switching else "normal",
            )
            self.ft8_connect.configure(
                text=(
                    "Disconnect"
                    if s.mode == "ft8"
                    else "Connect " + getattr(s, "digital_mode", "FT8")
                ),
                state="disabled" if s.switching else "normal",
            )
            disconnected = not s.switching and s.mode is None
            for button in (
                self.save_profile_button,
                self.use_profile_button,
                self.delete_profile_button,
            ):
                button.configure(state="normal" if disconnected else "disabled")
            self.save_station_button.configure(
                state="disabled" if s.armed else "normal"
            )
            fault = rx.radio_state.get("tx_fault") if rx else None
            connection_error = (
                rx.status
                if rx
                and rx.status.startswith(
                    (
                        "Reconnecting",
                        "Connection failed",
                        "Connection error",
                        "Radio control",
                        "Radio disconnected",
                    )
                )
                else ""
            )
            station_error = ""
            if s.station:
                status = str(s.station.status)
                if any(
                    word in status.lower()
                    for word in (
                        "blocked",
                        "failed",
                        "not confirmed",
                        "telemetry lost",
                        "timed out",
                        "clock not synchronized",
                        "could not be verified",
                    )
                ):
                    station_error = status
            recovering = bool(s.station and getattr(s.station, "recovering", False))
            if recovering and (not fault or telemetry_fault(fault)):
                fault = None
                connection_error = station_error = ""
            error = fault or s.error or connection_error or station_error
            if error and error != self.alert_error:
                self.alerts.send("ICOMzero error", str(error), error=True)
            self.alert_error = error
            if recovering and not fault:
                self.notice.configure(text=s.station.status, foreground="#e6c273")
            elif fault:
                self.notice.configure(text="TX stopped · " + str(fault), foreground=RED)
            elif s.error:
                self.notice.configure(text=s.error, foreground=RED)
            elif time.monotonic() > self.toast_until:
                self.notice.configure(
                    text="Ctrl+1–7 tabs · Ctrl+Space stop TX · Ctrl+Q quit",
                    foreground=MUTED,
                )
            if rx and not s.switching:
                hz = rx.displayed_frequency()
                if s.mode == "radio":
                    if (
                        getattr(self, "cw_pending", False)
                        and self.current() == "cw"
                        and rx.busy()
                        and not rx.radio_state.get("ptt")
                        and not rx.radio_state.get("ptt_pending")
                        and hz
                    ):
                        self.cw_pending = False
                        segment = cw_segment(hz)
                        if segment and not segment[1] <= hz < segment[2]:
                            target = dict(
                                presets(
                                    rx.radio_state.get("profile", DEFAULT_PROFILE),
                                    cw=True,
                                )
                            ).get(segment[0])
                            if target:
                                rx.tune(target)
                        rx.command("mode", 3)
                        rx.play_audio, rx.muted = True, False
                        self.muted.set(False)
                    if self.current() == "cw":
                        self.cw_tx_status.configure(
                            text=rx.radio_state.get(
                                "cw_status", "Text keyer · IC-7300MK2"
                            ),
                            foreground=(
                                RED if rx.radio_state.get("cw_active") else MUTED
                            ),
                        )
                    self.frequency.configure(
                        text=f"{hz/1e6:.6f} MHz" if hz else "Connecting…"
                    )
                    radio_mode = {
                        0: "LSB",
                        1: "USB",
                        2: "AM",
                        3: "CW",
                        4: "RTTY",
                        5: "FM",
                        7: "CW-R",
                        8: "RTTY-R",
                    }.get(rx.radio_state.get("mode"), "USB")
                    if self.radio_mode.get() != radio_mode:
                        self.radio_mode.set(radio_mode)
                    bands = presets(
                        rx.radio_state.get("profile", DEFAULT_PROFILE),
                        cw=self.current() == "cw"
                        or rx.radio_state.get("mode") in (3, 7),
                    )
                    options = tuple(name for name, _ in bands)
                    if options != getattr(self, "radio_band_options", None):
                        self.radio_band_options = options
                        self.radio_band_combo.configure(values=options)
                    self.refresh_cw()
                    self.draw_spectrum()
                elif s.mode == "ft8":
                    self.refresh_decodes()
                state = rx.radio_state
                if state.get("ptt") or s.armed:
                    now = time.monotonic()
                    swr = fresh_meter(state, "swr", now)
                    watts = fresh_meter(state, "watts", now)
                    self.state_label.configure(
                        text=(
                            ("TX" if state.get("ptt") else "● Armed")
                            + f"  SWR {swr:.1f}"
                            if swr is not None
                            else ("TX" if state.get("ptt") else "● Armed")
                        ),
                        foreground=RED,
                    )
                    if watts is not None:
                        self.state_label.configure(
                            text=self.state_label.cget("text") + f"  {watts:.0f} W"
                        )
                else:
                    self.state_label.configure(text="Receive only", foreground=MUTED)
            else:
                self.state_label.configure(
                    text="Switching…" if s.switching else "Ready", foreground=MUTED
                )
            if self.current() == "log":
                self.refresh_log()
            if time.monotonic() - self.last_summary > 1:
                self.last_summary = time.monotonic()
                self.log_status.configure(
                    text=self.book.contact_sync.status
                    + "   ·   "
                    + " · ".join(self.book.summary())
                )
            if getattr(self, "provider_result", None) is not None:
                self.provider_status.configure(text=self.provider_result)
            state = self.update.state
            self.refresh_update_status()
            self.update_label.configure(
                text="Update: "
                + state
                + (" · " + self.update.error if self.update.error else "")
            )
            self.download_button.configure(
                state="normal" if state == "available" else "disabled"
            )
            self.install_button.configure(
                text="Restart app" if state == "done" else "Install update",
                state=(
                    "normal"
                    if state == "done" or (state == "ready" and disconnected)
                    else "disabled"
                ),
            )
            self.update_progress.configure(
                value=(
                    self.update.received / self.update.total if self.update.total else 0
                )
            )
        except Exception as error:
            self.last_tick_error = type(error).__name__
            self.notify("Interface update: " + type(error).__name__, error=True)
        finally:
            if not self.closing:
                self.next_tick = self.root.after(80, self.tick)

    def focus_path(self):
        # Native ttk popdowns have Tcl paths but no Python widget object.
        # focus_get/focus_displayof attempt nametowidget and raise KeyError.
        if self.closing:
            return ""
        try:
            return str(self.root.tk.call("focus", "-displayof", self.root._w))
        except self.tk.TclError:
            return ""

    def check_focus(self):
        if self.closing:
            return
        if not self.focus_path():
            self.voice_release(immediate=True)
            for callback in self.releases.values():
                self.root.after_cancel(callback)
            self.releases.clear()
            self.held.clear()

    def key_release(self, event):
        identity = event.keycode
        if identity in self.releases:
            self.root.after_cancel(self.releases.pop(identity))

        def finish():
            self.releases.pop(identity, None)
            kind = self.held.pop(identity, None)
            if kind == "ptt":
                self.voice_release("keyboard")

        self.releases[identity] = self.root.after(12, finish)

    def key_press(self, event):
        identity = event.keycode
        if identity in self.releases:
            self.root.after_cancel(self.releases.pop(identity))
        repeated = identity in self.held
        prior = self.held.get(identity)
        self.held[identity] = prior or "ordinary"
        control = bool(event.state & (4 | (8 if is_macos() else 0)))
        if (
            event.keysym == "F11"
            or (control and event.keysym == "Return")
            or prior == "fullscreen"
        ):
            if not repeated:
                self.root.attributes(
                    "-fullscreen", not self.root.attributes("-fullscreen")
                )
            self.held[identity] = "fullscreen"
            return "break"
        if control and event.keysym.lower() == "q":
            self.close()
            return "break"
        if control and (
            event.keysym == "space" or (is_macos() and event.keysym == "period")
        ):
            self.safe(self.sessions.stop_tx)
            return "break"
        if control and event.keysym in ("1", "2", "3", "4", "5", "6", "7"):
            self.tabs.select(int(event.keysym) - 1)
            return "break"
        if control and event.keysym in ("Tab", "ISO_Left_Tab"):
            if not repeated:
                self.tabs.select(
                    (self.tabs.index("current") + (-1 if event.state & 1 else 1))
                    % len(self.frames)
                )
            return "break"
        if self.closing:
            return "break"
        if event.keysym in ("Return", "space") and isinstance(
            getattr(event.widget, "tab_key", None), str
        ):
            if not repeated:
                self.tabs.select(self.frames[event.widget.tab_key])
            return "break"
        kind = event.widget.winfo_class()
        if (
            kind == "Text"
            and event.widget is self.cw_text
            and event.keysym.lower() == "w"
            and not control
        ):
            if not repeated:
                self.disable_cw()
            return "break"
        if kind in (
            "Entry",
            "TEntry",
            "Text",
            "TCombobox",
            "Spinbox",
            "TSpinbox",
            "TNotebook",
        ):
            return None
        view = self.current()
        if (
            view == "map"
            and event.keysym == "Return"
            and self.sessions.rx
            and self.sessions.rx.radio_state.get("tx_fault")
        ):
            self.safe(
                lambda: (
                    self.sessions.action("clear_fault")
                    if self.sessions.mode == "ft8"
                    else self.sessions.rx.command("clear_fault")
                )
            )
            return "break"
        if (
            view in ("ft8", "ft4")
            and event.keysym == "Return"
            and self.sessions.rx
            and self.sessions.rx.radio_state.get("tx_fault")
        ):
            self.safe(lambda: self.sessions.action("clear_fault"))
            return "break"
        if kind in ("TButton", "Button") and event.keysym == "Return":
            if not repeated:
                event.widget.invoke()
            return "break"
        if view in ("ft8", "ft4") and event.keysym == "Return" and repeated:
            return "break"
        if view not in ("radio", "cw"):
            return None
        if view == "radio" and event.keysym.lower() == "p" and not control:
            self.held[identity] = "ptt"
            if not repeated:
                self.safe(lambda: self.voice_press("keyboard"))
            return "break"
        if (
            event.keysym == "Return"
            and self.sessions.rx
            and self.sessions.rx.radio_state.get("tx_fault")
        ):
            self.safe(lambda: self.sessions.rx.command("clear_fault"))
            return "break"
        if control and event.keysym in ("Up", "Down"):
            if not repeated:
                self.change_zoom(1 if event.keysym == "Up" else -1)
            return "break"
        if control and event.keysym in ("Left", "Right"):
            self.volume.set(
                min(
                    100,
                    max(0, self.volume.get() + (5 if event.keysym == "Right" else -5)),
                )
            )
            self.muted.set(False)
            self.set_audio()
            return "break"
        if control and event.keysym.lower() == "m":
            if not repeated:
                self.muted.set(not self.muted.get())
                self.set_audio()
            return "break"
        if event.keysym in ("Left", "Right"):
            now = time.monotonic()
            if now - self.last_tune > 0.085:
                self.tune(-1 if event.keysym == "Left" else 1)
                self.last_tune = now
            return "break"
        if event.keysym in ("Up", "Down") and self.cw_on.get():
            self.cw_text.yview_scroll(-1 if event.keysym == "Up" else 1, "units")
            return "break"
        if not control and not repeated:
            key = event.keysym.lower()
            if key == "w":
                self.cw_on.set(not self.cw_on.get())
                self.cw_changed()
                return "break"
            if key == "n":
                self.safe(lambda: self.radio_command("nr"))
                return "break"
            if key == "t":
                self.safe(lambda: self.radio_command("tuner"))
                return "break"
            if key == "m":
                self.radio_mode.set("USB" if self.radio_mode.get() == "LSB" else "LSB")
                self.safe(self.set_mode)
                return "break"
            if key == "b":
                self.radio_band_combo.focus_set()
                return "break"
            if key == "s":
                self.tabs.select(self.frames["settings"])
                return "break"
        if event.keysym == "Return":
            if not repeated:
                self.safe(lambda: self.connect("radio"))
            return "break"
        return None

    def close(self):
        self.voice_release(immediate=True)
        if self.closing:
            return
        self.closing = True
        if self.audio_save:
            self.root.after_cancel(self.audio_save)
            self.save_audio()
        self.session_label.configure(text="Stopping session…")

        def stop():
            try:
                self.sessions.close()
            except Exception:
                self.sessions.stop_tx()
            finally:
                self.map_reports.close()

        self.stop_worker = threading.Thread(target=stop, daemon=True)
        self.stop_worker.start()
        self.root.after(80, self.finish_close)

    def finish_close(self):
        if self.stop_worker.is_alive() or self.update.state == "installing":
            self.root.after(80, self.finish_close)
            return
        self.update.cancel()
        self.book.close()
        self.alerts.close()
        self.root.destroy()

    def run(self):
        import signal

        # Tk reports exceptions raised inside callbacks instead of necessarily
        # leaving mainloop. Signals must explicitly start orderly async closure.
        previous = {
            sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)
        }
        for sig in previous:
            signal.signal(sig, lambda *_: self.root.after_idle(self.close))
        try:
            try:
                self.root.mainloop()
            except KeyboardInterrupt:
                self.close()
                self.root.mainloop()
        finally:
            if not self.closing:
                self.close()
                self.root.mainloop()
            for sig, handler in previous.items():
                signal.signal(sig, handler)
        if getattr(self, "restart", False):
            import os, sys

            args = (
                [sys.executable, "--desktop"]
                if getattr(sys, "frozen", False)
                else [sys.executable, self.app["__file__"], "--desktop"]
            )
            os.execv(sys.executable, args)
