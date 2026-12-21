/* Gallery page: owned + shared images, thumbnails, download, open detail. */

import { api, currentUserId, requireAuth } from "./api.js";
import {
  mountNav,
  toast,
  run,
  formatBytes,
  timeLeft,
  imageBlob,
  downloadBlob,
  filenameFor,
  escapeHtml,
} from "./ui.js";

requireAuth();
mountNav("images.html");

const grid = document.getElementById("grid");
const empty = document.getElementById("empty");
const emptyTitle = document.getElementById("empty-title");
const emptyText = document.getElementById("empty-text");
const count = document.getElementById("count");
const search = document.getElementById("search");
const refresh = document.getElementById("refresh");
const loading = document.getElementById("loading");
const redeemForm = document.getElementById("redeem-form");
const redeemCode = document.getElementById("redeem-code");
const redeemSubmit = document.getElementById("redeem-submit");
const redeemResult = document.getElementById("redeem-result");
const me = currentUserId();

let all = [];
let objectUrls = [];

/* --- loading ----------------------------------------------------------- */

async function load() {
  loading.hidden = false;
  empty.hidden = true;
  try {
    all = await api("/images");
    render();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    loading.hidden = true;
  }
}

function releaseUrls() {
  objectUrls.forEach((url) => URL.revokeObjectURL(url));
  objectUrls = [];
}

/* --- rendering --------------------------------------------------------- */

function card(image) {
  const mine = image.owner_id === me;
  const href = `image.html?id=${encodeURIComponent(image.id)}`;

  return `
    <article class="group flex flex-col overflow-hidden rounded-xl border border-slate-800 bg-slate-900/60 shadow-sm transition hover:border-slate-700 hover:bg-slate-900">
      <a href="${href}" class="relative block aspect-[4/3] overflow-hidden bg-slate-950">
        <div data-thumb="${escapeHtml(image.id)}"
             class="absolute inset-0 grid place-items-center text-slate-700">
          ${image.encrypted ? lockPlaceholder() : `<span class="text-xs text-slate-500">loading…</span>`}
        </div>
        <div class="absolute left-2 top-2 flex flex-wrap gap-1">
          <span class="rounded-full border px-2 py-0.5 text-[11px] font-medium ${
            mine
              ? "border-sky-500/40 bg-sky-500/10 text-sky-300"
              : "border-violet-500/40 bg-violet-500/10 text-violet-300"
          }">${mine ? "mine" : "shared"}</span>
          ${
            image.encrypted
              ? `<span class="rounded-full border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-300">encrypted</span>`
              : ""
          }
        </div>
      </a>

      <div class="flex flex-1 flex-col gap-3 p-3">
        <div class="min-w-0">
          <a href="${href}" class="block truncate text-sm font-medium text-slate-100 hover:text-sky-300"
             title="${escapeHtml(image.filename)}">${escapeHtml(image.filename)}</a>
          <p class="mt-1 text-xs text-slate-500">
            ${formatBytes(image.size_bytes)}
            ${image.width && image.height ? ` · ${image.width}×${image.height}` : ""}
            · ${image.status}
          </p>
          <p class="text-xs text-slate-500">${escapeHtml(timeLeft(image.expires_at))}</p>
        </div>

        <div class="mt-auto flex items-center gap-2">
          <a href="${href}"
             class="flex-1 rounded-lg bg-sky-500 px-3 py-1.5 text-center text-sm font-medium text-slate-950 transition hover:bg-sky-400">
            Open
          </a>
          <button type="button" data-download="${escapeHtml(image.id)}"
                  class="rounded-lg border border-slate-700 px-3 py-1.5 text-sm text-slate-300 transition hover:border-slate-600 hover:bg-slate-800">
            Download
          </button>
        </div>
      </div>
    </article>`;
}

function render() {
  const query = search.value.trim().toLowerCase();
  const shown = query
    ? all.filter((image) => image.filename.toLowerCase().includes(query))
    : all;

  releaseUrls();
  grid.innerHTML = shown.map(card).join("");
  count.textContent = `${all.length} image${all.length === 1 ? "" : "s"}`;

  empty.hidden = shown.length > 0;
  if (!shown.length) {
    emptyTitle.textContent = all.length ? "No matching images" : "No images yet";
    emptyText.textContent = all.length
      ? "Try a different filename."
      : "Upload your first image to get started.";
  }

  wireDownloads(shown);
  loadThumbnails(shown);
}

function wireDownloads(shown) {
  for (const button of grid.querySelectorAll("[data-download]")) {
    const image = shown.find((item) => item.id === button.dataset.download);
    if (!image) continue;
    button.addEventListener("click", () =>
      run(async () => {
        button.disabled = true;
        try {
          downloadBlob(await imageBlob(image), filenameFor(image));
          toast("Download started.", "success");
        } finally {
          button.disabled = false;
        }
      })
    );
  }
}

/** Thumbnails need the bearer token, so they are fetched as blobs. */
async function loadThumbnails(shown) {
  const queue = shown.filter((image) => !image.encrypted);
  const worker = async () => {
    while (queue.length) {
      const image = queue.shift();
      const host = grid.querySelector(`[data-thumb="${CSS.escape(image.id)}"]`);
      if (!host) continue;

      try {
        const blob = await imageBlob(image);
        const url = URL.createObjectURL(blob);
        objectUrls.push(url);
        host.innerHTML = `<img src="${url}" alt="" class="h-full w-full object-cover transition duration-300 group-hover:scale-[1.03]" />`;
      } catch {
        host.innerHTML = `<span class="text-xs text-slate-600">preview unavailable</span>`;
      }
    }
  };

  await Promise.all([worker(), worker(), worker(), worker()]);
}

function lockPlaceholder() {
  return `
    <div class="grid h-full w-full place-items-center bg-gradient-to-br from-slate-900 to-slate-950">
      <svg viewBox="0 0 24 24" fill="none" class="h-8 w-8 text-slate-600" aria-hidden="true" title="Encrypted">
        <rect x="5" y="10" width="14" height="10" rx="2" stroke="currentColor" stroke-width="1.5"/>
        <path d="M8.5 10V7.5a3.5 3.5 0 0 1 7 0V10" stroke="currentColor" stroke-width="1.5"/>
      </svg>
    </div>`;
}

/* --- wiring ------------------------------------------------------------ */

redeemForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  redeemResult.hidden = true;

  const code = redeemCode.value.trim();
  if (!code) {
    toast("Enter a share code.", "error");
    return;
  }

  redeemSubmit.disabled = true;
  redeemSubmit.textContent = "Redeeming…";
  try {
    const result = await api("/images/redeem", { method: "POST", body: { code } });
    redeemResult.className = "rounded-lg text-emerald-300";
    redeemResult.textContent = `Code accepted — image ${result.image_id} is now shared with you.`;
    redeemResult.hidden = false;
    redeemCode.value = "";
    toast("Share code redeemed.", "success");
    await load();
  } catch (error) {
    redeemResult.className = "rounded-lg text-rose-300";
    redeemResult.textContent = error.message;
    redeemResult.hidden = false;
  } finally {
    redeemSubmit.disabled = false;
    redeemSubmit.textContent = "Redeem";
  }
});

search.addEventListener("input", render);
refresh.addEventListener("click", () => run(load));
window.addEventListener("beforeunload", releaseUrls);

load();
