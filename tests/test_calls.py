"""Tests use generated samples; never assert real hardware quality."""
import socket
import threading
import time
import unittest
import uuid
import numpy as np
from lantalk.media import Media, JitterBuffer, packet, unpack, SILENCE, FRAMES, RATE
from lantalk.calls import Calls


class FakeStream:
    def __init__(self, backend, output, **options):
        self.backend, self.output, self.options = backend, output, options
        self.stop_event = threading.Event()
        self.thread = None
        self.closed = False

    def start(self):
        self.backend.starts += 1
        def pump():
            position = 0
            while not self.stop_event.is_set():
                t = (np.arange(FRAMES) + position) / RATE
                position += FRAMES
                data = np.zeros((FRAMES, 1), dtype=np.float32) if self.output else (0.25 * np.sin(2 * np.pi * self.backend.frequency * t)).astype(np.float32)[:, None]
                self.options["callback"](data, FRAMES, None, None)
                if self.output and np.max(np.abs(data)) > 0.01:
                    self.backend.audible += 1
                self.stop_event.wait(FRAMES / RATE)
        self.thread = threading.Thread(target=pump, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(1)

    def close(self):
        self.stop()
        self.closed = True


class FakeBackend:
    instances = 0

    def __init__(self):
        self.frequency = (311, 701)[FakeBackend.instances % 2]
        FakeBackend.instances += 1
        self.starts = self.audible = 0
        self.streams = []

    def check_input_settings(self, **kwargs):
        pass

    def check_output_settings(self, **kwargs):
        pass

    def InputStream(self, **kwargs):
        stream = FakeStream(self, False, **kwargs)
        self.streams.append(stream)
        return stream

    def OutputStream(self, **kwargs):
        stream = FakeStream(self, True, **kwargs)
        self.streams.append(stream)
        return stream


def wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition timed out")


class MediaTest(unittest.TestCase):
    def test_packet_roundtrip(self):
        session = str(uuid.uuid4())
        self.assertEqual(unpack(packet(session, 42, SILENCE), session), (42, SILENCE))

    def test_wrong_session_size_magic(self):
        session = str(uuid.uuid4())
        encoded = packet(session, 0, SILENCE)
        for raw in (encoded[:-1], encoded + b"0", b"FAIL" + encoded[4:]):
            with self.assertRaises(ValueError):
                unpack(raw, session)
        with self.assertRaises(ValueError):
            unpack(encoded, str(uuid.uuid4()))
        with self.assertRaises(ValueError):
            packet(session, 0, b"bad")

    def test_reorder_duplicate_late(self):
        buffer = JitterBuffer()
        for seq in (2, 0, 1, 1):
            buffer.put(seq, bytes([seq]) * 960)
        self.assertEqual(buffer.get(), bytes(960))
        self.assertEqual(buffer.get(), bytes([1]) * 960)
        buffer.put(0, SILENCE)
        self.assertEqual(buffer.dropped, 1)
        self.assertEqual(buffer.get(), bytes([2]) * 960)

    def test_silence_for_missing_and_rebuffer(self):
        buffer = JitterBuffer(target=1)
        self.assertEqual(buffer.get(), SILENCE)
        buffer.put(10, b"a" * 960)
        self.assertEqual(buffer.get(), b"a" * 960)
        self.assertEqual(buffer.get(), SILENCE)
        buffer.put(20, b"b" * 960)
        self.assertEqual(buffer.get(), b"b" * 960)

    def test_replayed_packet_after_underrun_is_discarded(self):
        buffer = JitterBuffer(target=1)
        buffer.put(10, b"a" * 960)
        buffer.get()
        buffer.get()
        buffer.put(10, b"a" * 960)
        self.assertFalse(buffer.frames)
        self.assertEqual(buffer.get(), SILENCE)

    def test_bounded_jitter_and_catchup(self):
        buffer = JitterBuffer()
        for seq in range(100):
            buffer.put(seq, SILENCE)
        self.assertLessEqual(len(buffer.frames), 12)
        buffer.get()
        self.assertLessEqual(len(buffer.frames), 3)

    def test_default_continuous_capture_mute_unmute_and_queue(self):
        media = Media(None, None, str(uuid.uuid4()))
        data = np.full((480, 1), 0.5, np.float32)
        # Default capture transmits immediately; no PTT setter or timer.
        media.input_callback(data, 480, None, None)
        self.assertNotEqual(media.encode_capture(media.outgoing.get_nowait()), SILENCE)
        media.muted = True
        media.input_callback(data, 480, None, None)
        self.assertEqual(media.encode_capture(media.outgoing.get_nowait()), SILENCE)
        media.muted = False
        media.input_callback(data, 480, None, None)
        self.assertNotEqual(media.encode_capture(media.outgoing.get_nowait()), SILENCE)
        for _ in range(100):
            media.input_callback(data, 480, None, None)
        self.assertEqual(media.outgoing.qsize(), 3)

    def test_playback_continues_while_transmitting_or_muted(self):
        media = Media(None, None, str(uuid.uuid4()))
        for n in range(3):
            media.jitter.put(n, np.full(480, 10000, dtype="<i2").tobytes())
        data = np.full((480, 1), 0.5, np.float32)
        media.input_callback(data, 480, None, None)
        self.assertNotEqual(media.encode_capture(media.outgoing.get_nowait()), SILENCE)
        output = np.zeros((480, 1), np.float32)
        media.output_callback(output, 480, None, None)
        self.assertTrue(np.any(output))
        media.muted = True
        media.output_callback(output, 480, None, None)
        self.assertTrue(np.any(output))

    def test_partial_stream_open_cleanup(self):
        backend = FakeBackend()
        def fail(**kwargs):
            raise RuntimeError("output unavailable")
        backend.OutputStream = fail
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            media = Media(udp, ("127.0.0.1", 45459), str(uuid.uuid4()), backend=backend)
            with self.assertRaises(RuntimeError):
                media.start()
            self.assertTrue(backend.streams[0].closed)
        finally:
            udp.close()


class CallsTest(unittest.TestCase):
    def setUp(self):
        self.backends = [FakeBackend(), FakeBackend()]
        self.services = []
        for i, backend in enumerate(self.backends):
            def factory(*args, _backend=backend, **kwargs):
                return Media(*args, backend=_backend, **kwargs)
            service = Calls(str(uuid.uuid4()), "test-" + str(i), interface="127.0.0.1", media_factory=factory)
            service.start()
            self.services.append(service)
        self.a, self.b = self.services

    def tearDown(self):
        for service in self.services:
            service.close()
        for backend in self.backends:
            self.assertTrue(all(s.closed for s in backend.streams))

    def dial(self):
        self.a.dial(dict(id=self.b.identity, name=self.b.name, ip="127.0.0.1", call_port=self.b.port))
        wait_for(lambda: self.b.snapshot()["state"] == "incoming")

    def test_consent_bidirectional_pcm_and_hangup(self):
        self.dial()
        self.assertEqual([b.starts for b in self.backends], [0, 0])
        self.b.accept()
        wait_for(lambda: all(s.snapshot()["state"] == "active" for s in self.services))
        wait_for(lambda: all(b.audible >= 3 for b in self.backends))
        for service in self.services:
            stats = service.snapshot()["stats"]
            self.assertGreater(stats["sent"], 0)
            self.assertGreater(stats["received"], 0)
        self.a.hangup()
        wait_for(lambda: all(s.snapshot()["state"] == "idle" for s in self.services))

    def test_repeat_call_and_sustained_media(self):
        for _ in range(2):
            self.dial()
            self.b.accept()
            wait_for(lambda: all(s.snapshot()["state"] == "active" for s in self.services))
            wait_for(lambda: all(s.snapshot()["stats"].get("received", 0) >= 300 for s in self.services), timeout=8)
            self.a.hangup()
            wait_for(lambda: all(s.snapshot()["state"] == "idle" for s in self.services))

    def test_reject_never_opens_microphone(self):
        self.dial()
        self.b.hangup()
        wait_for(lambda: all(s.snapshot()["state"] == "idle" for s in self.services))
        self.assertEqual([b.starts for b in self.backends], [0, 0])

    def test_caller_cancel_clears_incoming_without_capture(self):
        self.dial()
        self.a.hangup()
        wait_for(lambda: all(s.snapshot()["state"] == "idle" for s in self.services))
        self.assertEqual([b.starts for b in self.backends], [0, 0])

    def test_cannot_start_second_call(self):
        self.dial()
        with self.assertRaises(RuntimeError):
            self.a.dial(dict(id=self.b.identity, ip="127.0.0.1", call_port=self.b.port))

    def test_peer_audio_failure_closes_both(self):
        def fail(*args, **kwargs):
            raise RuntimeError("device missing")
        self.b.media_factory = fail
        self.dial()
        self.b.accept()
        wait_for(lambda: all(s.snapshot()["state"] == "idle" for s in self.services))
        self.assertIn("device missing", self.b.snapshot()["message"])

    def test_peer_quit_closes_call(self):
        self.dial()
        self.b.accept()
        wait_for(lambda: all(s.snapshot()["state"] == "active" for s in self.services))
        self.b.close()
        wait_for(lambda: self.a.snapshot()["state"] == "idle")

    def test_wrong_target_never_opens_microphone(self):
        self.a.dial(dict(id=str(uuid.uuid4()), ip="127.0.0.1", call_port=self.b.port))
        wait_for(lambda: self.a.snapshot()["state"] == "idle")
        self.assertEqual([b.starts for b in self.backends], [0, 0])
