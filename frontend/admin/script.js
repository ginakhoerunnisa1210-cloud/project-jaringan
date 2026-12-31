const $ = s => document.querySelector(s);
const STATUS = {WAITING:["Menunggu Barang","wait"], READY:["Siap Dimulai","ready"], RUNNING:["Sedang Berlangsung","run"], FINISHED:["Selesai","done"]};
const rp = n => { let v = 0n; try { v = BigInt(n ?? 0); } catch (e) {} return "Rp" + v.toLocaleString("id-ID"); };
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const badge = (st, d) => { const [t, c] = STATUS[st] || [st, "done"]; return `<span class="badge ${c}">${esc(d || t)}</span>`; };
let rooms = [], photos = {}, itemRoom = null, photoB64 = null, timer = null, delArm = null;

const call = async (action, data) => {
  try { return await window.pywebview.api.request(action, data || {}); }
  catch (e) { return {status: "ERROR", message: "Bridge gagal: " + e}; }
};
function toast(msg, bad) {
  const t = $("#toast"); t.textContent = msg; t.className = bad ? "bad" : ""; t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => t.hidden = true, 3200);
}
const showErr = (el, msg) => { el.textContent = msg; el.hidden = !msg; };

/* ---------- login ---------- */
async function init() {
  $("#login-form").onsubmit = async e => {
    e.preventDefault(); showErr($("#login-err"), ""); $("#login-btn").disabled = true;
    try {
      const c = await window.pywebview.api.connect($("#host").value.trim(), $("#port").value);
      if (c.status !== "SUCCESS") return showErr($("#login-err"), c.message);
      const r = await call("LOGIN", {username: $("#username").value.trim(), password: $("#password").value, role: "admin"});
      if (r.status !== "SUCCESS") return showErr($("#login-err"), r.message);
      $("#me").textContent = r.data.username; creds = {host: $("#host").value.trim(), port: $("#port").value, username: $("#username").value.trim(), password: $("#password").value}; $("#login").hidden = true; $("#app").hidden = false;
      await refresh(); timer = setInterval(refresh, 5000); setInterval(pollEvents, 400);
    } finally { $("#login-btn").disabled = false; }
  };
  $("#logout").onclick = async () => { if (await confirmBox("Keluar dari panel Admin?")) { try { await window.pywebview.api.close(); } catch (e) {} location.reload(); } };
  document.querySelectorAll(".nav").forEach(b => b.onclick = () => setView(b.dataset.view));
  document.querySelectorAll("[data-close]").forEach(b => b.onclick = () => b.closest(".modal").hidden = true);
  $("#new-room").onclick = () => { $("#room-name").value = ""; $("#m-room").hidden = false; $("#room-name").focus(); };
  $("#room-form").onsubmit = async e => {
    e.preventDefault();
    const r = await call("CREATE_ROOM", {name: $("#room-name").value});
    if (r.status !== "SUCCESS") return toast(r.message, true);
    $("#m-room").hidden = true; toast("Room “" + r.data.name + "” dibuat."); await refresh(); setView("rooms");
  };
  $("#rooms-body").onclick = onRoomAction;
  ["i-name","i-desc","i-start","i-step","i-dur"].forEach(id => $("#" + id).oninput = updatePreview);
  $("#i-photo").onchange = pickPhoto; $("#item-form").onsubmit = submitItem;
}
function setView(v) {
  document.querySelectorAll(".nav").forEach(b => b.classList.toggle("active", b.dataset.view === v));
  $("#v-dashboard").hidden = v !== "dashboard"; $("#v-rooms").hidden = v !== "rooms"; $("#v-history").hidden = v !== "history";
  $("#title").textContent = {dashboard: "Dashboard", rooms: "Room Lelang", history: "Riwayat"}[v]; if (v === "history") loadAdminHistory();
}

