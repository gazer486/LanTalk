"""Real TCP/UDP, native AEC, fake devices: 60-second fault-injection soak."""
import socket
import time
import uuid
from lantalk.calls import Calls
from lantalk.media import Media
from test_calls import FakeBackend, wait_for


class LossySocket:
    def __init__(self, sock):
        self.sock = sock
        self.drop_until = 0.0
    def __getattr__(self, key):
        return getattr(self.sock, key)
    def recv(self, count):
        value = self.sock.recv(count)
        if time.monotonic() < self.drop_until:
            raise socket.timeout()
        return value


def run():
    services = []
    backends = []
    for n in range(2):
        backend = FakeBackend()
        backends.append(backend)
        def factory(udp, *args, _backend=backend, **kwargs):
            return Media(LossySocket(udp), *args, backend=_backend, **kwargs)
        service = Calls(str(uuid.uuid4()), "soak-" + str(n), interface="127.0.0.1", media_factory=factory)
        service.start()
        services.append(service)
    a, b = services
    try:
        a.dial(dict(id=b.identity, name=b.name, ip="127.0.0.1", call_port=b.port))
        wait_for(lambda: b.snapshot()["state"] == "incoming")
        b.accept()
        wait_for(lambda: all(s.snapshot()["state"] == "active" for s in services))
        started = time.monotonic()
        real_send = a.current.control.send
        def delayed_ping(kind, **fields):
            elapsed = time.monotonic() - started
            if kind == "ping" and 32 <= elapsed < 40:
                return
            return real_send(kind, **fields)
        a.current.control.send = delayed_ping
        dropped = False
        warned_media = warned_control = False
        while time.monotonic() - started < 60:
            elapsed = time.monotonic() - started
            if elapsed >= 5 and not dropped:
                a.current.media.udp.drop_until = time.monotonic() + 13
                dropped = True
                print("Injected 13-second one-way UDP loss", flush=True)
            states = [s.snapshot() for s in services]
            assert all(s["state"] == "active" for s in states), states
            warned_media |= "음성 수신 지연" in states[0]["message"]
            warned_control |= "제어 응답 지연" in states[1]["message"]
            time.sleep(0.1)
        assert warned_media and warned_control, "Expected degraded-state warnings"
        for service in services:
            stats = service.snapshot()["stats"]
            assert stats["received"] > 1000 and stats["aec_frames"] > 1000, stats
            assert stats["receive_age"] < 1 and not stats["error"], stats
        print("PASS: 60-second native-AEC call survived 13s media loss and 8s heartbeat delay")
        print("Final stats:", [s.snapshot()["stats"] for s in services])
        a.hangup()
        wait_for(lambda: all(s.snapshot()["state"] == "idle" for s in services))
    finally:
        for service in services:
            service.close()
        assert all(stream.closed for backend in backends for stream in backend.streams)


if __name__ == "__main__":
    run()
