/* Login page: validate locally, then POST /auth/login. */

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
  submit.textContent = busy ? "Signing in…" : "Sign in";
  submit.classList.toggle("opacity-60", busy);
  submit.classList.toggle("cursor-wait", busy);
}

form.addEventListener("input", clearError);

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();

  const email = form.email.value.trim();
  const password = form.password.value;

  if (!email) return showError("Enter your email address.");
  if (!password) return showError("Enter your password.");

  setBusy(true);
  try {
    const data = await api("/auth/login", {
      method: "POST",
      body: { email, password },
    });
    setTokens(data);
    toast("Welcome back.", "success");
    location.replace("images.html");
  } catch (error) {
    // 401 from /auth/login means wrong credentials; 422 would be a bad payload.
    showError(error.message);
    setBusy(false);
  }
});
