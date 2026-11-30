"""입력 전용 캡처. 콜백은 최신 snapshot 하나만 교체한다."""
from .levels import measure


class Microphone:
    def __init__(self, backend=None):
        self._backend = backend
        self.stream = None
        self._generation = 0
        self.snapshot = self._empty()

    @staticmethod
    def _empty():
        return dict(measure([]), samples=0, rate=0, seconds=0.0,
                    overflows=0, status="대기", running=False)

    @property
    def backend(self):
        if self._backend is None:
            import sounddevice
            self._backend = sounddevice
        return self._backend

    def devices(self):
        return [(i, dict(d)) for i, d in enumerate(self.backend.query_devices())
                if d["max_input_channels"] > 0]

    def default_device(self):
        return int(self.backend.default.device[0])

    def start(self, device):
        self.stop()
        info = self.backend.query_devices(device, "input")
        rate = float(info["default_samplerate"])
        self.backend.check_input_settings(device=device, channels=1,
                                          dtype="float32", samplerate=rate)
        self._generation += 1
        generation = self._generation
        self.snapshot = dict(self._empty(), rate=rate, running=True, status="입력 시작")
        samples = 0
        overflows = 0

        def callback(indata, frames, timing, status):
            nonlocal samples, overflows
            if generation != self._generation:
                return
            samples += frames
            if getattr(status, "input_overflow", False):
                overflows += 1
            values = measure(indata)
            self.snapshot = dict(values, samples=samples, rate=rate,
                                 seconds=samples / rate, overflows=overflows,
                                 status=str(status) if status else "입력 스트림 동작 중",
                                 running=True)

        def finished():
            if generation == self._generation:
                self.snapshot = dict(self.snapshot, running=False, status="입력 스트림 종료")

        stream = None
        try:
            stream = self.backend.InputStream(device=device, channels=1,
                samplerate=rate, dtype="float32", blocksize=0,
                callback=callback, finished_callback=finished)
            self.stream = stream
            stream.start()
        except Exception:
            self._generation += 1
            self.stream = None
            self.snapshot = dict(self.snapshot, running=False, status="입력 시작 실패")
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
            raise

    def stop(self):
        self._generation += 1
        stream, self.stream = self.stream, None
        try:
            if stream is not None:
                try:
                    stream.stop()
                finally:
                    stream.close()
        finally:
            self.snapshot = dict(self.snapshot, running=False, status="중지")

    close = stop
