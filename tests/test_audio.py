import unittest
from types import SimpleNamespace
import numpy as np
from lantalk.audio import Microphone


class Stream:
    def __init__(self, backend, **kwargs):
        self.backend = backend
        self.kwargs = kwargs
        self.closed = False
        self.stopped = False
    def start(self):
        if self.backend.fail_start:
            raise RuntimeError("start failure")
    def stop(self):
        self.stopped = True
        if self.backend.fail_stop:
            raise RuntimeError("stop failure")
    def close(self):
        self.closed = True
    def feed(self, overflow=False):
        self.kwargs["callback"](np.full((480, 1), 0.5), 480, None,
                                SimpleNamespace(input_overflow=overflow))


class Backend:
    def __init__(self):
        self.default = SimpleNamespace(device=(1, 0))
        self.fail_start = self.fail_open = self.fail_stop = False
        self.entries = [dict(name="output", max_input_channels=0, default_samplerate=48000),
                        dict(name="mic", max_input_channels=1, default_samplerate=48000)]
        self.streams = []
    def query_devices(self, device=None, kind=None):
        return self.entries if device is None else self.entries[device]
    def check_input_settings(self, **kwargs):
        self.checked = kwargs
    def InputStream(self, **kwargs):
        if self.fail_open:
            raise RuntimeError("open failure")
        stream = Stream(self, **kwargs)
        self.streams.append(stream)
        return stream


class AudioTest(unittest.TestCase):
    def setUp(self):
        self.backend = Backend()
        self.mic = Microphone(self.backend)
    def tearDown(self):
        self.backend.fail_stop = False
        self.mic.close()
    def test_devices(self):
        self.assertEqual([i for i, _ in self.mic.devices()], [1])
        self.assertEqual(self.mic.default_device(), 1)
    def test_empty_devices(self):
        self.backend.entries = []
        self.assertEqual(self.mic.devices(), [])
    def test_capture(self):
        self.mic.start(1)
        stream = self.backend.streams[-1]
        stream.feed(True)
        s = self.mic.snapshot
        self.assertEqual(s["samples"], 480)
        self.assertEqual(s["overflows"], 1)
        self.assertAlmostEqual(s["seconds"], 0.01)
        self.assertEqual(s["rms"], 0.5)
        self.assertEqual(self.backend.checked["channels"], 1)
    def test_restart_and_stale_callback(self):
        self.mic.start(1)
        old = self.backend.streams[-1]
        old.feed()
        self.mic.start(1)
        old.feed()
        self.assertTrue(old.closed)
        self.assertTrue(old.stopped)
        self.assertEqual(self.mic.snapshot["samples"], 0)
        self.backend.streams[-1].feed()
        self.assertEqual(self.mic.snapshot["samples"], 480)
    def test_open_failure(self):
        self.backend.fail_open = True
        with self.assertRaises(RuntimeError):
            self.mic.start(1)
        self.assertIsNone(self.mic.stream)
        self.assertFalse(self.mic.snapshot["running"])
    def test_start_failure_cleanup(self):
        self.backend.fail_start = True
        with self.assertRaises(RuntimeError):
            self.mic.start(1)
        self.assertTrue(self.backend.streams[-1].closed)
        self.assertFalse(self.mic.snapshot["running"])
    def test_stop_failure_cleanup(self):
        self.mic.start(1)
        self.backend.fail_stop = True
        with self.assertRaises(RuntimeError):
            self.mic.stop()
        self.assertTrue(self.backend.streams[-1].closed)
        self.assertFalse(self.mic.snapshot["running"])
    def test_finished(self):
        self.mic.start(1)
        self.backend.streams[-1].kwargs["finished_callback"]()
        self.assertFalse(self.mic.snapshot["running"])
    def test_repeat_stop(self):
        self.mic.stop()
        self.mic.stop()
        self.assertFalse(self.mic.snapshot["running"])
