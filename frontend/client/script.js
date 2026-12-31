const $ = s => document.querySelector(s);
const big = v => { try { return BigInt(v ?? 0); } catch (e) { return 0n; } };
const rp = v => "Rp" + big(v).toLocaleString("id-ID");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const CLS = {WAITING:"wait", READY:"ready", RUNNING:"run", FINISHED:"done"};
const badge = (st, d) => `<span class="badge ${CLS[st] || "done"}">${esc(d || st)}</span>`;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const when = s => { if (!s) return "-"; const d = new Date(String(s).replace(" ", "T") + "Z"); return isNaN(d) ? s : d.toLocaleString("id-ID", {dateStyle: "short", timeStyle: "medium"}); };
const clock = s => { const d = new Date(String(s).replace(" ", "T") + "Z"); return isNaN(d) ? "" : d.toLocaleTimeString("id-ID", {hour: "2-digit", minute: "2-digit", second: "2-digit"}); };
const RESULT = {WIN:"Menang", LOSE:"Kalah", NO_WINNER:"Tanpa pemenang", CANCELLED:"Dibatalkan", ONGOING:"Berlangsung", "-":"-"};
const RESULT_CLASS = {WIN:"win", LOSE:"lose", NO_WINNER:"neutral", CANCELLED:"neutral", ONGOING:"ongoing"};
const KIND = {INITIAL:"Saldo awal", TOP_UP:"Tambah saldo", HOLD:"Dana ditahan", RELEASE:"Hold dilepas", CHARGE:"Dipotong (menang)"};
let mode = "login", creds = null, rooms = [], cur = null, curId = null, activeRoomId = null, topUpKey = null, chat = [], bal = null, photos = {}, lost = false, polling = false, rt = null;
const api = () => window.pywebview.api;
const call = async (a, d) => { try { return await api().request(a, d || {}); } catch (e) { return {status: "ERROR", message: "Bridge gagal: " + e}; } };
function toast(m, bad) { const t = $("#toast"); t.textContent = m; t.className = bad ? "bad" : ""; t.hidden = false; clearTimeout(t._h); t._h = setTimeout(() => t.hidden = true, 3500); }
function authMsg(t, ok) { const el = $("#auth-msg"); el.textContent = t; el.className = ok ? "ok" : "err"; el.hidden = !t; }
function confirmBox(text, title) {
  return new Promise(res => { $("#c-title").textContent = title || "Konfirmasi"; $("#c-text").textContent = text; $("#m-confirm").hidden = false;
    const done = v => { $("#m-confirm").hidden = true; res(v); }; $("#c-yes").onclick = () => done(true); $("#c-no").onclick = () => done(false); });
}
function setMode(m) {
  mode = m; document.querySelectorAll(".tab").forEach(b => b.classList.toggle("active", b.dataset.mode === m));
  $("#confirm-wrap").hidden = $("#bal-wrap").hidden = m !== "register"; $("#auth-btn").textContent = m === "login" ? "Masuk" : "Daftar"; authMsg("");
  $("#password-hint").hidden = m !== "register";
}
function setView(v) {
  document.querySelectorAll(".nav").forEach(b => b.classList.toggle("active", b.dataset.view === v));
  for (const x of ["dashboard", "wait", "history"]) $("#v-" + x).hidden = x !== v;
  $("#nav-wait").hidden = !curId; if (v === "history") loadHistory(); if (v === "dashboard") loadTopups();
}
async function photo(id) {
  if (!photos[id]) { const r = await call("GET_PHOTO", {room_id: id}); if (r.status === "SUCCESS") photos[id] = `data:${r.data.mime};base64,${r.data.photo_b64}`; }
  return photos[id];
}
function setConn(ok) {
  const c = $("#conn"); c.className = "small conn " + (ok ? "on" : "off"); c.textContent = ok ? "Terhubung ke server" : "Terputus dari server";
  $("#app").classList.toggle("disconnected", !ok); $("#server-label").textContent = ok ? "Server aktif" : "Server terputus";
  const accountConnection = $("#account-connection");
  accountConnection.className = "small " + (ok ? "on" : "off");
  accountConnection.textContent = ok ? "Terhubung ke server" : "Mencoba menyambungkan kembali";
  updateTopUpAvailability();
}

