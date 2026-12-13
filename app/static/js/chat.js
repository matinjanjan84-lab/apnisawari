(function () {
  "use strict";
  const cfg = JSON.parse(document.getElementById("chat-config").textContent);
  const log = document.getElementById("chatLog");
  const form = document.getElementById("chatForm");
  const input = document.getElementById("chatBody");
  const base = `/bookings/${cfg.bookingId}/chat`;
  let last = 0;
  const seen = new Set();

  function add(m) {
    if (seen.has(m.id)) return;
    seen.add(m.id);
    last = Math.max(last, m.id);
    const nearBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
    const el = document.createElement("div");
    el.className = "bubble " + (m.mine ? "mine" : "theirs");
    el.innerHTML = `<div class="txt">${Apni.escape(m.body)}</div><div class="when">${Apni.escape(m.time)}</div>`;
    log.appendChild(el);
    if (nearBottom || m.mine) log.scrollTop = log.scrollHeight;
  }
  function empty() {
    if (!log.children.length) log.innerHTML = '<div class="chat-empty text-muted text-center my-auto"><i class="bi bi-chat-heart fs-1 d-block mb-2"></i>Say salaam to start the conversation.</div>';
    else log.querySelector(".chat-empty")?.remove();
  }

  cfg.messages.forEach(add);
  empty();
  log.scrollTop = log.scrollHeight;

  async function poll() {
    try {
      const data = await Apni.getJSON(`${base}/messages?after=${last}`);
      if (data.messages.length) { log.querySelector(".chat-empty")?.remove(); data.messages.forEach(add); }
    } catch (_) {}
  }
  setInterval(poll, 3000);

  form?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = input.value.trim();
    if (!body) return;
    input.value = "";
    try {
      const res = await Apni.postJSON(`${base}/send`, { body });
      log.querySelector(".chat-empty")?.remove();
      add(res.message);
    } catch (err) {
      Apni.toast("Message not sent: " + err.message, { tone: "danger" });
      input.value = body;
    }
  });
})();
