/*
 * In-browser handover video recorder.
 * Draws the camera feed onto a canvas with a burned-in PKT timestamp + booking
 * reference, records the canvas (plus microphone) with MediaRecorder, and puts
 * the resulting file into the form's <input type=file name=video> so the normal
 * form submit uploads it. Falls back to the plain file input (mobile camera capture).
 */
(function () {
  "use strict";

  const MIN_SECONDS = 15;

  function pickMimeType() {
    const types = ["video/webm;codecs=vp9,opus", "video/webm;codecs=vp8,opus", "video/webm", "video/mp4"];
    return types.find((t) => window.MediaRecorder && MediaRecorder.isTypeSupported(t)) || "";
  }

  function stamp() {
    return new Date().toLocaleString("en-PK", { timeZone: "Asia/Karachi", hour12: false }) + " PKT";
  }

  class HandoverRecorder {
    constructor(root) {
      this.root = root;
      this.form = root.closest("form");
      this.label = root.dataset.label || "ApniSawari handover";
      this.video = root.querySelector("video.preview");
      this.canvas = root.querySelector("canvas");
      this.playback = root.querySelector("video.playback");
      this.fileInput = this.form.querySelector("input[name=video]");
      this.timeInput = this.form.querySelector("input[name=client_recorded_at]");
      this.status = root.querySelector("[data-status]");
      this.btnStart = root.querySelector("[data-action=start]");
      this.btnStop = root.querySelector("[data-action=stop]");
      this.indicator = root.querySelector(".rec-indicator");
      this.chunks = [];

      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder || !this.canvas.captureStream) {
        this.setStatus("In-browser recording is not supported here - use the file picker below to record with your camera app.");
        this.btnStart.disabled = true;
        return;
      }
      this.btnStart.addEventListener("click", () => this.start());
      this.btnStop.addEventListener("click", () => this.stop());
    }

    setStatus(text) { if (this.status) this.status.textContent = text; }

    async start() {
      try {
        this.stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
          audio: true,
        });
      } catch (err) {
        this.setStatus("Camera permission denied or unavailable: " + err.message);
        return;
      }
      this.video.srcObject = this.stream;
      await this.video.play();
      const settings = this.stream.getVideoTracks()[0].getSettings();
      this.canvas.width = settings.width || 1280;
      this.canvas.height = settings.height || 720;
      this.canvas.classList.remove("d-none");
      this.playback.classList.add("d-none");

      const ctx = this.canvas.getContext("2d");
      const draw = () => {
        if (!this.stream) return;
        const { width: w, height: h } = this.canvas;
        ctx.drawImage(this.video, 0, 0, w, h);
        const fontSize = Math.max(16, Math.round(h / 28));
        ctx.font = `bold ${fontSize}px system-ui, sans-serif`;
        const text = `${this.label}  •  ${stamp()}`;
        const pad = fontSize * 0.5;
        ctx.fillStyle = "rgba(0,0,0,0.55)";
        ctx.fillRect(0, h - fontSize - pad * 2, w, fontSize + pad * 2);
        ctx.fillStyle = "#fff";
        ctx.fillText(text, pad, h - pad * 1.4);
        this.raf = requestAnimationFrame(draw);
      };
      draw();

      const output = this.canvas.captureStream(25);
      this.stream.getAudioTracks().forEach((t) => output.addTrack(t));
      this.mimeType = pickMimeType();
      this.recorder = new MediaRecorder(output, this.mimeType ? { mimeType: this.mimeType, videoBitsPerSecond: 2_500_000 } : undefined);
      this.chunks = [];
      this.recorder.ondataavailable = (e) => { if (e.data.size) this.chunks.push(e.data); };
      this.recorder.onstop = () => this.finish();
      this.recorder.start(1000);
      this.startedAt = Date.now();
      if (this.timeInput) this.timeInput.value = new Date().toISOString();

      this.btnStart.classList.add("d-none");
      this.btnStop.classList.remove("d-none");
      this.indicator.classList.remove("d-none");
      this.tick = setInterval(() => {
        const s = Math.round((Date.now() - this.startedAt) / 1000);
        this.setStatus(`Recording ${s}s - walk slowly around the car, then show the interior, dashboard (fuel & odometer).`);
      }, 500);
    }

    stop() {
      const seconds = (Date.now() - this.startedAt) / 1000;
      if (seconds < MIN_SECONDS && !window.confirm(`The video is only ${Math.round(seconds)}s. A full walk-around usually takes at least ${MIN_SECONDS}s. Stop anyway?`)) {
        return;
      }
      clearInterval(this.tick);
      this.recorder.stop();
    }

    finish() {
      cancelAnimationFrame(this.raf);
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
      const type = (this.mimeType || "video/webm").split(";")[0];
      const ext = type.includes("mp4") ? "mp4" : "webm";
      const blob = new Blob(this.chunks, { type });
      const file = new File([blob], `handover-${Date.now()}.${ext}`, { type });
      const transfer = new DataTransfer();
      transfer.items.add(file);
      this.fileInput.files = transfer.files;

      this.canvas.classList.add("d-none");
      this.playback.src = URL.createObjectURL(blob);
      this.playback.classList.remove("d-none");
      this.indicator.classList.add("d-none");
      this.btnStop.classList.add("d-none");
      this.btnStart.classList.remove("d-none");
      this.btnStart.innerHTML = '<i class="bi bi-arrow-repeat"></i> Re-record';
      this.setStatus(`Recorded ${(blob.size / 1048576).toFixed(1)} MB. Review it, then submit the form.`);
    }
  }

  document.querySelectorAll("[data-handover-recorder]").forEach((el) => new HandoverRecorder(el));
})();
