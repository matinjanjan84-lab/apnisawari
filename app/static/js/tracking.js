/* Live trip tracking: the renter's device shares GPS; host/admin maps poll for positions. */
(function () {
  "use strict";

  const POLL_MS = 10000;
  const SEND_MS = 10000;

  /** Renter side: share location while the trip is active. */
  class LocationSharer {
    constructor(button, bookingId, onPosition) {
      this.button = button;
      this.url = `/api/bookings/${bookingId}/location`;
      this.onPosition = onPosition || (() => {});
      this.watchId = null;
      this.lastSent = 0;
      this.storageKey = `apni:share:${bookingId}`;
      if (!navigator.geolocation) {
        button.disabled = true;
        button.textContent = "Location not supported on this device";
        return;
      }
      button.addEventListener("click", () => (this.watchId === null ? this.start() : this.stop()));
      if (localStorage.getItem(this.storageKey) === "1") this.start();
    }

    start() {
      this.watchId = navigator.geolocation.watchPosition(
        (pos) => this.handle(pos),
        (err) => { this.render(`Location error: ${err.message}`, "danger"); this.stop(); },
        { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 },
      );
      localStorage.setItem(this.storageKey, "1");
      this.render("Sharing live location…", "success");
    }

    stop() {
      if (this.watchId !== null) navigator.geolocation.clearWatch(this.watchId);
      this.watchId = null;
      localStorage.removeItem(this.storageKey);
      this.render("Share live location with host", "outline-brand");
    }

    async handle(pos) {
      const point = { lat: pos.coords.latitude, lng: pos.coords.longitude, accuracy: pos.coords.accuracy };
      this.onPosition(point);
      if (Date.now() - this.lastSent < SEND_MS) return;
      this.lastSent = Date.now();
      try {
        await Apni.postJSON(this.url, point);
        this.render(`Sharing live location · updated ${new Date().toLocaleTimeString()}`, "success");
      } catch (_) {
        this.render("Could not send location - retrying…", "warning");
      }
    }

    render(text, tone) {
      this.button.className = `btn btn-${tone} w-100`;
      this.button.innerHTML = `<i class="bi bi-broadcast"></i> ${Apni.escape(text)}`;
    }
  }

  /** Single trip viewer (booking page). */
  function watchTrip(mapEl, bookingId, center) {
    const map = ApniMap.create(mapEl, center, 13);
    const marker = L.marker(center, { icon: ApniMap.pin(ApniMap.COLORS.live) });
    const line = L.polyline([], { color: ApniMap.COLORS.live, weight: 4, opacity: 0.7 }).addTo(map);
    const label = document.querySelector("[data-last-seen]");
    let centred = false;

    const poll = async () => {
      try {
        const data = await Apni.getJSON(`/api/bookings/${bookingId}/location`);
        line.setLatLngs(data.track);
        if (data.latest) {
          marker.setLatLng([data.latest.lat, data.latest.lng]).addTo(map);
          if (!centred) { map.setView([data.latest.lat, data.latest.lng], 14); centred = true; }
          if (label) label.textContent = `Last update: ${new Date(data.latest.at).toLocaleString("en-PK")}`;
        } else if (label) {
          label.textContent = "Waiting for the renter's device to share location…";
        }
      } catch (_) { /* ignore transient errors */ }
    };
    poll();
    setInterval(poll, POLL_MS);
    return map;
  }

  /** Fleet viewer (host dashboard / admin live trips). */
  function watchFleet(mapEl, url, center, listEl) {
    const map = ApniMap.create(mapEl, center, 6);
    const markers = new Map();
    let fitted = false;

    const poll = async () => {
      let data;
      try { data = await Apni.getJSON(url); } catch (_) { return; }
      const seen = new Set();
      const bounds = [];
      data.trips.forEach((t) => {
        if (t.lat == null) return;
        seen.add(t.booking_id);
        bounds.push([t.lat, t.lng]);
        const html = `<strong>${Apni.escape(t.car)}</strong> (${Apni.escape(t.registration)})<br>
          Renter: ${Apni.escape(t.renter)}<br>Return: ${t.return_date}${t.overdue ? ' <span class="text-danger">OVERDUE</span>' : ""}<br>
          <a href="/bookings/${t.booking_id}">Open trip #${t.booking_id}</a>`;
        if (!markers.has(t.booking_id)) {
          markers.set(t.booking_id, L.marker([t.lat, t.lng], { icon: ApniMap.pin(t.overdue ? "#dc3545" : ApniMap.COLORS.live) }).addTo(map));
        }
        markers.get(t.booking_id).setLatLng([t.lat, t.lng]).bindPopup(html);
      });
      for (const [id, m] of markers) if (!seen.has(id)) { m.remove(); markers.delete(id); }
      if (!fitted && bounds.length) { map.fitBounds(bounds, { padding: [40, 40], maxZoom: 14 }); fitted = true; }

      if (listEl) {
        listEl.innerHTML = data.trips.length ? data.trips.map((t) => `
          <a href="/bookings/${t.booking_id}" class="list-group-item list-group-item-action">
            <div class="d-flex justify-content-between"><strong>${Apni.escape(t.car)}</strong>
            ${t.overdue ? '<span class="badge bg-danger">Overdue</span>' : '<span class="badge bg-primary">Active</span>'}</div>
            <div class="small text-muted">${Apni.escape(t.renter)} · return ${t.return_date}</div>
            <div class="small ${t.at ? "text-success" : "text-muted"}">${t.at ? "Seen " + new Date(t.at).toLocaleTimeString("en-PK") : "No GPS fix yet"}</div>
          </a>`).join("") : '<div class="list-group-item text-muted">No active trips right now.</div>';
      }
    };
    poll();
    setInterval(poll, POLL_MS);
    return map;
  }

  window.ApniTracking = { LocationSharer, watchTrip, watchFleet };
})();
