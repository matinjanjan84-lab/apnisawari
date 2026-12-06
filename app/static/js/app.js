/* Shared helpers: CSRF-aware fetch, toasts, notification polling. */
(function () {
  "use strict";

  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";

  window.Apni = {
    csrfToken,

    async postJSON(url, body) {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify(body),
        credentials: "same-origin",
      });
      if (!res.ok) throw new Error(`Request failed (${res.status})`);
      return res.json();
    },

    async getJSON(url) {
      const res = await fetch(url, { credentials: "same-origin" });
      if (!res.ok) throw new Error(`Request failed (${res.status})`);
      return res.json();
    },

    pkr(value) {
      return "Rs " + Math.round(Number(value) || 0).toLocaleString("en-PK");
    },

    escape(text) {
      const div = document.createElement("div");
      div.textContent = text == null ? "" : String(text);
      return div.innerHTML;
    },

    toast(message, { url = null, tone = "dark", delay = 8000 } = {}) {
      const area = document.getElementById("toast-area");
      if (!area || !window.bootstrap) return;
      const el = document.createElement("div");
      el.className = `toast align-items-center text-bg-${tone} border-0`;
      el.setAttribute("role", "status");
      el.innerHTML = `<div class="d-flex"><div class="toast-body">${Apni.escape(message)}
        ${url ? `<div class="mt-2"><a class="btn btn-sm btn-light" href="${url}">Open</a></div>` : ""}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button></div>`;
      area.appendChild(el);
      new bootstrap.Toast(el, { delay }).show();
      el.addEventListener("hidden.bs.toast", () => el.remove());
    },
  };

  // Confirmation for destructive buttons: <button data-confirm="Are you sure?">
  document.addEventListener("submit", (e) => {
    const btn = e.submitter;
    const msg = btn?.dataset.confirm || e.target.dataset.confirm;
    if (msg && !window.confirm(msg)) e.preventDefault();
  });

  // Keep return date >= pickup date on any page with paired date inputs.
  document.querySelectorAll("[data-date-start]").forEach((start) => {
    const end = document.querySelector(start.dataset.dateStart);
    if (!end) return;
    const sync = () => {
      if (start.value) end.min = start.value;
      if (end.value && start.value && end.value < start.value) end.value = start.value;
    };
    start.addEventListener("change", sync);
    sync();
  });

  // Notification polling (badge + toast for new items, especially incoming calls).
  if (document.body.dataset.loggedIn === "1") {
    const badge = document.getElementById("notif-badge");
    const seenKey = "apni:lastNotification";
    const poll = async () => {
      try {
        const data = await Apni.getJSON("/api/notifications/summary");
        if (badge) {
          badge.textContent = data.unread;
          badge.classList.toggle("d-none", !data.unread);
        }
        const latest = data.latest;
        const lastSeen = Number(sessionStorage.getItem(seenKey) || 0);
        if (latest && latest.id > lastSeen) {
          sessionStorage.setItem(seenKey, latest.id);
          if (lastSeen || latest.kind === "call") {
            Apni.toast(latest.message, { url: latest.url, tone: latest.kind === "call" ? "success" : "dark", delay: latest.kind === "call" ? 30000 : 8000 });
          }
        }
      } catch (_) { /* offline or logged out - ignore */ }
    };
    poll();
    setInterval(poll, 15000);
  }
})();
