// The job page: follow the translation, then show the result, the checks and the delete button.
(() => {
  const root = document.querySelector("[data-job]");
  if (!root) return;
  const id = root.dataset.job;
  const unit = root.dataset.unit;
  const $ = (sel) => root.querySelector(sel);
  const states = root.querySelectorAll("[data-state]");
  const phaseEl = $("[data-phase]"), bar = $("[data-bar]"), countEl = $("[data-count]");
  const qaEl = $("[data-qa]"), expiresEl = $("[data-expires]"), errorEl = $("[data-error]");
  const img = $("[data-preview]"), wait = $("[data-preview-wait]"), note = $("[data-preview-note]");
  const PHASES = {
    "": "Waiting for its turn",
    reading: "Reading the document",
    translating: "Translating",
    writing: "Rebuilding the layout",
    checking: "Checking the result",
  };
  const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

  function show(name) { states.forEach((s) => { s.hidden = s.dataset.state !== name; }); }

  function setBar(pct, indeterminate) {
    bar.classList.toggle("is-indeterminate", indeterminate);
    bar.firstElementChild.style.width = indeterminate ? "" : `${pct}%`;
    bar.setAttribute("aria-valuenow", indeterminate ? "0" : String(Math.round(pct)));
  }

  function qaRows(qa) {
    const rows = [["Translated", plural(qa.translated, unit)]];
    if (qa.skipped) rows.push(["Kept as they are", `${plural(qa.skipped, unit)} with no words to translate (numbers, symbols)`]);
    if (qa.failed) rows.push(["Not translated", `${plural(qa.failed, unit)} kept in the original language`]);
    const fitted = Object.values(qa.overflow || {}).reduce((a, b) => a + b, 0);
    if (fitted) rows.push(["Fitted", `${plural(fitted, unit)} set a little smaller or given more room to fit`]);
    if (qa.needs_review) rows.push(["Worth a look", `${plural(qa.needs_review, unit)} set much smaller than the original`]);
    for (const w of qa.warnings || []) rows.push(["Note", w]);
    qaEl.replaceChildren(...rows.map(([k, v]) => {
      const li = document.createElement("li");
      const a = document.createElement("span"); a.className = "rows__name"; a.textContent = k;
      const b = document.createElement("span"); b.className = "rows__value"; b.textContent = v;
      li.append(a, b); return li;
    }));
  }

  function render(job) {
    if (job.status === "done") {
      show("done");
      if (job.qa) qaRows(job.qa);
      if (job.expires_at) {
        const at = new Date(job.expires_at * 1000);
        expiresEl.textContent = `The files are deleted on ${at.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })} at ${at.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}.`;
      }
      if (job.ext === ".pdf") {
        img.src = `/api/jobs/${id}/preview.png`;
        img.onload = () => { img.hidden = false; wait.hidden = true; };
      }
      return true;
    }
    if (job.status === "failed") {
      show("failed");
      errorEl.textContent = job.error || "Something went wrong while translating this file.";
      if (job.ext === ".pdf") note.textContent = "No preview: the translation did not finish.";
      return true;
    }
    show("working");
    const label = PHASES[job.phase] || PHASES[""];
    if (job.phase === "translating" && job.total) {
      phaseEl.textContent = `${label} — ${unit} ${job.done.toLocaleString()} of ${job.total.toLocaleString()}`;
      setBar(10 + 80 * (job.done / job.total), false);
      countEl.textContent = "";
    } else {
      phaseEl.textContent = label;
      const at = { reading: 5, writing: 92, checking: 97 }[job.phase];
      if (at) setBar(at, false); else setBar(0, true);
      countEl.textContent = job.status === "queued" ? "Another file is being translated first." : "";
    }
    return false;
  }

  async function poll() {
    try {
      const r = await fetch(`/api/jobs/${id}`, { cache: "no-store" });
      if (r.status === 404) { window.location.reload(); return; }
      if (render(await r.json())) return;
    } catch {
      phaseEl.textContent = "Waiting for the server";
    }
    setTimeout(poll, 1000);
  }

  $("[data-delete]").addEventListener("click", async (e) => {
    e.currentTarget.disabled = true;
    const r = await fetch(`/api/jobs/${id}`, { method: "DELETE" });
    if (r.status === 204 || r.status === 404) { window.location.assign("/translate"); return; }
    e.currentTarget.disabled = false;
  });

  const first = JSON.parse(document.getElementById("job-data").textContent);
  if (!render(first)) setTimeout(poll, 600);
})();
