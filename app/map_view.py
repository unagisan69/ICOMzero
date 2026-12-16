"""Offline map drawing and native/compact reception-map presentation."""

from functools import lru_cache
import json
import math
from pathlib import Path
import time

from PIL import Image, ImageDraw
from bandplan import REGION2
from propagation import AGES, CREDIT, SOURCES, MapState, locator

OCEAN, LAND, EDGE = "#0b1824", "#203a45", "#36555f"
TEXT, MUTED, GREEN = "#e5f1f2", "#8da7b2", "#72edbc"
BANDS = ("All",) + tuple(b[0] for b in REGION2)


def project(point, width, height):
    lat, lon = point
    return (lon + 180) / 360 * (width - 1), (90 - lat) / 180 * (height - 1)


@lru_cache(maxsize=512)
def route(a, b, width, height):
    """Great-circle display lines, split at the map's dateline."""

    def vector(p):
        lat, lon = map(math.radians, p)
        return (
            math.cos(lat) * math.cos(lon),
            math.cos(lat) * math.sin(lon),
            math.sin(lat),
        )

    u, v = vector(a), vector(b)
    angle = math.acos(max(-1, min(1, sum(x * y for x, y in zip(u, v)))))
    points, segments = [], []
    for i in range(49):
        f = i / 48
        if abs(math.sin(angle)) < 1e-6:
            p = tuple((1 - f) * x + f * y for x, y in zip(u, v))
        else:
            p = tuple(
                (math.sin((1 - f) * angle) * x + math.sin(f * angle) * y)
                / math.sin(angle)
                for x, y in zip(u, v)
            )
        point = project(
            (
                math.degrees(math.atan2(p[2], math.hypot(p[0], p[1]))),
                math.degrees(math.atan2(p[1], p[0])),
            ),
            width,
            height,
        )
        if points and abs(point[0] - points[-1][0]) > width / 2:
            if len(points) > 1:
                segments.append(points)
            points = []
        points.append(point)
    if len(points) > 1:
        segments.append(points)
    return segments


@lru_cache(maxsize=1)
def coastline():
    path = Path(__file__).with_name("land.json")
    if not path.exists():
        path = Path(__file__).resolve().parent.parent / "vendor/natural-earth/land.json"
    return json.loads(path.read_text())


@lru_cache(maxsize=2)
def background(width, height):
    image = Image.new("RGB", (width, height), OCEAN)
    d = ImageDraw.Draw(image)
    for lon in range(-150, 180, 30):
        x, _ = project((0, lon), width, height)
        d.line((x, 0, x, height), fill="#142936")
    for lat in range(-60, 90, 30):
        _, y = project((lat, 0), width, height)
        d.line((0, y, width, y), fill="#142936")
    for polygon in coastline():
        points = [project((lat, lon), width, height) for lon, lat in polygon]
        if len(points) >= 3:
            d.polygon(points, fill=LAND, outline=EDGE)
    d.rounded_rectangle((0, 0, width - 1, height - 1), 8, outline="#304b59")
    return image


def signal_color(snr):
    if snr is None:
        return "#a6a0ec"
    return "#f4bc72" if snr < -15 else ("#62b9df" if snr < 0 else GREEN)


def draw_map(width, height, state, rows):
    width, height = max(20, int(width)), max(20, int(height))
    image = background(width, height).copy()
    d = ImageDraw.Draw(image)
    home = locator(state.grid)
    markers = []
    # Older paths first, with selected reports painted on top.
    selected = [s for s in rows if s.key == state.selected]
    visible = [s for s in rows[:250] if s.key != state.selected] + selected
    for s in reversed(visible[: -len(selected)] if selected else visible):
        remote = locator(s.remote(state.call)[1])
        if remote and home:
            for line in route(home, remote, width, height):
                d.line(line, fill="#294a58", width=1)
    for s in visible:
        remote = locator(s.remote(state.call)[1])
        if not remote:
            continue
        x, y = project(remote, width, height)
        chosen = s.key == state.selected
        color = signal_color(s.snr)
        if chosen and home:
            for line in route(home, remote, width, height):
                d.line(line, fill=color, width=2)
        radius = 4 if chosen else (2 if width < 400 else 3)
        d.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)
        if chosen:
            d.ellipse((x - 7, y - 7, x + 7, y + 7), outline=TEXT)
        markers.append((x, y, s.key))
    if home:
        x, y = project(home, width, height)
        d.ellipse((x - 6, y - 6, x + 6, y + 6), outline=GREEN)
        d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=GREEN)
    return image, markers


