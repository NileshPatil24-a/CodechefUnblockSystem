const API_BASE = import.meta.env.VITE_API_BASE || '';

export function getToken() {
  return localStorage.getItem('auth_token') || '';
}

export function setToken(token) {
  if (token) {
    localStorage.setItem('auth_token', token);
  } else {
    localStorage.removeItem('auth_token');
  }
}

async function request(path, options = {}) {
  const token = getToken();
  const headers = {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options.headers || {}),
  };

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      detail = data.detail || data.error || detail;
    } catch (_) {
      // ignore non-JSON body
    }
    throw new Error(detail);
  }

  return res.json();
}

export const api = {
  register: (mobile_number, password) =>
    request('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify({ mobile_number, password }),
    }),
  login: (mobile_number, password) =>
    request('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ mobile_number, password }),
    }),
  me: () => request('/api/auth/me'),

  // WhatsApp connection for the logged-in user
  connectWhatsApp: () => request('/api/whatsapp/connect', { method: 'POST' }),
  whatsappStatus: () => request('/api/whatsapp/status'),
  disconnectWhatsApp: (logout = false) =>
    request(`/api/whatsapp/disconnect?logout=${logout}`, { method: 'POST' }),
  listWhatsAppGroups: () => request('/api/whatsapp/groups'),
  listSelectedWhatsAppGroups: () => request('/api/whatsapp/groups/selected'),
  saveWhatsAppGroups: (selected_groups) =>
    request('/api/whatsapp/groups', {
      method: 'PUT',
      body: JSON.stringify({ selected_groups }),
    }),

  // CodeChef Admin login (one login per Chrome profile)
  codechefStatus: () => request('/api/codechef/status'),
  connectCodeChef: (codechef_username, codechef_password) =>
    request('/api/codechef/connect', {
      method: 'POST',
      body: JSON.stringify({ codechef_username, codechef_password }),
    }),
  verifyCodeChef: () => request('/api/codechef/verify', { method: 'POST' }),
  openCodeChefBrowser: () => request('/api/codechef/login-browser', { method: 'POST' }),
  disconnectCodeChef: () => request('/api/codechef/disconnect', { method: 'POST' }),
  getContestCodes: () => request('/api/codechef/contest-codes'),
  saveContestCodes: (raw_text) =>
    request('/api/codechef/contest-codes', {
      method: 'PUT',
      body: JSON.stringify({ raw_text }),
    }),
  testUnblockStudent: (assessment_code, username, action = 'unblock') =>
    request('/api/codechef/test-unblock', {
      method: 'POST',
      body: JSON.stringify({ assessment_code, username, action }),
    }),
};
