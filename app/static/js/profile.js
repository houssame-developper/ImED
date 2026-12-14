/* Profile page: account details, copyable user id and profile updates. */

import { api, requireAuth } from "./api.js";
import { mountNav, toast, copyText, formatDate } from "./ui.js";

requireAuth();
mountNav("profile.html");

const loading = document.getElementById("loading");
const content = document.getElementById("content");
const emailText = document.getElementById("profile-email");
const nameText = document.getElementById("profile-name");
const createdText = document.getElementById("profile-created");
const idText = document.getElementById("profile-id");
const copyId = document.getElementById("copy-id");

const form = document.getElementById("profile-form");
const emailInput = document.getElementById("profile-email-input");
const nameInput = document.getElementById("profile-name-input");
const passwordInput = document.getElementById("profile-password-input");
const submit = document.getElementById("profile-submit");
const result = document.getElementById("profile-result");

let profile = null;

function showResult(message, tone = "success") {
  result.className =
    tone === "success"
      ? "rounded-lg border border-emerald-500/40 bg-emerald-950/50 px-3 py-2 text-sm text-emerald-200"
      : "rounded-lg border border-rose-500/40 bg-rose-950/50 px-3 py-2 text-sm text-rose-200";
  result.textContent = message;
  result.hidden = false;
}

function render() {
  emailText.textContent = profile.email;
  nameText.textContent = profile.full_name || "—";
  createdText.textContent = formatDate(profile.created_at);
  idText.textContent = profile.id;

  emailInput.value = profile.email;
  nameInput.value = profile.full_name || "";
}

async function load() {
  try {
    profile = await api("/users/me");
    render();
    loading.hidden = true;
    content.hidden = false;
  } catch (error) {
    loading.textContent = error.message;
  }
}

copyId.addEventListener("click", async () => {
  const copied = await copyText(profile?.id || "");
  toast(
    copied ? "User id copied." : "Could not copy the id — select it manually.",
    copied ? "success" : "error"
  );
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  result.hidden = true;

  const email = emailInput.value.trim();
  const fullName = nameInput.value.trim();
  const password = passwordInput.value;

  if (!email) {
    showResult("Email is required.", "error");
    return;
  }
  if (password && password.length < 8) {
    showResult("The new password must be at least 8 characters.", "error");
    return;
  }

  const body = { email, full_name: fullName || null };
  if (password) body.password = password;

  submit.disabled = true;
  submit.textContent = "Saving…";
  try {
    profile = await api("/users/me", { method: "PUT", body });
    render();
    passwordInput.value = "";
    showResult("Profile updated.");
    toast("Profile updated.", "success");
  } catch (error) {
    showResult(error.message, "error");
  } finally {
    submit.disabled = false;
    submit.textContent = "Save changes";
  }
});

load();
