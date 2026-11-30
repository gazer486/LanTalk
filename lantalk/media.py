"""48 kHz mono PCM, 10 ms UDP packets; bounded queues, no audio in control TCP.
Full duplex after consent; timestamp-aligned AEC and tolerant UDP transport.
"""
import errno
from .aec import EchoCanceller, RenderHistory, AudioClock
import queue
import socket
import struct
import threading
import time
import uuid
import numpy as np

RATE = 48000
FRAMES = 480
HEADER = struct.Struct("!4s16sQ")
PAYLOAD = FRAMES * 2
SILENCE = bytes(PAYLOAD)


def packet(session, sequence, pcm):
    if len(pcm) != PAYLOAD:
        raise ValueError("PCM must contain 480 int16 samples")
    return HEADER.pack(b"LTA1", uuid.UUID(session).bytes, sequence) + pcm


def unpack(data, session):
    if len(data) != HEADER.size + PAYLOAD:
        raise ValueError("invalid audio packet length")
    magic, identity, sequence = HEADER.unpack_from(data)
    if magic != b"LTA1" or identity != uuid.UUID(session).bytes:
        raise ValueError("invalid audio session")
    return sequence, data[HEADER.size:]


class JitterBuffer:
    """Short reorder buffer. Late frames discarded; clock drift cannot grow latency."""
    def __init__(self, target=3, maximum=12):
        self.target, self.maximum = target, maximum
        self.frames = {}
        self.next = None
        self.highest = -1
        self.consumed = -1
        self.missing = 0
        self.dropped = 0
        self.lock = threading.Lock()

    def put(self, seq, data):
        with self.lock:
            if seq <= self.consumed or seq <= self.highest - 200 or (self.next is not None and seq < self.next):
                self.dropped += 1
                return
            if seq in self.frames:
                return
            self.highest = max(self.highest, seq)
            self.frames[seq] = data
            if len(self.frames) > self.maximum:
                old = min(self.frames)
                del self.frames[old]
                self.dropped += 1

    def get(self):
        with self.lock:
            if self.next is None:
                if len(self.frames) < self.target:
                    return SILENCE
                self.next = min(self.frames)
            # Catch up after a stall or capture/output clock drift.
            if self.frames and (max(self.frames) - self.next > self.maximum or len(self.frames) > self.target + 3):
                self.next = sorted(self.frames)[-self.target]
                for seq in list(self.frames):
                    if seq < self.next:
                        del self.frames[seq]
                        self.dropped += 1
            value = self.frames.pop(self.next, None)
            self.consumed = self.next
            self.next += 1
            if value is None:
                self.missing += 1
                if not self.frames:
                    self.next = None  # rebuffer, never keep playing old packets
                return SILENCE
            return value


