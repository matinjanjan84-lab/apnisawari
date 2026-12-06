/*
 * WebRTC audio/video call between booking parties.
 * Signalling runs over /ws/bookings/{id}/call; whoever is already in the room
 * when the other peer joins creates the offer ("polite" late joiner answers).
 */
(function () {
  "use strict";

  const cfg = JSON.parse(document.getElementById("call-config").textContent);
  const $ = (id) => document.getElementById(id);
  const localVideo = $("localVideo"), remoteVideo = $("remoteVideo"), statusEl = $("callStatus"), avatar = $("callAvatar");
  const ICE_SERVERS = [{ urls: ["stun:stun.l.google.com:19302", "stun:stun1.l.google.com:19302"] }];

  let ws = null, pc = null, localStream = null, pendingIce = [], timerHandle = null, closedByUser = false;

  const setStatus = (text) => { statusEl.textContent = text; };
  const send = (msg) => { if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg)); };

  async function init() {
    if (!navigator.mediaDevices?.getUserMedia) {
      setStatus("Calls need HTTPS (or localhost) and a modern browser.");
      return;
    }
    try {
      localStream = await navigator.mediaDevices.getUserMedia({ audio: true, video: cfg.video });
    } catch (err) {
      setStatus("Microphone/camera permission denied: " + err.message);
      return;
    }
    localVideo.srcObject = localStream;
    if (!cfg.video) localVideo.classList.add("d-none");
    connect();
  }

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws/bookings/${cfg.bookingId}/call`);
    setStatus("Connecting…");
    ws.onmessage = (e) => handle(JSON.parse(e.data));
    ws.onclose = (e) => {
      if (closedByUser) return;
      if (e.code === 4409) setStatus("This call already has two participants.");
      else if (e.code >= 4400) setStatus("You are not allowed to join this call.");
      else { setStatus("Connection lost - reconnecting…"); setTimeout(connect, 3000); }
    };
  }

  function createPeer() {
    if (pc) pc.close();
    pc = new RTCPeerConnection({ iceServers: ICE_SERVERS });
    pendingIce = [];
    localStream.getTracks().forEach((t) => pc.addTrack(t, localStream));
    pc.onicecandidate = (e) => { if (e.candidate) send({ type: "ice", candidate: e.candidate }); };
    pc.ontrack = (e) => {
      remoteVideo.srcObject = e.streams[0];
      avatar.classList.toggle("d-none", cfg.video);
    };
    pc.onconnectionstatechange = () => {
      const state = pc.connectionState;
      if (state === "connected") { setStatus("Connected"); startTimer(); }
      else if (state === "disconnected" || state === "failed") { setStatus("Call interrupted…"); stopTimer(); }
    };
  }

  async function flushIce() {
    for (const c of pendingIce) { try { await pc.addIceCandidate(c); } catch (_) {} }
    pendingIce = [];
  }

  async function handle(msg) {
    switch (msg.type) {
      case "joined":
        setStatus(msg.peers ? "Joining call…" : `Calling ${cfg.otherName}… waiting for them to join`);
        break;
      case "peer-joined": {
        setStatus("Connecting…");
        createPeer();
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        send({ type: "offer", sdp: pc.localDescription });
        break;
      }
      case "offer":
        createPeer();
        await pc.setRemoteDescription(msg.sdp);
        await flushIce();
        await pc.setLocalDescription(await pc.createAnswer());
        send({ type: "answer", sdp: pc.localDescription });
        break;
      case "answer":
        if (pc) { await pc.setRemoteDescription(msg.sdp); await flushIce(); }
        break;
      case "ice":
        if (pc && pc.remoteDescription) { try { await pc.addIceCandidate(msg.candidate); } catch (_) {} }
        else pendingIce.push(msg.candidate);
        break;
      case "peer-left":
      case "hangup":
        if (pc) { pc.close(); pc = null; }
        remoteVideo.srcObject = null;
        avatar.classList.remove("d-none");
        stopTimer();
        setStatus(`${cfg.otherName} left the call. Waiting…`);
        break;
      case "room-full":
        setStatus("This call already has two participants.");
        break;
    }
  }

  function startTimer() {
    const started = Date.now();
    stopTimer();
    timerHandle = setInterval(() => {
      const s = Math.floor((Date.now() - started) / 1000);
      setStatus(`Connected · ${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`);
    }, 1000);
  }
  function stopTimer() { clearInterval(timerHandle); }

  $("btnMute").addEventListener("click", (e) => {
    const track = localStream?.getAudioTracks()[0];
    if (!track) return;
    track.enabled = !track.enabled;
    e.currentTarget.classList.toggle("btn-danger", !track.enabled);
    e.currentTarget.innerHTML = `<i class="bi bi-mic${track.enabled ? "" : "-mute"}-fill"></i>`;
  });

  const camBtn = $("btnCamera");
  if (camBtn) camBtn.addEventListener("click", (e) => {
    const track = localStream?.getVideoTracks()[0];
    if (!track) return;
    track.enabled = !track.enabled;
    e.currentTarget.classList.toggle("btn-danger", !track.enabled);
    e.currentTarget.innerHTML = `<i class="bi bi-camera-video${track.enabled ? "" : "-off"}-fill"></i>`;
  });

  $("btnHangup").addEventListener("click", () => {
    closedByUser = true;
    send({ type: "hangup" });
    if (pc) pc.close();
    localStream?.getTracks().forEach((t) => t.stop());
    if (ws) ws.close();
    location.href = `/bookings/${cfg.bookingId}`;
  });

  window.addEventListener("beforeunload", () => { closedByUser = true; send({ type: "hangup" }); });

  init();
})();
