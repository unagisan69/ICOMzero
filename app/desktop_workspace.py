"""Desktop digital operating workspace. All RF actions go through DesktopApp."""

import math
import time
from datetime import datetime, timezone
import numpy as np
from PIL import Image, ImageDraw
from countries import country, message_country, short_country
from desktop_theme import BG, PANEL, CARD, GREEN, MUTED, RED, TEXT
from digital import protocol
from ft8log import (
    WORKED_WINDOWS,
    load_settings,
    save_settings,
    set_worked_window,
    worked_window,
)
from ft8qso import call_fields
from propagation import locator, distance
from runtime import is_macos

LINE = "#263644"
GOLD = "#ffc884"
SANS = "Helvetica Neue" if is_macos() else "DejaVu Sans"
MONO = "Menlo" if is_macos() else "DejaVu Sans Mono"


def heading(home, target):
    if not home or not target or home == target:
        return None
    a, b, c, d = map(math.radians, (*home, *target))
    east = math.sin(d - b) * math.cos(c)
    north = math.cos(a) * math.sin(c) - math.sin(a) * math.cos(c) * math.cos(d - b)
    return round(math.degrees(math.atan2(east, north))) % 360


def station_grid(message, history):
    call, tail = call_fields(message)
    for grid in [tail] + [
        call_fields(m)[1]
        for m in reversed(history)
        if not m.local_tx and call_fields(m)[0] == call
    ]:
        if len(grid) >= 4 and grid != "RR73" and locator(grid):
            return grid
    return ""


HINTS = {
    "Sync log": "Synchronize contacts with the configured log services.",
    "+ New entry": "Record a contact manually.",
    "Test Wavelog": "Check the configured Wavelog connection.",
    "Wavelog enabled": "Submit new logged contacts to Wavelog.",
    "QRZ enabled": "Submit new logged contacts to QRZ.",
    "Export…": "Save contacts to a log file.",
    "Send line": "Transmit the entered text in Morse code.",
    "Download": "Download the available update without installing it.",
    "Open downloaded DMG": "Open the downloaded Mac installer disk image.",
    "Install / restart": "Install the downloaded release and restart the app.",
    "Save logging settings": "Save upload destinations and credentials.",
    "Save station settings": "Save the station identity and transmit settings.",
    "Save digital settings": "Apply visibility filters and automatic calling limits.",
    "Save contact": "Save the entered contact to the log.",
    "Cancel": "Close without saving changes.",
    "Check for updates at launch": "Look for new releases when the app starts.",
    "Auto CQ": "Call CQ repeatedly and handle replies automatically. Stop TX ends calling.",
    "Call CQ": "Transmit a general call in the next available slot.",
    "Reply": "Continue the exchange with the sender of the selected message.",
    "Auto": "Let the sequencer choose the TX audio offset again.",
    "+": "Raise the TX audio offset by 10 Hz.",
    "−": "Lower the TX audio offset by 10 Hz.",
    "Tune": "Run the antenna tuner. This transmits a carrier.",
    "Tune antenna": "Run the antenna tuner. This transmits a carrier.",
    "Tune ATU (RF)": "Run the antenna tuner. This transmits a carrier.",
    "Find": "Search visible messages and locations. Press Escape to clear the search.",
    "All": "Show all messages allowed by your decode visibility settings.",
    "CQ": "Show received CQ calls only.",
    "To me": "Show received messages addressed to your callsign.",
    "↓  Follow newest": "Clear the selected station and jump to the newest decode.",
    "■ Stop TX": "Stop transmitting and cancel automatic calling. Shortcut: Ctrl+Space.",
    "Stop on radio": "Monitor only. Use Stop on the radio to end transmission.",
    "Mute": "Silence local playback without stopping reception.",
    "Unmute": "Restore local receiver audio.",
    "Disconnect": "End this radio session.",
    "Pair Remote": "Pair this computer using the code displayed on the radio.",
    "NR": "Toggle receiver noise reduction.",
    "− Tune": "Tune down by one frequency step.",
    "+ Tune": "Tune up by one frequency step.",
    "Zoom −": "Show a wider frequency range.",
    "Zoom +": "Magnify the frequency scale around the tuned signal.",
    "Show all decodes": "Include exchanges between other stations in Band activity.",
    "Auto CQ indefinitely": "Keep calling beyond the ordinary attempt limit until stopped.",
    "Refresh": "Reload the contact log.",
    "Edit": "Edit the selected contact.",
    "Clone": "Create a copy of the selected radio profile.",
    "New": "Create a radio connection profile.",
    "Use profile": "Make the selected profile active for your next connection.",
    "Retry uploads": "Retry submitting contacts waiting in the upload queue.",
    "Previous": "Show the previous page of contacts.",
    "Next": "Show the next page of contacts.",
    "Import…": "Import contacts from a log file.",
    "Export local…": "Save local contacts to a file.",
    "Sync local": "Synchronize the local contact log.",
    "Test QRZ": "Check the configured QRZ connection.",
    "Check for updates": "Check for a newer published desktop release.",
    "Copy diagnostics": "Copy troubleshooting information to the clipboard.",
    "Save connection": "Save the connection details for this radio profile.",
    "Save microphone": "Use the selected audio input for voice transmission.",
    "Refresh microphones": "Scan again for available audio inputs.",
    "Close CW": "Return to the radio view.",
    "Expand CW": "Give the CW decoder more space.",
    "■ Stop CW": "Stop sending Morse code.",
    "● Hold P · Talk": "Hold P or press and hold this button to transmit voice.",
}


