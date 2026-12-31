// Both surfaces use the same job IDs. Render untrusted text as text only.
export function renderJobs(jobs, send) {
  const panel = document.getElementById("jobs");
  const list = panel.querySelector("ol");
  const active = jobs.filter(job => job.ended == null);
  panel.hidden = !jobs.length;
  panel.querySelector("summary").textContent = active.length
    ? `Jobs · ${active.length} pending` : "Recent jobs";
  const focused = document.activeElement?.dataset.job;
  const rows = jobs.map(job => {
    const row = document.createElement("li");
    const info = document.createElement("span");
    const title = job.goal || ({status:"System status", process:"Process", vision:"Vision"})[job.agent] || "Desktop";
    const when = job.ended ?? job.due ?? job.started ?? job.created;
    const time = new Date(when * 1000).toLocaleString([], {dateStyle:"short", timeStyle:"medium"});
    const status = job.status === "review_required" ? "Interrupted · check before retrying" : job.status;
    info.textContent = [title, job.progress].filter(Boolean).join(" · ");
    const meta = document.createElement("small");
    meta.textContent = `${status} · ${time} · ${job.id}`;
    info.append(meta);
    row.append(info);
    if (job.ended == null && job.status !== "stopping") {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Cancel";
      button.dataset.job = job.id;
      button.setAttribute("aria-label", "Cancel " + title);
      button.onclick = () => send("cancel_job", {id:job.id});
      row.append(button);
    }
    return row;
  });
  list.replaceChildren(...rows);
  if (focused) {
    const replacement = [...list.querySelectorAll("button")].find(b => b.dataset.job === focused);
    (replacement || panel.querySelector("summary")).focus({preventScroll:true});
  }
}
