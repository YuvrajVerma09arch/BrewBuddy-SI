/**
 * Shared formatting helpers for Daily Brew UI.
 */

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/**
 * Format ISO timestamp cleanly without shifting local calendar day unexpectedly.
 * @param {string | null | undefined} iso
 * @returns {string}
 */
export function formatDateTime(iso) {
  if (!iso) return '—';
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/.exec(String(iso));
  if (match) {
    const year = match[1];
    const monthIdx = Math.max(0, Math.min(11, Number(match[2]) - 1));
    const day = Number(match[3]);
    const hhmm = match[4] && match[5] ? ` · ${match[4]}:${match[5]}` : '';
    return `${MONTHS[monthIdx]} ${day}, ${year}${hhmm}`;
  }
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString('en-IN', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/**
 * Format INR numeric cost cleanly.
 * @param {number | null | undefined} val
 * @param {number} [decimals]
 * @returns {string}
 */
export function formatInr(val, decimals = 4) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '₹0';
  const num = Number(val);
  if (num === 0) return '₹0.00';
  return `₹${num.toFixed(decimals)}`;
}

/**
 * Human-friendly label and CSS modifier for Brew Buddy pipeline routes.
 * @param {string} route
 * @returns {{ label: string, chipClass: string }}
 */
export function getRouteMeta(route) {
  switch (route) {
    case 'small_model':
      return { label: 'Small Model', chipClass: 'trace-chip--route-small' };
    case 'big_model':
      return { label: 'Big Model', chipClass: 'trace-chip--route-big' };
    case 'skip_llm_order_status':
      return { label: 'Skip-LLM (Deterministic)', chipClass: 'trace-chip--route-skip' };
    case 'cache_exact':
      return { label: 'Cache Exact Hit', chipClass: 'trace-chip--route-cache' };
    case 'cache_fuzzy':
      return { label: 'Cache Fuzzy Hit', chipClass: 'trace-chip--route-cache' };
    default:
      return { label: route || 'unknown', chipClass: '' };
  }
}

/**
 * Badge CSS class for order statuses.
 * @param {string | null | undefined} status
 * @returns {string}
 */
export function getOrderStatusClass(status) {
  switch ((status || '').toLowerCase()) {
    case 'shipped':
      return 'badge--shipped';
    case 'packed':
      return 'badge--packed';
    case 'delivered':
      return 'badge--delivered';
    case 'returned':
      return 'badge--returned';
    default:
      return '';
  }
}