class HoverHelp:
    """One delayed, in-window hint. Never move focus or grab the keyboard."""

    def install_help(self):
        self.tip_timer = None
        self.tip = self.tk.Label(
            self.root,
            bg="#243645",
            fg=TEXT,
            padx=10,
            pady=6,
            font=(SANS, -12),
            wraplength=315,
            justify="left",
            highlightthickness=1,
            highlightbackground="#455a6b",
            takefocus=False,
        )
        self.hints = {
            self.device: "Open radio profiles and connection settings.",
            self.version_button: "Open update settings and check the installed version.",
            self.audio_plot: "Click the waterfall to set the TX offset. The amber marker is TX. The selected station is RX.",
            self.ft8_bands: "Select a digital band. Automatic antenna tuning may transmit.",
            self.radio_band_combo: "Choose a band for the radio.",
            self.mode_combo: "Choose the radio modulation mode.",
            self.step_combo: "Set the frequency change for each tuning step.",
            self.profile_combo: "Select the radio profile to view or edit.",
            self.decode_search: "Filter by message, callsign or location. Escape clears the search.",
            self.worked: "Hide stations logged on this band and mode in the past 24 hours or at any time.",
            self.notice: "Show the complete station and session status.",
        }
        if hasattr(self, "mic_combo"):
            self.hints[self.mic_combo] = (
                "Select an input device for voice transmission."
            )
        for key, description in zip(
            ("radio", "cw", "ft8", "ft4", "map", "log", "settings"),
            (
                "Tune the receiver and use voice controls.",
                "Open Morse code decoding and keying.",
                "Open FT8. Automatic tuning may transmit.",
                "Open FT4. Automatic tuning may transmit.",
                "View received stations on the propagation map.",
                "Browse the contact log.",
                "Configure the radio, station, digital modes, logging and audio.",
            ),
        ):
            self.hints[self.nav_items[key]] = description
        self.root.bind_class(self.tag, "<Enter>", self.start_hint, add="+")
        for event in (
            "<Leave>",
            "<ButtonPress>",
            "<KeyPress>",
            "<Unmap>",
            "<MouseWheel>",
        ):
            self.root.bind_class(self.tag, event, self.hide_hint, add="+")

    def hide_hint(self, event=None):
        if self.tip_timer is not None:
            self.root.after_cancel(self.tip_timer)
            self.tip_timer = None
        if self.tip.winfo_manager():
            self.tip.place_forget()

    def hint_text(self, widget):
        if widget in self.hints:
            return self.hints[widget]
        if hasattr(widget, "option_hint"):
            return widget.option_hint
        kind = widget.winfo_class()
        if kind in ("TButton", "TCheckbutton", "TRadiobutton", "Button"):
            text = str(widget.cget("text")).strip()
            if text == "Call CQ" and widget.master is self.cw_tx_bar:
                return "Send a CQ call in Morse code."
            if widget is self.call_button:
                return (
                    "Start a call to the selected sender using the current TX offset."
                )
            if text == "•••":
                return (
                    "POTA calling, " if not self.remote else ""
                ) + "Record selected QSO and Clear warning."
            if "Auto CQ" in text and text != "Auto CQ":
                return "Stop automatic CQ and cancel queued calls."
            if text.startswith("Connect"):
                return "Connect to the active radio profile." + (
                    " Automatic tuning may transmit."
                    if widget is self.ft8_connect
                    else ""
                )
            if text == "Delete":
                return (
                    "Delete the selected radio profile."
                    if widget is self.delete_profile_button
                    else "Delete the selected contact."
                )
            if text in HINTS:
                return HINTS[text]
            if kind in ("TCheckbutton", "TRadiobutton"):
                return "Toggle " + text.lower() + "."
            return text.rstrip("…") + "."
        if kind in ("TEntry", "TSpinbox", "TCombobox"):
            if kind == "TCombobox" and "Last 24 hours" in widget.cget("values"):
                return self.hints[self.worked]
            var = str(widget.cget("textvariable"))
            if var == str(self.search):
                return "Filter the contact log by callsign."
            for name, value in self.map_view.filters.items():
                if var == str(value):
                    return {
                        "minutes": "Show reports from this many minutes ago to now.",
                        "source": "Choose which reception reports to plot.",
                        "band": "Filter map reports by band.",
                        "mode": "Filter map reports by mode.",
                    }[name]
            if var == str(self.cw_wpm):
                return "Set Morse transmission speed in words per minute."
            if var == str(self.cw_power):
                return "Set CW transmit power in watts."
            grid = widget.grid_info()
            if grid:
                for label in widget.master.grid_slaves(row=grid["row"], column=0):
                    if label.winfo_class() == "TLabel":
                        title = str(label.cget("text")).rstrip(":")
                        return (
                            "Set "
                            + title
                            + (
                                "."
                                if kind != "TSpinbox"
                                else f" ({widget.cget('from')}–{widget.cget('to')})."
                            )
                        )
            if kind == "TCombobox":
                return "Select a value from the list."
        if kind == "TScale":
            if str(widget.cget("variable")) == str(self.mic_level):
                return "Adjust microphone input level for voice transmission."
            return "Adjust local playback volume."

    def start_hint(self, event):
        self.hide_hint()
        widget = event.widget
        if not isinstance(widget, self.tk.Misc):
            return
        text = self.hint_text(widget)
        if not text:
            return

        def show():
            self.tip_timer = None
            if not widget.winfo_exists() or not widget.winfo_ismapped():
                return
            x, y = self.root.winfo_pointerxy()
            if self.root.winfo_containing(x, y) is not widget:
                return
            self.tip.configure(text=text)
            x -= self.root.winfo_rootx()
            y -= self.root.winfo_rooty()
            w, h = self.tip.winfo_reqwidth(), self.tip.winfo_reqheight()
            if y + 22 + h > self.root.winfo_height():
                y -= h + 12
            else:
                y += 22
            self.tip.place(
                x=max(4, min(x + 8, self.root.winfo_width() - w - 4)), y=max(4, y)
            )
            self.tip.lift()

        self.tip_timer = self.root.after(550, show)

    def gear_icon(self, color):
        if not hasattr(self, "gears"):
            self.gears = {}
        if color not in self.gears:
            image = Image.new("RGBA", (96, 96))
            draw = ImageDraw.Draw(image)
            points = []
            for tooth in range(8):
                for turn, radius in (
                    (-0.43, 31),
                    (-0.25, 34),
                    (-0.18, 43),
                    (0.18, 43),
                    (0.25, 34),
                    (0.43, 31),
                ):
                    angle = (tooth + turn) * math.pi / 4
                    points.append(
                        (48 + radius * math.cos(angle), 48 + radius * math.sin(angle))
                    )
            draw.polygon(points, fill=color)
            draw.ellipse((31, 31, 64, 64), fill=(0, 0, 0, 0))
            self.gears[color] = self.ImageTk.PhotoImage(
                image.resize((24, 24), Image.Resampling.LANCZOS), master=self.root
            )
        return self.gears[color]


