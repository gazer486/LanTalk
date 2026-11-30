"""Timestamp-aligned playback reference and native Speex AEC via pyaec.
Only this application's actual rendered samples are referenced. No recording.
"""
from collections import deque
import math
import time
import numpy as np

RATE = 48000
FRAMES = 480


def audio_time(timing, field, fallback=None):
    """Map each stream's PortAudio ADC/DAC clock to local monotonic time."""
    now = time.monotonic() if fallback is None else fallback
    try:
        event = float(getattr(timing, field))
        current = float(timing.currentTime)
        delta = event - current
        if not math.isfinite(delta) or abs(delta) > 2 or event <= 0:
            return now
        return now + delta
    except (AttributeError, TypeError, ValueError):
        return now


class AudioClock:
    """Keep ADC/DAC placement stable despite Python callback scheduling jitter."""
    def __init__(self):
        self.offset = None
        self.valid = False

    def map(self, timing, field, now):
        try:
            current = float(timing.currentTime)
            stamp = float(getattr(timing, field))
            if not math.isfinite(current) or not math.isfinite(stamp) or stamp <= 0 or abs(stamp-current) > 2:
                raise ValueError()
            candidate = now-current
            if self.offset is None or abs(candidate-self.offset) > 1:
                self.offset = candidate
            else:
                # Earliest callback arrival estimates clock offset; later
                # Python scheduling delays must not move the audio timeline.
                self.offset = min(self.offset, candidate)
            self.valid = True
            return stamp+self.offset
        except (AttributeError, TypeError, ValueError):
            self.valid = False
            return now


class RenderHistory:
    def __init__(self):
        # Each entry owns immutable samples; only the output callback appends.
        self.blocks = deque(maxlen=200)

    def add(self, start, samples):
        self.blocks.append((start, np.asarray(samples, dtype=np.float32).reshape(-1).copy()))

    def reference(self, start, count=FRAMES):
        result = np.zeros(count, dtype=np.float32)
        covered = np.zeros(count, dtype=bool)
        end = start + count / RATE
        for block_start, samples in tuple(self.blocks):
            if block_start >= end or block_start + len(samples) / RATE <= start:
                continue
            offset = int(round((block_start - start) * RATE))
            dst = max(0, offset)
            src = max(0, -offset)
            size = min(count - dst, len(samples) - src)
            if size > 0:
                result[dst:dst + size] = samples[src:src + size]
                covered[dst:dst + size] = True
        return result, float(np.mean(covered))


class StreamingFIR:
    """Causal anti-alias/interpolation filter for 48k <-> 8k voice processing."""
    def __init__(self):
        n = np.arange(97) - 48
        self.taps = 2 * 0.07 * np.sinc(2 * 0.07 * n) * np.hanning(97)
        self.taps /= np.sum(self.taps)
        self.history = np.zeros(96)

    def apply(self, data):
        joined = np.concatenate((self.history, data))
        output = np.convolve(joined, self.taps, mode="valid")
        self.history = joined[-96:].copy()
        return output


class EchoCanceller:
    def __init__(self, history, delay_ms=0):
        if not 0 <= delay_ms <= 300:
            raise ValueError("AEC 참조 지연은 0~300ms입니다")
        try:
            from pyaec import Aec
            self.factory = Aec
            # 200 ms room echo tail. Disable noise gate: preserve double talk.
            self.engine = Aec(80, 1600, 8000, False)
        except Exception as exc:
            raise RuntimeError("AEC 초기화 실패. python -m pip install -r requirements.txt 실행 후 재시도: " + str(exc)) from exc
        self.near_filter = StreamingFIR()
        self.far_filter = StreamingFIR()
        self.output_filter = StreamingFIR()
        self.history = history
        self.delay = delay_ms / 1000
        self.last_time = None
        self.coverage = 0.0
        self.frames = 0
        self.resets = 0

    def process(self, microphone, capture_time):
        pcm = np.asarray(microphone, dtype=np.float32).reshape(-1)
        if len(pcm) != FRAMES:
            raise ValueError("AEC requires a 480-sample frame")
        if self.last_time is not None and abs(capture_time - self.last_time - FRAMES / RATE) > 0.04:
            self.engine = self.factory(80, 1600, 8000, False)
            self.near_filter = StreamingFIR()
            self.far_filter = StreamingFIR()
            self.output_filter = StreamingFIR()
            self.resets += 1
        self.last_time = capture_time
        reference, self.coverage = self.history.reference(capture_time - self.delay)
        # pyaec 1.0.1 does not configure Speex's echo sample-rate via ctl.
        # Its native default is 8kHz: explicitly resample rather than running
        # 48k samples through a wrongly tuned high-pass/adaptation filter.
        near = (np.clip(self.near_filter.apply(pcm)[::6], -1, 1) * 32767).astype(np.int16)
        far = (np.clip(self.far_filter.apply(reference)[::6], -1, 1) * 32767).astype(np.int16)
        output = np.asarray(self.engine.cancel_echo(near, far), dtype=np.float64)
        upsampled = np.zeros(FRAMES)
        upsampled[::6] = output
        rendered = self.output_filter.apply(upsampled) * 6
        self.frames += 1
        return np.clip(rendered, -32768, 32767).astype("<i2").tobytes()
