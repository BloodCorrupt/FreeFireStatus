const state = {
  authenticated: false,
  accounts: [],
  activeAccount: null,
  friends: [],
  tracked: [],
  filter: "all",
  search: "",
  pollTimer: null,
};

const $ = (id) => document.getElementById(id);

async function api(url, options = {}) {
  const res = await fetch(url, options);
  if (res.status === 401 && !url.includes("/api/auth/")) {
    showLogin();
    throw new Error("Session expired");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

function showLogin() {
  state.authenticated = false;
  if (state.pollTimer) clearInterval(state.pollTimer);
  $("dashboard-view").classList.add("hidden");
  $("login-view").classList.remove("hidden");
}

function showDashboard() {
  state.authenticated = true;
  $("login-view").classList.add("hidden");
  $("dashboard-view").classList.remove("hidden");
  loadAll();
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(loadStatus, 5000);
}

async function checkAuth() {
  try {
    const me = await api("/api/auth/me");
    if (me.authenticated) showDashboard();
    else showLogin();
  } catch {
    showLogin();
  }
}

async function loadAll() {
  await Promise.all([loadAccounts(), loadStatus()]);
}

async function loadAccounts() {
  const data = await api("/api/accounts");
  state.accounts = data.accounts || [];
  renderAccountSwitcher();
  renderAccountsModal();
}

async function loadStatus() {
  const data = await api("/api/status");
  state.activeAccount = data.active_account;
  state.friends = data.friends || [];
  state.tracked = data.tracked || [];

  $("db-badge").textContent = `DB: ${data.db_dialect}`;
  $("demo-badge").classList.toggle("hidden", !data.demo_mode);

  const acc = data.active_account;
  const dot = $("conn-dot");
  const badge = $("active-state");
  const errBox = $("connection-error");

  if (!acc) {
    $("active-name").textContent = "No account selected";
    $("active-sub").textContent = "Upload a guest100067.dat / .txt file to begin";
    badge.textContent = "idle";
    badge.className = "state-badge";
    dot.className = "logo-dot";
    errBox.classList.add("hidden");
  } else {
    $("active-name").textContent = acc.account_name || acc.label;
    const region = acc.region ? `Region: ${acc.region}` : "Region: --";
    const uid = acc.account_uid || acc.guest_uid;
    $("active-sub").textContent = `${acc.label} • UID ${uid} • ${region}`;
    badge.textContent = acc.connection_state;
    badge.className = `state-badge ${acc.connection_state}`;
    dot.className = `logo-dot ${acc.connection_state}`;

    if (acc.last_error) {
      errBox.textContent = acc.last_error;
      errBox.classList.remove("hidden");
    } else {
      errBox.classList.add("hidden");
    }
  }

  const c = data.counts || {};
  $("stat-total").textContent = c.total ?? 0;
  $("stat-match").textContent = c.in_match ?? 0;
  $("stat-squad").textContent = c.in_squad ?? 0;
  $("stat-online").textContent = c.online ?? 0;
  $("stat-room").textContent = c.in_room ?? 0;
  $("stat-offline").textContent = c.offline ?? 0;

  renderTracked();
  renderFriends();
}

function renderTracked() {
  const sec = $("tracked-section");
  const grid = $("tracked-grid");
  sec.classList.toggle("hidden", state.tracked.length === 0);
  grid.innerHTML = "";
  for (const t of state.tracked) {
    const initials = (t.nickname || "FF").slice(0, 2).toUpperCase();
    const card = document.createElement("article");
    card.className = "friend-card";
    card.innerHTML = `
      <div class="avatar ${escapeHtml(t.status_code)}">${escapeHtml(initials)}</div>
      <div class="friend-body">
        <div class="friend-top">
          <div class="friend-name" title="${escapeHtml(t.nickname)}">${escapeHtml(t.nickname || `Player ${t.uid}`)}</div>
          <div style="display:flex;align-items:center;gap:6px;">
            <span class="status-tag ${escapeHtml(t.status_code)}">${escapeHtml(t.status_label)}</span>
            <button class="btn btn-secondary btn-reload" data-force-check="${escapeHtml(t.uid)}" title="Force Check">&#x21bb;</button>
            <button class="btn btn-danger btn-xs" data-untrack="${escapeHtml(t.uid)}" title="Remove">&times;</button>
          </div>
        </div>
        <div class="friend-uid" data-copy="${escapeHtml(t.uid)}" title="Click to copy UID">UID: ${escapeHtml(t.uid)}</div>
        <div class="friend-activity">${escapeHtml(t.activity_detail || "Offline")}</div>
      </div>
    `;
    grid.appendChild(card);
  }
}

function renderAccountSwitcher() {
  const sel = $("account-switcher");
  sel.innerHTML = "";
  if (state.accounts.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "No accounts uploaded";
    sel.appendChild(opt);
    return;
  }
  for (const acc of state.accounts) {
    const opt = document.createElement("option");
    opt.value = acc.id;
    opt.textContent = `${acc.label} (${acc.guest_uid})${acc.is_active ? " • Active" : ""}`;
    if (acc.is_active) opt.selected = true;
    sel.appendChild(opt);
  }
}

function renderAccountsModal() {
  const list = $("accounts-list");
  list.innerHTML = "";
  if (state.accounts.length === 0) {
    list.innerHTML = `<p class="muted">No accounts saved in database yet.</p>`;
    return;
  }
  for (const acc of state.accounts) {
    const row = document.createElement("div");
    row.className = "account-row";
    row.innerHTML = `
      <div>
        <div><strong>${escapeHtml(acc.label)}</strong> ${acc.is_active ? '<span class="pill pill-demo">ACTIVE</span>' : ""}</div>
        <div class="muted" style="font-size:12px;">Guest UID: ${escapeHtml(acc.guest_uid)} • State: ${escapeHtml(acc.connection_state)}</div>
      </div>
      <div class="account-row-actions">
        ${acc.is_active ? "" : `<button class="btn btn-secondary" data-activate="${acc.id}">Switch</button>`}
        <button class="btn btn-danger" data-delete="${acc.id}">Delete</button>
      </div>
    `;
    list.appendChild(row);
  }
}

function renderFriends() {
  const grid = $("friends-grid");
  const empty = $("friends-empty");
  const q = state.search.trim().toLowerCase();

  const filtered = state.friends.filter((f) => {
    if (state.filter === "active" && f.status_code === "offline") return false;
    if (state.filter !== "all" && state.filter !== "active" && f.status_code !== state.filter) return false;
    if (q) {
      return (
        (f.friend_name || "").toLowerCase().includes(q) ||
        (f.friend_uid || "").toLowerCase().includes(q)
      );
    }
    return true;
  });

  grid.innerHTML = "";
  empty.classList.toggle("hidden", filtered.length > 0);

  for (const f of filtered) {
    const initials = (f.friend_name || "FF").slice(0, 2).toUpperCase();
    const card = document.createElement("article");
    card.className = "friend-card";
    card.innerHTML = `
      <div class="avatar ${escapeHtml(f.status_code)}">${escapeHtml(initials)}</div>
      <div class="friend-body">
        <div class="friend-top">
          <div class="friend-name" title="${escapeHtml(f.friend_name)}">${escapeHtml(f.friend_name || "Unknown")}</div>
          <span class="status-tag ${escapeHtml(f.status_code)}">${escapeHtml(f.status_label)}</span>
        </div>
        <div class="friend-uid" data-copy="${escapeHtml(f.friend_uid)}" title="Click to copy UID">UID: ${escapeHtml(f.friend_uid)}</div>
        <div class="friend-activity">${escapeHtml(f.activity_detail || "Offline")}</div>
      </div>
    `;
    grid.appendChild(card);
  }
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function setFilter(filter) {
  state.filter = filter;
  document.querySelectorAll("[data-filter]").forEach((el) => {
    el.classList.toggle("active", el.dataset.filter === filter);
  });
  renderTracked();
  renderFriends();
}

function renderTracked() {
  const sec = $("tracked-section");
  const grid = $("tracked-grid");
  sec.classList.toggle("hidden", state.tracked.length === 0);
  grid.innerHTML = "";
  for (const t of state.tracked) {
    const initials = (t.nickname || "FF").slice(0, 2).toUpperCase();
    const card = document.createElement("article");
    card.className = "friend-card";
    card.innerHTML = `
      <div class="avatar ${escapeHtml(t.status_code)}">${escapeHtml(initials)}</div>
      <div class="friend-body">
        <div class="friend-top">
          <div class="friend-name" title="${escapeHtml(t.nickname)}">${escapeHtml(t.nickname || `Player ${t.uid}`)}</div>
          <div style="display:flex;align-items:center;gap:6px;">
            <span class="status-tag ${escapeHtml(t.status_code)}">${escapeHtml(t.status_label)}</span>
            <button class="btn btn-secondary btn-reload" data-force-check="${escapeHtml(t.uid)}" title="Force Check">&#x21bb;</button>
            <button class="btn btn-danger btn-xs" data-untrack="${escapeHtml(t.uid)}" title="Remove">&times;</button>
          </div>
        </div>
        <div class="friend-uid" data-copy="${escapeHtml(t.uid)}" title="Click to copy UID">UID: ${escapeHtml(t.uid)}</div>
        <div class="friend-activity">${escapeHtml(t.activity_detail || "Offline")}</div>
      </div>
    `;
    grid.appendChild(card);
  }
}

// Event Listeners
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("login-error").classList.add("hidden");
  try {
    await api("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: $("login-username").value,
        password: $("login-password").value,
      }),
    });
    showDashboard();
  } catch (err) {
    $("login-error").textContent = err.message;
    $("login-error").classList.remove("hidden");
  }
});

