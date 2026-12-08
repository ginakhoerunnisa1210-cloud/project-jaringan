"""Koneksi TCP persisten. Thread pembaca memisahkan RESPONSE (dicocokkan dgn id) dan EVENT (callback)."""
import socket, threading, itertools, queue, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import protocol

class NetworkClient:
    def __init__(self, on_event=None):
        self.sock = None; self.on_event = on_event or (lambda ev: None)
        self._ids = itertools.count(1); self._pending = {}; self._lock = threading.Lock()
        self.connected = False; self._closing = False

    def connect(self, host, port, timeout=5):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(None); self.connected = True
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        try:
            for line in self.sock.makefile("rb"):
                msg = protocol.decode(line)
                if msg.get("type") == "EVENT":
                    self.on_event(msg)
                elif msg.get("type") == "RESPONSE":
                    q = self._pending.pop(msg.get("id"), None)
                    if q: q.put(msg)
        except (OSError, ValueError):
            pass
        finally:
            self.connected = False
            if not self._closing: self.on_event({"type":"EVENT","event":"DISCONNECTED","data":{}})

    def request(self, action, data=None, timeout=10):
        rid = next(self._ids); q = queue.Queue(); self._pending[rid] = q
        with self._lock:
            self.sock.sendall(protocol.encode({"type":"REQUEST","id":rid,"action":action,"data":data or {}}))
        try: return q.get(timeout=timeout)
        except queue.Empty:
            self._pending.pop(rid, None); return {"status":"ERROR","message":"Timeout dari server."}

    def close(self):
        self._closing = True
        if self.sock:
            try: self.sock.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            self.sock.close()
