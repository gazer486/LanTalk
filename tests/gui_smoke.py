"""GUI 実起動検証: fake audio backend only; no hardware claim."""
import tkinter as tk
from unittest.mock import patch
from lantalk.audio import Microphone
from lantalk.gui import App
from test_audio import Backend

backend = Backend()
root = tk.Tk()
with patch("lantalk.gui.Microphone", lambda: Microphone(backend)):
    app = App(root)
root.update()
assert app.choice.current() == 0
app.start()
backend.streams[-1].feed()
# Existing timer fires through the actual Tk event loop.
root.after(150, root.quit)
root.mainloop()
assert "480" in app.stats.get(), app.stats.get()
assert "소리 감지" in app.status.get(), app.status.get()
app.stop()
assert backend.streams[-1].closed
app.start()
assert app.mic.snapshot["running"]
from lantalk.discovery import Discovery
import time
peer = Discovery(name="GUI-test-peer", interval=0.2)
peer.start()
try:
    deadline = time.monotonic() + 6
    while not app.peers.exists(peer.id) and time.monotonic() < deadline:
        root.update()
        time.sleep(0.05)
    assert app.peers.exists(peer.id), app.lan_status.get()
    assert app.peers.item(peer.id)["values"][0] == "GUI-test-peer"
    peer.close()
    deadline = time.monotonic() + 9
    while app.peers.exists(peer.id) and time.monotonic() < deadline:
        root.update()
        time.sleep(0.05)
    assert not app.peers.exists(peer.id)
finally:
    peer.close()
    app.close()
assert backend.streams[-1].closed
assert not app.discovery.thread.is_alive()
print("PASS: GUI microphone lifecycle (fake audio), real LAN peer display/removal and cleanup")