def details(state, spot):
    call, grid = spot.remote(state.call)
    km = spot.km(state.call, state.grid)
    age = max(0, int(time.time() - spot.stamp))
    return (
        call,
        grid or "—",
        f"{km:,} km" if km is not None else "Grid unknown",
        f"{spot.snr:+d} dB" if spot.snr is not None else "Logged",
        f"{age//60}m" if age >= 60 else f"{age}s",
    )


class DesktopMap:
    def __init__(self, parent, reports, book):
        import tkinter as tk
        from tkinter import ttk
        from PIL import ImageTk

        self.tk, self.ImageTk = tk, ImageTk
        self.reports, self.book = reports, book
        self.state = MapState(reports)
        self.last = 0
        self.render_key = None
        self.markers = []
        self.offset = (0, 0)
        self.rows = []
        title = ttk.Frame(parent)
        title.pack(fill="x")
        ttk.Label(title, text="Signal reach", font=("DejaVu Sans", 21, "bold")).pack(
            side="left"
        )
        self.summary = ttk.Label(title, style="Muted.TLabel")
        self.summary.pack(side="right")
        toolbar = ttk.Frame(parent, padding=(0, 12))
        toolbar.pack(fill="x")
        self.filters = {}
        for name, values, value in (
            ("source", SOURCES, "Heard me"),
            ("band", BANDS, "All"),
            ("mode", ("All", "FT8", "FT4", "CW"), "All"),
            ("minutes", tuple(str(a) for a in AGES), "30"),
        ):
            ttk.Label(
                toolbar,
                text="Window (min)" if name == "minutes" else name.title(),
                style="Muted.TLabel",
            ).pack(side="left", padx=(0, 5))
            var = tk.StringVar(value=value)
            box = ttk.Combobox(
                toolbar,
                textvariable=var,
                values=values,
                state="readonly",
                width=12 if name == "source" else 6,
            )
            box.pack(side="left", padx=(0, 15))
            box.bind("<<ComboboxSelected>>", self.changed)
            self.filters[name] = var
        body = ttk.Panedwindow(parent, orient="horizontal")
        body.pack(fill="both", expand=True)
        map_frame, list_frame = ttk.Frame(body), ttk.Frame(body)
        body.add(map_frame, weight=4)
        body.add(list_frame, weight=1)
        self.canvas = tk.Canvas(
            map_frame, background="#0a1117", highlightthickness=0, takefocus=True
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Button-1>", self.clicked)
        self.canvas.bind("<Up>", lambda _: self.move(-1))
        self.canvas.bind("<Down>", lambda _: self.move(1))
        self.canvas.bind("<Key-b>", lambda _: self.cycle("band", BANDS))
        self.canvas.bind("<Key-v>", lambda _: self.cycle("source", SOURCES))
        self.canvas.bind(
            "<Key-q>", lambda _: self.cycle("mode", ("All", "FT8", "FT4", "CW"))
        )
        self.canvas.bind("<Configure>", lambda _: self.invalidate())
        self.detail = ttk.Label(
            map_frame,
            text="Waiting for reception reports",
            wraplength=650,
            style="Muted.TLabel",
            padding=(0, 10),
        )
        self.detail.pack(fill="x")
        self.tree = ttk.Treeview(
            list_frame,
            columns=("call", "band", "snr", "age"),
            show="headings",
            selectmode="browse",
            height=8,
        )
        for key, text, width in (
            ("call", "Station", 96),
            ("band", "Band", 56),
            ("snr", "dB", 45),
            ("age", "Age", 45),
        ):
            self.tree.heading(key, text=text)
            self.tree.column(key, width=width, minwidth=35, stretch=key == "call")
        style = ttk.Style(parent)
        style.configure(
            "Map.Vertical.TScrollbar",
            background="#304b58",
            troughcolor="#101b23",
            bordercolor="#101b23",
            lightcolor="#304b58",
            darkcolor="#304b58",
            arrowcolor=MUTED,
        )
        style.map(
            "Map.Vertical.TScrollbar",
            background=[("active", "#42616b"), ("!active", "#304b58")],
            arrowcolor=[("!active", MUTED)],
        )
        scroll = ttk.Scrollbar(
            list_frame, command=self.tree.yview, style="Map.Vertical.TScrollbar"
        )
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.selected)
        self.status = ttk.Label(parent, style="Muted.TLabel", padding=(0, 8))
        self.status.pack(fill="x")
        ttk.Label(
            parent, text=CREDIT, style="Muted.TLabel", font=("DejaVu Sans", 8)
        ).pack(anchor="w")
        ttk.Label(
            parent,
            text="Reported reception · approximate grid locations · Map: Natural Earth",
            style="Muted.TLabel",
            font=("DejaVu Sans", 8),
        ).pack(anchor="w")

    def invalidate(self):
        self.render_key = None
        self.last = 0

    def move(self, delta):
        self.state.move(delta, self.rows)
        self.invalidate()
        return "break"

    def cycle(self, field, values):
        var = self.filters[field]
        var.set(values[(values.index(var.get()) + 1) % len(values)])
        self.changed()
        return "break"

    def changed(self, _=None):
        for name, var in self.filters.items():
            setattr(
                self.state, name, int(var.get()) if name == "minutes" else var.get()
            )
        self.state.selected = None
        self.invalidate()

    def selected(self, _=None):
        selection = self.tree.selection()
        if selection:
            index = int(selection[0])
            if index < len(self.rows):
                self.state.selected = self.rows[index].key
                self.invalidate()

    def clicked(self, event):
        x, y = event.x - self.offset[0], event.y - self.offset[1]
        if self.markers:
            px, py, key = min(
                self.markers, key=lambda m: (m[0] - x) ** 2 + (m[1] - y) ** 2
            )
            if math.hypot(px - x, py - y) <= 16:
                self.state.selected = key
                self.invalidate()

    def refresh(self, settings):
        if time.monotonic() - self.last < 1:
            return
        self.last = time.monotonic()
        self.state.call, self.state.grid = (
            settings["callsign"].upper(),
            settings["grid"].upper(),
        )
        self.reports.configure(self.state.call, self.state.grid)
        rows = self.state.rows(self.book)
        self.rows = rows
        width, height = max(20, self.canvas.winfo_width()), max(
            20, self.canvas.winfo_height()
        )
        mw, mh = width, min(height, max(20, width // 2))
        self.detail.configure(wraplength=max(100, width - 12))
        key = (
            mw,
            mh,
            self.state.grid,
            self.state.call,
            self.state.selected,
            tuple(rows),
        )
        if key != self.render_key:
            self.render_key = key
            image, self.markers = draw_map(mw, mh, self.state, rows)
            self.photo = self.ImageTk.PhotoImage(image)
            self.canvas.delete("all")
            self.offset = ((width - mw) // 2, (height - mh) // 2)
            self.canvas.create_image(*self.offset, anchor="nw", image=self.photo)
        # Keep native row selection/focus steady as live spots arrive.
        values = [
            (
                s.remote(self.state.call)[0],
                s.band,
                "—" if s.snr is None else f"{s.snr:+d}",
                details(self.state, s)[4],
            )
            for s in rows
        ]
        existing = self.tree.get_children()
        for i, value in enumerate(values):
            if str(i) in existing:
                self.tree.item(str(i), values=value)
            else:
                self.tree.insert("", "end", iid=str(i), values=value)
        for iid in existing[len(values) :]:
            self.tree.delete(iid)
        chosen = next((s for s in rows if s.key == self.state.selected), None)
        if chosen:
            index = str(rows.index(chosen))
            if self.tree.selection() != (index,):
                self.tree.selection_set(index)
            call, grid, km, snr, age = details(self.state, chosen)
            self.detail.configure(
                text=f"{call}  ·  {grid}  ·  {km}  ·  {snr}  ·  {chosen.mode}  ·  {chosen.frequency/1e6:.6f} MHz  ·  {chosen.source}"
            )
        else:
            self.detail.configure(
                text=(
                    "Select a station or map marker"
                    if rows
                    else "Loading recent history and live reports; check source, band, mode and time window."
                )
            )
        distances = [s.km(self.state.call, self.state.grid) or 0 for s in rows]
        self.summary.configure(
            text=f"{len(rows)} stations   ·   {max(distances, default=0):,} km furthest"
        )
        self.status.configure(
            text=(
                self.state.qso_status
                if self.state.source == "QSOs"
                else self.reports.status
            )
            + f"   ·   {self.state.call or 'Set callsign in Settings'} / {self.state.grid or 'grid unset'}"
        )


def compact_frame(display, state, rows, status, tx="", info=False):
    image = Image.new("RGB", (320, 170), "#0a1117")
    draw = ImageDraw.Draw(image)
    small = display.fonts["small"]
    mini = display.fonts.setdefault("map_mini", small.font_variant(size=9))
    draw.text((8, 2), "Map · " + state.source, font=small, fill=TEXT)
    draw.text(
        (216, 2),
        (tx or f"{len(rows)} stations")[:16],
        font=mini,
        fill="#ff7b87" if tx else GREEN,
    )
    draw.text(
        (8, 18),
        f"{state.band} · {state.mode} · {state.minutes}m · {state.call}",
        font=mini,
        fill=MUTED,
    )
    map_image, _ = draw_map(304, 104, state, rows)
    image.paste(map_image, (8, 32))
    selected = next(
        (s for s in rows if s.key == state.selected), rows[0] if rows else None
    )
    if selected:
        call, grid, km, snr, age = details(state, selected)
        text = f"{call} · {snr} · {km} · {age}"
    else:
        text = (
            (state.qso_status if state.source == "QSOs" else status)
            if state.call
            else "Set callsign + grid in Settings"
        )
    draw.rectangle((0, 122, 320, 142), fill="#142630")
    draw.text((8, 125), text[:50], font=mini, fill=GREEN)
    draw.text(
        (8, 144), "F/X station · B band · V view · Z/C time", font=mini, fill=MUTED
    )
    draw.text(
        (8, 157), "Tab back · I info · PSK Reporter / M0LTE", font=mini, fill=MUTED
    )
    if info:
        draw.rounded_rectangle((9, 29, 311, 142), 8, fill="#172832", outline=GREEN)
        for i, text in enumerate(
            (
                "Reported reception, not full coverage",
                "PSK Reporter: Philip Gladstone",
                "Live MQTT: Tom Fanning M0LTE",
                "Map: Natural Earth (public domain)",
                "Q: modes · Space: stop digital TX",
                "I / Enter / Tab: close",
            )
        ):
            draw.text((17, 37 + i * 16), text, font=mini, fill=TEXT if i < 4 else MUTED)
    display.pointer_regions = []
    return image


def compact_key(state, key, rows):
    if key in (33, 103, 45, 108, 482):
        state.move(-1 if key in (33, 103, 482) else 1, rows)
    elif key == 48:
        state.band = BANDS[(BANDS.index(state.band) + 1) % len(BANDS)]
        state.selected = None
    elif key == 47:
        state.source = SOURCES[(SOURCES.index(state.source) + 1) % len(SOURCES)]
        state.selected = None
    elif key == 16:
        modes = ("All", "FT8", "FT4", "CW")
        state.mode = modes[(modes.index(state.mode) + 1) % len(modes)]
        state.selected = None
    elif key in (44, 46, 105, 106):
        state.minutes = AGES[
            (AGES.index(state.minutes) + (-1 if key in (44, 105) else 1)) % len(AGES)
        ]
        state.selected = None
