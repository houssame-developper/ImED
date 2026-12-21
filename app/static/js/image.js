/* Image detail page: preview, download, encrypt, transform, share, delete. */

import { api, currentUserId, requireAuth } from "./api.js";
import {
  mountNav,
  toast,
  run,
  formatBytes,
  formatDate,
  timeLeft,
  imageBlob,
  downloadBlob,
  filenameFor,
  escapeHtml,
  copyText,
} from "./ui.js";

requireAuth();
mountNav("images.html");

const params = new URLSearchParams(location.search);
const imageId = params.get("id");

const loading = document.getElementById("loading");
const content = document.getElementById("content");
const notFound = document.getElementById("not-found");
const title = document.getElementById("title");
const badges = document.getElementById("badges");
const preview = document.getElementById("preview-img");
const previewHost = document.getElementById("preview-host");
const previewNote = document.getElementById("preview-note");
const ownerPanel = document.getElementById("owner-panel");

const fields = {
  size: document.getElementById("meta-size"),
  dimensions: document.getElementById("meta-dimensions"),
  type: document.getElementById("meta-type"),
  status: document.getElementById("meta-status"),
  encryption: document.getElementById("meta-encryption"),
  owner: document.getElementById("meta-owner"),
  created: document.getElementById("meta-created"),
  expires: document.getElementById("meta-expires"),
  id: document.getElementById("meta-id"),
};

const downloadButton = document.getElementById("download");
const downloadEncryptedButton = document.getElementById("download-encrypted");
const encryptButton = document.getElementById("encrypt");
const deleteButton = document.getElementById("delete");

const transformForm = document.getElementById("transform-form");
const transformType = document.getElementById("transform-type");
const transformFields = document.getElementById("transform-fields");
const transformSubmit = document.getElementById("transform-submit");
const transformResult = document.getElementById("transform-result");

const shareForm = document.getElementById("share-form");
const shareUser = document.getElementById("share-user");
const shareHours = document.getElementById("share-hours");
const shareSubmit = document.getElementById("share-submit");
const shareResult = document.getElementById("share-result");

const shareCodeForm = document.getElementById("share-code-form");
const shareCodeExpiry = document.getElementById("share-code-expiry");
const shareCodeCustomWrap = document.getElementById("share-code-custom-wrap");
const shareCodeCustom = document.getElementById("share-code-custom");
const shareCodeSubmit = document.getElementById("share-code-submit");
const shareCodeResult = document.getElementById("share-code-result");
const shareCodeValue = document.getElementById("share-code-value");
const shareCodeExpires = document.getElementById("share-code-expires");
const shareCodeCopy = document.getElementById("share-code-copy");
const sharesList = document.getElementById("shares-list");
const sharesEmpty = document.getElementById("shares-empty");

if (!imageId) {
  location.replace("images.html");
  throw new Error("missing image id");
}

const me = currentUserId();
let image = null;
let previewUrl = null;

// Small inline lock so the encrypted state is visible at a glance.
const LOCK_ICON = `<svg viewBox="0 0 24 24" fill="none" class="h-3 w-3" aria-hidden="true">
  <path d="M7 10V8a5 5 0 0 1 10 0v2" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" />
  <rect x="4.5" y="10" width="15" height="10.5" rx="2" stroke="currentColor" stroke-width="1.7" />
</svg>`;

/* --- load -------------------------------------------------------------- */

async function load() {
  try {
    image = await api(`/images/${encodeURIComponent(imageId)}`);
  } catch (error) {
    loading.hidden = true;
    notFound.hidden = false;
    document.getElementById("not-found-text").textContent = error.message;
    return;
  }
  render();
  loading.hidden = true;
  content.hidden = false;
  loadShares();
  loadPreview();
}

