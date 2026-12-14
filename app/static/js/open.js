/* Open page: upload a .enc file, decrypt it server-side and preview the image. */

import { api, requireAuth } from "./api.js";
import { mountNav, toast, formatBytes, downloadBlob } from "./ui.js";

requireAuth();
mountNav("open.html");

const form = document.getElementById("form");
const input = document.getElementById("file");
const errorBox = document.getElementById("error");
const submit = document.getElementById("submit");
const result = document.getElementById("result");
const preview = document.getElementById("preview");
const meta = document.getElementById("meta");
const downloadButton = document.getElementById("download");

// The decrypted response tells us the real type; use it for the file extension.
const EXT_BY_TYPE = {
  "image/png": "png",
  "image/jpeg": "jpg",
  "image/webp": "webp",
  "image/gif": "gif",
};

let blob = null;
let objectUrl = null;
let filename = "decrypted.png";

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
}

function clearError() {
  errorBox.textContent = "";
  errorBox.hidden = true;
}

input.addEventListener("change", clearError);

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();

  const file = input.files[0];
  if (!file) {
    showError("Choose an .enc file first.");
    return;
  }

  const body = new FormData();
  body.append("file", file);

  submit.disabled = true;
  submit.textContent = "Decrypting…";
  try {
    const response = await api("/images/open-encrypted", {
      method: "POST",
      body,
      form: true,
    });
    const type = (response.headers.get("content-type") || "application/octet-stream").split(";")[0];
    const data = await response.blob();

    if (objectUrl) URL.revokeObjectURL(objectUrl);
    blob = data;
    objectUrl = URL.createObjectURL(blob);
    preview.src = objectUrl;
    preview.hidden = false;
    // Wait for decoding so the reported dimensions are the real ones.
    await preview.decode().catch(() => {});

    const base = file.name.replace(/\.enc$/i, "") || "decrypted";
    filename = `${base}.${EXT_BY_TYPE[type] || "bin"}`;
    meta.textContent = `${preview.naturalWidth} × ${preview.naturalHeight} · ${formatBytes(blob.size)} · ${type}`;
    result.hidden = false;
    toast("Encrypted file opened.", "success");
  } catch (error) {
    showError(error.message);
  } finally {
    submit.disabled = false;
    submit.textContent = "Decrypt & open";
  }
});

downloadButton.addEventListener("click", () => {
  if (!blob) return;
  downloadBlob(blob, filename);
  toast("Image downloaded.", "success");
});

window.addEventListener("beforeunload", () => {
  if (objectUrl) URL.revokeObjectURL(objectUrl);
});