$("btn-logout").addEventListener("click", async () => {
  await api("/api/auth/logout", { method: "POST" });
  showLogin();
});

$("account-switcher").addEventListener("change", async (e) => {
  const id = e.target.value;
  if (!id) return;
  await api(`/api/accounts/${id}/activate`, { method: "POST" });
  await loadAll();
});

$("btn-refresh").addEventListener("click", async () => {
  await api("/api/status/refresh", { method: "POST" });
  setTimeout(loadStatus, 600);
});

$("search-input").addEventListener("input", (e) => {
  state.search = e.target.value;
  renderFriends();
});

$("uid-checker-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const uid = $("uid-checker-input").value.trim();
  const errEl = $("checker-error");
  const resEl = $("checker-result");
  errEl.classList.add("hidden");
  resEl.classList.add("hidden");

  if (!/^\d+$/.test(uid)) {
    errEl.textContent = "Please enter a valid numeric Player UID.";
    errEl.classList.remove("hidden");
    return;
  }

  $("btn-check-uid").disabled = true;
  $("btn-check-uid").textContent = "Checking...";
  try {
    const data = await api(`/api/player/${uid}`);
    const p = data.player;
    const clanHtml = p.clan
      ? `<div class="checker-meta"><span>Guild: <strong>${escapeHtml(p.clan.name)}</strong> (UID ${escapeHtml(p.clan.uid)})</span><span>Lvl ${escapeHtml(p.clan.level)} • ${escapeHtml(p.clan.members)} members</span></div>`
      : "";
    const statusBadge = p.live_status
      ? `<span class="status-tag ${escapeHtml(p.live_status.status_code)}">${escapeHtml(p.live_status.status_label)}</span>`
      : `<span class="pill pill-subtle">${p.is_friend ? "Friend" : "Not in Friend List"}</span>`;

    resEl.innerHTML = `
      <div class="checker-info">
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <h3>${escapeHtml(p.nickname || "Unknown")}</h3>
          ${statusBadge}
        </div>
        <div class="checker-meta">
          <span>UID: <strong>${escapeHtml(p.uid)}</strong></span>
          <span>Region: <strong>${escapeHtml(p.region || "--")}</strong></span>
          <span>Level: <strong>${escapeHtml(p.level ?? "--")}</strong></span>
          <span>Likes: <strong>${escapeHtml(p.likes ?? "--")}</strong></span>
        </div>
        <div class="checker-meta">
          <span>Created: ${escapeHtml(p.created_at || "--")}</span>
          <span>Last Login: ${escapeHtml(p.last_login || "--")}</span>
        </div>
        ${clanHtml}
        ${p.bio ? `<div class="checker-bio">Bio: ${escapeHtml(p.bio)}</div>` : ""}
        <div id="friend-req-msg" class="alert hidden"></div>
      </div>
      <div class="checker-actions">
        <button type="button" class="btn btn-primary" id="btn-send-friend-req" data-uid="${escapeHtml(p.uid)}" ${p.is_friend ? "disabled" : ""}>
          ${p.is_friend ? "Already Friends" : "+ Send Friend Request"}
        </button>
        <button type="button" class="btn btn-secondary" id="btn-save-checked-uid" data-uid="${escapeHtml(p.uid)}" data-name="${escapeHtml(p.nickname || "")}">
          + Save to Watchlist
        </button>
      </div>
    `;
    resEl.classList.remove("hidden");
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  } finally {
    $("btn-check-uid").disabled = false;
    $("btn-check-uid").textContent = "Check UID";
  }
});

