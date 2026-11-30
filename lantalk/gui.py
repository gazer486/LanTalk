"""Tkinter 메인 스레드에서만 화면을 갱신한다."""
import time
import tkinter as tk
from tkinter import ttk, messagebox
from .audio import Microphone
from .discovery import Discovery
from .calls import Calls
from .diagnostics import log_path


class App:
    def __init__(self, root, name=None, interface="0.0.0.0"):
        self.root = root
        self.mic = Microphone()
        self.discovery = Discovery(name=name, interface=interface)
        self.calls = Calls(self.discovery.id, self.discovery.name, interface=interface)
        self.call_start_error = ""
        try:
            self.calls.start()
            self.discovery.call_port = self.calls.port
        except OSError as exc:
            self.call_start_error = str(exc)
        self.outputs = []
        self.devices = []
        self.last_samples = 0
        self.last_progress = time.monotonic()
        root.title("LanTalk — LAN 음성 통화")
        root.geometry("900x880")
        box = ttk.Frame(root, padding=20)
        box.pack(fill="both", expand=True)
        ttk.Label(box, text="마이크 / 출력 장치", font=("", 17)).pack(anchor="w")
        self.choice = ttk.Combobox(box, state="readonly", width=65)
        self.choice.pack(fill="x", pady=6)
        self.output_choice = ttk.Combobox(box, state="readonly", width=65)
        self.output_choice.pack(fill="x", pady=6)
        buttons = ttk.Frame(box)
        buttons.pack(fill="x")
        self.refresh_button = ttk.Button(buttons, text="장치 새로고침", command=self.refresh)
        self.refresh_button.pack(side="left")
        self.start_button = ttk.Button(buttons, text="시작", command=self.start)
        self.start_button.pack(side="left", padx=8)
        ttk.Button(buttons, text="중지", command=self.stop).pack(side="left")
        self.meter = ttk.Progressbar(box, maximum=60)
        self.meter.pack(fill="x", pady=6)
        self.level = tk.StringVar(value="입력 대기")
        ttk.Label(box, textvariable=self.level).pack(anchor="w")
        self.stats = tk.StringVar()
        ttk.Label(box, textvariable=self.stats).pack(anchor="w", pady=8)
        self.status = tk.StringVar(value="장치를 선택하고 시작하세요.")
        ttk.Label(box, textvariable=self.status, wraplength=660).pack(anchor="w", pady=8)
        ttk.Label(box, text="마이크 진단은 선택 사항입니다. 상대를 선택하고 통화 요청을 누르세요.",
                  wraplength=660).pack(anchor="w", pady=12)
        lan = ttk.LabelFrame(box, text="같은 LAN의 LanTalk 실행 컴퓨터", padding=10)
        lan.pack(fill="both", expand=True)
        ttk.Label(lan, text="내 표시 이름: " + self.discovery.name).pack(anchor="w")
        controls = ttk.Frame(lan)
        controls.pack(fill="x", pady=5)
        ttk.Button(controls, text="검색 시작 / 재시도", command=self.discovery.start).pack(side="left")
        ttk.Button(controls, text="검색 중지", command=self.stop_discovery).pack(side="left", padx=8)
        self.peers = ttk.Treeview(lan, columns=("name", "ip", "status"), show="headings", height=4)
        for key, label, width in (("name", "컴퓨터 이름", 250), ("ip", "IPv4 주소", 160),
                                  ("status", "통화 앱 상태", 250)):
            self.peers.heading(key, text=label)
            self.peers.column(key, width=width)
        self.peers.pack(fill="both", expand=True)
        self.lan_status = tk.StringVar(value="검색 시작 중")
        ttk.Label(lan, textvariable=self.lan_status, wraplength=740).pack(anchor="w", pady=6)
        call_box = ttk.LabelFrame(box, text="음성 통화 — 신뢰하는 LAN에서만 사용 (암호화 없음)", padding=8)
        call_box.pack(fill="x", pady=5)
        row = ttk.Frame(call_box)
        row.pack(fill="x")
        self.dial_button = ttk.Button(row, text="선택 상대에게 통화 요청", command=self.dial)
        self.dial_button.pack(side="left")
        self.accept_button = ttk.Button(row, text="수락", command=self.accept_call)
        self.accept_button.pack(side="left", padx=5)
        self.end_button = ttk.Button(row, text="거절 / 취소 / 종료", command=self.calls.hangup)
        self.end_button.pack(side="left")
        ttk.Label(call_box, text="수락 후 상시 양방향 통화 — 말할 때 버튼을 누를 필요가 없습니다.").pack(anchor="w")
        row = ttk.Frame(call_box)
        row.pack(fill="x")
        self.muted = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="마이크 음소거", variable=self.muted).pack(side="left", padx=8)
        ttk.Label(row, text="수신 음량").pack(side="left")
        self.volume = tk.DoubleVar(value=0.7)
        ttk.Scale(row, from_=0, to=1, variable=self.volume).pack(side="left", fill="x", expand=True)
        aec_row = ttk.Frame(call_box)
        aec_row.pack(fill="x")
        self.aec_enabled = tk.BooleanVar(value=True)
        self.aec_check = ttk.Checkbutton(aec_row, text="에코 제거(AEC)", variable=self.aec_enabled)
        self.aec_check.pack(side="left")
        ttk.Label(aec_row, text="추가 참조 지연(ms, 기본 0)").pack(side="left", padx=5)
        self.aec_delay = tk.IntVar(value=0)
        self.aec_delay_box = ttk.Spinbox(aec_row, from_=0, to=300, increment=10, textvariable=self.aec_delay, width=5)
        self.aec_delay_box.pack(side="left")
        self.call_status = tk.StringVar(value="통화 대기")
        ttk.Label(call_box, textvariable=self.call_status, wraplength=840).pack(anchor="w", pady=6)
        ttk.Label(call_box, text="AEC는 이 앱의 스피커 출력을 참조합니다. 처음에는 음량을 낮게 설정하세요. 효과는 장치/방 환경에 따라 다릅니다.", wraplength=840).pack(anchor="w")
        ttk.Label(call_box, text="진단 로그 (음성 저장 안 함): " + str(log_path()), wraplength=840).pack(anchor="w")
        self.discovery.start()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.timer = root.after(100, self.tick)

    def refresh(self):
        try:
            self.devices = self.mic.devices()
            self.outputs = [(i, dict(d)) for i, d in enumerate(self.mic.backend.query_devices()) if d.get("max_output_channels", 0) > 0]
            self.output_choice["values"] = ["OS 기본 출력"] + ["{}: {}".format(i, d["name"]) for i, d in self.outputs]
            self.output_choice.current(0)
            self.choice["values"] = ["{}: {}".format(i, d["name"]) for i, d in self.devices]
            if not self.devices:
                self.choice.set("")
                self.status.set("입력 장치가 없습니다. OS 사운드 설정과 연결을 확인하세요.")
                return
            try:
                default = self.mic.default_device()
            except Exception:
                default = -1
            index = next((n for n, (i, _) in enumerate(self.devices) if i == default), 0)
            self.choice.current(index)
            self.status.set("장치를 선택하고 시작하세요.")
        except Exception as exc:
            self.status.set("장치 조회 실패: {}".format(exc))

    def start(self):
        if self.calls.snapshot()["state"] != "idle":
            return
        index = self.choice.current()
        if index < 0 or index >= len(self.devices):
            messagebox.showwarning("장치 선택", "입력 장치를 선택하세요.")
            return
        try:
            self.mic.start(self.devices[index][0])
            self.last_samples = 0
            self.last_progress = time.monotonic()
        except Exception as exc:
            messagebox.showerror("마이크 시작 실패", str(exc) + "\n마이크 권한 및 OS 입력 장치를 확인하세요.")

    def stop(self):
        try:
            self.mic.stop()
        except Exception as exc:
            messagebox.showerror("중지 오류", str(exc))

    def stop_discovery(self):
        try:
            self.discovery.close()
        except Exception as exc:
            messagebox.showerror("검색 종료 오류", str(exc))

    def update_peers(self):
        snapshot = self.discovery.snapshot()
        wanted = {p["id"] for p in snapshot["peers"]}
        for item in self.peers.get_children():
            if item not in wanted:
                self.peers.delete(item)
        for p in snapshot["peers"]:
            age = max(0, time.monotonic() - p["last_seen"])
            values = (p["name"], p["ip"], ("요청 가능" if p.get("call_port") else "구버전/검색 전용") + " · {:.1f}초 전".format(age))
            if self.peers.exists(p["id"]):
                self.peers.item(p["id"], values=values)
            else:
                self.peers.insert("", "end", iid=p["id"], values=values)
        text = "{} · 상대 {}대".format(snapshot["state"], len(wanted))
        if snapshot["error"]:
            text += " / " + snapshot["error"]
        elif not wanted and snapshot["state"] == "검색 중":
            text += " / 상대 앱·방화벽·Wi-Fi 격리 설정을 확인하세요."
        self.lan_status.set(text)

    def configure_call(self):
        index = self.choice.current()
        if index < 0 or index >= len(self.devices):
            raise ValueError("입력 마이크를 선택하세요")
        self.mic.stop()
        output_index = self.output_choice.current() - 1
        output_device = self.outputs[output_index][0] if 0 <= output_index < len(self.outputs) else None
        delay = self.aec_delay.get()
        if not 0 <= delay <= 300:
            raise ValueError("AEC 추가 참조 지연은 0~300ms로 입력하세요")
        self.calls.configure(input_device=self.devices[index][0], output_device=output_device,
                             aec_enabled=self.aec_enabled.get(), aec_delay_ms=delay)
        self.muted.set(False)

    def dial(self):
        try:
            if self.call_start_error:
                raise RuntimeError(self.call_start_error)
            selected = self.peers.selection()
            peers = self.discovery.snapshot()["peers"]
            peer = next((p for p in peers if selected and p["id"] == selected[0]), None)
            if not peer or not peer.get("call_port"):
                raise ValueError("통화 가능한 상대를 선택하세요. 두 Mac 모두 최신 버전이어야 합니다.")
            self.configure_call()
            self.calls.dial(peer)
        except Exception as exc:
            messagebox.showerror("통화 요청 실패", str(exc))

    def accept_call(self):
        try:
            self.configure_call()
            self.calls.accept()
        except Exception as exc:
            messagebox.showerror("통화 수락 실패", str(exc))
            self.calls.hangup()

    def update_call(self):
        call = self.calls.snapshot()
        state = call["state"]
        self.calls.set_audio(muted=self.muted.get(), volume=self.volume.get())
        self.dial_button.configure(state="normal" if state == "idle" and not self.call_start_error else "disabled")
        self.accept_button.configure(state="normal" if state == "incoming" else "disabled")
        self.end_button.configure(state="normal" if state != "idle" else "disabled")
        editable = "normal" if state in ("idle", "incoming") else "disabled"
        self.aec_check.configure(state=editable)
        self.aec_delay_box.configure(state=editable)
        peer = call["peer"]
        text = call["message"]
        if peer:
            text += " / {} ({})".format(peer.get("name", "상대"), peer.get("ip", ""))
        if call["stats"]:
            stats = call["stats"]
            text += " / 송신 {} · 수신 {} · 보충 무음 {} · 버림 {}".format(stats["sent"], stats["received"], stats["missing"], stats["dropped"])
            text += " / AEC {} · 참조 {:.0%} · UDP 오류 {}".format(stats.get("aec", "확인 중"), stats.get("aec_coverage", 0), stats.get("udp_errors", 0))
            if stats.get("warning"):
                text += " / " + stats["warning"]
        self.call_status.set(self.call_start_error or text)
        return state

    def tick(self):
        self.update_peers()
        call_state = self.update_call()
        s = self.mic.snapshot
        running = s["running"]
        busy = call_state not in ("idle", "incoming")
        self.choice.configure(state="disabled" if running or busy else "readonly")
        self.output_choice.configure(state="disabled" if busy else "readonly")
        self.start_button.configure(state="disabled" if running or call_state != "idle" else "normal")
        self.refresh_button.configure(state="disabled" if running or busy else "normal")
        self.meter["value"] = max(0, min(60, s["dbfs"] + 60)) if running else 0
        self.level.set("RMS: {:.1f} dBFS    Peak: {:.1f} dBFS{}".format(
            s["dbfs"], s["peak_dbfs"], "    클리핑 주의" if s["peak"] >= 0.99 else ""))
        self.stats.set("샘플: {:,}    입력 분량: {:.1f}초    {:.0f} Hz    overflow: {}".format(
            s["samples"], s["seconds"], s["rate"], s["overflows"]))
        if s["samples"] != self.last_samples:
            self.last_samples = s["samples"]
            self.last_progress = time.monotonic()
        if running:
            detail = "소리 감지 (정상 판정 아님)" if s["dbfs"] > -50 else "소리가 작거나 무음"
            if time.monotonic() - self.last_progress > 2:
                detail = "샘플 수신 대기/정체 — 권한과 장치를 확인하세요"
            self.status.set(s["status"] + " / " + detail)
        elif s["samples"] or s["status"] != "대기":
            self.status.set(s["status"])
        self.timer = self.root.after(100, self.tick)

    def close(self):
        self.root.after_cancel(self.timer)
        try:
            self.mic.close()
        finally:
            try:
                self.discovery.close()
            finally:
                try:
                    self.calls.close()
                finally:
                    self.root.destroy()


def run(name=None, interface="0.0.0.0"):
    root = tk.Tk()
    App(root, name=name, interface=interface)
    root.mainloop()
