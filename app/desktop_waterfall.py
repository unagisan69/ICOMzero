"""Desktop digital receive audio. Only the Tk thread computes spectra."""

from collections import deque

import numpy as np

SPAN = 3000


def offset_at(x, width):
    if width < 2:
        return None
    hz = round(SPAN * x / (width - 1))
    return hz if 200 <= hz <= 2800 else None


class AudioSpectrum:
    def __init__(self, rate, feed_decoder):
        self.feed_decoder = feed_decoder
        self.blocks = deque(maxlen=32)
        self.size = 2048 * (rate // 12000)
        self.window = np.hanning(self.size)
        self.serial = 0

    def feed(self, pcm):
        # No FFT, locks, or Tk calls on the receiver thread.
        self.feed_decoder(pcm)
        self.serial += 1
        self.blocks.append((self.serial, pcm))

    def scope(self):
        blocks = tuple(self.blocks)
        if not blocks or blocks[-1][0] == getattr(self, "rendered", None):
            return None
        self.rendered = blocks[-1][0]
        samples = b"".join(pcm for _, pcm in blocks)
        data = np.frombuffer(samples[-2 * self.size :], dtype="<i2")
        if len(data) < self.size:
            data = np.pad(data, (self.size - len(data), 0))
        # 12 kHz Icom and 48 kHz Kenwood have identical bin spacing.
        magnitude = np.abs(np.fft.rfft(data * self.window)[:512])
        db = 20 * np.log10(1 + magnitude / self.window.sum())
        floor = np.percentile(db[35:478], 35)
        levels = np.clip((db - floor + 4) * 4, 0, 160).astype("u1")
        return self.rendered, 0, SPAN, levels.tobytes()
