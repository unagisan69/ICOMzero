"""Region 2 receive-navigation guides, not transmitter privilege limits.

Source: IARU Region 2 Band Plan, September 2020, linked by
https://www.iaru-r2.org/en/reference/band-plans/
National allocations may differ, especially 60 m and microwave segments.
"""

REGION2 = (
    ("160m", 1800000, 2000000),
    ("80m", 3500000, 4000000),
    ("60m", 5351500, 5366500),
    ("40m", 7000000, 7300000),
    ("30m", 10100000, 10150000),
    ("20m", 14000000, 14350000),
    ("17m", 18068000, 18168000),
    ("15m", 21000000, 21450000),
    ("12m", 24890000, 24990000),
    ("10m", 28000000, 29700000),
    ("6m", 50000000, 54000000),
    ("2m", 144000000, 148000000),
    ("1.25m", 220000000, 225000000),
    ("70cm", 420000000, 450000000),
    ("33cm", 902000000, 928000000),
    ("23cm", 1240000000, 1300000000),
    ("13cm", 2300000000, 2450000000),
    ("6cm", 5650000000, 5925000000),
    ("3cm", 10000000000, 10500000000),
)


def visible_edges(start, end):
    return tuple(
        (name, hz, kind)
        for name, low, high in REGION2
        for hz, kind in ((low, "start"), (high, "end"))
        if start <= hz <= end
    )


def band_at(hz):
    return next(
        (
            (name, low, high)
            for name, low, high in REGION2
            if hz is not None and low <= hz <= high
        ),
        None,
    )


# Primary Region 2 CW navigation segments; not transmitter privilege limits.
CW_SEGMENTS = (
    ("160m", 1800000, 1840000),
    ("80m", 3500000, 3570000),
    ("40m", 7000000, 7040000),
    ("30m", 10100000, 10130000),
    ("20m", 14000000, 14070000),
    ("17m", 18068000, 18095000),
    ("15m", 21000000, 21070000),
    ("12m", 24890000, 24915000),
    ("10m", 28000000, 28070000),
    ("6m", 50000000, 50100000),
    ("2m", 144000000, 144100000),
    ("70cm", 432000000, 432100000),
)


def cw_segment(hz):
    band = band_at(hz)
    return next((entry for entry in CW_SEGMENTS if band and entry[0] == band[0]), None)