$("checker-result").addEventListener("click", async (e) => {
  const saveBtn = e.target.closest("#btn-save-checked-uid");
  if (saveBtn) {
    saveBtn.disabled = true;
    await api("/api/tracked", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uid: saveBtn.dataset.uid, nickname: saveBtn.dataset.name }),
    });
    saveBtn.textContent = "Saved!";
    await loadStatus();
    return;
  }

  const btn = e.target.closest("#btn-send-friend-req");
  if (!btn) return;
  const uid = btn.dataset.uid;
  const msgEl = $("friend-req-msg");
  msgEl.className = "alert hidden";
  btn.disabled = true;
  btn.textContent = "Sending...";
  try {
    const res = await api(`/api/player/${uid}/friend-request`, { method: "POST" });
    msgEl.textContent = res.message || "Friend request sent!";
    msgEl.className = "alert alert-success";
    btn.textContent = "Request Sent";
  } catch (err) {
    msgEl.textContent = err.message;
    msgEl.className = "alert alert-error";
    btn.disabled = false;
    btn.textContent = "+ Send Friend Request";
  }
});

document.querySelectorAll("[data-filter]").forEach((el) => {
  el.addEventListener("click", () => setFilter(el.dataset.filter));
});

$("friends-grid").addEventListener("click", (e) => {
  const uidEl = e.target.closest("[data-copy]");
  if (uidEl) {
    navigator.clipboard?.writeText(uidEl.dataset.copy);
  }
});

