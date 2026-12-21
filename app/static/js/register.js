/* Register page: enforce the API rules (password >= 8) before the request. */

import { api, setTokens, redirectIfAuthed } from "./api.js";
import { toast } from "./ui.js";

redirectIfAuthed();

const form = document.getElementById("form");
const errorBox = document.getElementById("error");
const submit = document.getElementById("submit");

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
}

function clearError() {
  errorBox.textContent = "";
  errorBox.hidden = true;
}

function setBusy(busy) {
  submit.disabled = busy;
  submit.textContent = busy ? "Creating account…" : "Create account";
  submit.classList.toggle("opacity-60", busy);
  submit.classList.toggle("cursor-wait", busy);
}

form.addEventListener("input", clearError);

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();

  const email = form.email.value.trim();
  const fullName = form.full_name.value.trim();
  const password = form.password.value;
  const confirm = form.confirm.value;

  // Same rules as app/schemas/auth.py: UserRegister.
  if (!email) return showError("Enter your email address.");
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    return showError("Enter a valid email address, e.g. you@example.com.");
  }
  if (password.length < 8) {
    return showError("Password must be at least 8 characters long.");
  }
  if (password !== confirm) return showError("The two passwords do not match.");

  setBusy(true);
  try {
    const payload = { email, password };
    if (fullName) payload.full_name = fullName;

    const data = await api("/auth/register", { method: "POST", body: payload });
    setTokens(data);
    toast("Account created. Welcome!", "success");
    location.replace("images.html");
  } catch (error) {
    showError(error.message);
    setBusy(false);
  }
});