/* ---------- data ---------- */
async function refresh() {
  const [d, r] = await Promise.all([call("GET_DASHBOARD"), call("GET_ROOMS")]);
  if (d.status === "SUCCESS") renderDash(d.data); else if (/terputus/.test(d.message || "")) toast(d.message, true);
  if (r.status === "SUCCESS") { rooms = r.data.rooms; renderRooms(); }
}
function renderDash(d) {
  const cards = [["Total Room", d.total_rooms], ["Menunggu Barang", d.waiting], ["Menunggu Peserta", d.ready_empty], ["Siap Dimulai", d.ready_full], ["Sedang Berlangsung", d.running],
    ["Selesai", d.finished], ["Peserta Online", d.online], ["Barang Terdaftar", d.total_items], ["Total Penawaran", d.total_bids]];
  $("#stats").innerHTML = cards.map(([l, v]) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`).join("");
  $("#recent").innerHTML = d.recent.length ? d.recent.map(r => `<div class="recent-row"><div><b>${esc(r.name)}</b>
    <div class="muted small">#${r.id} · ${r.item ? esc(r.item) : "belum ada barang"} · ${r.participants} peserta</div></div>${badge(r.status, r.display)}</div>`).join("")
    : '<div class="empty">Belum ada aktivitas.</div>';
}
function renderRooms() {
  $("#rooms-empty").hidden = rooms.length > 0;
  $("#rooms-body").innerHTML = rooms.map(r => {
    const can = r.status === "WAITING" || r.status === "READY";
    const item = r.item ? `<div class="itemcell"><div class="thumb" data-photo="${r.has_photo ? r.id : ""}">${r.has_photo ? "" : "—"}</div>
      <div><b>${esc(r.item)}</b><div class="muted small">${rp(r.start_price)} · +${rp(r.bid_step)} · ${Math.round(r.duration_sec / 60 * 10) / 10} mnt</div></div></div>`
      : '<span class="muted">Belum ada barang</span>';
    return `<tr><td>#${r.id}</td><td><b>${esc(r.name)}</b></td><td>${badge(r.status, r.display)}</td><td>${r.participants}</td><td>${item}</td>
      <td><div class="act"><button class="btn sm ghost" data-act="detail" data-id="${r.id}">Detail</button><button class="btn sm ghost" data-act="who" data-id="${r.id}">Peserta</button><button class="btn sm ghost" data-act="share" data-id="${r.id}">Bagikan Room</button>${r.status === "READY" && r.participants > 0 ? `<button class="btn sm primary" data-act="start" data-id="${r.id}">Mulai Lelang</button>` : ""}${!r.item && can ? `<button class="btn sm primary" data-act="item" data-id="${r.id}">Tambah Barang</button>` : ""}
      ${can ? `<button class="btn sm danger" data-act="del" data-id="${r.id}">Hapus</button>` : ""}</div></td></tr>`;
  }).join("");
  document.querySelectorAll("[data-photo]").forEach(async el => {
    const id = el.dataset.photo; if (!id) return;
    if (!photos[id]) { const r = await call("GET_PHOTO", {room_id: +id}); if (r.status === "SUCCESS") photos[id] = `data:${r.data.mime};base64,${r.data.photo_b64}`; }
    if (photos[id]) el.outerHTML = `<img class="thumb" src="${photos[id]}" alt="">`;
  });
}

/* ---------- bagikan room ---------- */
let shareRoom = null;
async function openShare(room, op = "get") {
  shareRoom = room;
  const r = await call("SHARE_ROOM", {room_id: room.id, op});
  if (r.status !== "SUCCESS") return toast(r.message, true);
  const d = r.data, on = d.state === "active";
  $("#s-title").textContent = "Bagikan – " + room.name;
  $("#s-state").textContent = {active: "Tautan aktif", revoked: "Tautan dicabut", none: "Belum ada tautan"}[d.state];
  $("#s-active").hidden = !on; $("#s-create").hidden = on; $("#s-qr").hidden = true;
  if (on) {
    $("#s-url").value = d.url; $("#s-qr").src = "data:image/png;base64," + d.qr_b64;
    $("#s-wa").href = "https://wa.me/?text=" + encodeURIComponent(`Ikuti lelang “${room.name}”: ${d.url}`);
  }
  $("#m-share").hidden = false;
}
$("#s-create").onclick = () => openShare(shareRoom, "create");
$("#s-copy").onclick = async () => {
  try { await navigator.clipboard.writeText($("#s-url").value); }
  catch (e) { $("#s-url").select(); if (!document.execCommand("copy")) return toast("Gagal menyalin. Salin manual.", true); }
  toast("URL disalin.");
};
$("#s-show").onclick = () => $("#s-qr").hidden = !$("#s-qr").hidden;
$("#s-new").onclick = async () => { if (await confirmBox("Buat ulang tautan? Tautan lama tidak bisa dipakai lagi.")) openShare(shareRoom, "regenerate"); };
$("#s-revoke").onclick = async () => { if (await confirmBox("Cabut tautan room ini?")) openShare(shareRoom, "revoke"); };

/* ---------- aksi room ---------- */
async function onRoomAction(e) {
  const b = e.target.closest("button[data-act]"); if (!b) return;
  const id = +b.dataset.id, room = rooms.find(r => r.id === id);
  if (b.dataset.act === "share") return openShare(room);
  if (b.dataset.act === "item") return openItem(room);
  if (b.dataset.act === "who") return showPeople(id);
  if (b.dataset.act === "detail") return openDetail(id);
  if (b.dataset.act === "start") { const r = await call("START_AUCTION", {room_id: id}); toast(r.message, r.status !== "SUCCESS"); return refresh(); }
  if (delArm !== id) {                                   // klik pertama: minta konfirmasi (tanpa dialog bawaan)
    delArm = id; b.textContent = "Yakin hapus?"; setTimeout(() => { if (delArm === id) { delArm = null; b.textContent = "Hapus"; } }, 3000); return;
  }
  delArm = null; const r = await call("DELETE_ROOM", {room_id: id});
  toast(r.message, r.status !== "SUCCESS"); delete photos[id]; refresh();
}
function openItem(room) {
  itemRoom = room.id; photoB64 = null; $("#item-form").reset(); $("#i-dur").value = 5; showErr($("#item-err"), "");
  $("#item-room").textContent = room.name; updatePreview(); $("#pv-img").style.backgroundImage = ""; $("#pv-img").textContent = "Belum ada foto";
  $("#m-item").hidden = false; $("#i-name").focus();
}
function updatePreview() {
  $("#pv-name").textContent = $("#i-name").value || "Nama barang"; $("#pv-desc").textContent = $("#i-desc").value || "Deskripsi barang";
  $("#pv-start").textContent = rp($("#i-start").value); $("#pv-step").textContent = rp($("#i-step").value); $("#pv-dur").textContent = ($("#i-dur").value || 0) + " menit";
}
function pickPhoto() {
  const f = $("#i-photo").files[0]; photoB64 = null; if (!f) return;
  if (f.size > 5 * 1024 * 1024) { $("#i-photo").value = ""; return showErr($("#item-err"), "Ukuran foto maksimal 5 MB."); }
  showErr($("#item-err"), "");
  const rd = new FileReader();
  rd.onload = () => { photoB64 = rd.result.split(",")[1]; $("#pv-img").style.backgroundImage = `url(${rd.result})`; $("#pv-img").textContent = ""; };
  rd.readAsDataURL(f);
}
async function submitItem(e) {
  e.preventDefault(); showErr($("#item-err"), "");
  const r = await call("ADD_ITEM", {room_id: itemRoom, name: $("#i-name").value, description: $("#i-desc").value,
    start_price: Number($("#i-start").value), bid_step: Number($("#i-step").value),
    duration_sec: Math.round(Number($("#i-dur").value) * 60), photo_b64: photoB64});
  if (r.status !== "SUCCESS") return showErr($("#item-err"), r.message);
  $("#m-item").hidden = true; toast("Barang berhasil disimpan."); delete photos[itemRoom]; refresh();
}

/* ---------- event real-time dari server (via bridge) & daftar peserta ---------- */
let peopleRoom = null, rt = null;
const refreshSoon = () => { clearTimeout(rt); rt = setTimeout(refresh, 150); };
async function pollEvents() {
  let evs = []; try { evs = await window.pywebview.api.poll(); } catch (e) { return; }
  if (!evs.length) return;
  evs.forEach(onAdminEvent);
  refreshSoon();
  if (peopleRoom && !$("#m-people").hidden && evs.some(e => e.data && e.data.room_id === peopleRoom)) loadPeople();
}
async function showPeople(id) {
  const room = rooms.find(r => r.id === id); peopleRoom = id;
  $("#people-room").textContent = room ? room.name : "#" + id; $("#m-people").hidden = false; await loadPeople();
}
async function loadPeople() {
  const r = await call("GET_PARTICIPANTS", {room_id: peopleRoom}), el = $("#people-list");
  if (r.status !== "SUCCESS") { el.textContent = r.message; return; }
  const ps = r.data.participants;
  el.innerHTML = `<div class="muted small">${ps.length} peserta</div>` + (ps.length ? ps.map(p => `<div class="recent-row"><div><span class="dot ${p.online ? "on" : ""}"></span> <b>${esc(p.username)}</b>
    <span class="muted small">${p.online ? "online" : "offline"}</span></div><div class="muted small">Saldo ${rp(p.available)}</div></div>`).join("") : '<div class="empty">Belum ada peserta.</div>');
}
/* ---------- live auction (monitor), chat, riwayat, konfirmasi, koneksi ---------- */
let creds = null, lost = false, detail = null, dt = null;
const when = s => { if (!s) return "-"; const d = new Date(String(s).replace(" ", "T") + "Z"); return isNaN(d) ? s : d.toLocaleString("id-ID", {dateStyle: "short", timeStyle: "medium"}); };
const clock = s => { const d = new Date(String(s).replace(" ", "T") + "Z"); return isNaN(d) ? "" : d.toLocaleTimeString("id-ID", {hour: "2-digit", minute: "2-digit", second: "2-digit"}); };
const KIND = {INITIAL: "Saldo awal", TOP_UP: "Tambah saldo", HOLD: "Dana ditahan", RELEASE: "Hold dilepas", CHARGE: "Dipotong (menang)"};
const OUT = {WINNER: "Ada pemenang", NO_WINNER: "Tanpa pemenang", CANCELLED: "Dibatalkan"};
function confirmBox(text, title) {
  return new Promise(res => { $("#c-title").textContent = title || "Konfirmasi"; $("#c-text").textContent = text; $("#m-confirm").hidden = false;
    const done = v => { $("#m-confirm").hidden = true; res(v); }; $("#c-yes").onclick = () => done(true); $("#c-no").onclick = () => done(false); });
}
function setConn(ok) { const c = $("#conn"); c.className = "small conn " + (ok ? "on" : "off"); c.textContent = ok ? "● Terhubung ke server" : "● Terputus dari server"; }
async function lostConn() {
  if (lost || !creds) return; lost = true; setConn(false); const bn = $("#banner"); bn.textContent = "Koneksi ke server terputus. Mencoba menyambung kembali..."; bn.hidden = false;
  while (lost) {
    await new Promise(r => setTimeout(r, 2000));
    const c = await window.pywebview.api.connect(creds.host, creds.port); if (c.status !== "SUCCESS") continue;
    const r = await call("LOGIN", {username: creds.username, password: creds.password, role: "admin"}); if (r.status !== "SUCCESS") continue;
    lost = false; bn.hidden = true; setConn(true); toast("Tersambung kembali ke server."); refresh(); if (detail && !$("#m-detail").hidden) loadDetail();
  }
}
let dtr = null; const loadDetailSoon = () => { clearTimeout(dtr); dtr = setTimeout(loadDetail, 150); };
function onAdminEvent(ev) {
  const d = ev.data || {};
  if (ev.event === "DISCONNECTED") return lostConn();
  if (!detail || $("#m-detail").hidden || d.room_id !== detail.id) return;
  if (ev.event === "NEW_MESSAGE") { if (!detail.chat.some(m => m.id === d.id)) detail.chat.push(d); renderDetailChat(); }
  else if (/^(NEW_BID|AUCTION_|PARTICIPANT_|ROOM_STATUS)/.test(ev.event)) loadDetailSoon();
}
async function openDetail(id) { detail = {id, chat: [], bids: [], st: null}; $("#m-detail").hidden = false; await loadDetail(); }
async function loadDetail() {
  if (!detail) return;
  const [s, b, c] = await Promise.all([call("GET_ROOM_STATE", {room_id: detail.id}), call("GET_BID_HISTORY", {room_id: detail.id}), call("GET_CHAT_HISTORY", {room_id: detail.id})]);
  if (s.status !== "SUCCESS") { if (/terputus/i.test(s.message || "")) return;   /* gangguan koneksi sesaat: biarkan panel terbuka, dimuat ulang saat tersambung */
    toast(s.message, true); $("#m-detail").hidden = true; detail = null; return; }
  detail.st = s.data; detail.st.auction.t0 = performance.now(); detail.bids = b.status === "SUCCESS" ? b.data.bids : []; detail.chat = c.status === "SUCCESS" ? c.data.messages : []; renderDetail();
}
function resultText(res) {
  if (!res) return "Lelang telah selesai.";
  if (res.outcome === "WINNER") return `🏆 Pemenang: <b>${esc(res.winner)}</b> · Harga akhir <b>${rp(res.final_price)}</b> · ${res.total_bids} penawaran`;
  return res.outcome === "CANCELLED" ? "⛔ Lelang dibatalkan. Semua dana yang ditahan telah dilepaskan." : "Lelang selesai tanpa pemenang (tidak ada penawaran).";
}
function renderDetail() {
  const st = detail.st, r = st.room, it = st.item, a = st.auction, run = r.status === "RUNNING", done = r.status === "FINISHED";
  $("#dt-title").textContent = r.name; $("#dt-badge").innerHTML = badge(r.status, r.display);
  $("#dt-item").innerHTML = it ? `<b>${esc(it.name)}</b><div class="muted small">${esc(it.description || "")}</div><div class="muted small">Harga awal ${rp(it.start_price)} · kelipatan ${rp(it.bid_step)} · durasi ${Math.round(it.duration_sec / 60 * 10) / 10} menit</div>` : '<div class="muted">Belum ada barang.</div>';
  $("#dt-live").hidden = !run; $("#dt-high").textContent = a.highest ? rp(a.highest) : "Belum ada penawaran"; $("#dt-leader").textContent = a.leader ? "Pemimpin: " + a.leader : "";
  $("#dt-result").innerHTML = done ? `<div class="ok" style="margin:10px 0">${resultText(st.result)}</div>` : "";
  $("#dt-btns").innerHTML = (r.status === "READY" && st.count > 0 ? '<button class="btn primary" data-do="start">Mulai Lelang</button>' : "") + (run ? '<button class="btn danger" data-do="end">Akhiri Lelang</button><button class="btn ghost" data-do="cancel">Batalkan Lelang</button>' : "");
  $("#dt-bids").innerHTML = detail.bids.length ? detail.bids.slice().reverse().map((x, i) => `<div class="bidrow ${i === 0 ? "top" : ""}"><span>${esc(x.username)}</span><span>${rp(x.amount)}</span><span class="muted">${clock(x.created_at)}</span></div>`).join("") : '<div class="muted small">Belum ada penawaran.</div>';
  $("#dt-count").textContent = st.participants.length;
  $("#dt-people").innerHTML = st.participants.map(p => `<div class="bidrow"><span><span class="dot ${p.online ? "on" : ""}"></span> <b>${esc(p.username)}</b></span><span class="muted small">Saldo ${rp(p.available)}</span></div>`).join("") || '<div class="muted small">Belum ada peserta.</div>';
  $("#dt-chat-input").disabled = done; renderDetailChat(); tickDetail();
}
function renderDetailChat() {
  const el = $("#dt-chat"); el.innerHTML = detail.chat.length ? detail.chat.map(m => `<div class="msg ${m.role}"><b>${esc(m.sender)}</b><span class="t">${clock(m.created_at)}</span><div>${esc(m.message)}</div></div>`).join("") : '<div class="muted small">Belum ada pesan.</div>'; el.scrollTop = el.scrollHeight;
}
function tickDetail() {
  if (!detail || !detail.st || detail.st.room.status !== "RUNNING" || $("#m-detail").hidden) return;
  const ms = Math.max(0, detail.st.auction.remaining_ms - (performance.now() - detail.st.auction.t0)), s = Math.ceil(ms / 1000);
  $("#dt-timer").textContent = String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0"); $("#dt-timer").classList.toggle("low", ms < 10000);
}
setInterval(tickDetail, 250);
document.addEventListener("submit", async e => {
  if (e.target.id !== "dt-chat-form") return; e.preventDefault(); const t = $("#dt-chat-input").value.trim(); if (!t || !detail) return;
  const r = await call("SEND_MESSAGE", {room_id: detail.id, message: t}); if (r.status !== "SUCCESS") return toast(r.message, true); $("#dt-chat-input").value = "";
});
document.addEventListener("click", async e => {
  const b = e.target.closest("#dt-btns button[data-do]"); if (b && detail) {
    const act = b.dataset.do, id = detail.id;
    if (act === "start") { const r = await call("START_AUCTION", {room_id: id}); toast(r.message, r.status !== "SUCCESS"); }
    if (act === "end" && await confirmBox("Akhiri lelang sekarang? Pemenang ditentukan dari penawaran tertinggi saat ini dan saldonya dipotong.", "Akhiri Lelang")) { const r = await call("END_AUCTION", {room_id: id}); toast(r.message, r.status !== "SUCCESS"); }
    if (act === "cancel" && await confirmBox("Batalkan lelang? Tidak ada pemenang dan semua dana yang ditahan dilepaskan.", "Batalkan Lelang")) { const r = await call("CANCEL_AUCTION", {room_id: id}); toast(r.message, r.status !== "SUCCESS"); }
    loadDetailSoon(); refreshSoon(); return;
  }
  const h = e.target.closest("#ah-rooms button[data-id]"); if (h) openDetail(+h.dataset.id);
});
async function loadAdminHistory() {
  const [a, t] = await Promise.all([call("GET_AUCTION_HISTORY"), call("GET_BALANCE_HISTORY")]);
  if (a.status === "SUCCESS") $("#ah-rooms").innerHTML = a.data.auctions.map(r => `<tr><td>#${r.id}</td><td><b>${esc(r.name)}</b></td><td>${esc(r.item || "-")}</td><td>${r.participants}</td><td>${r.bid_count}</td>
    <td>${badge(r.status, r.outcome ? OUT[r.outcome] : r.display)}</td><td>${esc(r.winner || "-")}</td><td>${r.final_price ? rp(r.final_price) : "-"}</td><td>${r.ended_at ? when(r.ended_at) : "-"}</td>
    <td><button class="btn sm ghost" data-id="${r.id}">Detail</button></td></tr>`).join("") || '<tr><td colspan="10" class="empty">Belum ada riwayat.</td></tr>';
  if (t.status === "SUCCESS") $("#ah-tx").innerHTML = t.data.transactions.map(x => `<tr><td>${when(x.created_at)}</td><td>${esc(x.username)}</td><td>${KIND[x.kind] || esc(x.kind)}</td><td>${esc(x.room || "-")}</td>
    <td class="right">${rp(x.amount)}</td><td class="right">${rp(x.bal_after)}</td><td class="right">${rp(x.hold_after)}</td></tr>`).join("") || '<tr><td colspan="7" class="empty">Belum ada transaksi.</td></tr>';
}
if (window.pywebview && window.pywebview.api) init(); else window.addEventListener("pywebviewready", init);
