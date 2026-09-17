"""Small synthesized UI sounds (no audio files needed)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import numpy as np
from livekit import rtc

SAMPLE_RATE = 24000


def _tone(freq: float, seconds: float, volume: float, fade: float = 0.015) -> np.ndarray:
    t = np.arange(int(SAMPLE_RATE * seconds)) / SAMPLE_RATE
    wave = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(2 * np.pi * freq * 2 * t)  # soft 2nd harmonic
    env = np.ones_like(t)
    n = int(SAMPLE_RATE * fade)
    env[:n] = np.linspace(0, 1, n)
    env[-n:] = np.linspace(1, 0, n)
    env *= np.exp(-t * 6)  # gentle decay, bell-like
    return wave * env * volume


def online_chime() -> np.ndarray:
    """Two quick rising notes: 'I'm here'. ~0.35s."""
    a = _tone(880.0, 0.16, 0.35)    # A5
    b = _tone(1318.5, 0.22, 0.30)   # E6
    gap = np.zeros(int(SAMPLE_RATE * 0.02))
    return np.concatenate([a, gap, b])


async def frames(samples: np.ndarray, chunk_ms: int = 20) -> AsyncIterator[rtc.AudioFrame]:
    pcm = np.clip(samples * 32767, -32768, 32767).astype(np.int16)
    step = SAMPLE_RATE * chunk_ms // 1000
    for i in range(0, len(pcm), step):
        chunk = pcm[i : i + step]
        yield rtc.AudioFrame(
            data=chunk.tobytes(), sample_rate=SAMPLE_RATE, num_channels=1, samples_per_channel=len(chunk)
        )
