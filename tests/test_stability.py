import errno
import json
import socket
import threading
import time
import unittest
import uuid
import numpy as np
from lantalk.calls import Control
from lantalk.diagnostics import connection_health
from lantalk.media import Media, SILENCE, FRAMES


class StabilityTest(unittest.TestCase):
    def test_udp_loss_does_not_hangup_live_control(self):
        self.assertIn("음성 수신 지연", connection_health(100, 1, 99, 2))

    def test_control_loss_does_not_hangup_live_audio(self):
        self.assertIn("제어 응답 지연", connection_health(100, 1, 2, 99))

    def test_both_channels_expire(self):
        with self.assertRaises(TimeoutError):
            connection_health(100, 1, 65, 60)
        self.assertEqual(connection_health(100, 99, 99, 0), "")

    def test_partial_control_write_preserves_suffix(self):
        class Socket:
            def __init__(self):
                self.wire = bytearray()
                self.calls = 0
            def settimeout(self, value):
                pass
            def send(self, data):
                self.calls += 1
                if self.calls == 2:
                    raise socket.timeout()
                size = min(3, len(data)) if self.calls == 1 else len(data)
                self.wire.extend(data[:size])
                return size
        sock = Socket()
        control = Control(sock)
        with self.assertRaises(TimeoutError):
            control.send("ping", timeout=0)
        control.send("ping")
        self.assertEqual(json.loads(sock.wire), {"kind": "ping"})
        self.assertEqual(bytes(sock.wire).count(b"\n"), 1)

    def test_fragmented_callback_sizes(self):
        media = Media(None, None, str(uuid.uuid4()), aec_enabled=False)
        for _ in range(2):
            media.input_callback(np.full((240, 1), 0.2, np.float32), 240, None, None)
        self.assertEqual(len(media.encode_capture(media.outgoing.get_nowait())), 960)
        self.assertFalse(media.error)
        for seq in range(3):
            media.jitter.put(seq, np.full(FRAMES, 10000, dtype="<i2").tobytes())
        out = np.empty((720, 1), np.float32)
        media.output_callback(out, 720, None, None)
        self.assertFalse(media.error)
        self.assertTrue(np.all(out > 0))
        self.assertEqual(len(media.play_pending), 240)

    def test_partial_muted_capture_cannot_leak_on_unmute(self):
        media = Media(None, None, str(uuid.uuid4()), aec_enabled=False)
        media.muted = True
        media.input_callback(np.full((240, 1), 0.2, np.float32), 240, None, None)
        media.muted = False
        media.input_callback(np.full((240, 1), 0.2, np.float32), 240, None, None)
        self.assertEqual(media.encode_capture(media.outgoing.get_nowait()), SILENCE)

    def test_reference_includes_actual_volume(self):
        media = Media(None, None, str(uuid.uuid4()))
        media.volume = 0.25
        for seq in range(3):
            media.jitter.put(seq, np.full(FRAMES, 10000, dtype="<i2").tobytes())
        out = np.zeros((480, 1), np.float32)
        media.output_callback(out, 480, None, None)
        np.testing.assert_allclose(media.render.blocks[-1][1], out[:, 0])
        self.assertAlmostEqual(float(out[0, 0]), 10000 / 32768 * 0.25)

    def test_udp_transient_error_recovers_in_worker(self):
        session = str(uuid.uuid4())
        media = Media(None, None, session, aec_enabled=False)
        class UDP:
            def __init__(self):
                self.failed_send = self.failed_recv = False
                self.sent = []
            def send(self, raw):
                if not self.failed_send:
                    self.failed_send = True
                    raise OSError(errno.ENOBUFS, "temporary pressure")
                self.sent.append(raw)
                return len(raw)
            def recv(self, size):
                if not self.failed_recv:
                    self.failed_recv = True
                    raise OSError(errno.ECONNREFUSED, "temporary peer restart")
                time.sleep(0.005)
                raise socket.timeout()
        udp = UDP()
        media.udp = udp
        media.input_callback(np.full((960, 1), 0.1, np.float32), 960, None, None)
        worker = threading.Thread(target=media._network)
        worker.start()
        try:
            deadline = time.monotonic() + 2
            while not udp.sent and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(udp.sent)
            self.assertTrue(worker.is_alive())
            self.assertFalse(media.error)
            self.assertGreaterEqual(media.udp_errors, 2)
        finally:
            media.stop_event.set()
            worker.join(1)

    def test_fatal_udp_error_is_not_hidden(self):
        media = Media(None, None, str(uuid.uuid4()))
        self.assertFalse(media.recoverable(OSError(errno.EBADF, "closed")))
