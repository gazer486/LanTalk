"""One consent-gated call: TCP control + session-scoped UDP media.
Trusted LAN only: plaintext, no authenticated identity or encryption.
"""
import json
import socket
import threading
import time
import uuid
from .media import Media
from .diagnostics import event, connection_health


class Control:
    def __init__(self, sock):
        self.sock = sock
        self.buffer = b""
        self.pending = b""
        sock.settimeout(0.2)

    def send(self, kind, timeout=3.0, **fields):
        raw = json.dumps(dict(kind=kind, **fields), ensure_ascii=False).encode() + b"\n"
        if not (kind == "ping" and self.pending):
            self.pending += raw
        if len(self.pending) > 2048:
            raise ValueError("control send buffer too large")
        deadline = time.monotonic() + timeout
        while self.pending:
            try:
                sent = self.sock.send(self.pending)
                if not sent:
                    raise ConnectionError("제어 연결 송신 종료")
                self.pending = self.pending[sent:]
            except (socket.timeout, BlockingIOError):
                pass
            if self.pending and time.monotonic() >= deadline:
                # Preserve unsent suffix: retry MUST NOT duplicate a JSON line.
                raise TimeoutError("제어 송신 지연 (재시도 대기)")

    def receive(self, timeout, stop):
        deadline = time.monotonic() + timeout
        while not stop.is_set():
            if b"\n" in self.buffer:
                line, self.buffer = self.buffer.split(b"\n", 1)
                try:
                    value = json.loads(line.decode())
                except (ValueError, UnicodeError, RecursionError) as exc:
                    raise ValueError("잘못된 통화 제어 데이터") from exc
                if not isinstance(value, dict) or not isinstance(value.get("kind"), str):
                    raise ValueError("잘못된 통화 제어 메시지")
                return value
            if time.monotonic() >= deadline:
                raise TimeoutError("상대 응답 시간 초과")
            try:
                data = self.sock.recv(1024)
            except socket.timeout:
                continue
            if not data:
                raise ConnectionError("상대 연결 종료")
            self.buffer += data
            if len(self.buffer) > 2048:
                raise ValueError("통화 제어 메시지가 너무 큽니다")
        raise InterruptedError("통화 종료")


def valid_port(value):
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError("잘못된 오디오 포트")
    return value


class Session:
    def __init__(self, peer=None):
        self.peer = peer or {}
        self.stop = threading.Event()
        self.decision = threading.Event()
        self.accepted = False
        self.thread = None
        self.control = None
        self.media = None