function render() {
  title.textContent = image.filename;
  document.title = `${image.filename} · ImED`;

  const mine = image.owner_id === me;
  badges.innerHTML = `
    <span class="rounded-full border px-2.5 py-1 text-xs font-medium ${
      mine
        ? "border-sky-500/40 bg-sky-500/10 text-sky-300"
        : "border-violet-500/40 bg-violet-500/10 text-violet-300"
    }">${mine ? "you own this image" : "shared with you"}</span>
    <span class="inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-medium ${
      image.encrypted
        ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
        : "border-slate-700 bg-slate-800/60 text-slate-300"
    }">${image.encrypted ? `${LOCK_ICON} encrypted · AES-256-GCM` : "not encrypted"}</span>
    <span class="rounded-full border border-slate-700 bg-slate-800/60 px-2.5 py-1 text-xs font-medium text-slate-300">${escapeHtml(image.status)}</span>`;

  fields.size.textContent = formatBytes(image.size_bytes);
  fields.dimensions.textContent =
    image.width && image.height ? `${image.width} × ${image.height}` : "unknown";
  fields.type.textContent = image.content_type;
  fields.status.textContent = image.status;
  fields.encryption.textContent = image.encrypted
    ? "AES-256-GCM (encrypted at rest)"
    : "not encrypted";
  fields.owner.textContent = mine ? "you" : image.owner_id;
  fields.created.textContent = formatDate(image.created_at);
  fields.expires.textContent = `${formatDate(image.expires_at)} (${timeLeft(image.expires_at)})`;
  fields.id.textContent = image.id;

  ownerPanel.hidden = !mine;
  encryptButton.hidden = !mine || image.encrypted;
  downloadEncryptedButton.hidden = !image.encrypted;
  downloadButton.textContent = image.encrypted ? "Download decrypted" : "Download";
  previewNote.textContent = image.encrypted
    ? "Viewing a decrypted copy — the stored bytes stay encrypted."
    : "Served directly from storage.";

  transformType.dispatchEvent(new Event("change"));
}

async function loadPreview() {
  previewHost.classList.add("opacity-50");
  try {
    const blob = await imageBlob(image);
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = URL.createObjectURL(blob);
    preview.src = previewUrl;
    // Wait for decoding so naturalWidth/Height describe the new bytes.
    await preview.decode();
    preview.hidden = false;
    document.getElementById("preview-empty").hidden = true;
  } catch (error) {
    document.getElementById("preview-empty").textContent = error.message;
    document.getElementById("preview-empty").hidden = false;
  } finally {
    previewHost.classList.remove("opacity-50");
  }
}

/* --- actions ----------------------------------------------------------- */

downloadButton.addEventListener("click", () =>
  run(async () => {
    downloadButton.disabled = true;
    try {
      downloadBlob(await imageBlob(image), filenameFor(image));
      toast("Download started.", "success");
    } finally {
      downloadButton.disabled = false;
    }
  })
);

downloadEncryptedButton.addEventListener("click", () =>
  run(async () => {
    downloadEncryptedButton.disabled = true;
    try {
      const response = await api(`/images/${encodeURIComponent(image.id)}/encrypted`);
      const blob = await response.blob();
      downloadBlob(blob, `${image.filename}.enc`);
      toast("Encrypted file downloaded. Share it with another ImED user to open it.", "success");
    } finally {
      downloadEncryptedButton.disabled = false;
    }
  })
);

encryptButton.addEventListener("click", () =>
  run(async () => {
    if (
      !confirm(
        "Encrypt the stored bytes with AES-256-GCM?\n\n" +
          "The preview and downloads are decrypted automatically for you."
      )
    ) {
      return;
    }
    encryptButton.disabled = true;
    try {
      image = await api(`/images/${encodeURIComponent(image.id)}/encrypt`, { method: "POST" });
      toast("Encrypted at rest (AES-256-GCM). Preview and download are decrypted for you.", "success");
      render();
      await loadPreview();
    } finally {
      encryptButton.disabled = false;
    }
  })
);

deleteButton.addEventListener("click", () =>
  run(async () => {
    if (!confirm(`Delete "${image.filename}" permanently?`)) return;
    deleteButton.disabled = true;
    try {
      await api(`/images/${encodeURIComponent(image.id)}`, { method: "DELETE" });
      toast("Image deleted.", "success");
      location.replace("images.html");
    } finally {
      deleteButton.disabled = false;
    }
  })
);

/* --- transform --------------------------------------------------------- */

/* --- transform fields -------------------------------------------------- */