async function loadTopups() {
  const r = await call("GET_BALANCE_HISTORY"), el = $("#topup-history");
  if (r.status !== "SUCCESS") { el.textContent = "Riwayat belum bisa dimuat."; return; }
  el.innerHTML = r.data.transactions.filter(x => x.kind === "TOP_UP").map(x =>
    `<div style="display:flex;justify-content:space-between;gap:12px;padding:6px 0"><span>${when(x.created_at)}</span><b>+${rp(x.amount)}</b></div>`).join("") || "Belum ada penambahan saldo.";
}
function updateTopUpAvailability() {
  const joined = activeRoomId !== null && activeRoomId !== undefined;
  const openButton = $("#topup-open");
  if (openButton) openButton.disabled = joined;
  const lockedMessage = $("#topup-locked");
  if (lockedMessage) lockedMessage.hidden = !joined;
  if (joined) {
    const form = $("#topup-form");
    if (form) form.hidden = true;
    if ($("#topup-amount")) $("#topup-amount").value = "";
    if ($("#topup-message")) $("#topup-message").hidden = true;
    topUpKey = null;
  }
}

function passwordError(password) {
  if (password.length < 8 || password.length > 100) return "Password harus 8-100 karakter.";
  if (!/[a-z]/.test(password)) return "Password harus mengandung huruf kecil.";
  if (!/[A-Z]/.test(password)) return "Password harus mengandung huruf besar.";
  if (!/[0-9]/.test(password)) return "Password harus mengandung angka.";
  if (!/[^A-Za-z0-9]/.test(password)) return "Password harus mengandung karakter khusus.";
  return "";
}

