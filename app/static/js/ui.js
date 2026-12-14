/* Shared page chrome: navigation, toasts and small formatting helpers. */

import { api, currentUserId, logout } from "./api.js";

/* --- navigation -------------------------------------------------------- */

const LINKS = [
  { href: "images.html", label: "Gallery" },
  { href: "upload.html", label: "Upload" },
  { href: "open.html", label: "Open encrypted" },
  { href: "profile.html", label: "Profile" },
];

/**
 * Render the top bar into #nav (present on every page except login/register).
 * `active` is the href of the current page, used to highlight its link.
 */
export function mountNav(active) {
  const host = document.getElementById("nav");
  if (!host) return;

  const id = currentUserId();
  const user = id ? id.slice(-6) : "…";

  host.innerHTML = `
    <header class="sticky top-0 z-30 border-b border-slate-800/80 bg-slate-950/80 backdrop-blur">
      <div class="mx-auto flex max-w-5xl flex-wrap items-center gap-3 px-4 py-3">
        <a href="images.html" class="flex items-center gap-2 font-semibold tracking-tight text-slate-100">
          <span class="grid h-8 w-8 place-items-center rounded-lg bg-sky-500/15 text-sky-400 ring-1 ring-sky-500/30">
            <svg viewBox="0 0 24 24" fill="none" class="h-4 w-4" aria-hidden="true">
              <path d="M4 16.5 8.5 10l3.5 4.5L15 11l5 7.5H4Z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>
              <circle cx="8" cy="6.5" r="1.8" stroke="currentColor" stroke-width="1.6"/>
            </svg>
          </span>
          <span>ImED</span>
        </a>

        <nav class="ml-2 flex items-center gap-1 text-sm">
          ${LINKS.map(
            (link) => `
              <a href="${link.href}"
                 class="rounded-lg px-3 py-1.5 transition ${
                   link.href === active
                     ? "bg-slate-800 text-slate-100"
                     : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                 }">${link.label}</a>`
          ).join("")}
        </nav>

        <div class="ml-auto flex items-center gap-2">
          <span class="hidden items-center gap-2 rounded-full border border-slate-800 bg-slate-900/70 py-1 pl-2 pr-3 text-xs text-slate-400 sm:flex"
                title="User id: ${escapeHtml(id || "unknown")}">
            <span class="grid h-5 w-5 place-items-center rounded-full bg-slate-800 text-[10px] font-semibold uppercase text-slate-300">
              ${escapeHtml(user.slice(0, 2))}
            </span>
            <span class="font-mono">…${escapeHtml(user)}</span>
          </span>
          <button id="logout" type="button"
                  class="rounded-lg border border-slate-800 px-3 py-1.5 text-sm text-slate-300 transition hover:border-slate-700 hover:bg-slate-800/60">
            Sign out
          </button>
        </div>
      </div>
    </header>`;

  host.querySelector("#logout").addEventListener("click", () => {
    toast("Signed out.");
    logout();
  });
}

/* --- toasts ------------------------------------------------------------ */

const TOAST_STYLES = {
  info: "border-slate-700 bg-slate-900 text-slate-100",
  success: "border-emerald-500/40 bg-emerald-950 text-emerald-200",
  error: "border-rose-500/40 bg-rose-950 text-rose-200",
};

let toastTimer = null;

/** Small notification in the bottom-right corner. */
export function toast(message, kind = "info") {
  let el = document.getElementById("toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "toast";
    el.setAttribute("role", "status");
    el.className =
      "fixed bottom-4 right-4 z-50 max-w-sm rounded-xl border px-4 py-3 text-sm shadow-lg shadow-black/40";
    document.body.append(el);
  }

  el.className =
    "fixed bottom-4 right-4 z-50 max-w-sm rounded-xl border px-4 py-3 text-sm shadow-lg shadow-black/40 " +
    (TOAST_STYLES[kind] || TOAST_STYLES.info);
  el.textContent = message;

  const duration = kind === "error" ? 7000 : 4000;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.remove(), duration);
}

/** Run an async action, turning failures into an error toast. */
export async function run(action) {
  try {
    return await action();
  } catch (error) {
    toast(error.message || "Something went wrong.", "error");
    return undefined;
  }
}

/** Disable a button while its action runs, restoring the label afterwards. */
export async function withBusy(button, label, action) {
  const original = button.textContent;
  button.disabled = true;
  button.classList.add("opacity-60", "cursor-wait");
  button.textContent = label;
  try {
    return await action();
  } finally {
    button.disabled = false;
    button.classList.remove("opacity-60", "cursor-wait");
    button.textContent = original;
  }
}

/* --- formatting -------------------------------------------------------- */

export function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char];
  });
}

export function formatBytes(value) {
  if (!value) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
}

export function formatDate(value) {
  return value ? new Date(value).toLocaleString() : "—";
}

/** Copy text to the clipboard, with a fallback for older browsers. */
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.append(area);
    area.select();
    const copied = document.execCommand("copy");
    area.remove();
    return copied;
  }
}

/** "18 minutes left" style label for the 2-day expiry. */
export function timeLeft(value) {
  if (!value) return "no expiry";
  const ms = new Date(value).getTime() - Date.now();
  if (ms <= 0) return "expired";
  const hours = Math.floor(ms / 3_600_000);
  if (hours >= 24) return `${Math.floor(hours / 24)}d ${hours % 24}h left`;
  if (hours >= 1) return `${hours}h left`;
  return `${Math.max(1, Math.floor(ms / 60_000))}min left`;
}

/** Pick a sensible filename with an extension matching the content type. */
export function filenameFor(image, prefix = "") {
  const base = (image.filename || `image-${image.id}`).replace(/^.*[\\/]/, "");
  const ext = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
    "image/tiff": ".tiff",
  }[image.content_type];
  const hasExt = /\.[a-z0-9]{2,5}$/i.test(base);
  return `${prefix}${hasExt || !ext ? base : base + ext}`;
}

export function downloadBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name || "download.bin";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * Fetch the viewable bytes of an image: encrypted images are decrypted on the
 * fly, everything else is served as-is. The blob gets the real image MIME type
 * so it can be used in <img> and saved with the right extension.
 */
export async function imageBlob(image) {
  const response = await api(
    image.encrypted ? `/images/${image.id}/decrypt` : `/images/${image.id}/content`,
    image.encrypted ? { method: "POST" } : {}
  );
  const blob = await response.blob();
  return new Blob([blob], { type: image.content_type || "application/octet-stream" });
}
