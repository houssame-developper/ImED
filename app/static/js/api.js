/* Shared API client: tokens, JSON/blob requests and readable errors. */

// The prefix comes from .env through /ui/config.js; the fallback keeps the UI
// working when the page is opened without that script.
export const API = window.IMED_CONFIG?.apiPrefix || "/api/v1";

const TOKEN_KEY = "imed_access_token";
const REFRESH_KEY = "imed_refresh_token";

export function getToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function setTokens(data) {
  localStorage.setItem(TOKEN_KEY, data.access_token);
  if (data.refresh_token) localStorage.setItem(REFRESH_KEY, data.refresh_token);
}

export function clearTokens() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

export function currentUserId() {
  const token = getToken();
  if (!token) return null;
  try {
    const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    return payload.sub || null;
  } catch {
    return null;
  }
}

export function requireAuth() {
  if (!getToken()) location.replace("login.html");
}

export function redirectIfAuthed() {
  if (getToken()) location.replace("images.html");
}

export function logout() {
  clearTokens();
  location.replace("login.html");
}

/**
 * Call the API. Returns parsed JSON, or the raw Response for binary endpoints.
 * FastAPI 422 arrays are turned into "field: message" strings.
 */
export async function api(path, { method = "GET", body, form = false } = {}) {
  const headers = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined && !form) headers["Content-Type"] = "application/json";

  const response = await fetch(`${API}${path}`, {
    method,
    headers,
    // API reads must be fresh: a transform changes the bytes behind the same URL.
    cache: "no-store",
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  });

  if (response.status === 401 && !path.startsWith("/auth/")) {
    clearTokens();
    location.replace("login.html");
    throw new Error("Session expired, please sign in again.");
  }
  if (!response.ok) throw new Error(await describeError(response));
  if (response.status === 204) return null;

  const type = response.headers.get("content-type") || "";
  return type.includes("application/json") ? response.json() : response;
}

/** Binary download helper (image content, decrypted bytes). */
export async function apiBlob(path, options = {}) {
  const response = await api(path, options);
  return response.blob();
}

async function describeError(response) {
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    /* not JSON */
  }

  if (response.status === 422 && Array.isArray(payload?.detail)) {
    return payload.detail
      .map((item) => {
        const field = (item.loc || []).slice(1).join(".");
        return `${field || "input"}: ${item.msg}`;
      })
      .join("; ");
  }
  if (payload?.detail) {
    return typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail);
  }
  return `${response.status} ${response.statusText}`;
}
