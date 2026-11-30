"""Real Tk + discovery + TCP/UDP + fake audio streams, two app windows."""
import time
import tkinter as tk
from unittest.mock import patch
from lantalk.audio import Microphone
from lantalk.calls import Calls
from lantalk.media import Media
from lantalk.gui import App
from test_audio import Backend
from test_calls import FakeBackend


def wait_gui(root, predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root.update()
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("GUI call wait timed out")


def run():
    root = tk.Tk()
    backends = []
    apps = []
    def create_calls(*args, **kwargs):
        backend = FakeBackend()
        backends.append(backend)
        def media(*args, **kwargs):
            return Media(*args, backend=backend, **kwargs)
        return Calls(*args, media_factory=media, **kwargs)
    try:
        with patch("lantalk.gui.Microphone", lambda: Microphone(Backend())), patch("lantalk.gui.Calls", create_calls):
            apps.append(App(root, name="call-gui-A"))
            apps.append(App(tk.Toplevel(root), name="call-gui-B"))
        a, b = apps
        assert all(not hasattr(app, "ptt") and not hasattr(app, "speaker_mode") for app in apps)
        wait_gui(root, lambda: a.peers.exists(b.discovery.id) and b.peers.exists(a.discovery.id))
        a.peers.selection_set(b.discovery.id)
        a.dial_button.invoke()
        wait_gui(root, lambda: b.calls.snapshot()["state"] == "incoming")
        wait_gui(root, lambda: str(b.accept_button["state"]) == "normal")
        assert all(backend.starts == 0 for backend in backends), "audio before consent"
        b.accept_button.invoke()
        wait_gui(root, lambda: all(app.calls.snapshot()["state"] == "active" for app in apps))
        wait_gui(root, lambda: all(backend.audible >= 3 for backend in backends))
        print("PASS GUI: default continuous call without PTT or mode selection")
        counts = [backend.audible for backend in backends]
        a.root.event_generate("<FocusOut>")
        b.root.event_generate("<FocusOut>")
        wait_gui(root, lambda: all(backend.audible >= count + 10 for backend, count in zip(backends, counts)))
        print("PASS GUI: bidirectional output continues after focus loss")
        a.muted.set(True)
        wait_gui(root, lambda: a.calls.current.media.muted)
        a.muted.set(False)
        wait_gui(root, lambda: not a.calls.current.media.muted)
        print("PASS GUI: mute/unmute controls retained")
        print("PACKET STATS", [app.calls.snapshot()["stats"] for app in apps])
        a.end_button.invoke()
        wait_gui(root, lambda: all(app.calls.snapshot()["state"] == "idle" for app in apps))
        print("PASS GUI: hangup clears both calls")
    finally:
        for app in reversed(apps):
            app.close()
        for backend in backends:
            assert all(stream.closed for stream in backend.streams)


if __name__ == "__main__":
    run()
