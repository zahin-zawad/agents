const BASE = import.meta.env.VITE_API_BASE || "";

export function getToken() {
  return localStorage.getItem("dashboard_token") || "";
}

export function setToken(token) {
  if (token) localStorage.setItem("dashboard_token", token);
  else localStorage.removeItem("dashboard_token");
}

async function request(path, options = {}) {
  const response = await fetch(`${BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
      ...(options.headers || {}),
    },
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`${response.status}: ${text}`);
  }
  if (response.status === 204) return null;
  return response.json();
}

export const api = {
  overview: () => request("/api/admin/overview"),
  conversations: () => request("/api/admin/conversations"),
  messages: (id) => request(`/api/admin/conversations/${encodeURIComponent(id)}/messages`),
  setMode: (id, mode) =>
    request(`/api/admin/conversations/${encodeURIComponent(id)}/mode`, {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),
  reply: (id, text) =>
    request(`/api/admin/conversations/${encodeURIComponent(id)}/reply`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  orders: () => request("/api/admin/orders"),
  updateOrder: (id, patch) =>
    request(`/api/admin/orders/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  products: () => request("/api/admin/products"),
  notifications: () => request("/api/admin/notifications"),
  health: () => request("/api/admin/health"),
};
