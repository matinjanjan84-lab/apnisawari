/*
 * Trip & fuel cost estimator widget.
 * Markup contract (inside `root`):
 *   inputs: [name=car_id] (optional), [name=start_date], [name=end_date], [name=round_trip],
 *           [name=local_km_per_day], [name=engine_cc], [name=fuel_type], [name=kmpl], [name=distance_km]
 *   output: [data-est=<key>] elements, [data-est-box] container
 */
(function () {
  "use strict";

  class TripEstimator {
    constructor(root, { mapEl, center, carLocation } = {}) {
      this.root = root;
      this.box = root.querySelector("[data-est-box]");
      this.distanceInput = root.querySelector("[name=distance_km]");
      this.points = {};
      this.timer = null;

      if (mapEl) {
        this.planner = new ApniMap.TripPlanner(mapEl, {
          form: root, center, carLocation,
          onChange: (points) => { this.points = points; this.updateRoute(); },
        });
      }
      root.querySelectorAll("input, select").forEach((el) => {
        if (el.name && !["map_mode", "csrf_token", "renter_note"].includes(el.name)) {
          el.addEventListener("change", () => this.schedule());
          el.addEventListener("input", () => this.schedule());
        }
      });
      this.schedule();
    }

    val(name) {
      const el = this.root.querySelector(`[name="${name}"]`);
      if (!el) return "";
      return el.type === "checkbox" ? (el.checked ? "true" : "false") : el.value;
    }

    async updateRoute() {
      const from = this.points.pickup, to = this.points.destination;
      if (!from || !to) return;
      this.setText("distance_note", "Calculating road distance…");
      const km = await ApniMap.routeDistanceKm(from, to);
      if (this.distanceInput) this.distanceInput.value = km ? km.toFixed(1) : "";
      this.schedule(0);
    }

    schedule(delay = 300) {
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.refresh(), delay);
    }

    async refresh() {
      const params = new URLSearchParams();
      for (const name of ["car_id", "start_date", "end_date", "round_trip", "local_km_per_day", "engine_cc", "fuel_type", "kmpl", "distance_km"]) {
        const v = this.val(name);
        if (v !== "") params.set(name, v);
      }
      const from = this.points.pickup, to = this.points.destination;
      if (!params.has("distance_km") && from && to) {
        params.set("from_lat", from.lat); params.set("from_lng", from.lng);
        params.set("to_lat", to.lat); params.set("to_lng", to.lng);
      }
      try {
        this.render(await Apni.getJSON(`/api/estimate?${params}`));
      } catch (_) {
        this.setText("distance_note", "Could not calculate an estimate - check the values entered.");
      }
    }

    setText(key, text) {
      this.root.querySelectorAll(`[data-est="${key}"]`).forEach((el) => { el.textContent = text; });
    }

    render(data) {
      const r = data.rental, f = data.fuel;
      this.root.querySelectorAll("[data-est-rental]").forEach((el) => el.classList.toggle("d-none", !r));
      if (r) {
        this.setText("days", `${Apni.pkr(r.daily_rate)} × ${r.days} day${r.days > 1 ? "s" : ""}`);
        this.setText("subtotal", Apni.pkr(r.subtotal));
        this.setText("fee_label", `Service fee (${r.service_fee_percent}%)`);
        this.setText("fee", Apni.pkr(r.service_fee));
        this.setText("rental_total", Apni.pkr(r.total));
      }
      // Total trip km (incl. round trip & local driving) is submitted with the booking.
      const tripKm = this.root.querySelector("[name=trip_distance_km]");
      if (tripKm) tripKm.value = f.distance_km > 0 ? f.distance_km : "";
      this.setText("fuel_cost", Apni.pkr(f.cost));
      this.setText("fuel_detail", `${f.distance_km} km ÷ ${f.kmpl} km/l = ${f.litres} L × ${Apni.pkr(f.price_per_litre)}`);
      this.setText("kmpl", `${f.kmpl} km/l${data.kmpl_is_estimated ? " (estimated from engine size)" : ""}`);
      this.setText("fuel_type", data.fuel_type_label);
      this.setText("grand_total", Apni.pkr(data.grand_total));
      const notes = {
        route: `Road distance: ${data.one_way_km} km one way.`,
        approximate: `Approx. road distance: ${data.one_way_km} km one way (routing service unavailable).`,
        none: "Tip: pick a destination on the map to include fuel for your trip.",
      };
      this.setText("distance_note", notes[data.distance_source] || "");
    }
  }

  window.TripEstimator = TripEstimator;
})();