class DesktopWorkspace(HoverHelp):
    def build_chrome(self):
        tk, ttk, style = self.tk, self.ttk, self.style
        self.tint = "#123146" if self.remote else "#12332f"
        style.configure(".", font=(SANS, -13))
        style.configure("Pages.TNotebook", borderwidth=0, background=BG)
        style.configure("TCombobox", font=(SANS, -13), padding=6)
        style.configure(
            "Horizontal.TProgressbar",
            background=GREEN,
            troughcolor=LINE,
            thickness=4,
            borderwidth=0,
        )
        style.configure("TX.Horizontal.TProgressbar", background=RED)
        style.layout(
            "Horizontal.TProgressbar",
            [
                (
                    "Horizontal.Progressbar.trough",
                    {
                        "sticky": "nswe",
                        "children": [
                            (
                                "Horizontal.Progressbar.pbar",
                                {"side": "left", "sticky": "ns"},
                            )
                        ],
                    },
                )
            ],
        )
        style.configure(
            "Horizontal.TProgressbar",
            gripcount=0,
            arrowsize=4,
            lightcolor=LINE,
            darkcolor=LINE,
            bordercolor=LINE,
        )
        self.skin = []
        for name, bg, fg in (
            ("TButton", CARD, TEXT),
            ("Accent.TButton", self.tint, GREEN),
            ("Primary.TButton", GREEN, BG),
            ("Danger.TButton", "#391f2a", RED),
            ("ActiveMode.TButton", self.tint, GREEN),
            ("RecoveryMode.TButton", "#634726", GOLD),
        ):

            def tile(fill, edge):
                # Supersample the nine-slice edges so both Tk renderers keep a smooth arc.
                bitmap = Image.new("RGB", (96, 96), BG)
                ImageDraw.Draw(bitmap).rounded_rectangle(
                    (0, 0, 95, 95), radius=28, fill=fill, outline=edge, width=4
                )
                bitmap = bitmap.resize((24, 24), Image.Resampling.LANCZOS)
                self.skin.append(self.ImageTk.PhotoImage(bitmap, master=self.root))
                return self.skin[-1]

            hover = {RED: "#572b36", GREEN: "#284255", TEXT: "#293d4e"}.get(
                fg, "#655125"
            )
            if bg == GREEN:
                hover = "#b7ebff" if self.remote else "#acffe7"
            elem = "Station" + name + ".surface"
            style.element_create(
                elem,
                "image",
                tile(bg, LINE if bg == CARD else bg),
                ("disabled", tile(PANEL, LINE)),
                ("pressed", tile("#a7c9cd" if bg == GREEN else "#304353", TEXT)),
                ("active", tile(hover, RED if fg == RED else GREEN)),
                ("focus", tile(bg, MUTED)),
                border=9,
                padding=0,
                sticky="nswe",
            )
            style.layout(
                name,
                [
                    (
                        elem,
                        {
                            "sticky": "nswe",
                            "children": [
                                (
                                    "Button.padding",
                                    {
                                        "sticky": "nswe",
                                        "children": [
                                            ("Button.label", {"sticky": "nswe"})
                                        ],
                                    },
                                )
                            ],
                        },
                    )
                ],
            )
            style.configure(
                name,
                width=0,
                padding=(11, 8),
                font=(SANS, -13, "bold"),
                foreground=fg,
                anchor="center",
            )
            style.map(name, background=[], foreground=[("disabled", "#728295")])
        self.header = bar = ttk.Frame(self.root, padding=(12, 6))
        bar.pack(fill="x")
        bar.columnconfigure((0, 2), weight=1, uniform="side")
        logo = tk.Canvas(bar, width=160, height=36, bg=BG, highlightthickness=0)
        logo.grid(row=0, column=0, sticky="w")
        for i, h in enumerate([4, 9, 14, 8, 3]):
            logo.create_line(
                3 + i * 6,
                18 - h,
                3 + i * 6,
                18 + h,
                width=3,
                fill=GREEN,
                capstyle="round",
            )
        logo.create_text(
            38,
            18,
            text="x6x00zero" if self.remote else "ICOMzero",
            anchor="w",
            font=(SANS, -19, "bold"),
            fill=TEXT,
        )
        self.nav = ttk.Frame(bar)
        self.nav.grid(row=0, column=1)
        self.tools = ttk.Frame(bar)
        self.tools.grid(row=0, column=2, sticky="e")
        self.device = self.button(self.tools, "Radio", self.radio_settings, width=14)
        self.device.pack(side="left")
        self.sound = self.button(self.tools, "Mute", self.toggle_sound, width=7)
        self.sound.pack(side="left", padx=5)
        self.tk.Frame(self.root, height=1, bg=LINE).pack(fill="x")
        foot = ttk.Frame(self.root, padding=(12, 4))
        foot.pack(side="bottom", fill="x")
        tk.Frame(self.root, height=1, bg=LINE).pack(side="bottom", fill="x")
        self.identity = self.label(foot, "", foreground=GREEN, font=(MONO, -12, "bold"))
        self.identity.pack(side="left", padx=(0, 10))
        self.utc = self.label(foot, "", font=(MONO, -12))
        self.utc.pack(side="right", padx=(10, 0))
        self.global_stop = self.button(
            foot, "■ Stop TX", self.sessions.stop_tx, style="Danger.TButton"
        )
        self.global_stop.pack(side="right", padx=8)
        self.state_label = self.label(foot, "Ready", style="Muted.TLabel")
        self.state_label.pack(side="right")
        self.version_button = self.button(foot, "Updates", self.show_updates)
        self.version_button.pack(side="right", padx=8)
        self.notice = self.label(foot, "", width=1, style="Muted.TLabel")
        self.notice.pack(side="left", fill="x", expand=True)
        self.session_label = self.label(foot, "", width=1, style="Muted.TLabel")
        self.session_label.pack(side="left", fill="x", expand=True)
        self.next_profile = 0
        self.refresh_profile()
        self.notice.bind(
            "<Button-1>",
            lambda _: self.messagebox.showinfo(
                "Station status",
                self.notice.cget("text") + "\n" + self.session_label.cget("text"),
                parent=self.root,
            ),
        )

    def radio_settings(self):
        self.tabs.select(self.frames["settings"])
        self.settings_tabs.select(0)

    def toggle_sound(self):
        self.muted.set(not self.muted.get())
        self.set_audio()

    def refresh_profile(self):
        self.next_profile = time.monotonic() + 2
        self.operator = load_settings()
        s = self.sessions
        power = None
        if s.mode == "ft8" and s.rx:
            power = (
                s.rx.radio_state.get("power")
                if self.remote
                else self.operator.get("tx_power_w")
            )
        self.identity.configure(
            text="  ".join(
                filter(
                    None,
                    (
                        self.operator.get("callsign"),
                        self.operator.get("grid"),
                        f"{power} W" if power else "",
                    ),
                )
            )
        )
        profile = self.store.active()
        self.device.configure(
            text=str(profile.get("connection", {}).get("Radio") or profile["name"])[:14]
            + " ▾"
        )

    def chrome_tick(self):
        if not hasattr(self, "utc"):
            return
        if time.monotonic() > self.next_profile:
            self.refresh_profile()
        self.utc.configure(text=datetime.now(timezone.utc).strftime("%H:%M:%S UTC"))
        self.sound.configure(text="Unmute" if self.muted.get() else "Mute")
        s = self.sessions
        self.device.configure(style="Accent.TButton" if s.rx else "TButton")
        if self.current() not in ("ft8", "ft4"):
            if not self.global_stop.winfo_manager():
                self.global_stop.pack(side="right", padx=8, before=self.state_label)
            return
        if self.global_stop.winfo_manager():
            self.global_stop.pack_forget()
        observer = getattr(s.rx, "monitor_only", False) is True
        self.stop_here.configure(
            text="Stop on radio" if observer else "■ Stop TX",
            state="disabled" if observer else "normal",
        )
        if not s.decoder or s.switching:
            if self.decode_rows:
                self.decode_tree.delete(*self.decode_tree.get_children())
                self.decode_rows = {}
                self.last_decodes = None
            self.dial_text.configure(text="—.——— ———")
            self.meter.delete("all")
            self.meter_key = None
            self.phase.configure(text="Offline", foreground=MUTED)
            self.ft8_progress.configure(value=0)
            self.ft8_info.configure(
                text="Connect to receive  ·  Automatic antenna tuning may transmit on band changes"
            )
            self.render_station()
            self.plot(None, None, True)
            for button in self.digital_tx_buttons:
                button.configure(state="disabled")
            for button, label in self.automation_buttons.values():
                button.configure(text=label, style="TButton", state="disabled")
        elif not self.remote:
            for button in self.digital_tx_buttons:
                button.configure(state="normal")
            for button, _ in self.automation_buttons.values():
                button.configure(state="normal")

    def build_ft8(self):
        tk, ttk = self.tk, self.ttk
        self.digital_panel = frame = ttk.Frame(self.workspace)
        frame.pack(in_=self.frames["ft8"], fill="both", expand=True)
        bar = ttk.Frame(frame)
        bar.pack(fill="x")
        self.ft8_band = tk.StringVar(value="40m")
        self.ft8_bands = ttk.Combobox(
            bar,
            textvariable=self.ft8_band,
            values=[n for n, _ in self.sessions.bands()],
            state="readonly",
            width=5,
        )
        self.ft8_bands.pack(side="left")
        self.ft8_bands.bind(
            "<<ComboboxSelected>>", lambda _: self.safe(self.change_ft8_band)
        )
        self.dial_text = self.label(bar, "—.——— ———", font=(MONO, -28, "bold"))
        self.dial_text.pack(side="left", padx=(14, 5))
        self.label(bar, "MHz", foreground=MUTED).pack(side="left")
        self.label(
            bar,
            "DIGU" if self.remote else "USB-D",
            foreground=MUTED,
            background=CARD,
            padding=4,
            font=(MONO, -11, "bold"),
        ).pack(side="left", padx=10)
        self.digital_tx_buttons = []
        self.action_menu = tk.Menu(frame, tearoff=False)
        self.automation_buttons = {}
        self.stop_here = self.button(
            bar, "■ Stop TX", self.sessions.stop_tx, style="Danger.TButton"
        )
        self.stop_here.pack(side="right")
        self.tx_button(bar, "Tune", "tuner" if self.remote else "tune").pack(
            side="right", padx=6
        )
        self.ft8_connect = self.button(
            bar, "Connect FT8", lambda: self.connect("ft8"), style="Accent.TButton"
        )
        self.ft8_connect.pack(side="right")
        timer = ttk.Frame(bar)
        timer.pack(side="right", padx=14)
        self.phase = self.label(
            timer, "Offline", font=(MONO, -12, "bold"), foreground=GREEN
        )
        self.phase.pack(anchor="w")
        self.ft8_progress = ttk.Progressbar(timer, maximum=1, length=164)
        self.meter = tk.Canvas(bar, width=1, height=26, bg=BG, highlightthickness=0)
        self.meter.pack(side="left", expand=True, fill="x", padx=10)
        self.ft8_progress.pack(fill="x", pady=(4, 0))
        self.ft8_info = self.label(
            frame, "", width=1, foreground=MUTED, font=(SANS, -12)
        )
        self.ft8_info.pack(fill="x", pady=(4, 6))
        self.native_strip = self.audio_plot = tk.Canvas(
            frame,
            width=100,
            height=100,
            background="#091725",
            highlightbackground=LINE,
            highlightthickness=1,
        )
        self.audio_plot.pack(fill="x", pady=(0, 10))
        self.audio_plot.bind(
            "<Button-1>", self.change_offset if self.remote else self.choose_offset
        )
        self.plot_key = self.station_key = self.source_key = None
        frame.bind("<Configure>", self.size_digital)
        self.side = side = tk.Frame(frame, width=320, bg=BG)
        side.pack(side="right", fill="y", padx=(12, 0))
        side.pack_propagate(False)
        self.build_station(side)
        self.build_activity(self.card(frame))
        self.render_station()

    def size_digital(self, event):
        self.side.configure(width=min(376, max(300, round(event.width * 0.27))))
        self.audio_plot.configure(height=max(64, min(144, round(event.height * 0.17))))
        self.meter_key = None
        self.style.configure(
            "Activity.Treeview", rowheight=35 if event.height >= 730 else 27
        )

    def card(self, parent):
        card = self.tk.Frame(
            parent, bg=PANEL, highlightthickness=1, highlightbackground=LINE
        )
        card.pack(fill="both", expand=True)
        return card

    def tx_button(self, parent, text, action, **kw):
        button = self.button(parent, text, lambda: self.ft8_action(action), **kw)
        self.digital_tx_buttons.append(button)
        return button

    def row(self, parent, **pack):
        frame = self.tk.Frame(parent, bg=PANEL)
        frame.pack(fill="x", padx=12, **pack)
        return frame

    def caption(self, parent, text, size=12, fg=MUTED, font=SANS, weight="normal"):
        return self.label(
            parent, text, background=PANEL, foreground=fg, font=(font, -size, weight)
        )

    def build_station(self, side):
        calling = self.tk.Frame(
            side, bg=PANEL, highlightthickness=1, highlightbackground=LINE
        )
        calling.pack(side="bottom", fill="x", pady=(9, 0))
        row = self.row(calling, pady=10)
        row.columnconfigure(0, weight=2)
        row.columnconfigure(1, weight=1)
        auto = self.button(row, "Auto CQ", lambda: self.ft8_action("auto_cq"), width=15)
        auto.grid(row=0, column=0, sticky="ew")
        self.automation_buttons["auto_cq"] = (auto, "Auto CQ")
        self.tx_button(row, "Call CQ", "cq").grid(row=0, column=1, sticky="ew", padx=6)
        self.button(row, "•••", self.more_actions).grid(row=0, column=2)
        station = self.card(side)
        actions = self.row(station, side="bottom", pady=(4, 10))
        actions.columnconfigure((0, 1), weight=1, uniform="action")
        self.call_button = self.tx_button(
            actions, "Call selected", "call_selected", style="Primary.TButton", width=1
        )
        self.call_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.tx_button(actions, "Reply", "reply", width=1).grid(
            row=0, column=1, sticky="ew", padx=(4, 0)
        )
        offset = self.row(station, side="bottom", pady=4, expand=True)
        self.caption(offset, "TX offset", 12, TEXT, SANS, "bold").pack(side="left")
        self.step_buttons = []
        for step, label in ((10, "+"), (-10, "−")):
            button = self.button(offset, label, lambda n=step: self.step_offset(n))
            button.pack(side="right")
            self.step_buttons.append(button)
            if step > 0:
                self.tx_audio_label = self.caption(
                    offset, "— Hz", 13, GOLD, MONO, "bold"
                )
                self.tx_audio_label.pack(side="right", padx=6)
        if not self.remote:
            self.auto_offset = self.button(
                offset, "Auto", lambda: self.choose_offset("Auto")
            )
            self.auto_offset.pack(side="right", padx=4)
        top = self.row(station, pady=(7, 3), expand=True)
        self.compass = self.tk.Canvas(
            top, width=66, height=66, bg=PANEL, highlightthickness=0
        )
        self.compass.pack(side="right")
        self.caption(top, "SELECTED STATION", 10, MUTED, SANS, "bold").pack(anchor="w")
        self.target = self.caption(top, "", 24, TEXT, MONO, "bold")
        self.target.pack(anchor="w")
        self.place_label = self.caption(top, "", 12, GREEN)
        self.place_label.pack(anchor="w")
        self.tk.Frame(station, height=1, bg=LINE).pack(fill="x", padx=12)
        stats = self.row(station, pady=4, expand=True)
        self.stats = []
        for col, title in enumerate(("Grid", "Distance", "Bearing")):
            stats.columnconfigure(col, weight=1, uniform="stats")
            self.caption(stats, title, 11).grid(row=0, column=col, sticky="w")
            value = self.caption(stats, "—", 13, TEXT, MONO, "bold")
            value.grid(row=1, column=col, sticky="w")
            self.stats.append(value)
        self.tk.Frame(station, height=1, bg=LINE).pack(fill="x", padx=12)

    def more_actions(self):
        menu = self.action_menu
        menu.delete(0, "end")
        if not self.remote:
            active = getattr(self.sessions.station, "automation_action", None)
            for name, action in (
                ("POTA Hunt", "pota_hunt"),
                ("Auto CQ POTA", "auto_cq_pota"),
            ):
                menu.add_command(
                    label=("Stop " if active == action else "") + name,
                    command=lambda a=action: self.safe(lambda: self.ft8_action(a)),
                )
            menu.add_separator()
        menu.add_command(
            label="Record selected QSO", command=lambda: self.safe(self.record_decode)
        )
        menu.add_command(
            label="Clear warning",
            command=lambda: self.safe(
                lambda: (
                    self.ft8_action("clear_fault")
                    if self.remote
                    else self.sessions.action("clear_fault")
                )
            ),
        )
        menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())

    def finish_decode_update(self, wanted, new, selected, position):
        # Scroll on arrivals even when a previous station is selected. Do not
        # change the target of a pending call or jump on a signal correction.
        arrived = any(iid not in self.decode_rows for iid in wanted)
        self.decode_rows = new
        tree = self.decode_tree
        if selected and selected[0] in new and tree.selection() != selected:
            tree.selection_set(selected[0])
        if arrived:
            tree.see(wanted[-1])
            tree.yview_moveto(1.0)
        else:
            tree.yview_moveto(position)

    def build_activity(self, card):
        tk, ttk = self.tk, self.ttk
        bar = self.row(card, pady=6)
        self.count = self.caption(bar, "Band activity", 14, TEXT, SANS, "bold")
        self.count.pack(side="left")
        self.query = tk.StringVar()
        self.decode_search = ttk.Entry(bar, textvariable=self.query, width=10)
        self.decode_search.bind("<Escape>", lambda _: self.toggle_search())
        self.query.trace_add(
            "write", lambda *_: self.filter_activity(self.scope_filter)
        )
        self.button(bar, "Find", self.toggle_search).pack(side="right", padx=(4, 0))
        self.worked = self.button(bar, "Worked: off", self.worked_menu)
        self.worked.pack(side="right", padx=(6, 0))
        self.scope_filter = "All"
        self.filters = {}
        for name in ("To me", "CQ", "All"):
            btn = self.button(
                bar,
                name,
                lambda scope=name: self.filter_activity(scope),
                style="Accent.TButton" if name == "All" else "TButton",
            )
            btn.pack(side="right", padx=1)
            self.filters[name] = btn
        bottom = self.row(card, side="bottom", pady=4)
        self.button(
            bottom, "↓  Follow newest", self.follow_decodes, style="Accent.TButton"
        ).pack(side="right")
        self.summary = self.caption(bottom, "Waiting for decodes")
        self.summary.pack(side="left")
        self.style.configure(
            "Activity.Treeview",
            font=(MONO, -13),
            rowheight=29,
            background=PANEL,
            fieldbackground=PANEL,
            borderwidth=0,
            foreground=TEXT,
        )
        self.style.configure(
            "Activity.Treeview.Heading",
            font=(SANS, -11, "bold"),
            background=CARD,
            foreground=MUTED,
            padding=(5, 6),
            relief="flat",
        )
        self.style.map(
            "Activity.Treeview",
            background=[("selected", self.tint)],
            foreground=[("selected", TEXT)],
        )
        tree = self.decode_tree = ttk.Treeview(
            card,
            columns=("utc", "hz", "message", "snr", "country"),
            displaycolumns=("utc", "snr", "hz", "message", "country"),
            show="headings",
            selectmode="browse",
            style="Activity.Treeview",
            height=3,
        )
        for key, title, width in (
            ("utc", "UTC", 84),
            ("snr", "dB", 50),
            ("hz", "Hz", 62),
            ("message", "MESSAGE", 215),
            ("country", "LOCATION", 110),
        ):
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=width, minwidth=width, stretch=True, anchor="w")
        scroll = ttk.Scrollbar(card, orient="vertical", command=tree.yview)
        scroll.pack(side="right", fill="y")
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(fill="both", expand=True)
        tree.tag_configure("own", background="#292623", foreground=GOLD)
        tree.tag_configure("tx", background="#1f2337", foreground="#c1bdff")
        tree.tag_configure("activation", foreground=GREEN)
        tree.tag_configure("cq", foreground="#a6eada" if not self.remote else "#addef6")
        tree.tag_configure("alternate", background="#131e29")
        if self.remote:
            tree.bind("<<TreeviewSelect>>", self.show_decode_target)
        else:
            tree.bind(
                "<Return>",
                lambda _: self.safe(lambda: self.ft8_action("call_selected"))
                or "break",
            )
        tree.bind("<<TreeviewSelect>>", lambda _: self.render_station(), add="+")
        tree.bind("<Down>", self.decode_down)
        tree.bind("<Up>", self.decode_up)
        tree.bind("<Control-End>", lambda _: self.follow_decodes())

    def toggle_search(self):
        if self.decode_search.winfo_manager():
            self.query.set("")
            self.decode_search.pack_forget()
            self.count.pack(side="left")
            self.decode_tree.focus_set()
        else:
            self.count.pack_forget()
            self.decode_search.pack(side="left", fill="x", expand=True, padx=(0, 4))
            self.decode_search.focus_set()

    def worked_menu(self):
        menu = self.action_menu
        menu.delete(0, "end")
        for value in WORKED_WINDOWS:
            menu.add_command(
                label="Hide worked · " + value,
                command=lambda v=value: self.safe(lambda: self.apply_worked(v)),
            )
        menu.tk_popup(
            self.worked.winfo_rootx(),
            self.worked.winfo_rooty() + self.worked.winfo_height(),
        )

    def apply_worked(self, value):
        settings = load_settings()
        set_worked_window(settings, value)
        save_settings(settings)
        self.worked_window.set(value)
        self.refresh_profile()
        self.render_station()

    def filter_activity(self, scope):
        self.scope_filter = scope
        for name, button in self.filters.items():
            button.configure(style="Accent.TButton" if name == scope else "TButton")
        self.last_decodes = None

    def filtered_rows(self, messages):
        if not hasattr(self, "query"):
            return messages
        own = self.operator.get("callsign", "").upper()
        query = self.query.get().strip().upper()
        return [
            m
            for m in messages
            if (
                self.scope_filter == "All"
                or (
                    self.scope_filter == "CQ"
                    and m.text.startswith("CQ ")
                    and not m.local_tx
                )
                or (
                    self.scope_filter == "To me"
                    and own
                    and m.involves(own)
                    and not m.local_tx
                )
            )
            and (
                not query
                or query in m.text.upper()
                or query in short_country(message_country(m)).upper()
            )
        ]

    def station_target(self):
        """Follow the live exchange without changing the operator's manual selection."""
        selected = self.selected_decode()
        active = getattr(self.sessions.station, "current_partner", "") or ""
        if not active:
            return selected, ""
        for msg in reversed(self.sessions.history.messages):
            if not msg.local_tx and call_fields(msg)[0] == active:
                return msg, active
        return None, active

    def render_station(self):
        m, active = self.station_target()
        own = self.operator.get("callsign", "")
        home = self.operator.get("grid", "")
        worked = WORKED_WINDOWS.index(worked_window(self.operator))
        key = (
            id(m),
            active,
            id(self.selected_decode()),
            own,
            home,
            self.last_decodes,
            worked,
        )
        if key == self.station_key:
            return
        self.station_key = key
        self.worked.configure(text="Worked: " + ("off", "24 h", "all")[worked])
        self.count.configure(text=f"Band activity   {len(self.decode_rows)}")
        slot = max(
            (row.slot for row in self.decode_rows.values() if not row.local_tx),
            default=None,
        )
        total = sum(
            row.slot == slot and not row.local_tx for row in self.decode_rows.values()
        )
        self.summary.configure(
            text=f"Latest RX slot  ·  {total} shown" if total else "No received decodes"
        )
        call = active or (call_fields(m)[0] if m and not m.local_tx else "")
        grid = station_grid(m, self.sessions.history.messages) if call and m else ""
        if active and not grid:
            grid = (
                getattr(getattr(self.sessions.station, "sequence", None), "grid", "")
                or ""
            )
        kind = ""
        if active:
            kind = "Calling"
        elif call:
            kind = (
                "To me"
                if own and m.involves(own)
                else (
                    "POTA"
                    if m.text.startswith("CQ POTA ")
                    else "CQ" if m.text.startswith("CQ ") else "RX"
                )
            )
        self.target.configure(text=call or ("Local TX" if m and m.local_tx else "—"))
        self.place_label.configure(
            text=(
                kind
                + "  ·  "
                + short_country(message_country(m) if m else country(call))
                if call
                else "Select a received message"
            )
        )
        # Only the explicit selection can initiate a manual call.
        selected = self.selected_decode()
        manual = call_fields(selected)[0] if selected and not selected.local_tx else ""
        self.call_button.configure(text="Call " + (manual or "selected"))
        self.target.configure(font=(MONO, -18 if len(call) > 10 else -24, "bold"))
        src, dst = locator(home), locator(grid)
        km, bearing = distance(src, dst), heading(src, dst)
        for label, value in zip(
            self.stats,
            (
                grid or "—",
                f"{km:,} km" if km is not None else "—",
                f"{bearing}°" if bearing is not None else "—",
            ),
        ):
            label.configure(text=value)
        c = self.compass
        c.delete("all")
        c.create_oval(2, 2, 64, 64, outline="#395062")
        for i in range(36):
            angle = math.radians(i * 10)
            x, y = math.sin(angle), -math.cos(angle)
            if i % 9 == 0:
                c.create_text(
                    33 + 24 * x,
                    33 + 24 * y,
                    text="NESW"[i // 9],
                    fill=MUTED,
                    font=(MONO, -9),
                )
            else:
                c.create_line(
                    33 + 26 * x, 33 + 26 * y, 33 + 28 * x, 33 + 28 * y, fill=MUTED
                )
        if bearing is not None:
            x, y = math.sin(math.radians(bearing)), -math.cos(math.radians(bearing))
            for sign, color in ((1, GREEN), (-1, "#52697b")):
                c.create_polygon(
                    33 + 18 * sign * x,
                    33 + 18 * sign * y,
                    33 - 5 * y,
                    33 + 5 * x,
                    33 + 5 * y,
                    33 - 5 * x,
                    fill=color,
                )

    def step_offset(self, step):
        s = self.sessions
        if not s.ready or s.switching:
            return
        if self.remote:
            if getattr(s.rx, "native", False) and not s.rx.sending:
                s.rx.set_offset(step=step)
        elif s.station and not s.station.offset_locked:
            s.station.select_offset(int(s.station.sequence.hz) + step)

    def render_digital(self, progress):
        if not hasattr(self, "audio_plot") or self.current() not in ("ft8", "ft4"):
            return
        s = self.sessions
        self.render_station()
        self.dial_text.configure(text=f"{s.dial/1e6:.6f}" if s.dial else "—.——— ———")
        state = s.rx.radio_state
        tx = state.get("ptt")
        phase = "Transmitting" if tx else ("Receiving" if s.ready else "Waiting")
        left = protocol(s.digital_mode).period * (1 - progress)
        self.phase.configure(
            text=f"{phase}   {left:.1f} s", foreground=RED if tx else GREEN
        )
        self.draw_signal(tx)
        if self.remote:
            rx = s.rx
            if not getattr(rx, "native", False):
                return
            with rx.lock:
                rows = list(rx.waterfall)
                hz = rx.ft.get("txf")
                locked = not rx.offset_ok() or rx.offset is not None
            if rows and not rx.sending and time.monotonic() - rows[-1][0] > 3:
                rows = []
            self.plot(rows, hz, locked or s.switching)
        else:
            station = s.station
            if not station or not s.audio_spectrum:
                self.plot(None, None, True)
                return
            auto = str(station.sequence.settings.get("tx_hz", "Auto")).lower() == "auto"
            self.auto_offset.configure(
                style="ActiveMode.TButton" if auto else "TButton"
            )
            if not s.ready or tx or station.tuning or state.get("ptt_pending"):
                s.audio_spectrum.blocks.clear()
            self.plot(
                s.audio_spectrum,
                station.sequence.hz,
                station.offset_locked or not s.ready or s.switching,
            )

    def draw_signal(self, tx):
        c = self.meter
        width = min(c.winfo_width(), 225)
        history = self.sessions.history.messages
        last = next((m for m in reversed(history) if not m.local_tx), None)
        key = (width, tx, last.key if last else None, last.snr if last else None)
        if getattr(self, "meter_key", None) == key:
            return
        self.meter_key = key
        c.delete("all")
        if tx or not last or width < 130:
            return
        count = (width - 100) // 7
        for i in range(count):
            color = GREEN if i < count * max(0, last.snr + 30) / 50 else LINE
            c.create_rectangle(
                i * 7, 21 - 5 - 12 * i / count, i * 7 + 4, 21, fill=color, outline=""
            )
        c.create_text(
            width - 1,
            14,
            anchor="e",
            text=f"Last {last.snr:+d} dB",
            fill=MUTED,
            font=(MONO, -12),
        )

    def plot(self, source, hz, locked):
        canvas = self.audio_plot
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if w < 50 or h < 60:
            return
        height = h - 19
        s = self.sessions
        key = (id(s.rx), s.revision, s.dial, s.digital_mode, w, h, source is None)
        if key != self.source_key:
            self.source_key = key
            self.plot_key = None
            self.trace = type(self.spectrum)()
        trace = self.trace
        lo, hi = 0, 3000
        if source and self.remote:
            stamp, lo, hi, data = source[-1]
            if hi <= lo or not data:
                return
            if stamp != trace.key:
                raw = b"".join(
                    row
                    for _, a, b, row in reversed(source[-height:])
                    if (a, b, len(row)) == (lo, hi, len(data))
                )
                levels = np.frombuffer(raw, "i1").reshape(-1, len(data))
                scaled = np.interp(
                    levels, [0, 5, 10, 16, 22, 32], [0, 32, 64, 96, 128, 160]
                ).astype("uint8")
                trace.image = Image.fromarray(trace.palette[scaled]).resize(
                    (w, len(levels))
                )
                trace.key = stamp
        elif self.remote:
            trace.key = trace.image = None
        elif source is not None:
            trace.update(source.scope(), None, w, height, 1)
        selection = self.selected_decode()
        rxhz = selection.hz if selection and not selection.local_tx else None
        key = (trace.key, hz, locked, rxhz)
        if key == self.plot_key:
            return
        self.plot_key = key
        self.tx_audio_label.configure(text=f"{hz:,} Hz" if hz else "— Hz")
        for button in self.step_buttons + ([] if self.remote else [self.auto_offset]):
            button.configure(state="disabled" if locked else "normal")
        canvas.configure(cursor="arrow" if locked else "crosshair")
        canvas.delete("all")
        if trace.image is not None:
            bitmap = Image.new("RGB", (w, h - 19), "#081728")
            bitmap.paste(trace.image, (0, 0))
            self.strip_photo = self.ImageTk.PhotoImage(bitmap, master=self.root)
            canvas.create_image(0, 0, image=self.strip_photo, anchor="nw")
        else:
            canvas.create_text(
                w / 2, h / 2, text="Waiting for waterfall", fill=MUTED, font=(SANS, -13)
            )

        def pixel(value):
            return round((value - lo) * (w - 1) / (hi - lo))

        for value in range(math.ceil(lo / 250) * 250, hi + 1, 250):
            x = pixel(value)
            canvas.create_line(x, h - 19, x, h - 16, fill=MUTED)
            canvas.create_text(
                max(20, min(w - 24, x)),
                h - 9,
                text=str(value),
                fill=MUTED,
                font=(MONO, -10),
            )
        for value, color, name in ((rxhz, GREEN, "RX"), (hz, GOLD, "TX")):
            if not value or not lo <= value <= hi:
                continue
            x = pixel(value)
            y = 28 if name == "RX" and hz and abs(x - pixel(hz)) < 83 else 5
            canvas.create_line(x, 0, x, h - 19, fill=color)
            cx = max(42, min(w - 42, x))
            canvas.create_rectangle(cx - 38, y, cx + 38, y + 19, fill=color, outline="")
            canvas.create_text(
                cx, y + 10, text=f"{name} {value:,}", fill=BG, font=(MONO, -11, "bold")
            )
        if (
            not locked
            and (not hz or pixel(hz) < w - 160)
            and (not rxhz or pixel(rxhz) < w - 160)
        ):
            canvas.create_text(
                w - 10,
                14,
                text="Click to set TX",
                anchor="e",
                fill=TEXT,
                font=(SANS, -11),
            )
