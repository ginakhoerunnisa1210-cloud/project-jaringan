"""Jembatan PyWebView <-> TCP, dipakai Admin dan Client.
Event dari server (broadcast) masuk antrean; JavaScript mengambilnya lewat poll()."""
import queue
from client.network import NetworkClient

class Api:
    def __init__(self):
        self._net = None; self._events = queue.Queue()     # underscore: tidak diekspos ke JS

    def connect(self, host, port):
        try:
            self.close()
            self._net = NetworkClient(on_event=self._events.put); self._net.connect(host, int(port))
            return {"status": "SUCCESS"}
        except (OSError, ValueError) as e:
            self._net = None
            return {"status": "ERROR", "message": f"Tidak dapat terhubung ke {host}:{port} ({e})"}

    def request(self, action, data=None):
        if not self._net or not self._net.connected:
            return {"status": "ERROR", "message": "Koneksi ke server terputus."}
        try: return self._net.request(action, data or {}, timeout=30)
        except OSError: return {"status": "ERROR", "message": "Koneksi ke server terputus."}

    def poll(self):
        out = []
        try:
            while len(out) < 200: out.append(self._events.get_nowait())
        except queue.Empty: pass
        return out

    def close(self):
        if self._net: self._net.close(); self._net = None
        try:
            while True: self._events.get_nowait()
        except queue.Empty: pass
