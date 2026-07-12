const jsonHeaders = {
  'Content-Type': 'application/json',
};

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

function apiUrl(path) {
  return `${apiBaseUrl}${path}`;
}

async function request(path, options = {}) {
  const response = await fetch(apiUrl(path), options);
  if (!response.ok) {
    const text = await response.text();
    let message = text || `${response.status} ${response.statusText}`;
    if (text) {
      try {
        const body = JSON.parse(text);
        message = body.detail || body.message || body.msg || message;
      } catch {
        message = text;
      }
    }
    throw new Error(message);
  }
  if (response.status === 204) return null;
  const text = await response.text();
  return text ? JSON.parse(text) : null;
}

function authHeaders(token) {
  return {
    ...jsonHeaders,
    Authorization: `Bearer ${token}`,
  };
}

export function fetchWatchlist(token) {
  return request('/api/watchlist', {
    headers: authHeaders(token),
  });
}

export function addWatchlistStock(token, payload) {
  return request('/api/watchlist', {
    method: 'POST',
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function deleteWatchlistStock(token, itemId) {
  return request(`/api/watchlist/${encodeURIComponent(itemId)}`, {
    method: 'DELETE',
    headers: authHeaders(token),
  });
}

export function fetchPremarketToday(token, tradingDate = '') {
  const params = new URLSearchParams();
  if (tradingDate) params.set('trading_date', tradingDate);
  const suffix = params.toString() ? `?${params.toString()}` : '';
  return request(`/api/premarket/today${suffix}`, {
    headers: authHeaders(token),
  });
}

export function runWatchlist(token, payload) {
  return request('/api/premarket/run-watchlist', {
    method: 'POST',
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function updateNotificationSettings(token, payload) {
  return request('/api/notification-settings', {
    method: 'PUT',
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function searchMarketStocks(q, limit = 8) {
  const params = new URLSearchParams({
    q,
    limit: String(limit),
  });
  return request(`/api/market/stocks/search?${params.toString()}`);
}

export function fetchDebugEvidence(filters = {}) {
  const params = new URLSearchParams();
  if (filters.stockCode) params.set('stock_code', filters.stockCode);
  if (filters.source) params.set('source', filters.source);
  if (filters.q) params.set('q', filters.q);
  if (filters.limit) params.set('limit', String(filters.limit));
  const suffix = params.toString() ? `?${params.toString()}` : '';
  return request(`/api/debug/evidence${suffix}`);
}

export function debugSourceCollection(token, payload) {
  return request('/api/debug/source-collection', {
    method: 'POST',
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function fetchRagKnowledgeBases(token) {
  return request('/api/rag/knowledge-bases', {
    headers: authHeaders(token),
  });
}

export function fetchRagStatus(token) {
  return request('/api/debug/rag/status', {
    headers: authHeaders(token),
  });
}

export function fetchRagDocuments(token, knowledgeBaseId, query = '') {
  const params = new URLSearchParams();
  if (query) params.set('q', query);
  params.set('limit', '200');
  return request(`/api/rag/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents?${params.toString()}`, {
    headers: authHeaders(token),
  });
}

export function searchRag(token, { query, stockCode = '', knowledgeBaseId = '', limit = 8 }) {
  const params = new URLSearchParams({ q: query, limit: String(limit) });
  if (stockCode) params.set('stock_code', stockCode);
  if (knowledgeBaseId) params.set('knowledge_base_id', knowledgeBaseId);
  return request(`/api/rag/search?${params.toString()}`, {
    headers: authHeaders(token),
  });
}

export function fetchRagTrace(token, traceId) {
  return request(`/api/debug/rag/traces/${encodeURIComponent(traceId)}`, {
    headers: authHeaders(token),
  });
}
