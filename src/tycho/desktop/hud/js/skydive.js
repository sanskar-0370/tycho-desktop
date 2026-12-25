"use strict";
const el = id => document.getElementById(id);
let socket, pending, ready = false, privacy = false;
function show(text, state = "") {
  el("status").textContent = text;
  el("status").dataset.state = state;
}
function send(type, data = {}) {
  if (ready && socket.readyState === WebSocket.OPEN)
    socket.send(JSON.stringify({type, ...data}));
}
function connect() {
  socket = new WebSocket("ws://" + location.host + "/ws?live=1");
  socket.onclose = () => {
    ready = false;
    el("review").close();
    el("run").disabled = el("listen").disabled = el("stop").disabled = true;
    el("link").textContent = "Offline";
    show("Start Tycho with Ctrl + Space. Reconnecting…");
    setTimeout(connect, 2500);
  };
  socket.onmessage = event => {
    const msg = JSON.parse(event.data);
    if (msg.type === "state") {
      if (!ready) {
        ready = true;
        el("run").disabled = el("stop").disabled = false;
        el("link").textContent = msg.dry_run ? "Preview" : msg.hands_free ? "Hands-free" : "Connected";
        show(msg.task ? "Working on " + msg.task.goal : "Ready");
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
    if (msg.type === "reply" || msg.type === "error") show(msg.text, msg.status || msg.type);
    if (msg.type === "listening" && msg.active) show("Listening…");
    if (msg.type === "transcript") show(msg.text);
  };
}
el("command").onsubmit = event => {
  event.preventDefault();
  const text = el("goal").value.trim();
  if (!ready || !text) return;
  send("command", {text});
  el("goal").value = "";
  show("Working…");
};
el("listen").onclick = () => send("listen_once");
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
