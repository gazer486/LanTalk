"""LAN-only IPv4 multicast presence; no audio, authentication or scanning."""
import json
import socket
import threading
import time
import uuid

GROUP = "239.255.42.99"
PORT = 45454
INTERVAL = 2.0
EXPIRY = 7.0
MAX_PACKET = 1024
MAX_PEERS = 256


def clean_name(name):
    return "".join(c for c in str(name) if c.isprintable()).strip()[:80] or "LanTalk"


def encode(kind, peer_id, name, call_port=0):
    return json.dumps(dict(app="lantalk", version=1, kind=kind,
                           id=peer_id, name=clean_name(name), call_port=call_port), ensure_ascii=False).encode("utf-8")


def decode(data):
    if len(data) > MAX_PACKET:
        raise ValueError("oversized packet")
    try:
        p = json.loads(data.decode("utf-8"))
        if not isinstance(p, dict) or p.get("app") != "lantalk" or type(p.get("version")) is not int or p["version"] != 1:
            raise ValueError("unknown protocol")
        if p.get("kind") not in ("hello", "bye"):
            raise ValueError("unknown kind")
        if not isinstance(p.get("id"), str) or str(uuid.UUID(p["id"])) != p["id"]:
            raise ValueError("invalid id")
        if not isinstance(p.get("name"), str) or not 1 <= len(p["name"]) <= 80:
            raise ValueError("invalid name")
        call_port = p.get("call_port", 0)
        if type(call_port) is not int or not 0 <= call_port <= 65535:
            raise ValueError("invalid call port")
        return dict(p, name=clean_name(p["name"]), call_port=call_port)
    except (UnicodeError, TypeError, KeyError, AttributeError) as exc:
        raise ValueError("invalid packet") from exc


class PeerTable:
    """Owned by worker; callers use Discovery's locked snapshots."""
    def __init__(self, own_id, expiry=EXPIRY):
        self.own_id = own_id
        self.expiry = expiry
        self.rows = {}

    def accept(self, packet, ip, now):
        p = decode(packet)
        if p["id"] == self.own_id:
            return
        if p["kind"] == "bye":
            existing = self.rows.get(p["id"])
            if existing and existing["ip"] == ip:
                self.rows.pop(p["id"], None)
            return
        if p["id"] not in self.rows and len(self.rows) >= MAX_PEERS:
            return
        self.rows[p["id"]] = dict(id=p["id"], name=p["name"], ip=ip, last_seen=now, call_port=p["call_port"])

    def expire(self, now):
        self.rows = {key: p for key, p in self.rows.items() if now - p["last_seen"] < self.expiry}


class Discovery:
    def __init__(self, name=None, group=GROUP, port=PORT, interface="0.0.0.0",
                 interval=INTERVAL, expiry=EXPIRY):
        self.name = clean_name(name or socket.gethostname())
        self.id = str(uuid.uuid4())
        self.group, self.port, self.interface = group, port, interface
        self.call_port = 0
        self.interval = interval
        self.table = PeerTable(self.id, expiry)
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.sock = None
        self.state = "중지"
        self.error = ""

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        with self.lock:
            self.table.rows.clear()
            self.error = ""
            self.state = "검색 시작 중"
        self.thread = threading.Thread(target=self._run, name="lantalk-discovery", daemon=True)
        self.thread.start()

    def snapshot(self):
        with self.lock:
            peers = [dict(p) for p in self.table.rows.values()]
            return dict(state=self.state, error=self.error,
                        peers=sorted(peers, key=lambda p: (p["name"].casefold(), p["id"])))

    def _send(self, sock, kind):
        sock.sendto(encode(kind, self.id, self.name, self.call_port), (self.group, self.port))

    def _run(self):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", self.port))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                            socket.inet_aton(self.group) + socket.inet_aton(self.interface))
            if self.interface != "0.0.0.0":
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self.interface))
            sock.settimeout(0.2)
            self.sock = sock
            with self.lock:
                self.state = "검색 중"
            next_hello = 0.0
            while not self.stop_event.is_set():
                now = time.monotonic()
                if now >= next_hello:
                    self._send(sock, "hello")
                    next_hello = now + self.interval
                with self.lock:
                    self.table.expire(now)
                try:
                    data, address = sock.recvfrom(MAX_PACKET + 1)
                except socket.timeout:
                    continue
                try:
                    with self.lock:
                        self.table.accept(data, address[0], time.monotonic())
                except (ValueError, RecursionError):
                    continue
            try:
                self._send(sock, "bye")
            except OSError:
                pass
        except OSError as exc:
            with self.lock:
                self.error = str(exc)
        finally:
            if sock is not None:
                sock.close()
            self.sock = None
            with self.lock:
                self.state = "검색 오류" if self.error else "중지"
                self.table.rows.clear()

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)
            if self.thread.is_alive():
                raise RuntimeError("LAN 검색 스레드가 종료되지 않았습니다")
