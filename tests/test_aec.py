"""Real native AEC with deterministic synthetic signals, not room measurements."""
import unittest
from types import SimpleNamespace
import numpy as np
from lantalk.aec import EchoCanceller, RenderHistory, AudioClock, audio_time, RATE, FRAMES


class AecTest(unittest.TestCase):
    def test_timestamp_mapping(self):
        timing = SimpleNamespace(currentTime=100, inputBufferAdcTime=99.98, outputBufferDacTime=100.05)
        self.assertAlmostEqual(audio_time(timing, "inputBufferAdcTime", 200), 199.98)
        self.assertAlmostEqual(audio_time(timing, "outputBufferDacTime", 200), 200.05)
        self.assertEqual(audio_time(None, "inputBufferAdcTime", 200), 200)

    def test_callback_jitter_does_not_move_audio_clock(self):
        clock = AudioClock()
        a = SimpleNamespace(currentTime=100, inputBufferAdcTime=99.98)
        b = SimpleNamespace(currentTime=100.01, inputBufferAdcTime=99.99)
        first = clock.map(a, "inputBufferAdcTime", 200)
        second = clock.map(b, "inputBufferAdcTime", 200.015)
        self.assertAlmostEqual(second-first, 0.01)

    def test_reference_alignment_partial_and_bound(self):
        history = RenderHistory()
        history.add(10, np.full(FRAMES, 0.25))
        history.add(10.01, np.full(FRAMES, 0.5))
        frame, coverage = history.reference(10.005)
        np.testing.assert_allclose(frame[:240], 0.25)
        np.testing.assert_allclose(frame[240:], 0.5)
        self.assertEqual(coverage, 1)
        for n in range(300):
            history.add(20 + n * 0.01, np.zeros(FRAMES))
        self.assertEqual(len(history.blocks), 200)

    def run_echo(self, double_talk=False):
        rng = np.random.default_rng(713)
        count = RATE * 6
        far = rng.normal(0, 0.075, count).astype(np.float32)
        echo = np.zeros(count, np.float32)
        echo[240:] += far[:-240] * 0.45
        echo[720:] += far[:-720] * 0.15
        own = np.zeros(count, np.float32)
        if double_talk:
            t = np.arange(RATE * 2) / RATE
            own[-RATE * 2:] = 0.05 * np.sin(2 * np.pi * 311 * t) + 0.02 * np.sin(2 * np.pi * 701 * t)
        history = RenderHistory()
        engine = EchoCanceller(history)
        output = []
        baseline = []
        near_engine = EchoCanceller(RenderHistory())
        echo_baseline = []
        echo_engine = EchoCanceller(RenderHistory())
        for i in range(0, count, FRAMES):
            timestamp = 10 + i / RATE
            history.add(timestamp, far[i:i+FRAMES])
            out = engine.process(echo[i:i+FRAMES] + own[i:i+FRAMES], timestamp)
            output.append(np.frombuffer(out, dtype="<i2").astype(np.float32) / 32767)
            baseline.append(np.frombuffer(near_engine.process(own[i:i+FRAMES], timestamp), dtype="<i2").astype(np.float32) / 32767)
            echo_baseline.append(np.frombuffer(echo_engine.process(echo[i:i+FRAMES], timestamp), dtype="<i2").astype(np.float32) / 32767)
        result = np.concatenate(output)
        window = slice(-RATE, None)
        baseline = np.concatenate(baseline)
        residual = result[window] - baseline[window]
        # Same voice-band/high-pass path for baseline: do not count bandwidth
        # reduction itself as AEC benefit.
        processed_echo = np.concatenate(echo_baseline)[window]
        reduction = 10 * np.log10(np.mean(processed_echo ** 2) / max(np.mean(residual ** 2), 1e-12))
        return reduction, result[window], baseline[window]

    def test_native_echo_reduction(self):
        reduction, _, _ = self.run_echo()
        print("Synthetic echo-only reduction: {:.2f} dB".format(reduction))
        self.assertGreater(reduction, 15)

    def test_double_talk_not_half_duplex(self):
        reduction, result, own = self.run_echo(True)
        gain = float(np.dot(result, own) / np.dot(own, own))
        print("Synthetic double-talk reduction: {:.2f} dB; near-voice gain {:.3f}".format(reduction, gain))
        self.assertGreater(reduction, 8)
        self.assertGreater(gain, 0.7)
        self.assertLess(gain, 1.3)

    def test_no_reference_preserves_near_voice(self):
        engine = EchoCanceller(RenderHistory())
        outputs = []
        for n in range(100):
            t = (np.arange(FRAMES) + n * FRAMES) / RATE
            signal = 0.1 * np.sin(2 * np.pi * 333 * t)
            outputs.append(np.frombuffer(engine.process(signal, 10 + n * 0.01), dtype="<i2").astype(float))
        self.assertGreater(np.std(np.concatenate(outputs)[-4800:]), 1000)
        self.assertEqual(engine.coverage, 0)
