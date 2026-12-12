"""Protocol parameters shared by capture, sequencing, UI and logging.

Timing: WSJT-X User Guide / bundled ft8_lib protocol constants.
Dial defaults: WSJT-X working frequencies (Region 2 / all-region entries).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Protocol:
    name: str
    period: float
    duration: float
    early_decode: float
    bands: tuple
    tx_offset: float = 0.5


FT8 = Protocol(
    "FT8",
    15.0,
    12.64,
    14.0,
    (
        ("160m", 1840000),
        ("80m", 3573000),
        ("60m", 5357000),
        ("40m", 7074000),
        ("30m", 10136000),
        ("20m", 14074000),
        ("17m", 18100000),
        ("15m", 21074000),
        ("12m", 24915000),
        ("10m", 28074000),
        ("6m", 50313000),
        ("2m", 144174000),
    ),
)
FT4 = Protocol(
    "FT4",
    7.5,
    5.04,
    6.5,
    (
        ("80m", 3575000),
        ("60m", 5357000),
        ("40m", 7047500),
        ("30m", 10140000),
        ("20m", 14080000),
        ("17m", 18104000),
        ("15m", 21140000),
        ("12m", 24919000),
        ("10m", 28180000),
        ("6m", 50318000),
        ("2m", 144170000),
    ),
)


def protocol(value="FT8"):
    if isinstance(value, Protocol):
        return value
    if value not in ("FT8", "FT4"):
        raise ValueError("Choose FT8 or FT4")
    return FT4 if value == "FT4" else FT8