// These names must match the filters supported by _apply_filter() on the backend.
const FILTERS = [
  ["BLUR", "Blur"],
  ["EMBOSS", "Emboss"],
  ["SMOOTH", "Smooth"],
  ["GAUSSIAN_BLUR", "Gaussian blur"],
  ["GRAYSCALE", "Grayscale (black & white)"],
];

const FIELD_SPECS = {
  resize: [
    { name: "width", label: "Width (px)", type: "number", min: 1, value: 400 },
    { name: "height", label: "Height (px)", type: "number", min: 1, value: 300 },
  ],
  crop: [
    { name: "width", label: "Width (px)", type: "number", min: 1, value: 200 },
    { name: "height", label: "Height (px)", type: "number", min: 1, value: 200 },
    { name: "x", label: "Left offset (optional, centred when empty)", type: "number", min: 0, optional: true },
    { name: "y", label: "Top offset (optional, centred when empty)", type: "number", min: 0, optional: true },
  ],
  rotate: [
    { name: "angle", label: "Angle (degrees, counter-clockwise)", type: "number", value: 90 },
  ],
  filter: [
    { name: "name", label: "Filter", type: "select", options: FILTERS, value: "GRAYSCALE" },
    { name: "radius", label: "Blur radius (Gaussian blur only)", type: "number", min: 0, step: 0.1, value: 2 },
  ],
  thumbnail: [
    { name: "size", label: "Longest side (px)", type: "number", min: 1, value: 160 },
  ],
};

const INPUT_CLASS =
  "w-full rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 focus:border-sky-500 focus:outline-none focus:ring-1 focus:ring-sky-500";

function fieldRow(field) {
  const id = `tf-${field.name}`;
  let control;
  if (field.type === "select") {
    const options = field.options
      .map(
        ([value, label]) =>
          `<option value="${value}"${value === field.value ? " selected" : ""}>${label}</option>`
      )
      .join("");
    control = `<select id="${id}" data-field="${field.name}" class="${INPUT_CLASS}">${options}</select>`;
  } else {
    const attrs = [
      field.min != null ? `min="${field.min}"` : "",
      field.step != null ? `step="${field.step}"` : "",
    ]
      .filter(Boolean)
      .join(" ");
    control = `<input id="${id}" data-field="${field.name}" type="number" ${attrs} value="${field.value ?? ""}" class="${INPUT_CLASS}" />`;
  }

  return `<div class="space-y-1.5" data-row="${field.name}">
    <label for="${id}" class="block text-sm font-medium text-slate-300">${field.label}</label>
    ${control}
  </div>`;
}

/** Draw the inputs that belong to the selected transform type. */
function renderTransformFields() {
  const spec = FIELD_SPECS[transformType.value] || [];
  transformFields.innerHTML = spec.map(fieldRow).join("");

  if (transformType.value !== "filter") return;
  // Radius only affects Gaussian blur, so hide it for the other filters.
  const select = transformFields.querySelector('[data-field="name"]');
  const radiusRow = transformFields.querySelector('[data-row="radius"]');
  const syncRadius = () => {
    radiusRow.hidden = select.value !== "GAUSSIAN_BLUR";
  };
  select.addEventListener("change", syncRadius);
  syncRadius();
}

/** Read the inputs into the `parameters` object the API expects. */
function readTransformParameters() {
  const spec = FIELD_SPECS[transformType.value] || [];
  const parameters = {};

  for (const field of spec) {
    const input = transformFields.querySelector(`[data-field="${field.name}"]`);
    const raw = input.value.trim();

    if (raw === "") {
      if (field.optional) continue;
      throw new Error(`${field.label} is required.`);
    }

    const value = field.type === "number" ? Number(raw) : raw;
    if (field.type === "number" && !Number.isFinite(value)) {
      throw new Error(`${field.label} must be a number.`);
    }
    if (field.type === "number" && field.min != null && value < field.min) {
      throw new Error(`${field.label} must be at least ${field.min}.`);
    }
    parameters[field.name] = value;
  }

  // Sending a radius with BLUR/EMBOSS/SMOOTH/GRAYSCALE would be misleading.
  if (transformType.value === "filter" && parameters.name !== "GAUSSIAN_BLUR") {
    delete parameters.radius;
  }
  return parameters;
}