$("btn-save-uid").addEventListener("click", async () => {
  const uid = $("uid-checker-input").value.trim();
  const errEl = $("checker-error");
  errEl.classList.add("hidden");
  if (!/^\d+$/.test(uid)) {
    errEl.textContent = "Please enter a valid numeric Player UID to save.";
    errEl.classList.remove("hidden");
    return;
  }
  await api("/api/tracked", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ uid }),
  });
  await loadStatus();
});

$("tracked-grid").addEventListener("click", async (e) => {
  const fc = e.target.closest("[data-force-check]");
  if (fc) {
    fc.disabled = true;
    fc.textContent = "...";
    try {
      await api("/api/status/refresh", { method: "POST" });
      await new Promise((r) => setTimeout(r, 900));
      await loadStatus();
    } finally {
      fc.disabled = false;
      fc.textContent = "\u21bb";
    }
    return;
  }
  const rm = e.target.closest("[data-untrack]");
  if (rm) {
    await api(`/api/tracked/${rm.dataset.untrack}`, { method: "DELETE" });
    await loadStatus();
    return;
  }
  const uidEl = e.target.closest("[data-copy]");
  if (uidEl) navigator.clipboard?.writeText(uidEl.dataset.copy);
});
$("btn-open-upload").addEventListener("click", () => $("upload-modal").classList.remove("hidden"));
$("btn-manage-accounts").addEventListener("click", () => {
  renderAccountsModal();
  $("accounts-modal").classList.remove("hidden");
});

document.querySelectorAll("[data-close]").forEach((el) => {
  el.addEventListener("click", () => $(el.dataset.close).classList.add("hidden"));
});

document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("hidden", p.dataset.panel !== tab.dataset.tab);
    });
  });
});

// Drag & Drop
const dropzone = $("dropzone");
const fileInput = $("guest-file");
fileInput.addEventListener("change", () => {
  if (fileInput.files[0]) $("dropzone-title").textContent = fileInput.files[0].name;
});
dropzone.addEventListener("dragover", (e) => { e.preventDefault(); });
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  if (e.dataTransfer.files[0]) {
    fileInput.files = e.dataTransfer.files;
    $("dropzone-title").textContent = e.dataTransfer.files[0].name;
  }
});

$("upload-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("upload-error").classList.add("hidden");
  const file = fileInput.files[0];
  if (!file) {
    $("upload-error").textContent = "Please choose a .dat, .txt, or .json file.";
    $("upload-error").classList.remove("hidden");
    return;
  }
  const fd = new FormData();
  fd.append("file", file);
  fd.append("label", $("upload-label").value);
  fd.append("activate", $("upload-activate").checked ? "true" : "false");

  try {
    await api("/api/accounts/upload", { method: "POST", body: fd });
    $("upload-modal").classList.add("hidden");
    $("upload-form").reset();
    $("dropzone-title").textContent = "Drop guest100067.dat or click to browse";
    await loadAll();
  } catch (err) {
    $("upload-error").textContent = err.message;
    $("upload-error").classList.remove("hidden");
  }
});

$("manual-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("manual-error").classList.add("hidden");
  try {
    await api("/api/accounts/manual", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        label: $("manual-label").value,
        guest_uid: $("manual-uid").value,
        guest_password: $("manual-password").value,
        activate: $("manual-activate").checked,
      }),
    });
    $("upload-modal").classList.add("hidden");
    $("manual-form").reset();
    await loadAll();
  } catch (err) {
    $("manual-error").textContent = err.message;
    $("manual-error").classList.remove("hidden");
  }
});

$("accounts-list").addEventListener("click", async (e) => {
  const actBtn = e.target.closest("[data-activate]");
  if (actBtn) {
    await api(`/api/accounts/${actBtn.dataset.activate}/activate`, { method: "POST" });
    $("accounts-modal").classList.add("hidden");
    await loadAll();
    return;
  }
  const delBtn = e.target.closest("[data-delete]");
  if (delBtn) {
    await api(`/api/accounts/${delBtn.dataset.delete}`, { method: "DELETE" });
    await loadAll();
  }
});

checkAuth();