class Media:
    def __init__(self, udp, peer, session, input_device=None, output_device=None,
                 backend=None, aec_enabled=True, aec_delay_ms=0):
        self.udp, self.peer, self.session = udp, peer, session
        self.input_device, self.output_device = input_device, output_device
        self.backend = backend
        self.aec_enabled, self.aec_delay_ms = aec_enabled, aec_delay_ms
        self.aec = None
        self.render = RenderHistory()
        self.input_clock, self.output_clock = AudioClock(), AudioClock()
        self.muted = False
        self.volume = 0.7
        self.jitter = JitterBuffer()
        self.outgoing = queue.Queue(maxsize=3)
        self.stop_event = threading.Event()
        self.input_stream = self.output_stream = None
        self.thread = None
        self.sent = self.received = self.capture_drops = self.overflows = 0
        self.error = self.warning = ""
        self.udp_errors = self.variable_blocks = 0
        self.peak = 0.0
        self.last_receive = self.last_capture = self.last_playback = 0.0
        self.capture_pending = np.empty(0, dtype=np.float32)
        self.capture_time = 0.0
        self.capture_muted = False
        self.play_pending = np.empty(0, dtype=np.float32)

    def input_callback(self, data, frames, timing, status):
        if self.stop_event.is_set():
            return
        try:
            self.last_capture = time.monotonic()
            if frames <= 0 or frames != len(data):
                raise ValueError("입력 프레임 데이터 불일치")
            if frames != FRAMES:
                self.variable_blocks += 1
            if status:
                self.overflows += 1
            samples = np.asarray(data[:, 0], dtype=np.float32)
            self.peak = float(np.max(np.abs(samples))) if samples.size else 0.0
            timestamp = self.input_clock.map(timing, "inputBufferAdcTime", self.last_capture)
            if self.capture_pending.size == 0:
                self.capture_time = timestamp
            elif abs(timestamp - (self.capture_time + self.capture_pending.size / RATE)) > 0.04:
                self.capture_pending = np.empty(0, dtype=np.float32)
                self.capture_time = timestamp
            combined_mute = self.capture_muted or bool(self.muted)
            self.capture_pending = np.concatenate((self.capture_pending, samples))
            while self.capture_pending.size >= FRAMES:
                capture = (self.capture_pending[:FRAMES].copy(), self.capture_time, combined_mute)
                combined_mute = bool(self.muted)
                self.capture_pending = self.capture_pending[FRAMES:]
                self.capture_time += FRAMES / RATE
                try:
                    self.outgoing.put_nowait(capture)
                except queue.Full:
                    try:
                        self.outgoing.get_nowait()
                    except queue.Empty:
                        pass
                    self.capture_drops += 1
                    try:
                        self.outgoing.put_nowait(capture)
                    except queue.Full:
                        pass
            self.capture_muted = combined_mute if self.capture_pending.size else False
        except Exception as exc:
            self.error = "입력 콜백 오류: " + repr(exc)

    def encode_capture(self, capture):
        samples, timestamp, muted = capture
        if self.aec:
            payload = self.aec.process(samples, timestamp)
        else:
            payload = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
        return SILENCE if muted or self.muted else payload

    def output_callback(self, out, frames, timing, status):
        out.fill(0)
        if self.stop_event.is_set():
            return
        try:
            self.last_playback = time.monotonic()
            if frames <= 0 or frames != len(out):
                raise ValueError("출력 프레임 데이터 불일치")
            if frames != FRAMES:
                self.variable_blocks += 1
            cursor = 0
            while cursor < frames:
                if self.play_pending.size == 0:
                    self.play_pending = np.frombuffer(self.jitter.get(), dtype="<i2").astype(np.float32) / 32768
                size = min(frames - cursor, len(self.play_pending))
                out[cursor:cursor + size] = (self.play_pending[:size] * self.volume)[:, None]
                self.play_pending = self.play_pending[size:]
                cursor += size
            if self.aec_enabled:
                self.render.add(self.output_clock.map(timing, "outputBufferDacTime", self.last_playback), out[:, 0])
        except Exception as exc:
            self.error = "출력 콜백 오류: " + repr(exc)
            out.fill(0)

    def start(self):
        if self.backend is None:
            import sounddevice
            self.backend = sounddevice
        self.backend.check_input_settings(device=self.input_device, channels=1, dtype="float32", samplerate=RATE)
        self.backend.check_output_settings(device=self.output_device, channels=1, dtype="float32", samplerate=RATE)
        try:
            if self.aec_enabled:
                self.aec = EchoCanceller(self.render, self.aec_delay_ms)
            self.udp.connect(self.peer)
            self.udp.settimeout(0.005)
            self.input_stream = self.backend.InputStream(device=self.input_device, channels=1,
                samplerate=RATE, dtype="float32", blocksize=FRAMES, callback=self.input_callback)
            self.output_stream = self.backend.OutputStream(device=self.output_device, channels=1,
                samplerate=RATE, dtype="float32", blocksize=FRAMES, callback=self.output_callback)
            self.output_stream.start()
            self.input_stream.start()
            self.thread = threading.Thread(target=self._network, name="lantalk-media", daemon=True)
            self.thread.start()
        except Exception:
            self.close()
            raise

    def recoverable(self, exc):
        transient = {errno.EINTR, errno.EAGAIN, errno.EWOULDBLOCK, errno.ENOBUFS,
                     errno.ECONNREFUSED, errno.EHOSTUNREACH, errno.ENETUNREACH, errno.ENETDOWN}
        if isinstance(exc, (socket.timeout, BlockingIOError)) or exc.errno in transient:
            self.udp_errors += 1
            self.warning = "일시적 UDP 오류: " + str(exc)
            return True
        return False

    def _network(self):
        sequence = 0
        try:
            while not self.stop_event.is_set():
                for _ in range(3):
                    try:
                        capture = self.outgoing.get_nowait()
                    except queue.Empty:
                        break
                    payload = self.encode_capture(capture)
                    encoded = packet(self.session, sequence, payload)
                    sequence += 1
                    try:
                        self.udp.send(encoded)
                        self.sent += 1
                    except OSError as exc:
                        if not self.recoverable(exc):
                            raise
                try:
                    raw = self.udp.recv(HEADER.size + PAYLOAD + 1)
                except socket.timeout:
                    continue
                except OSError as exc:
                    if not self.recoverable(exc):
                        raise
                    self.stop_event.wait(0.02)
                    continue
                try:
                    seq, payload = unpack(raw, self.session)
                except ValueError:
                    continue
                self.jitter.put(seq, payload)
                self.received += 1
                self.last_receive = time.monotonic()
                self.warning = ""
        except Exception as exc:
            if not self.stop_event.is_set():
                self.error = "미디어 작업 오류: " + repr(exc)

    def stats(self):
        now = time.monotonic()
        return dict(sent=self.sent, received=self.received, missing=self.jitter.missing,
                    dropped=self.capture_drops + self.jitter.dropped, overflows=self.overflows,
                    peak=self.peak, error=self.error, warning=self.warning,
                    udp_errors=self.udp_errors, variable_blocks=self.variable_blocks,
                    capture_age=round(now - self.last_capture, 2) if self.last_capture else None,
                    playback_age=round(now - self.last_playback, 2) if self.last_playback else None,
                    receive_age=round(now - self.last_receive, 2) if self.last_receive else None,
                    aec="활성" if self.aec else ("초기화 대기" if self.aec_enabled else "끔"),
                    aec_coverage=round(self.aec.coverage, 3) if self.aec else 0,
                    aec_frames=self.aec.frames if self.aec else 0,
                    adc_timing=self.input_clock.valid, dac_timing=self.output_clock.valid,
                    aec_resets=self.aec.resets if self.aec else 0)

    def close(self):
        self.stop_event.set()
        for stream in (self.input_stream, self.output_stream):
            if stream:
                try:
                    stream.stop()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
        self.input_stream = self.output_stream = None
        if self.thread:
            self.thread.join(timeout=1)
        # Session owns UDP; free native AEC only after its worker exits.
        if not self.thread or not self.thread.is_alive():
            self.aec = None
