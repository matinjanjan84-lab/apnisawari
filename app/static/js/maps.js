/* Leaflet + OpenStreetMap helpers (no API key required). */
(function () {
  "use strict";

  const COLORS = { pickup: "#0b6e4f", dropoff: "#6f42c1", destination: "#dc3545", car: "#f2a541", live: "#0d6efd" };

  const ApniMap = {
    COLORS,

    create(el, center, zoom = 12) {
      const map = L.map(el, { scrollWheelZoom: false }).setView(center, zoom);
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      }).addTo(map);
      map.on("focus", () => map.scrollWheelZoom.enable());
      return map;
    },

    pin(color) {
      return L.divIcon({ className: "map-pin", html: `<span style="background:${color}"></span>`, iconSize: [22, 22], iconAnchor: [11, 22], popupAnchor: [0, -20] });
    },

    pricePin(label) {
      return L.divIcon({ className: "", html: `<div class="price-pin">${label}</div>`, iconSize: null });
    },

    /** Driving distance (km) via the public OSRM demo server; null if unavailable. */
    async routeDistanceKm(a, b) {
      try {
        const url = `https://router.project-osrm.org/route/v1/driving/${a.lng},${a.lat};${b.lng},${b.lat}?overview=false`;
        const res = await fetch(url);
        if (!res.ok) return null;
        const data = await res.json();
        return data.code === "Ok" && data.routes.length ? data.routes[0].distance / 1000 : null;
      } catch (_) {
        return null;
      }
    },

    /** Best-effort reverse geocoding via Nominatim; returns "" on failure. */
    async reverseGeocode(lat, lng) {
      try {
        const res = await fetch(`https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=16&lat=${lat}&lon=${lng}`, {
          headers: { "Accept-Language": "en" },
        });
        if (!res.ok) return "";
        const data = await res.json();
        return (data.display_name || "").split(",").slice(0, 3).join(",").trim();
      } catch (_) {
        return "";
      }
    },

    /** Single draggable marker bound to lat/lng inputs (host car location). */
    locationPicker(el, { latInput, lngInput, addressInput, center }) {
      const lat = parseFloat(latInput.value), lng = parseFloat(lngInput.value);
      const has = !Number.isNaN(lat) && !Number.isNaN(lng);
      const map = ApniMap.create(el, has ? [lat, lng] : center, has ? 15 : 12);
      let marker = null;
      const place = async (latlng, fillAddress) => {
        if (!marker) {
          marker = L.marker(latlng, { draggable: true, icon: ApniMap.pin(COLORS.car) }).addTo(map);
          marker.on("dragend", () => place(marker.getLatLng(), true));
        }
        marker.setLatLng(latlng);
        latInput.value = latlng.lat.toFixed(6);
        lngInput.value = latlng.lng.toFixed(6);
        if (fillAddress && addressInput && !addressInput.value) {
          addressInput.value = await ApniMap.reverseGeocode(latlng.lat, latlng.lng);
        }
      };
      if (has) place(L.latLng(lat, lng), false);
      map.on("click", (e) => place(e.latlng, true));
      return {
        map,
        recenter(c) { if (!marker) map.setView(c, 12); },
      };
    },
  };

  /**
   * Trip planner: lets the renter set pickup, drop-off and destination points.
   * Writes `${mode}_latitude/_longitude/_address|_name` inputs inside `form`
   * and calls onChange({pickup, dropoff, destination}) whenever a point moves.
   */
  ApniMap.TripPlanner = class {
    constructor(el, { form, center, carLocation, onChange }) {
      this.form = form;
      this.onChange = onChange || (() => {});
      this.points = {};
      this.markers = {};
      this.mode = "destination";
      this.map = ApniMap.create(el, center, 12);
      if (carLocation) {
        L.marker(carLocation, { icon: ApniMap.pin(COLORS.car) }).addTo(this.map).bindPopup("Car location");
        this.set("pickup", L.latLng(carLocation[0], carLocation[1]), false);
      }
      this.map.on("click", (e) => this.set(this.mode, e.latlng, true));
      form.querySelectorAll("[name=map_mode]").forEach((radio) => {
        radio.addEventListener("change", () => { if (radio.checked) this.mode = radio.value; });
        if (radio.checked) this.mode = radio.value;
      });
    }

    input(name) { return this.form.querySelector(`[name="${name}"]`); }

    async set(mode, latlng, lookupAddress) {
      this.points[mode] = latlng;
      if (!this.markers[mode]) {
        this.markers[mode] = L.marker(latlng, { draggable: true, icon: ApniMap.pin(COLORS[mode]) })
          .addTo(this.map).bindTooltip(mode[0].toUpperCase() + mode.slice(1));
        this.markers[mode].on("dragend", () => this.set(mode, this.markers[mode].getLatLng(), true));
      }
      this.markers[mode].setLatLng(latlng);
      const lat = this.input(`${mode}_latitude`), lng = this.input(`${mode}_longitude`);
      if (lat) lat.value = latlng.lat.toFixed(6);
      if (lng) lng.value = latlng.lng.toFixed(6);
      this.onChange(this.points);
      if (lookupAddress) {
        const text = await ApniMap.reverseGeocode(latlng.lat, latlng.lng);
        const field = this.input(mode === "destination" ? "destination_name" : `${mode}_address`);
        if (field && text) field.value = text;
      }
    }
  };

  window.ApniMap = ApniMap;
})();
