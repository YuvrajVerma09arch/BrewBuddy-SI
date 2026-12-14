/**
 * Typed-style JSDoc API client for Daily Brew REST endpoints.
 * Unwraps the consistent `{ error: { code, message, details } }` envelope.
 */

export class ApiError extends Error {
  /**
   * @param {string} message
   * @param {{ status?: number, code?: string, details?: unknown }} [meta]
   */
  constructor(message, meta = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = meta.status ?? 500;
    this.code = meta.code ?? 'API_ERROR';
    this.details = meta.details ?? null;
  }
}

/**
 * Execute a JSON request against `/api/*` and normalize errors.
 * @param {string} path
 * @param {RequestInit} [options]
 * @returns {Promise<any>}
 */
async function requestJson(path, options = {}) {
  const res = await fetch(path, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  });

  let payload = null;
  const contentType = res.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    payload = await res.json().catch(() => null);
  }

  if (!res.ok) {
    const errObj = payload && payload.error ? payload.error : null;
    const message =
      (errObj && errObj.message) ||
      (payload && payload.detail) ||
      `Request failed with status ${res.status}`;
    throw new ApiError(message, {
      status: res.status,
      code: (errObj && errObj.code) || `HTTP_${res.status}`,
      details: errObj ? errObj.details : payload,
    });
  }

  return payload;
}

/** @returns {Promise<any>} */
export function fetchHealth() {
  return requestJson('/api/health');
}

/** @returns {Promise<any>} */
export function fetchConfig() {
  return requestJson('/api/config');
}

/**
 * Send a customer question to Brew Buddy AI.
 * @param {{ question: string, country: string, provider?: string, bypass_cache?: boolean }} body
 * @returns {Promise<any>}
 */
export function sendChat(body) {
  return requestJson('/api/chat', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** @returns {Promise<any>} */
export function fetchEvalResults() {
  return requestJson('/api/eval/results');
}

/**
 * Search support orders by phone, order_id, or AWB.
 * @param {string} q
 * @returns {Promise<any>}
 */
export function searchOrders(q) {
  const params = new URLSearchParams({ q: q.trim() });
  return requestJson(`/api/support/orders/search?${params.toString()}`);
}

/**
 * List paginated support tickets with optional status & flag filter.
 * @param {{ status?: string, flag?: string, limit?: number, offset?: number }} [query]
 * @returns {Promise<any>}
 */
export function fetchTickets({ status = 'open', flag = 'all', limit = 30, offset = 0 } = {}) {
  const params = new URLSearchParams({
    status,
    flag,
    limit: String(limit),
    offset: String(offset),
  });
  return requestJson(`/api/support/tickets?${params.toString()}`);
}

/**
 * Fetch operational flags summary and overdue/multi-ticket lists.
 * @param {{ limit?: number, offset?: number }} [query]
 * @returns {Promise<any>}
 */
export function fetchFlags({ limit = 25, offset = 0 } = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  return requestJson(`/api/support/flags?${params.toString()}`);
}

/**
 * Persist an editable support reply and resolve a ticket.
 * @param {string} ticketId
 * @param {string} replyText
 * @returns {Promise<any>}
 */
export function replyToTicket(ticketId, replyText) {
  return requestJson(`/api/support/tickets/${encodeURIComponent(ticketId)}/reply`, {
    method: 'POST',
    body: JSON.stringify({ reply_text: replyText }),
  });
}
