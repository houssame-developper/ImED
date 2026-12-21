/* Upload page: pick or drop one image, preview it, POST /images/upload. */

import { api, requireAuth } from "./api.js";
import { mountNav, toast, formatBytes } from "./ui.js";

requireAuth();
mountNav("upload.html");

const MAX_BYTES = 10 * 1024 * 1024; // settings.upload_max_bytes

const form = document.getElementById("form");
const drop = document.getElementById("drop");
const input = document.getElementById("file");
const errorBox = document.getElementById("error");
const submit = document.getElementById("submit");
const picker = document.getElementById("pick");
const chosen = document.getElementById("chosen");
const chosenName = document.getElementById("chosen-name");
const chosenSize = document.getElementById("chosen-size");
const preview = document.getElementById("preview");
const clear = document.getElementById("clear");

let file = null;
let previewUrl = null;

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
}

function clearError() {
  errorBox.textContent = "";
  errorBox.hidden = true;
}

function resetPreview() {
  file = null;
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = null;
  preview.removeAttribute("src");
  preview.hidden = true;
  chosen.hidden = true;
  drop.classList.remove("border-sky-500/60", "bg-sky-500/5");
  submit.disabled = true;
}

function selectFile(candidate) {
  clearError();
  resetPreview();

  if (!candidate) return;

  if (!candidate.type.startsWith("image/")) {
    showError("That file is not an image.");
    return;
  }
  if (candidate.size > MAX_BYTES) {
    showError(`Image is too large (${formatBytes(candidate.size)}). Maximum is ${formatBytes(MAX_BYTES)}.`);
    return;
  }

  file = candidate;
  previewUrl = URL.createObjectURL(candidate);
  preview.src = previewUrl;
  preview.hidden = false;
  chosenName.textContent = candidate.name;
  chosenSize.textContent = `${formatBytes(candidate.size)} · ${candidate.type}`;
  chosen.hidden = false;
  drop.classList.add("border-sky-500/60", "bg-sky-500/5");
  submit.disabled = false;
}

/* --- input wiring ------------------------------------------------------ */

picker.addEventListener("click", () => input.click());

input.addEventListener("change", () => selectFile(input.files[0] || null));

clear.addEventListener("click", () => {
  file = null;
  input.value = "";
  resetPreview();
});

for (const name of ["dragenter", "dragover"]) {
  drop.addEventListener(name, (event) => {
    event.preventDefault();
    drop.classList.add("border-sky-500/60", "bg-sky-500/5");
  });
}

for (const name of ["dragleave", "dragend"]) {
  drop.addEventListener(name, () => {
    if (!file) drop.classList.remove("border-sky-500/60", "bg-sky-500/5");
  });
}

drop.addEventListener("drop", (event) => {
  event.preventDefault();
  const dropped = event.dataTransfer?.files?.[0];
  if (dropped) {
    // Keep the hidden input in sync so a second submit sends the right file.
    const transfer = new DataTransfer();
    transfer.items.add(dropped);
    input.files = transfer.files;
    selectFile(dropped);
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();

  if (!file) return showError("Choose an image first.");

  const body = new FormData();
  body.append("file", file);

  submit.disabled = true;
  submit.textContent = "Uploading…";
  submit.classList.add("opacity-60", "cursor-wait");

  try {
    const image = await api("/images/upload", { method: "POST", body, form: true });
    toast(`Uploaded ${image.filename}.`, "success");
    location.replace(`image.html?id=${encodeURIComponent(image.id)}`);
  } catch (error) {
    showError(error.message);
    submit.disabled = false;
    submit.textContent = "Upload image";
    submit.classList.remove("opacity-60", "cursor-wait");
  }
});

resetPreview();
