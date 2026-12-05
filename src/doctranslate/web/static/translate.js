// The translate form: choose or drop a file, keep the language choices valid for it, send it, go to the job page.
(() => {
  const form = document.getElementById("translate-form");
  if (!form) return;
  const drop = form.querySelector("[data-drop]");
  const input = form.querySelector("#f-file");
  const title = form.querySelector("[data-drop-title]");
  const meta = form.querySelector("[data-drop-meta]");
  const fileErr = form.querySelector("#f-file-err");
  const source = form.querySelector("#f-source");
  const target = form.querySelector("#f-target");
  const targetErr = form.querySelector("#f-target-err");
  const rtlNote = form.querySelector("[data-rtl-note]");
  const profile = form.querySelector("#f-profile");
  const profileNote = form.querySelector("[data-profile-note]");
  const status = form.querySelector("[data-status]");
  const button = form.querySelector("button[type=submit]");
  const notes = JSON.parse(document.getElementById("profile-notes").textContent);
  const original = { title: title.textContent, meta: meta.textContent };

  const isPdf = () => !!input.files[0] && /\.pdf$/i.test(input.files[0].name);
  const size = (n) => n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;

  function showError(el, field, text) {
    el.textContent = text || el.textContent;
    el.hidden = !text;
    if (field) field.setAttribute("aria-invalid", text ? "true" : "false");
  }

  function refresh() {
    const file = input.files[0];
    drop.classList.toggle("is-chosen", !!file);
    title.textContent = file ? file.name : original.title;
    meta.textContent = file ? `${size(file.size)} · drop another file to replace it` : original.meta;
    const pdf = isPdf();
    for (const opt of target.options) opt.disabled = pdf && opt.dataset.rtl === "1";
    rtlNote.hidden = !pdf;
    if (target.selectedOptions[0] && target.selectedOptions[0].disabled) {
      const first = [...target.options].find((o) => !o.disabled && o.value !== source.value);
      if (first) target.value = first.value;
    }
    if (file) showError(fileErr, null, "");
  }

  input.addEventListener("change", refresh);
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("is-over"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("is-over")));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    if (e.dataTransfer && e.dataTransfer.files.length) { input.files = e.dataTransfer.files; refresh(); }
  });
  profile.addEventListener("change", () => { profileNote.textContent = notes[profile.value] || ""; });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    showError(fileErr, null, "");
    showError(targetErr, target, "");
    const file = input.files[0];
    if (!file || !/\.(docx|pdf)$/i.test(file.name)) {
      showError(fileErr, null, "Choose a .docx or .pdf file.");
      input.focus();
      status.textContent = "1 thing to fix above.";
      return;
    }
    if (source.value === target.value) {
      showError(targetErr, target, "Choose a target language different from the source.");
      target.focus();
      status.textContent = "1 thing to fix above.";
      return;
    }
    button.disabled = true;
    const slow = setTimeout(() => { status.textContent = "Uploading"; }, 300);
    try {
      const r = await fetch(form.action, { method: "POST", body: new FormData(form) });
      const data = await r.json().catch(() => ({}));
      if (r.ok && data.id) { window.location.assign(`/jobs/${data.id}`); return; }
      status.textContent = data.error || `The upload failed (${r.status}).`;
    } catch {
      status.textContent = "The upload did not reach the server. Check that DocTranslate is still running.";
    } finally {
      clearTimeout(slow);
      button.disabled = false;
    }
  });

  refresh();
})();