function newTopUpKey() {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function openTopUpForm() {
  if (activeRoomId !== null) return;
  $("#topup-message").hidden = true;
  $("#topup-form").hidden = false;
  $("#topup-amount").focus();
}

function setupTopUpForm() {
  $("#topup-cancel").onclick = () => {
    $("#topup-form").hidden = true;
    $("#topup-amount").value = "";
    $("#topup-message").hidden = true;
    topUpKey = null;
  };
  $("#topup-amount").oninput = e => {
    e.target.value = e.target.value.replace(/\D/g, "");
    topUpKey = null;
  };
  $("#topup-form").onsubmit = async e => {
    e.preventDefault();
    if (activeRoomId !== null) return updateTopUpAvailability();
    const amount = $("#topup-amount").value.trim();
    if (!/^[1-9][0-9]*$/.test(amount)) {
      $("#topup-message").textContent = "Nominal tambah saldo harus berupa angka bulat positif.";
      $("#topup-message").hidden = false;
      return;
    }
    if (!topUpKey) topUpKey = newTopUpKey();
    const button = $("#topup-submit");
    button.disabled = true;
    button.textContent = "Memproses...";
    const result = await call("TOP_UP", {amount, idempotency_key: topUpKey});
    if (result.status === "SUCCESS") loadTopups();
    if (result.status === "SUCCESS") {
      bal = {...bal, ...result.data};
      renderBalance();
      $("#topup-form").hidden = true;
      $("#topup-amount").value = "";
      $("#topup-message").hidden = true;
      topUpKey = null;
      toast("Saldo berhasil ditambahkan: " + rp(result.data.amount));
    } else {
      $("#topup-message").textContent = result.message || "Tambah saldo gagal.";
      $("#topup-message").hidden = false;
    }
    button.disabled = false;
    button.textContent = "Konfirmasi tambah saldo";
  };
}

/* ---------- login / registrasi ---------- */
function init() {
  document.querySelectorAll(".tab").forEach(b => b.onclick = () => setMode(b.dataset.mode));
  const desktop = window.matchMedia("(min-width: 761px)").matches;
  $(".participant-details").open = desktop;
  $(".chat-card").open = desktop;
  document.addEventListener("click", e => {
    if (e.target.closest("#topup-open")) openTopUpForm();
  });
  $("#mobile-account").onclick = () => { $("#m-account").hidden = false; };
  $("#mobile-account-logout").onclick = () => $("#logout").click();
  $("#balance").oninput = e => e.target.value = e.target.value.replace(/\D/g, "");
  $("#auth-form").onsubmit = async e => {
    e.preventDefault(); authMsg("");
    const u = $("#username").value.trim(), p = $("#password").value, host = $("#host").value.trim(), port = $("#port").value;
    if (u.length < 3 || u.length > 30 || /[\x00-\x1f\x7f]/.test(u)) return authMsg("Username harus 3-30 karakter dan tidak boleh mengandung karakter kontrol.");
    if (mode === "register") {
      const passwordValidation = passwordError(p);
      if (passwordValidation) return authMsg(passwordValidation);
      if (p !== $("#confirm").value) return authMsg("Konfirmasi password tidak sama.");
      if (!/^[1-9][0-9]*$/.test($("#balance").value)) return authMsg("Saldo awal wajib diisi dengan angka bulat positif.");
    }
    $("#auth-btn").disabled = true; $("#auth-btn").textContent = "Memproses...";
    try {
      const c = await api().connect(host, port);
      if (c.status !== "SUCCESS") return authMsg(c.message);
      if (mode === "register") {
        const r = await call("REGISTER", {username: u, password: p, balance: $("#balance").value});
        if (r.status !== "SUCCESS") return authMsg(r.message);
        setMode("login"); $("#password").value = ""; $("#confirm").value = ""; return authMsg(`Registrasi berhasil. Saldo awal ${rp(r.data.balance)}. Silakan masuk.`, true);
      }
      const r = await call("LOGIN", {username: u, password: p, role: "user"});
      if (r.status !== "SUCCESS") return authMsg(r.message);
      if (r.data.role !== "user") { await api().close(); return authMsg("Akun Admin tidak dapat dipakai di aplikasi peserta."); }
      creds = {username: u, password: p, host, port}; bal = r.data; await enter(r.data);
    } finally { $("#auth-btn").disabled = false; $("#auth-btn").textContent = mode === "login" ? "Masuk" : "Daftar"; }
  };
  $("#logout").onclick = async () => { if (await confirmBox("Keluar dari aplikasi? Keanggotaan room Anda tetap tersimpan.")) { await api().close(); location.reload(); } };
  $("#reload").onclick = loadRooms; $("#h-reload").onclick = loadHistory;
  document.querySelectorAll(".nav").forEach(b => b.onclick = () => setView(b.dataset.view));
  document.querySelectorAll("[data-close]").forEach(b => b.onclick = () => b.closest(".modal").hidden = true);
  $("#rooms").onclick = async e => {
    const b = e.target.closest("button[data-act]"); if (!b) return; const id = +b.dataset.id;
    if (b.dataset.act === "open") return openRoom(id);
    const r = await call("JOIN_ROOM", {room_id: id});
    if (r.status !== "SUCCESS") { toast(r.message, true); return loadRooms(); }
    curId = id; activeRoomId = id; updateTopUpAvailability(); chat = []; applyState(r.data); renderRoom(); setView("wait"); loadChat(); loadRooms();
  };
  $("#leave").onclick = async () => {
    const done = cur && cur.room.status === "FINISHED";
    if (!done && !(await confirmBox("Keluar dari room ini? Anda harus bergabung ulang untuk ikut lelang.", "Keluar Room"))) return;
    const r = await call("LEAVE_ROOM", {room_id: curId});
    if (r.status !== "SUCCESS") return toast(r.message, true);
    curId = null; activeRoomId = null; cur = null; updateTopUpAvailability(); setView("dashboard"); if (!done) toast("Anda keluar dari room."); loadRooms();
  };
  $("#chat-form").onsubmit = async e => {
    e.preventDefault(); const t = $("#chat-input").value.trim(); if (!t || !curId) return;
    document.activeElement.blur();
    const r = await call("SEND_MESSAGE", {room_id: curId, message: t}); if (r.status !== "SUCCESS") return toast(r.message, true); $("#chat-input").value = "";
  };
  $("#bid-amount").oninput = e => { e.target.value = e.target.value.replace(/\D/g, ""); bidMsg(""); renderHint(); };
  $("#bid-min").onclick = () => { if (cur && cur.auction.min_bid) { $("#bid-amount").value = cur.auction.min_bid; renderHint(); } };
  $("#bid-form").onsubmit = async e => {
    e.preventDefault(); const v = $("#bid-amount").value.trim();
    if (!/^[1-9][0-9]*$/.test(v)) return bidMsg("Masukkan nominal berupa angka bulat.", true);
    document.activeElement.blur();
    $("#bid-btn").disabled = true; const r = await call("PLACE_BID", {room_id: curId, amount: v}); $("#bid-btn").disabled = false;
    if (r.status === "SUCCESS") { bal = {...bal, ...r.data}; bidMsg("Penawaran diterima: " + rp(r.data.amount), false, true); toast("Penawaran " + rp(r.data.amount) + " diterima"); renderBalance(); renderHint(); }
    else { bidMsg(r.message, true); toast(r.message, true); }
  };
  $("#rooms").addEventListener("click", () => {});
  setInterval(tick, 250);
}
async function enter(data) {
  $("#auth").hidden = true; $("#app").hidden = false; $("#me").textContent = data.username; $("#greet").textContent = "Halo, " + data.username;
  $("#account-name").textContent = data.username;
  activeRoomId = data.active_room ?? null; updateTopUpAvailability();
  await loadRooms(); if (data.active_room) await openRoom(data.active_room);
  if (!polling) { polling = true; setInterval(pump, 400); }
  loadTopups();
  await openShared();
}
async function openShared() {
  const m = location.pathname.match(/^\/room\/([\w-]+)$/); if (!m) return;
  const r = await call("RESOLVE_SHARE", {token: m[1]});
  if (r.status !== "SUCCESS") return toast(r.message, true);
  const {id, name, status} = r.data;
  if (activeRoomId === id) return openRoom(id);
  if (status === "RUNNING") return toast(`Lelang di room “${name}” sudah berlangsung.`, true);
  if (status === "FINISHED") return toast(`Lelang di room “${name}” sudah selesai.`, true);
  if (!(await confirmBox(`Gabung ke room “${name}”?`, "Undangan room"))) return;
  const j = await call("JOIN_ROOM", {room_id: id});
  if (j.status !== "SUCCESS") return toast(j.message, true);
  curId = id; activeRoomId = id; updateTopUpAvailability(); chat = []; applyState(j.data); renderRoom(); setView("wait"); loadChat(); loadRooms();
}

/* ---------- dashboard ---------- */
function renderBalance() {
  if (!bal) return;
  const items = [
    ["Saldo total", bal.balance, "Total dana pada akun peserta.", '<svg viewBox="0 0 24 24"><rect x="3" y="6" width="18" height="13" rx="2"/><path d="M3 10h18M7 15h3"/></svg>'],
    ["Saldo ditahan", bal.held, "Dana yang sedang digunakan untuk bid.", '<svg viewBox="0 0 24 24"><path d="M5 10h14v10H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v2"/></svg>'],
    ["Saldo tersedia", bal.available, "Dana yang dapat digunakan untuk menawar.", '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8 12h8m-4-4v8"/></svg>', "available"]
  ];
  $("#bal").innerHTML = items.map(([l, v, desc, icon, key]) => `<div class="stat${key ? " stat-available" : ""}"${key ? ' data-stat="available"' : ""}><span class="stat-icon" aria-hidden="true">${icon}</span><div class="stat-copy"><b>${rp(v)}</b><span>${l}</span><small>${desc}</small>${key ? '<button type="button" class="btn primary sm stat-topup" id="topup-open">Tambah Saldo</button><span class="topup-locked" id="topup-locked" hidden>Top-up dikunci selama Anda masih bergabung ke room.</span><form class="topup-form" id="topup-form" hidden><label for="topup-amount">Nominal tambah saldo (Rp)<input id="topup-amount" inputmode="numeric" autocomplete="off" placeholder="Masukkan nominal positif"></label><div class="topup-form-actions"><button type="button" class="btn ghost" id="topup-cancel">Batal</button><button type="submit" class="btn primary" id="topup-submit">Konfirmasi tambah saldo</button></div><div class="err" id="topup-message" hidden></div></form>' : ""}</div></div>`).join("");
  setupTopUpForm();
  $("#topup-open").onclick = openTopUpForm;
  $("#account-available").textContent = rp(bal.available);
  updateTopUpAvailability();
}
async function loadBalance() { const b = await call("GET_BALANCE"); if (b.status === "SUCCESS") { bal = b.data; renderBalance(); renderHint(); } }
async function loadRooms() {
  const [r] = await Promise.all([call("GET_ROOMS"), loadBalance()]);
  if (r.status === "SUCCESS") { rooms = r.data.rooms; renderRooms(); }
}
function renderRooms() {
  $("#room-count").textContent = rooms.length + " room tersedia";
  $("#rooms").innerHTML = rooms.length ? rooms.map(r => {
    const open = r.status === "WAITING" || r.status === "READY";
    const btn = r.joined ? `<button class="btn primary sm" data-act="open" data-id="${r.id}">Ke Ruang Lelang</button>`
      : open ? `<button class="btn primary sm" data-act="join" data-id="${r.id}">Join Room</button>`
      : `<button class="btn ghost sm" disabled>${r.status === "RUNNING" ? "Sedang Berlangsung" : "Selesai"}</button>`;
    return `<div class="card room"><div class="rtop"><b>${esc(r.name)}</b>${badge(r.status, r.display)}</div>
      <div class="cover" data-photo="${r.has_photo ? r.id : ""}">${r.has_photo ? "" : "Foto barang belum tersedia"}</div>
      <div class="room-item">${r.item ? `<strong>${esc(r.item)}</strong><span class="muted">Harga awal ${rp(r.start_price)} · kelipatan ${rp(r.bid_step)}</span>` : '<strong>Barang belum ditambahkan</strong><span class="muted">Informasi barang akan tersedia setelah Admin menambahkannya.</span>'}</div>
      <div class="rtop room-foot"><span class="participant-total"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3"/><path d="M3 19a6 6 0 0 1 12 0m1-8a3 3 0 0 0 0-6m1 8a6 6 0 0 1 4 6"/></svg>${r.participants} peserta</span>${btn}</div></div>`;
  }).join("") : '<div class="empty"><span class="empty-symbol">⌂</span><b>Belum ada room lelang</b><span>Room yang dibuat Admin akan muncul di sini. Muat ulang untuk memeriksa pembaruan.</span></div>';
  document.querySelectorAll("#rooms [data-photo]").forEach(async el => {
    const id = el.dataset.photo; if (!id) return; const u = await photo(+id);
    if (u) { el.style.backgroundImage = `url(${u})`; el.textContent = ""; }
  });
}

/* ---------- ruang lelang: tunggu -> live -> hasil ---------- */
function applyState(st) {
  const old = cur && cur.room.id === st.room.id ? cur.auction : null;
  if (old && st.auction && st.auction.highest_id < old.highest_id) st.auction = old; else if (st.auction) st.auction.t0 = performance.now();
  cur = st;
}
async function loadChat() { const r = await call("GET_CHAT_HISTORY", {room_id: curId}); if (r.status === "SUCCESS") { chat = r.data.messages; renderChat(); } }
async function openRoom(id) {
  const [r, c] = await Promise.all([call("GET_ROOM_STATE", {room_id: id}), call("GET_CHAT_HISTORY", {room_id: id})]);
  if (r.status !== "SUCCESS") { toast(r.message, true); curId = null; cur = null; return setView("dashboard"); }
  curId = id; activeRoomId = id; updateTopUpAvailability(); applyState(r.data); chat = c.status === "SUCCESS" ? c.data.messages : []; renderRoom(); renderChat(); setView("wait");
}
function renderRoom() {
  if (!cur) return;
  const r = cur.room, it = cur.item, a = cur.auction || {}, running = r.status === "RUNNING", done = r.status === "FINISHED";
  $("#wgrid").classList.toggle("live-layout", running);
  $("#w-title").textContent = r.name; $("#w-badge").innerHTML = badge(r.status, r.display);
  $("#leave").textContent = done ? "Kembali ke Dashboard" : "Keluar Room"; $("#leave").hidden = running;
  const st = $("#w-started"); st.hidden = !running && !done; st.className = "started" + (done ? " end" : "");
  st.textContent = running ? "🔔 Lelang telah dimulai! Ajukan penawaran Anda sebelum waktu habis." : "🏁 Lelang telah selesai.";
  $("#w-status").className = "statusbox" + (running ? " run" : done ? " done" : "");
  $("#w-status").innerHTML = running ? "Lelang sedang berlangsung." : done ? "Lelang telah selesai." : `Anda berhasil bergabung ke ${esc(r.name)}.<br>Menunggu Admin memulai lelang...`;
  $("#w-item").innerHTML = it ? `<div class="bigimg" id="w-img">Belum ada foto</div><h3 style="margin-top:14px">${esc(it.name)}</h3>
    <div class="muted">${esc(it.description || "Tidak ada deskripsi.")}</div>
    <div class="facts"><div class="fact">Harga awal<b>${rp(it.start_price)}</b></div><div class="fact">Kelipatan bid<b>${rp(it.bid_step)}</b></div>
    <div class="fact">Durasi<b>${Math.round(it.duration_sec / 60 * 10) / 10} menit</b></div></div>`
    : '<div class="empty">Admin belum menambahkan barang untuk room ini.</div>';
  if (it && it.has_photo) photo(curId).then(u => { const el = $("#w-img"); if (u && el) { el.style.backgroundImage = `url(${u})`; el.textContent = ""; } });
  $("#w-count").textContent = cur.participants.length;
  $("#w-people").innerHTML = cur.participants.map(p => `<div class="person"><span class="person-avatar">${esc(p.username.slice(0, 2).toUpperCase())}</span><span class="dot ${p.online ? "on" : ""}"></span><b>${esc(p.username)}</b>
    ${p.username === creds.username ? '<span class="muted small">(Anda)</span>' : ""}${p.online ? "" : '<span class="muted small">offline</span>'}</div>`).join("");
  $("#r-live").hidden = !running; $("#r-bids-card").hidden = !(running || done) || !a.bid_count && !running;
  $("#chat-input").disabled = done; $("#chat-input").placeholder = done ? "Chat ditutup (lelang selesai)" : "Tulis pesan...";
  renderLive(); renderResult(); renderBids();
}
function renderLive() {
  if (!cur || cur.room.status !== "RUNNING") return; const a = cur.auction;
  const previous = $("#highest").textContent, next = a.highest ? rp(a.highest) : "Belum ada penawaran";
  $("#highest").textContent = next;
  if (previous !== "—" && previous !== next) {
    const box = $("#highest").closest(".pricebox"); box.classList.add("price-changed");
    clearTimeout(box._animation); box._animation = setTimeout(() => box.classList.remove("price-changed"), 500);
  }
  $("#leader").textContent = a.leader ? "Pemimpin: " + a.leader + (a.leader === creds.username ? " (Anda)" : "") : "Jadilah penawar pertama!";
  const inp = $("#bid-amount"); inp.placeholder = "Minimal " + rp(a.min_bid); renderHint(); tick();
}
function renderHint() { if (cur && cur.auction && cur.room.status === "RUNNING") $("#bid-hint").textContent = `Bid minimum ${rp(cur.auction.min_bid)} · kelipatan ${rp(cur.item.bid_step)} · saldo tersedia ${bal ? rp(bal.available) : "-"}`; }
function bidMsg(t, bad, good) { const m = $("#bid-msg"); m.textContent = t; m.className = "small " + (bad ? "bad" : good ? "good" : ""); }
function renderBids() {
  const bids = cur && cur.auction ? cur.auction.bids : []; $("#r-bids").innerHTML = bids.length ? bids.map((b, i) => `<div class="bidrow ${i === 0 ? "top" : ""}"><span>${esc(b.username)}${b.username === creds.username ? " (Anda)" : ""}</span><span>${rp(b.amount)}</span><span class="muted">${clock(b.created_at)}</span></div>`).join("") : '<div class="muted small">Belum ada penawaran.</div>';
}
function renderResult() {
  const box = $("#r-result"); box.hidden = !(cur && cur.room.status === "FINISHED"); if (box.hidden) return;
  const res = cur.result, it = cur.item; let html;
  if (!res) html = '<div class="result"><h3>Lelang telah selesai</h3></div>';
  else if (res.outcome === "WINNER") html = `<div class="result"><div class="trophy">🏆</div><div class="muted">Pemenang lelang</div><h3>${esc(res.winner)}${res.winner === creds.username ? " (Anda)" : ""}</h3>
    <div class="muted">${it ? esc(it.name) : ""}</div><div class="muted small" style="margin-top:8px">Harga akhir</div><div class="final">${rp(res.final_price)}</div>
    <div class="small muted" style="margin-top:8px">Status: Selesai · ${res.total_bids} penawaran</div>${res.winner === creds.username ? `<div class="ok" style="margin-top:10px">Selamat! ${rp(res.final_price)} telah dipotong dari saldo Anda.</div>` : '<div class="small muted" style="margin-top:8px">Dana yang Anda tahan sudah dikembalikan.</div>'}</div>`;
  else if (res.outcome === "CANCELLED") html = '<div class="result"><div class="trophy">⛔</div><h3>Lelang dibatalkan</h3><div class="muted">Semua dana yang ditahan telah dilepaskan.</div></div>';
  else html = '<div class="result"><div class="trophy">🕊️</div><h3>Lelang selesai tanpa pemenang</h3><div class="muted">Tidak ada penawaran, tidak ada saldo yang dipotong.</div></div>';
  box.innerHTML = html;
}
function renderChat() {
  const el = $("#chat-log"); el.innerHTML = chat.length ? chat.map(m => `<div class="msg ${m.role} ${m.sender === creds.username ? "me" : ""}"><b>${esc(m.sender)}</b><span class="t">${clock(m.created_at)}</span><div>${esc(m.message)}</div></div>`).join("") : '<div class="muted small">Belum ada pesan.</div>';
  el.scrollTop = el.scrollHeight;
}
function tick() {   // timer memakai sisa waktu dari SERVER (remaining_ms) + selisih jam lokal monotonik, bukan jam kalender perangkat
  if (!cur || cur.room.status !== "RUNNING" || !cur.auction) return;
  const ms = Math.max(0, cur.auction.remaining_ms - (performance.now() - cur.auction.t0)), s = Math.ceil(ms / 1000);
  $("#timer").textContent = String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0"); $("#timer").classList.toggle("low", ms < 10000);
  $("#bid-btn").disabled = ms <= 0; if (ms <= 0) $("#bid-hint").textContent = "Waktu habis. Menunggu hasil dari server...";
}

/* ---------- riwayat ---------- */
async function loadHistory() {
  const [a, t] = await Promise.all([call("GET_AUCTION_HISTORY"), call("GET_BALANCE_HISTORY")]);
  if (a.status === "SUCCESS") {
    const auctions = a.data.auctions;
    const won = auctions.filter(r => r.my_result === "WIN").length;
    $("#h-summary").innerHTML = `<div class="history-metric"><span class="metric-icon">◷</span><div><strong>${auctions.length}</strong><span>Room diikuti</span></div></div>
      <div class="history-metric"><span class="metric-icon">◆</span><div><strong>${won}</strong><span>Lelang dimenangkan</span></div></div>
      <div class="history-metric"><span class="metric-icon">↔</span><div><strong>${t.status === "SUCCESS" ? t.data.transactions.length : "—"}</strong><span>Perubahan saldo</span></div></div>`;
    $("#h-empty").hidden = auctions.length > 0;
    $("#h-rooms").innerHTML = auctions.map(r => `<tr><td><b>${esc(r.name)}</b></td><td>${esc(r.item || "-")}</td><td><span class="result-badge ${RESULT_CLASS[r.my_result] || "neutral"}">${RESULT[r.my_result] || esc(r.my_result)}</span></td>
      <td>${r.my_last_bid ? rp(r.my_last_bid) : "-"}</td><td>${r.final_price ? rp(r.final_price) : "-"}</td><td><button class="btn sm ghost" data-id="${r.id}" data-name="${esc(r.name)}">Detail</button></td></tr>`).join("");
  }
  if (t.status === "SUCCESS") $("#h-tx").innerHTML = t.data.transactions.map(x => `<tr><td>${when(x.created_at)}</td><td>${KIND[x.kind] || esc(x.kind)}</td><td>${esc(x.room || "-")}</td>
    <td class="right">${rp(x.amount)}</td><td class="right">${rp(x.bal_after)}</td><td class="right">${rp(x.hold_after)}</td></tr>`).join("") || '<tr><td colspan="6" class="empty">Belum ada transaksi.</td></tr>';
}
async function showDetail(id, name) {
  const [b, c] = await Promise.all([call("GET_BID_HISTORY", {room_id: id}), call("GET_CHAT_HISTORY", {room_id: id})]);
  $("#d-title").textContent = "Detail – " + name;
  $("#d-body").innerHTML = `<div class="dgrid"><div><h4>Riwayat Bid</h4>${b.status === "SUCCESS" && b.data.bids.length ? b.data.bids.map(x => `<div class="bidrow"><span>${esc(x.username)}</span><span>${rp(x.amount)}</span><span class="muted">${when(x.created_at)}</span></div>`).join("") : '<div class="muted small">Tidak ada bid.</div>'}</div>
    <div><h4>Riwayat Chat</h4><div class="chatlog" style="height:260px">${c.status === "SUCCESS" && c.data.messages.length ? c.data.messages.map(m => `<div class="msg ${m.role}"><b>${esc(m.sender)}</b><span class="t">${clock(m.created_at)}</span><div>${esc(m.message)}</div></div>`).join("") : '<div class="muted small">Tidak ada pesan.</div>'}</div></div></div>`;
  $("#m-detail").hidden = false;
}

/* ---------- event real-time dari server ---------- */
async function pump() { let evs = []; try { evs = await api().poll(); } catch (e) { return; } evs.forEach(onEvent); }
function onEvent(ev) {
  const d = ev.data || {}, mine = cur && d.room_id === curId;
  switch (ev.event) {
    case "DISCONNECTED": return lostConn();
    case "ACTIVE_ROOM_CHANGED": activeRoomId = d.room_id ?? null; updateTopUpAvailability(); break;
    case "PARTICIPANT_JOINED": if (mine) { if (!cur.participants.some(p => p.username === d.username)) cur.participants.push({username: d.username, online: true}); renderRoom(); } break;
    case "PARTICIPANT_LEFT": if (mine) { cur.participants = cur.participants.filter(p => p.username !== d.username); renderRoom(); } break;
    case "PARTICIPANT_PRESENCE": if (mine) { const p = cur.participants.find(x => x.username === d.username); if (p) p.online = d.online; renderRoom(); } break;
    case "AUCTION_STARTED": if (mine) { cur.room.status = "RUNNING"; cur.room.display = "Berlangsung"; d.auction.t0 = performance.now(); cur.auction = d.auction; renderRoom(); setView("wait"); toast("Lelang telah dimulai!"); } break;
    case "NEW_BID": if (mine && cur.auction && d.bid_id > cur.auction.highest_id) {
      const a = cur.auction; a.highest = d.amount; a.highest_id = d.bid_id; a.leader = d.username; a.min_bid = d.min_bid; a.bid_count = d.bid_count; a.remaining_ms = d.remaining_ms; a.t0 = performance.now();
      a.bids.unshift({id: d.bid_id, username: d.username, amount: d.amount, created_at: d.created_at}); a.bids = a.bids.slice(0, 30);
      const inp = $("#bid-amount"); if (!inp.value || big(inp.value) < big(d.min_bid)) inp.value = "";
      renderRoom(); } break;
    case "BALANCE_UPDATED": bal = {...bal, ...d}; renderBalance(); renderHint(); break;
    case "AUCTION_ENDED": if (mine) { cur.room.status = "FINISHED"; cur.room.display = "Selesai"; cur.result = {outcome: d.outcome, reason: d.reason, winner: d.winner, final_price: d.final_price, total_bids: d.total_bids}; renderRoom(); toast("Lelang telah berakhir."); } break;
    case "AUCTION_WINNER": if (mine && d.winner === creds.username) toast("🏆 Selamat, Anda memenangkan lelang!"); break;
    case "NEW_MESSAGE": if (mine) { if (!chat.some(m => m.id === d.id)) chat.push(d); renderChat(); } break;
    case "ROOM_STATUS_CHANGED":
      if (d.deleted) { delete photos[d.room_id]; if (d.room_id === activeRoomId) { activeRoomId = null; updateTopUpAvailability(); } if (d.room_id === curId) { curId = null; cur = null; setView("dashboard"); toast("Room dihapus oleh Admin.", true); } }
      else if (mine) call("GET_ROOM_STATE", {room_id: curId}).then(r => { if (r.status === "SUCCESS" && cur) { applyState(r.data); renderRoom(); } });
      clearTimeout(rt); rt = setTimeout(loadRooms, 150);
  }
}

/* ---------- koneksi terputus / server mati: sambung ulang otomatis tanpa duplikasi ---------- */
async function lostConn() {
  if (lost || !creds) return; lost = true; setConn(false);
  const bn = $("#banner"); bn.textContent = "Koneksi ke server terputus. Mencoba menyambung kembali..."; bn.hidden = false;
  while (lost) {
    await sleep(2000);
    const c = await api().connect(creds.host, creds.port); if (c.status !== "SUCCESS") continue;
    const r = await call("LOGIN", {username: creds.username, password: creds.password, role: "user"}); if (r.status !== "SUCCESS") continue;
    lost = false; bn.hidden = true; setConn(true); toast("Tersambung kembali."); bal = r.data;
    await loadRooms(); if (r.data.active_room) await openRoom(r.data.active_room); else { curId = null; activeRoomId = null; cur = null; updateTopUpAvailability(); setView("dashboard"); }
  }
}
document.addEventListener("click", e => { const b = e.target.closest("#h-rooms button[data-id]"); if (b) showDetail(+b.dataset.id, b.dataset.name); });
if (window.pywebview && window.pywebview.api) init(); else window.addEventListener("pywebviewready", init);
