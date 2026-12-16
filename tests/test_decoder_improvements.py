import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

import numpy as np

from ft8 import decode
from ft8qso import waveform


class Cancellation(unittest.TestCase):
    def test_overlapping_weaker_station_is_recovered_by_second_pass(self):
        for mode, count, offset in (("FT8", 180000, 6000), ("FT4", 90000, 3600)):
            strong = np.frombuffer(
                waveform("CQ K1ABC FN42", 1500, 12000, 20, mode), dtype="<i2"
            ).astype(float)
            weak = np.frombuffer(
                waveform(
                    "CQ W1AW FN31", 1530 if mode == "FT4" else 1520, 12000, 20, mode
                ),
                dtype="<i2",
            ).astype(float)
            pcm = np.random.default_rng(20261216).normal(0, 150, count)
            pcm[offset : offset + len(strong)] += strong + 0.08 * weak
            raw = np.clip(pcm, -32768, 32767).astype("<i2").tobytes()
            single = {row[2] for row in decode(raw, mode=mode, passes=1)}
            multiple = [row[2] for row in decode(raw, mode=mode)]
            self.assertIn("CQ K1ABC FN42", single)
            self.assertNotIn("CQ W1AW FN31", single)
            self.assertEqual(set(multiple), {"CQ K1ABC FN42", "CQ W1AW FN31"})
            self.assertEqual(len(multiple), 2)

    def test_noise_and_silence_do_not_create_decodes(self):
        for mode, count in (("FT8", 180000), ("FT4", 90000)):
            rng = np.random.default_rng(2915)
            for pcm in (
                np.zeros(count, dtype="<i2"),
                rng.normal(0, 2000, count).astype("<i2"),
            ):
                self.assertEqual(decode(pcm.tobytes(), mode=mode), [])


class HashCache(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.helper = Path(cls.temp.name) / "decoder-checks"
        sources = (
            list(Path("vendor/ft8_lib/ft8").glob("*.c"))
            + list(Path("vendor/ft8_lib/fft").glob("*.c"))
            + [Path("vendor/ft8_lib/common/monitor.c")]
        )
        subprocess.run(
            [
                os.environ.get("CC", "cc"),
                "-O2",
                "-std=gnu99",
                "-Ivendor/ft8_lib",
                "tests/native_decoder_checks.c",
                *map(str, sources),
                "-lm",
                "-o",
                str(cls.helper),
            ],
            check=True,
        )

    def fixture(self, message):
        return subprocess.check_output([str(self.helper), message])

    def test_callsign_learned_in_previous_cycle_resolves_hashed_message(self):
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root) / "calls"
            learning = self.fixture("CQ PJ4/K1ABC")
            hashed = self.fixture("PJ4/K1ABC W1AW RR73")
            before = [row[2] for row in decode(hashed)]
            self.assertTrue(any("<...>" in row for row in before), before)
            learned = [row[2] for row in decode(learning, hash_cache=cache)]
            self.assertTrue(any("PJ4/K1ABC" in row for row in learned), learned)
            after = [row[2] for row in decode(hashed, hash_cache=cache)]
            self.assertTrue(any("PJ4/K1ABC" in row for row in after), after)
            self.assertEqual(cache.stat().st_mode & 0o777, 0o600)

    def test_full_table_lookup_cache_roundtrip_and_expiry_do_not_hang(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(
                [str(self.helper), "--table", str(Path(root) / "calls")],
                timeout=5,
                check=True,
            )