class Calls:
    def __init__(self, identity, name, interface="0.0.0.0", media_factory=Media):
        self.identity, self.name, self.interface = identity, name, interface
        self.media_factory = media_factory
        self.lock = threading.Lock()
        self.current = None
        self.state, self.message = "idle", "통화 대기"
        self.config = dict(input_device=None, output_device=None, aec_enabled=True, aec_delay_ms=0)
        self.listener = None
        self.port = 0
        self.closed = threading.Event()
        self.listener_thread = None

    def start(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind((self.interface, 0))
            sock.listen(2)
            sock.settimeout(0.2)
        except Exception:
            sock.close()
            raise
        self.listener = sock
        self.port = sock.getsockname()[1]
        self.listener_thread = threading.Thread(target=self._listen, name="lantalk-calls", daemon=True)
        self.listener_thread.start()

    def configure(self, **options):
        with self.lock:
            self.config.update(options)

    def snapshot(self):
        with self.lock:
            session = self.current
            return dict(state=self.state, message=self.message,
                        peer=dict(session.peer) if session else {},
                        stats=session.media.stats() if session and session.media else {})

    def _state(self, session, state, message):
        changed = False
        with self.lock:
            if self.current is session:
                changed = (self.state, self.message) != (state, message)
                self.state, self.message = state, message
        if changed:
            event("call_state", state=state, message=message)

    def _reserve(self, session):
        with self.lock:
            if self.current or self.closed.is_set():
                return False
            self.current = session
            self.state, self.message = "connecting", "연결 중"
            return True

    def dial(self, peer):
        valid_port(peer.get("call_port"))
        session = Session(dict(peer))
        if not self._reserve(session):
            raise RuntimeError("진행 중인 통화를 먼저 종료하세요")
        session.thread = threading.Thread(target=self._session, args=(session, None), daemon=True)
        session.thread.start()

    def accept(self):
        with self.lock:
            if self.current and self.state == "incoming":
                self.current.accepted = True
                self.current.decision.set()

    def hangup(self):
        with self.lock:
            if self.current:
                self.current.stop.set()
                self.current.decision.set()

    def set_audio(self, muted=False, volume=0.7):
        with self.lock:
            if self.current and self.current.media:
                media = self.current.media
                media.muted = muted
                media.volume = max(0.0, min(1.0, volume))

    def _listen(self):
        while not self.closed.is_set():
            try:
                sock, address = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            session = Session(dict(ip=address[0]))
            if not self._reserve(session):
                try:
                    Control(sock).send("busy")
                except OSError:
                    pass
                sock.close()
                continue
            session.thread = threading.Thread(target=self._session, args=(session, sock), daemon=True)
            session.thread.start()

    def _session(self, session, accepted_socket):
        sock, udp, control = accepted_socket, None, None
        message = "통화 종료"
        try:
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            udp.bind((self.interface, 0))
            audio_port = udp.getsockname()[1]
            if sock is None:
                sock = socket.create_connection((session.peer["ip"], session.peer["call_port"]), timeout=4, source_address=(self.interface, 0))
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                control = Control(sock)
                session_id = str(uuid.uuid4())
                control.send("invite", version=1, target=session.peer["id"],
                             id=self.identity, name=self.name, session=session_id, port=audio_port)
                self._state(session, "outgoing", "상대방 수락 대기 (30초)")
                response = control.receive(30, session.stop)
                if response["kind"] != "accept":
                    raise ConnectionError("상대가 통화 중이거나 요청을 거절했습니다")
                if response.get("session") != session_id:
                    raise ValueError("통화 세션 불일치")
                remote_port = valid_port(response.get("port"))
            else:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                control = Control(sock)
                invite = control.receive(5, session.stop)
                if invite.get("kind") != "invite" or invite.get("version") != 1 or invite.get("target") != self.identity:
                    raise ValueError("호환되지 않는 통화 요청")
                session_id = str(uuid.UUID(invite.get("session", "")))
                peer_id = str(uuid.UUID(invite.get("id", "")))
                name = invite.get("name")
                if not isinstance(name, str) or not 1 <= len(name) <= 80:
                    raise ValueError("잘못된 상대 이름")
                remote_port = valid_port(invite.get("port"))
                with self.lock:
                    session.peer.update(id=peer_id, name="".join(c for c in name if c.isprintable()))
                self._state(session, "incoming", "수신 요청: 수락하면 마이크가 활성화됩니다")
                decision_deadline = time.monotonic() + 28
                while not session.decision.is_set() and not session.stop.is_set() and time.monotonic() < decision_deadline:
                    try:
                        pending = control.receive(0.2, session.stop)
                    except TimeoutError:
                        continue
                    if pending["kind"] == "bye":
                        raise InterruptedError("상대가 통화 요청을 취소했습니다")
                    raise ValueError("수락 대기 중 예상하지 못한 메시지")
                if not session.accepted or session.stop.is_set():
                    control.send("reject")
                    raise InterruptedError("수신 요청 거절/시간 초과")
                control.send("accept", session=session_id, port=audio_port)
            session.control = control
            self._state(session, "starting", "오디오 장치 연결 중")
            with self.lock:
                options = dict(self.config)
            session.media = self.media_factory(udp, (session.peer["ip"], remote_port), session_id, **options)
            # Both parties have consented at this point.
            session.media.start()
            control.send("ready")
            if control.receive(10, session.stop)["kind"] != "ready":
                raise ConnectionError("상대 오디오 장치 준비 실패")
            self._state(session, "active", "상시 통화 연결됨")
            event("call_connected", session=session_id, audio=options)
            next_report = 0.0
            next_ping = 0.0
            last_control = time.monotonic()
            started = last_control
            while not session.stop.is_set():
                now = time.monotonic()
                if session.media.error:
                    raise RuntimeError(session.media.error)
                warning = connection_health(now, started, last_control, session.media.last_receive)
                stats = session.media.stats()
                if (stats.get("capture_age") or 0) >= 3 or (stats.get("playback_age") or 0) >= 3:
                    warning = "오디오 콜백 정체 — 장치/절전 상태를 확인하세요"
                self._state(session, "active", warning or "상시 통화 연결됨")
                if now >= next_report:
                    event("call_stats", session=session_id, control_age=round(now-last_control, 2), **stats)
                    next_report = now + 5
                if now >= next_ping:
                    try:
                        control.send("ping", timeout=0.2)
                    except TimeoutError:
                        event("control_send_delayed", session=session_id)
                    next_ping = now + 1
                try:
                    incoming = control.receive(0.2, session.stop)
                except TimeoutError:
                    continue
                last_control = time.monotonic()
                if incoming["kind"] == "bye":
                    break
                if incoming["kind"] != "ping":
                    raise ValueError("예상하지 못한 제어 메시지")
        except InterruptedError:
            message = "통화 취소/종료"
        except Exception as exc:
            message = str(exc)
            event("call_error", error_type=type(exc).__name__, message=message)
        finally:
            event("call_ended", reason=message, stats=session.media.stats() if session.media else {})
            if control:
                try:
                    control.send("bye", timeout=0.2)
                except (OSError, ValueError):
                    pass
            if session.media:
                session.media.close()
            if udp:
                udp.close()
            if sock:
                sock.close()
            with self.lock:
                if self.current is session:
                    self.current = None
                    self.state, self.message = "idle", message

    def close(self):
        self.closed.set()
        self.hangup()
        if self.listener:
            self.listener.close()
        if self.listener_thread:
            self.listener_thread.join(timeout=1)
        with self.lock:
            session = self.current
        if session and session.thread:
            session.thread.join(timeout=6)
            if session.thread.is_alive():
                raise RuntimeError("통화 작업 종료 시간 초과")
