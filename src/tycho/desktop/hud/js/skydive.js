import {renderJobs} from "./jobs.js";
"use strict";
const el = id => document.getElementById(id);
let socket, pending, ready = false, privacy = false, ended = false;
let lastResult = "";
function show(text, state = "") {
  el("status").textContent = text;
  el("status").dataset.state = state;
}
function send(type, data = {}) {
  if (ready && socket.readyState === WebSocket.OPEN)
    socket.send(JSON.stringify({type, ...data}));
}
function closeSession() {
  ended = true;
  ready = false;
  socket?.close();
  el("review").close();
  window.close();
  // A manually opened browser tab may disallow window.close().
  el("goal").value = "";
  renderJobs([],send);
  el("details").textContent = "";
  el("command").hidden = el("close").hidden = true;
  document.querySelector("footer").hidden = true;
  el("link").textContent = "Closed";
  show("Session ended.");
  el("reopen").hidden = false;
}
function connect() {
  if (ended) return;
  socket = new WebSocket("ws://" + location.host + "/ws?live=1&surface=skydive");
  socket.onclose = () => {
    if (ended) return;
    ready = false;
    el("review").close();
    el("run").disabled = el("listen").disabled = el("stop").disabled = true;
    el("link").textContent = "Offline";
    show("Start Tycho with Ctrl + Space. Reconnecting…");
    setTimeout(connect, 2500);
  };
  socket.onmessage = event => {
    const msg = JSON.parse(event.data);
    if (msg.jobs) renderJobs(msg.jobs, send);
    if (msg.type === "session_ended") return closeSession();
    if (msg.type === "ready") show(lastResult || "Ready");
    if (msg.type === "state") {
      if (!ready) {
        ready = true;
        el("run").disabled = el("stop").disabled = false;
        el("link").textContent = msg.dry_run ? "Preview" : msg.hands_free ? "Hands-free" : "Connected";
        show(msg.task ? msg.task.progress || "Working on " + msg.task.goal : "Ready");
        el("goal").focus();
      }
      if ("privacy" in msg) privacy = msg.privacy;
      el("listen").disabled = privacy;
    }
    if ("pending" in msg) {
      pending = msg.pending;
      if (pending) {
        el("details").textContent = pending.tool + "\n" + JSON.stringify(pending.args, null, 2);
        el("review").showModal();
      } else el("review").close();
    }
    if (msg.type === "reply" || msg.type === "error") {
      show(msg.text, msg.status || msg.type);
      if (!["executing", "queued"].includes(msg.status)) lastResult = msg.text;
    }
    if (msg.type === "listening" && msg.active) show("Listening…");
    if (msg.type === "transcript") show(msg.text);
  };
}
el("command").onsubmit = event => {
  event.preventDefault();
  const text = el("goal").value.trim();
  if (!ready || !text) return;
  send("command", {text, request_id:crypto.randomUUID()});
  el("goal").value = "";
  show("Working…");
};
el("listen").onclick = () => send("listen_once");
el("close").onclick = () => {
  if (ready && socket.readyState === WebSocket.OPEN) send("command", {text:"End this session"});
  else closeSession();
};
el("reopen").onclick = () => location.reload();
el("stop").onclick = () => send("abort");
el("deny").onclick = () => send("decision", {id:pending.id, allow:false});
el("allow").onclick = () => send("decision", {id:pending.id, allow:true});
document.onkeydown = event => {
  if (event.key === "Escape") {
    event.preventDefault();
    send("abort");
  }
};
if (window.top === window.self) connect();
