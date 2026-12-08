(() => {
  let socket = null;
  let requestId = 0;
  let events = [];
  const pending = new Map();

  function rejectPending(message) {
    for (const [id, request] of pending) {
      clearTimeout(request.timeout);
      request.reject(new Error(message));
      pending.delete(id);
    }
  }

  function close() {
    const active = socket;
    socket = null;
    if (active && active.readyState < WebSocket.CLOSING) active.close(1000, "Client closed");
    rejectPending("Koneksi WebSocket ditutup.");
    events = [];
  }

  function connect() {
    close();
    return new Promise(resolve => {
      const scheme = location.protocol === "https:" ? "wss:" : "ws:";
      const active = new WebSocket(`${scheme}//${location.host}/ws`);
      socket = active;
      let settled = false;
      const timeout = setTimeout(() => {
        if (settled) return;
        settled = true;
        active.close();
        resolve({status: "ERROR", message: "Gateway Web tidak merespons. Pastikan Web Server berjalan."});
      }, 7000);

      active.onopen = () => {
        if (settled) return;
        settled = true;
        clearTimeout(timeout);
        resolve({status: "SUCCESS"});
      };
      active.onmessage = event => {
        let message;
        try { message = JSON.parse(event.data); }
        catch (error) { console.error("Respons WebSocket tidak valid.", error); return; }
        if (message.type === "RESPONSE") {
          const request = pending.get(message.id);
          if (!request) return;
          clearTimeout(request.timeout);
          pending.delete(message.id);
          request.resolve(message.response);
        } else if (message.type === "EVENT") {
          events.push(message);
        }
      };
      active.onerror = () => {
        if (settled) return;
        settled = true;
        clearTimeout(timeout);
        resolve({status: "ERROR", message: "Tidak dapat menghubungi Web Server. Periksa Wi-Fi yang sama dan izin firewall TCP port 8000."});
      };
      active.onclose = () => {
        if (!settled) {
          settled = true;
          clearTimeout(timeout);
          resolve({status: "ERROR", message: "Koneksi ke Web Server ditolak atau terputus."});
        } else if (socket === active) {
          socket = null;
          rejectPending("Koneksi WebSocket terputus.");
          events.push({type: "EVENT", event: "DISCONNECTED", data: {}});
        }
      };
    });
  }

  function request(action, data = {}) {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      return Promise.resolve({status: "ERROR", message: "Koneksi Web Server terputus."});
    }
    const id = ++requestId;
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        pending.delete(id);
        reject(new Error("Web Server tidak merespons dalam 35 detik."));
      }, 35000);
      pending.set(id, {resolve, reject, timeout});
      try {
        socket.send(JSON.stringify({type: "REQUEST", id, action, data}));
      } catch (error) {
        clearTimeout(timeout);
        pending.delete(id);
        reject(error);
      }
    });
  }

  window.pywebview = {api: {connect, request, poll: () => events.splice(0), close}};
})();
