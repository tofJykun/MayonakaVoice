"""Condition VAD input without changing the samples sent to ASR or speaker matching."""
import numpy as np


class DetectionLevel:
    def __init__(self):
        self.envelope = 0.

    def apply(self, frame):
        # Silero consumes 32 ms blocks. Fast attack and ~0.5 s release avoid
        # clipping on speech onsets or raising gain between individual syllables.
        self.envelope = max(float(np.max(np.abs(frame))), .94 * self.envelope)
        if self.envelope >= .24:
            return frame
        return frame * min(24., .24 / max(.0001, self.envelope))


def has_dynamics(samples):
    """Reject the brief VAD transients produced when a steady hum or hiss starts."""
    if len(samples) < 1600:
        return False
    frames = samples[:len(samples)//320*320].reshape(-1, 320)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    # Exclude margin silence. Ratios on active 20 ms frames are independent of gain.
    active = rms[rms > max(.0001, .15 * np.quantile(rms, .9))]
    if len(active) < 4:
        return False
    low, high = np.quantile(active, (.1, .9))
    return bool(high >= low * 1.25)
