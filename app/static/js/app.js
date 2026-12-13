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

  // Scroll-reveal and count-up animations.
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const countUp = (el) => {
    const target = Number(el.dataset.count) || 0;
    if (reduce || target === 0) { el.textContent = target; return; }
    const start = performance.now(), dur = 1600;
    const tick = (now) => {
      const p = Math.min((now - start) / dur, 1);
      el.textContent = Math.round(target * (1 - Math.pow(1 - p, 3)));
      if (p < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };
  const io = "IntersectionObserver" in window ? new IntersectionObserver((entries) => {
    entries.forEach((en) => {
      if (!en.isIntersecting) return;
      en.target.classList.add("in");
      en.target.querySelectorAll("[data-count]").forEach(countUp);
      if (en.target.matches("[data-count]")) countUp(en.target);
      io.unobserve(en.target);
    });
  }, { threshold: 0.15 }) : null;
  document.querySelectorAll(".reveal").forEach((el) => (io ? io.observe(el) : el.classList.add("in")));

  // ---- Dashboard animations: decor, count-up, draggable stat tiles ----
  const head = document.querySelector(".dash-head");
  if (head) {
    [[90, "5%", "-30px", "9s", "0s"], [150, "55%", "-70px", "12s", "-4s"], [60, "80%", "10px", "7s", "-2s"]].forEach(([s, l, t, dur, dl]) => {
      const o = document.createElement("span");
      o.className = "orb";
      o.style.cssText = `width:${s}px;height:${s}px;left:${l};top:${t};--t:${dur};--dl:${dl}`;
      head.prepend(o);
    });
    head.insertAdjacentHTML("beforeend",
      '<i class="bi bi-airplane-fill plane"></i><div class="lane"><i class="bi bi-car-front-fill"></i><i class="bi bi-truck-front-fill"></i></div>');
  }

  const grid = document.querySelector(".dash-stats");
  if (grid) {
    const cols = () => [...grid.children];
    cols().forEach((col, i) => {
      const tile = col.querySelector(".stat-tile");
      if (!tile) return;
      tile.style.setProperty("--i", i);
      tile.querySelector(".stat-icon")?.style.setProperty("--i", i);
      const val = tile.querySelector(".fs-4");
      const m = val && val.textContent.match(/\d[\d,]*(\.\d+)?/);
      if (m && !reduce) {
        const num = parseFloat(m[0].replace(/,/g, "")), dec = (m[1] || "").length - (m[1] ? 1 : 0);
        const before = val.textContent.slice(0, m.index), after = val.textContent.slice(m.index + m[0].length);
        const t0 = performance.now() + i * 90;
        const step = (now) => {
          const p = Math.max(0, Math.min((now - t0) / 1400, 1)), v = num * (1 - Math.pow(1 - p, 3));
          val.textContent = before + (dec ? v.toFixed(dec) : Math.round(v).toLocaleString("en-US")) + after;
          if (p < 1) requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
      }
    });

    // Restore saved order.
    const key = "apni:tiles:" + location.pathname;
    const label = (c) => c.querySelector(".stat-tile .small")?.textContent.trim();
    try {
      const saved = JSON.parse(localStorage.getItem(key) || "[]");
      saved.forEach((l) => { const c = cols().find((x) => label(x) === l); if (c) grid.appendChild(c); });
    } catch (_) {}

    grid.insertAdjacentHTML("beforebegin", '<div class="drag-hint"><i class="bi bi-arrows-move"></i> Drag the tiles to rearrange them</div>');

    // Pointer-based drag to reorder.
    let drag = null, moved = false;
    grid.addEventListener("pointerdown", (e) => {
      const tile = e.target.closest(".stat-tile");
      if (!tile || e.button) return;
      drag = { tile, col: tile.closest(".dash-stats > *"), x: e.clientX, y: e.clientY };
      moved = false;
      tile.setPointerCapture?.(e.pointerId);
    });
    grid.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (!moved && Math.hypot(dx, dy) < 6) return;
      moved = true;
      drag.tile.classList.add("is-dragging");
      drag.tile.style.transform = `translate(${dx}px, ${dy}px) scale(1.06) rotate(-2deg)`;
      cols().forEach((c) => c.classList.remove("drop-target"));
      const over = overCol(e);
      if (over) over.classList.add("drop-target");
    });
    const overCol = (e) => cols().find((c) => {
      if (c === drag.col) return false;
      const r = c.getBoundingClientRect();
      return e.clientX > r.left && e.clientX < r.right && e.clientY > r.top && e.clientY < r.bottom;
    });
    const end = (e) => {
      if (!drag) return;
      const { tile, col } = drag;
      if (moved) {
        const over = overCol(e);
        if (over) {
          const list = cols(), from = list.indexOf(col), to = list.indexOf(over);
          grid.insertBefore(col, from < to ? over.nextSibling : over);
          try { localStorage.setItem(key, JSON.stringify(cols().map(label))); } catch (_) {}
        }
        tile.style.transition = "transform .45s cubic-bezier(.3,1.5,.5,1)";
        tile.style.transform = "";
        setTimeout(() => { tile.style.transition = ""; tile.classList.remove("is-dragging"); }, 460);
      }
      cols().forEach((c) => c.classList.remove("drop-target"));
      drag = null;
    };
    grid.addEventListener("pointerup", end);
    grid.addEventListener("pointercancel", end);
    grid.addEventListener("click", (e) => { if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; } }, true);
    grid.addEventListener("dragstart", (e) => e.preventDefault());
  }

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