transformType.addEventListener("change", renderTransformFields);

// Worker-side statuses that mean the job is over, one way or the other.
const TRANSFORM_DONE = new Set(["processed", "failed"]);

function showTransformStatus(text, tone = "info") {
  const tones = {
    info: "rounded-lg border border-sky-500/40 bg-sky-950/40 px-3 py-2 text-sm text-sky-200",
    success:
      "rounded-lg border border-emerald-500/40 bg-emerald-950/50 px-3 py-2 text-sm text-emerald-200",
    error:
      "rounded-lg border border-rose-500/40 bg-rose-950/50 px-3 py-2 text-sm text-rose-200",
  };
  transformResult.className = tones[tone] || tones.info;
  transformResult.textContent = text;
  transformResult.hidden = false;
}

/**
 * The API only queues the job, so poll the image until the Celery worker
 * writes a terminal status. Returns the fresh image, or null on timeout.
 */
async function waitForTransform(id, timeoutMs = 60000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 700));
    const latest = await api(`/images/${encodeURIComponent(id)}`);
    if (TRANSFORM_DONE.has(latest.status)) return latest;
    showTransformStatus(`Worker status: ${latest.status}…`, "info");
  }
  return null;
}

transformForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  transformResult.hidden = true;

  let parameters;
  try {
    parameters = readTransformParameters();
  } catch (error) {
    showTransformStatus(error.message, "error");
    return;
  }

  // Capture the size before the job, so the result can say if it changed.
  const type = transformType.value;
  const before = { width: preview.naturalWidth, height: preview.naturalHeight };

  transformSubmit.disabled = true;
  transformSubmit.textContent = "Queueing…";
  try {
    const result = await api(`/images/${encodeURIComponent(image.id)}/transform`, {
      method: "POST",
      body: { transformation_type: type, parameters },
    });
    showTransformStatus(
      `Queued — status: ${result.status} (${result.progress}%). Waiting for the worker…`,
      "info"
    );

    const latest = await waitForTransform(image.id);
    if (!latest) {
      showTransformStatus(
        "Still processing — reload this page in a moment to see the result.",
        "info"
      );
      return;
    }

    image = latest;
    render();
    if (latest.status === "processed") {
      // Reload the bytes too: the file id is the same but the content changed.
      await loadPreview();
      const after = { width: preview.naturalWidth, height: preview.naturalHeight };
      if (type === "filter") {
        showTransformStatus(`Done — ${parameters.name} applied.`, "success");
      } else if (
        before.width &&
        after.width === before.width &&
        after.height === before.height
      ) {
        // A resize inside a box the image already fits is a legitimate no-op.
        const hint = type === "resize" || type === "thumbnail"
          ? " The image already fits these values."
          : "";
        showTransformStatus(
          `Done — size unchanged (${after.width} × ${after.height}).${hint}`,
          "success"
        );
      } else {
        showTransformStatus(`Done — now ${after.width} × ${after.height}.`, "success");
      }
    } else {
      showTransformStatus(
        `Transform failed${latest.error ? `: ${latest.error}` : "."}`,
        "error"
      );
    }
  } catch (error) {
    showTransformStatus(error.message, "error");
  } finally {
    transformSubmit.disabled = false;
    transformSubmit.textContent = "Apply transformation";
  }
});

/* --- sharing ----------------------------------------------------------- */

shareCodeExpiry.addEventListener("change", () => {
  shareCodeCustomWrap.hidden = shareCodeExpiry.value !== "custom";
});

function shareCodeHours() {
  const raw =
    shareCodeExpiry.value === "custom" ? shareCodeCustom.value : shareCodeExpiry.value;
  return Number(raw);
}

shareCodeForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const hours = shareCodeHours();
  if (!Number.isFinite(hours) || hours < 1) {
    toast("Choose how long the code should stay valid.", "error");
    return;
  }

  shareCodeSubmit.disabled = true;
  shareCodeSubmit.textContent = "Creating…";
  try {
    const result = await api(`/images/${encodeURIComponent(image.id)}/share-code`, {
      method: "POST",
      body: { expires_in_hours: hours },
    });
    shareCodeValue.textContent = result.code;
    shareCodeExpires.textContent = `Expires ${formatDate(result.expires_at)}. Send it to the person who should get access.`;
    shareCodeResult.hidden = false;
    toast("Share code created.", "success");
  } catch (error) {
    toast(error.message, "error");
  } finally {
    shareCodeSubmit.disabled = false;
    shareCodeSubmit.textContent = "Create code";
  }
});

shareCodeCopy.addEventListener("click", async () => {
  const copied = await copyText(shareCodeValue.textContent || "");
  toast(
    copied ? "Share code copied." : "Could not copy the code.",
    copied ? "success" : "error"
  );
});

/** Render the owner's "people with access" list. */
async function loadShares() {
  if (!image || image.owner_id !== me) return;
  try {
    const shares = await api(`/images/${encodeURIComponent(image.id)}/shares`);
    sharesEmpty.hidden = shares.length > 0;
    sharesList.innerHTML = shares.map(shareRow).join("");
  } catch (error) {
    sharesList.innerHTML = "";
    sharesEmpty.hidden = false;
    sharesEmpty.textContent = error.message;
  }
}

function shareRow(share) {
  const label = share.email || share.user_id;
  const expiry = share.active
    ? share.expires_at
      ? `Expires ${formatDate(share.expires_at)}`
      : "No expiry"
    : "Expired";

  return `<li class="rounded-lg border border-slate-800 bg-slate-950/50 p-2.5">
    <div class="flex items-start justify-between gap-2">
      <div class="min-w-0">
        <p class="truncate text-sm text-slate-200" title="${escapeHtml(label)}">${escapeHtml(label)}</p>
        <p class="break-all font-mono text-[10px] text-slate-500">${escapeHtml(share.user_id)}</p>
        <p class="mt-1 text-[11px] ${share.active ? "text-slate-500" : "text-rose-300"}">${escapeHtml(expiry)}</p>
      </div>
      <button type="button" data-revoke="${escapeHtml(share.user_id)}"
              class="shrink-0 rounded-lg border border-rose-500/40 px-2.5 py-1 text-xs text-rose-300 transition hover:bg-rose-950/40 disabled:opacity-60">
        Revoke
      </button>
    </div>
  </li>`;
}

sharesList.addEventListener("click", (event) => {
  const button = event.target.closest("[data-revoke]");
  if (!button) return;
  run(async () => {
    button.disabled = true;
    try {
      await api(
        `/images/${encodeURIComponent(image.id)}/share/${encodeURIComponent(button.dataset.revoke)}`,
        { method: "DELETE" }
      );
      toast("Access revoked.", "success");
      await loadShares();
    } finally {
      if (button.isConnected) button.disabled = false;
    }
  });
});

shareForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  shareResult.hidden = true;

  const userId = shareUser.value.trim();
  if (!userId) {
    toast("Enter the user id to share with.", "error");
    return;
  }

  const body = { user_id: userId };
  if (shareHours.value) body.expires_in_hours = Number(shareHours.value);

  shareSubmit.disabled = true;
  shareSubmit.textContent = "Sharing…";
  try {
    const share = await api(`/images/${encodeURIComponent(image.id)}/share`, {
      method: "POST",
      body,
    });
    shareResult.className =
      "rounded-lg border border-emerald-500/40 bg-emerald-950/50 px-3 py-2 text-sm text-emerald-200";
    shareResult.textContent = `Shared with ${share.user_id} until ${formatDate(share.expires_at)}.`;
    shareResult.hidden = false;
    shareUser.value = "";
    shareHours.value = "";
    toast("Access granted.", "success");
  } catch (error) {
    shareResult.className =
      "rounded-lg border border-rose-500/40 bg-rose-950/50 px-3 py-2 text-sm text-rose-200";
    shareResult.textContent = error.message;
    shareResult.hidden = false;
  } finally {
    shareSubmit.disabled = false;
    shareSubmit.textContent = "Share";
  }
});

window.addEventListener("beforeunload", () => {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
});

transformType.dispatchEvent(new Event("change"));
load();
