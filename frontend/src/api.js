// API layer — codes exactly to the backend contract.
// Same origin in production; Vite proxies /api -> http://localhost:8000 in dev.

async function request(path, options = {}) {
  let res;
  try {
    res = await fetch(path, {
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      ...options,
    });
  } catch (e) {
    throw new Error('Cannot reach the server. Is the backend running?');
  }
  let data = null;
  const text = await res.text();
  if (text) {
    try { data = JSON.parse(text); } catch { data = { detail: text }; }
  }
  if (!res.ok) {
    const detail = data?.detail || data?.message || data?.error;
    throw new Error(
      typeof detail === 'string' ? detail : `Request failed (${res.status})`,
    );
  }
  return data;
}

export const api = {
  health: () => request('/api/health'),
  status: () => request('/api/status'),
  suggestions: () => request('/api/suggestions'),

  listConversations: () => request('/api/conversations'),
  createConversation: (title) =>
    request('/api/conversations', {
      method: 'POST',
      body: JSON.stringify(title ? { title } : {}),
    }),
  getConversation: (id) => request(`/api/conversations/${encodeURIComponent(id)}`),
  deleteConversation: (id) =>
    request(`/api/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  sendMessage: (conversationId, content) =>
    request(`/api/conversations/${encodeURIComponent(conversationId)}/messages`, {
      method: 'POST',
      body: JSON.stringify({ content }),
    }),

  feedback: (messageId, rating) =>
    request(`/api/messages/${encodeURIComponent(messageId)}/feedback`, {
      method: 'POST',
      body: JSON.stringify({ rating }),
    }),

  analyticsSummary: () => request('/api/analytics/summary'),
  analyticsConversations: () => request('/api/analytics/conversations'),

  // Multipart resume upload via XHR so we can report real upload progress.
  uploadResume(conversationId, file, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `/api/conversations/${encodeURIComponent(conversationId)}/resume`);
      xhr.responseType = 'json';
      if (xhr.upload && onProgress) {
        xhr.upload.onprogress = (e) => {
          if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
        };
      }
      xhr.onload = () => {
        const data = xhr.response;
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else {
          const detail = data?.detail || data?.message || data?.error;
          reject(new Error(typeof detail === 'string' ? detail : `Upload failed (${xhr.status})`));
        }
      };
      xhr.onerror = () => reject(new Error('Upload failed — cannot reach the server.'));
      const form = new FormData();
      form.append('file', file);
      xhr.send(form);
    });
  },
};
