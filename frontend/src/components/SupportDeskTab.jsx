import React, { useCallback, useEffect, useState } from 'react';
import {
  fetchFlags,
  fetchTickets,
  replyToTicket,
  searchOrders,
} from '../api/client.js';
import { formatDateTime, getOrderStatusClass } from '../utils/format.js';
import {
  AlertFlameIcon,
  CheckStampIcon,
  ParcelBoxIcon,
  RefreshSpinIcon,
  SearchLoupeIcon,
  SendPlaneIcon,
} from './Icons.jsx';

const QUICK_FILL_CHIPS = [
  { label: '9876500011 · Asha R', query: '9876500011' },
  { label: 'DB10231 · Overdue', query: 'DB10231' },
  { label: 'DL883201 · AWB', query: 'DL883201' },
  { label: '9876500033 · Meera S', query: '9876500033' },
];

export function SupportDeskTab({ onOpenCountChange }) {
  const [searchQuery, setSearchQuery] = useState('');
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchResult, setSearchResult] = useState(null);
  const [searchError, setSearchError] = useState('');
  const [searchNotFound, setSearchNotFound] = useState('');

  const [flagsData, setFlagsData] = useState(null);
  const [showFlagDetails, setShowFlagDetails] = useState(false);

  const [statusFilter, setStatusFilter] = useState('open');
  const [flagFilter, setFlagFilter] = useState('all');
  const [ticketsData, setTicketsData] = useState(null);
  const [ticketsLoading, setTicketsLoading] = useState(true);
  const [ticketsError, setTicketsError] = useState('');

  const [draftReplies, setDraftReplies] = useState({});
  const [resolvingId, setResolvingId] = useState(null);
  const [toast, setToast] = useState(null);

  const showToast = useCallback((message, isError = false) => {
    setToast({ message, isError, id: Date.now() });
  }, []);

  useEffect(() => {
    if (!toast) return undefined;
    const timer = setTimeout(() => setToast(null), 4500);
    return () => clearTimeout(timer);
  }, [toast]);

  const loadFlags = useCallback(async () => {
    try {
      const res = await fetchFlags({ limit: 25, offset: 0 });
      setFlagsData(res);
      if (onOpenCountChange && typeof res?.summary?.open_tickets_count === 'number') {
        onOpenCountChange(res.summary.open_tickets_count);
      }
    } catch {
      // Non-fatal: tickets list also supplies counts
    }
  }, [onOpenCountChange]);

  const loadTickets = useCallback(
    async ({ status = statusFilter, flag = flagFilter, offset = 0, append = false } = {}) => {
      setTicketsLoading(true);
      setTicketsError('');
      try {
        const res = await fetchTickets({ status, flag, limit: 30, offset });
        setTicketsData((prev) =>
          append && prev
            ? {
                ...res,
                items: [...prev.items, ...res.items],
              }
            : res
        );
        setDraftReplies((prev) => {
          const next = { ...prev };
          for (const item of res.items || []) {
            if (next[item.ticket_id] === undefined) {
              next[item.ticket_id] = item.suggested_reply || '';
            }
          }
          return next;
        });
        if (onOpenCountChange && typeof res?.counts?.open === 'number') {
          onOpenCountChange(res.counts.open);
        }
      } catch (err) {
        setTicketsError(err.message || 'Failed to load support tickets.');
      } finally {
        setTicketsLoading(false);
      }
    },
    [statusFilter, flagFilter, onOpenCountChange]
  );

  useEffect(() => {
    loadFlags();
  }, [loadFlags]);

  useEffect(() => {
    loadTickets({ status: statusFilter, flag: flagFilter, offset: 0, append: false });
  }, [statusFilter, flagFilter, loadTickets]);

  const runSearch = useCallback(async (rawQuery) => {
    const clean = rawQuery.trim();
    setSearchQuery(clean);
    if (clean.length < 2) {
      setSearchError('Enter at least 2 characters (phone, Order ID, or AWB).');
      setSearchNotFound('');
      setSearchResult(null);
      return;
    }

    setSearchLoading(true);
    setSearchError('');
    setSearchNotFound('');
    try {
      const res = await searchOrders(clean);
      setSearchResult(res);
    } catch (err) {
      setSearchResult(null);
      if (err.status === 404) {
        setSearchNotFound(err.message || `No order or customer found for "${clean}".`);
      } else {
        setSearchError(err.message || 'Search failed.');
      }
    } finally {
      setSearchLoading(false);
    }
  }, []);

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    runSearch(searchQuery);
  };

  const handleResolveTicket = async (ticket) => {
    const text = (draftReplies[ticket.ticket_id] ?? ticket.suggested_reply ?? '').trim();
    if (!text) {
      showToast('Please enter a reply before resolving.', true);
      return;
    }

    setResolvingId(ticket.ticket_id);
    try {
      const res = await replyToTicket(ticket.ticket_id, text);
      showToast(`Ticket ${ticket.ticket_id} resolved & saved to SQLite!`);

      // Update visible search result if showing same customer
      setSearchResult((prev) => {
        if (!prev || prev.customer?.customer_phone !== ticket.customer_phone) return prev;
        return {
          ...prev,
          customer: {
            ...prev.customer,
            open_ticket_count: res.customer_flags.open_ticket_count,
            flags: {
              shipped_over_7d: res.customer_flags.shipped_over_7d,
              multi_open_tickets: res.customer_flags.multi_open_tickets,
            },
          },
          tickets: (prev.tickets || []).map((t) =>
            t.ticket_id === ticket.ticket_id ? { ...t, ...res.ticket } : t
          ),
        };
      });

      // Reload flags and current tickets queue so counts and lists stay accurate
      await Promise.all([
        loadFlags(),
        loadTickets({ status: statusFilter, flag: flagFilter, offset: 0, append: false }),
      ]);
    } catch (err) {
      showToast(err.message || `Could not resolve ${ticket.ticket_id}.`, true);
    } finally {
      setResolvingId(null);
    }
  };

  const counts = ticketsData?.counts || {};
  const flagSummary = flagsData?.summary || {};
  const tickets = ticketsData?.items || [];

  return (
    <div id="panel-support-desk" role="tabpanel" aria-labelledby="tab-support-desk" className="workspace-stack">
      {/* Unified Search & Support Banner */}
      <section className="cafe-card panel-card" aria-labelledby="support-search-heading">
        <div className="support-banner">
          <div>
            <h2 id="support-search-heading" className="section-title">
              <ParcelBoxIcon size={24} />
              <span>Support Desk · &ldquo;Where Is My Order?&rdquo;</span>
            </h2>
            <p className="section-desc">
              Instant SQLite B-tree lookup across ~1,000 orders by Phone, Order ID, or AWB.
            </p>

            <form className="search-form" onSubmit={handleSearchSubmit}>
              <label htmlFor="support-search-input" className="sr-only">
                Search by Phone, Order ID, or AWB
              </label>
              <input
                id="support-search-input"
                type="search"
                className="cafe-input"
                placeholder="Search Phone (9876500011), Order ID (DB10231), or AWB (DL883201)…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                maxLength={100}
              />
              <button type="submit" className="btn btn--primary" disabled={searchLoading}>
                <SearchLoupeIcon size={17} />
                <span>{searchLoading ? 'Searching…' : 'Lookup'}</span>
              </button>
              {(searchResult || searchNotFound || searchError || searchQuery) && (
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setSearchQuery('');
                    setSearchResult(null);
                    setSearchNotFound('');
                    setSearchError('');
                  }}
                >
                  Clear
                </button>
              )}
            </form>

            <div className="presets-wrap" style={{ marginTop: '0.85rem', marginBottom: 0 }}>
              <span className="presets-label">1-click demo lookups:</span>
              <div className="chip-list">
                {QUICK_FILL_CHIPS.map((chip) => (
                  <button
                    key={chip.query}
                    type="button"
                    className="preset-chip"
                    onClick={() => runSearch(chip.query)}
                  >
                    {chip.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="support-banner-art">
            <img
              src="/assets/support-parcel-cafe.jpg"
              alt="Daily Brew kraft coffee shipping parcel tied with twine beside a cold brew bottle"
            />
          </div>
        </div>

        {/* Search Results */}
        {searchLoading && (
          <div className="skeleton-card" aria-busy="true" aria-label="Searching customer orders" />
        )}

        {!searchLoading && searchError && (
          <div className="alert-box" role="alert">
            <span>{searchError}</span>
          </div>
        )}

        {!searchLoading && searchNotFound && (
          <div className="empty-state" role="status">
            <ParcelBoxIcon size={28} />
            <h3>No Match Found</h3>
            <p className="section-desc">{searchNotFound}</p>
          </div>
        )}

        {!searchLoading && searchResult && (
          <div className="customer-card" aria-live="polite">
            <div className="ticket-header" style={{ marginBottom: '0.75rem' }}>
              <div>
                <h3 style={{ fontSize: '1.25rem' }}>{searchResult.customer.customer_name}</h3>
                <div className="mono" style={{ fontSize: '0.88rem', color: 'var(--muted-roast)' }}>
                  Phone: {searchResult.customer.customer_phone} · matched by{' '}
                  <strong>{searchResult.matched_by}</strong>
                </div>
              </div>

              <div className="flags-stat-pills">
                <span className="badge badge--packed">
                  {searchResult.customer.total_orders} orders
                </span>
                <span className="badge badge--open">
                  {searchResult.customer.open_ticket_count} open tickets
                </span>
                {searchResult.customer.flags?.shipped_over_7d && (
                  <span className="badge badge--urgent">
                    <AlertFlameIcon size={13} />
                    <span>Shipped &gt; 7 Days</span>
                  </span>
                )}
                {searchResult.customer.flags?.multi_open_tickets && (
                  <span className="badge badge--urgent">
                    <AlertFlameIcon size={13} />
                    <span>Multi Open Tickets</span>
                  </span>
                )}
              </div>
            </div>

            {/* Customer Orders Newest-First */}
            <h4 style={{ fontSize: '1rem' }}>Orders (Newest First)</h4>
            {searchResult.orders.length === 0 ? (
              <p className="section-desc">This customer has no placed orders yet.</p>
            ) : (
              <div className="orders-grid">
                {searchResult.orders.map((order) => (
                  <article key={order.order_id} className="order-card">
                    <div className="ticket-header">
                      <span className="mono" style={{ fontWeight: 700 }}>
                        {order.order_id}
                      </span>
                      <div style={{ display: 'flex', gap: '0.35rem', flexWrap: 'wrap' }}>
                        <span className={`badge ${getOrderStatusClass(order.status)}`}>
                          {order.status}
                        </span>
                        {order.shipped_over_7d && (
                          <span className="badge badge--urgent">
                            &gt; 7d ({order.days_since_shipped ?? order.days_since_order}d)
                          </span>
                        )}
                      </div>
                    </div>

                    <div style={{ fontSize: '0.9rem', fontWeight: 600 }}>{order.items}</div>

                    <div
                      style={{
                        display: 'flex',
                        flexWrap: 'wrap',
                        justifyContent: 'space-between',
                        gap: '0.4rem',
                        fontSize: '0.82rem',
                        color: 'var(--muted-roast)',
                      }}
                    >
                      <span>{formatDateTime(order.created_at)}</span>
                      <span className="mono" style={{ fontWeight: 700, color: 'var(--espresso)' }}>
                        ₹{order.total}
                      </span>
                    </div>

                    <div className="mono" style={{ fontSize: '0.78rem', color: 'var(--muted-roast)' }}>
                      Courier: {order.courier || 'Pending'} · AWB: {order.awb || '—'} · Pin:{' '}
                      {order.pincode}
                    </div>
                  </article>
                ))}
              </div>
            )}

            {/* Customer Tickets Summary */}
            {searchResult.tickets && searchResult.tickets.length > 0 && (
              <div style={{ marginTop: '1rem' }}>
                <h4 style={{ fontSize: '1rem', marginBottom: '0.5rem' }}>
                  Customer Tickets ({searchResult.tickets.length})
                </h4>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                  {searchResult.tickets.map((t) => (
                    <div key={t.ticket_id} className="order-card">
                      <div className="ticket-header">
                        <div style={{ display: 'flex', gap: '0.4rem', alignItems: 'center' }}>
                          <span className="mono" style={{ fontWeight: 700 }}>
                            {t.ticket_id}
                          </span>
                          <span className="badge badge--channel">{t.channel}</span>
                        </div>
                        <span
                          className={`badge ${
                            t.status === 'resolved' ? 'badge--resolved' : 'badge--open'
                          }`}
                        >
                          {t.status}
                        </span>
                      </div>
                      <div style={{ fontSize: '0.88rem' }}>&ldquo;{t.message}&rdquo;</div>
                      {t.reply_text && (
                        <div style={{ fontSize: '0.82rem', color: 'var(--matcha-ink)' }}>
                          <strong>Reply:</strong> {t.reply_text}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Urgent Flags Banner & Ticket Queue */}
      <section className="cafe-card panel-card" aria-labelledby="tickets-queue-heading">
        <div className="flags-bar">
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', fontWeight: 700 }}>
              <AlertFlameIcon size={20} />
              <span>Urgent Operations Flags</span>
            </div>
            <div className="flags-stat-pills" style={{ marginTop: '0.5rem' }}>
              <span className="badge badge--open">
                <span className="mono">{flagSummary.open_tickets_count ?? counts.open ?? 0}</span>{' '}
                Open Tickets
              </span>
              <span className="badge badge--urgent">
                <span className="mono">{flagSummary.shipped_over_7d_count ?? 0}</span> Shipped &gt;
                7 Days
              </span>
              <span className="badge badge--urgent">
                <span className="mono">
                  {flagSummary.multi_open_ticket_customers_count ?? 0}
                </span>{' '}
                Multi-Ticket Customers
              </span>
            </div>
          </div>

          <button
            type="button"
            className="btn btn--sm"
            aria-expanded={showFlagDetails}
            onClick={() => setShowFlagDetails((prev) => !prev)}
          >
            {showFlagDetails ? 'Hide Flagged List' : 'Inspect Flagged Records'}
          </button>
        </div>

        {showFlagDetails && flagsData && (
          <div className="eval-meta-grid" style={{ marginBottom: '1.25rem' }}>
            <div className="sub-box">
              <h3 className="sub-box-title">
                Overdue Shipped Orders ({flagsData.shipped_over_7d_orders?.length || 0} shown)
              </h3>
              <div className="chip-list">
                {(flagsData.shipped_over_7d_orders || []).slice(0, 10).map((ord) => (
                  <button
                    key={ord.order_id}
                    type="button"
                    className="preset-chip"
                    onClick={() => runSearch(ord.order_id)}
                  >
                    <span className="mono">{ord.order_id}</span> · {ord.customer_name} (
                    {ord.days_since_shipped ?? ord.days_since_order}d)
                  </button>
                ))}
              </div>
            </div>

            <div className="sub-box">
              <h3 className="sub-box-title">
                Multi-Open-Ticket Customers (
                {flagsData.multi_open_ticket_customers?.length || 0} shown)
              </h3>
              <div className="chip-list">
                {(flagsData.multi_open_ticket_customers || []).slice(0, 10).map((cust) => (
                  <button
                    key={cust.customer_phone}
                    type="button"
                    className="preset-chip"
                    onClick={() => runSearch(cust.customer_phone)}
                  >
                    {cust.customer_name} · <span className="mono">{cust.customer_phone}</span> (
                    {cust.open_ticket_count} open)
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* Filter Toolbar */}
        <div className="section-header" style={{ marginBottom: '0.75rem' }}>
          <h2 id="tickets-queue-heading" className="section-title">
            <span>Customer Tickets Queue</span>
          </h2>
          <button
            type="button"
            className="btn btn--sm"
            onClick={() =>
              loadTickets({ status: statusFilter, flag: flagFilter, offset: 0, append: false })
            }
            disabled={ticketsLoading}
          >
            <RefreshSpinIcon size={15} />
            <span>Refresh</span>
          </button>
        </div>

        <div className="filter-toolbar">
          <div className="filter-group" role="group" aria-label="Filter tickets by urgent flag">
            <span className="control-label" style={{ marginRight: '0.25rem' }}>
              Flag:
            </span>
            {[
              { id: 'all', label: 'All' },
              {
                id: 'shipped_over_7d',
                label: `Shipped > 7 Days (${counts.shipped_over_7d ?? 0})`,
              },
              {
                id: 'multi_open_tickets',
                label: `Multi Open Tickets (${counts.multi_open_tickets ?? 0})`,
              },
            ].map((f) => (
              <button
                key={f.id}
                type="button"
                className="filter-pill"
                aria-pressed={flagFilter === f.id}
                onClick={() => setFlagFilter(f.id)}
              >
                {f.label}
              </button>
            ))}
          </div>

          <div className="filter-group" role="group" aria-label="Filter tickets by status">
            <span className="control-label" style={{ marginRight: '0.25rem' }}>
              Status:
            </span>
            {[
              { id: 'open', label: `Open (${counts.open ?? 0})` },
              { id: 'resolved', label: `Resolved (${counts.resolved ?? 0})` },
              { id: 'all', label: `All (${counts.total ?? 0})` },
            ].map((s) => (
              <button
                key={s.id}
                type="button"
                className="filter-pill"
                aria-pressed={statusFilter === s.id}
                onClick={() => setStatusFilter(s.id)}
              >
                {s.label}
              </button>
            ))}
          </div>
        </div>

        {/* Tickets List */}
        {ticketsLoading && tickets.length === 0 ? (
          <div className="tickets-grid" aria-busy="true" aria-label="Loading tickets">
            {[1, 2, 3].map((n) => (
              <div key={n} className="skeleton-card" />
            ))}
          </div>
        ) : ticketsError ? (
          <div className="alert-box" role="alert">
            <span>{ticketsError}</span>
            <button
              type="button"
              className="btn btn--sm"
              onClick={() =>
                loadTickets({ status: statusFilter, flag: flagFilter, offset: 0, append: false })
              }
            >
              Retry
            </button>
          </div>
        ) : tickets.length === 0 ? (
          <div className="empty-state" role="status">
            <CheckStampIcon size={32} />
            <h3>No Tickets Match These Filters</h3>
            <p className="section-desc">
              Try switching status or clearing the active urgent flag filter.
            </p>
            <button
              type="button"
              className="btn btn--sm"
              onClick={() => {
                setFlagFilter('all');
                setStatusFilter('all');
              }}
            >
              Show All Tickets
            </button>
          </div>
        ) : (
          <>
            <div className="tickets-grid">
              {tickets.map((ticket) => {
                const order = ticket.latest_order;
                const isResolved = ticket.status === 'resolved';
                const draft = draftReplies[ticket.ticket_id] ?? ticket.suggested_reply ?? '';
                const isResolving = resolvingId === ticket.ticket_id;

                return (
                  <article key={ticket.ticket_id} className="ticket-card">
                    <div className="ticket-header">
                      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.5rem' }}>
                        <span className="mono" style={{ fontWeight: 700, fontSize: '1rem' }}>
                          {ticket.ticket_id}
                        </span>
                        <strong>{ticket.customer_name}</strong>
                        <button
                          type="button"
                          className="link-btn mono"
                          style={{ fontSize: '0.84rem' }}
                          onClick={() => runSearch(ticket.customer_phone)}
                          title="Lookup all orders for this customer"
                        >
                          {ticket.customer_phone}
                        </button>
                        <span className="badge badge--channel">{ticket.channel}</span>
                        <span style={{ fontSize: '0.8rem', color: 'var(--muted-roast)' }}>
                          {formatDateTime(ticket.created_at)}
                        </span>
                      </div>

                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem' }}>
                        <span className={`badge ${isResolved ? 'badge--resolved' : 'badge--open'}`}>
                          {ticket.status}
                        </span>
                        {ticket.flags?.shipped_over_7d && (
                          <span className="badge badge--urgent">
                            <AlertFlameIcon size={13} />
                            <span>Shipped &gt; 7 Days</span>
                          </span>
                        )}
                        {ticket.flags?.multi_open_tickets && (
                          <span className="badge badge--urgent">
                            <AlertFlameIcon size={13} />
                            <span>Multi Open ({ticket.open_ticket_count})</span>
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="ticket-body-grid">
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                        <div className="ticket-quote">
                          <div className="kpi-label" style={{ marginBottom: '0.25rem' }}>
                            Customer Message
                          </div>
                          <div>&ldquo;{ticket.message}&rdquo;</div>
                        </div>

                        <div className="order-snapshot">
                          <div className="kpi-label" style={{ marginBottom: '0.3rem' }}>
                            Latest Order Snapshot
                          </div>
                          {order ? (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
                              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.45rem', alignItems: 'center' }}>
                                <strong className="mono">{order.order_id}</strong>
                                <span className={`badge ${getOrderStatusClass(order.status)}`}>
                                  {order.status}
                                </span>
                                {order.shipped_over_7d && (
                                  <span className="badge badge--urgent">
                                    {order.days_since_shipped ?? order.days_since_order}d since shipped
                                  </span>
                                )}
                                <strong className="mono">₹{order.total}</strong>
                              </div>
                              <div>{order.items}</div>
                              <div className="mono" style={{ fontSize: '0.78rem', color: 'var(--muted-roast)' }}>
                                {order.courier || 'Courier pending'} · AWB: {order.awb || '—'} ·{' '}
                                {formatDateTime(order.created_at)}
                              </div>
                            </div>
                          ) : (
                            <div style={{ color: 'var(--muted-roast)' }}>
                              No orders found for this customer phone. Fallback reply loaded.
                            </div>
                          )}
                        </div>
                      </div>

                      <div>
                        {isResolved ? (
                          <div
                            className="ticket-quote"
                            style={{ background: 'var(--matcha-soft)', color: 'var(--matcha-ink)' }}
                          >
                            <div className="kpi-label" style={{ color: 'var(--matcha-ink)', marginBottom: '0.3rem' }}>
                              Saved Resolution · {formatDateTime(ticket.replied_at)}
                            </div>
                            <div style={{ whiteSpace: 'pre-wrap' }}>{ticket.reply_text}</div>
                          </div>
                        ) : (
                          <div>
                            <label
                              className="control-label"
                              htmlFor={`reply-${ticket.ticket_id}`}
                              style={{ display: 'block', marginBottom: '0.35rem' }}
                            >
                              Suggested Support Reply (Editable)
                            </label>
                            <textarea
                              id={`reply-${ticket.ticket_id}`}
                              className="cafe-textarea"
                              value={draft}
                              onChange={(e) =>
                                setDraftReplies((prev) => ({
                                  ...prev,
                                  [ticket.ticket_id]: e.target.value,
                                }))
                              }
                              maxLength={2000}
                              disabled={isResolving}
                            />
                            <div className="reply-actions">
                              <button
                                type="button"
                                className="link-btn"
                                style={{ fontSize: '0.82rem' }}
                                disabled={isResolving}
                                onClick={() =>
                                  setDraftReplies((prev) => ({
                                    ...prev,
                                    [ticket.ticket_id]: ticket.suggested_reply || '',
                                  }))
                                }
                              >
                                Reset template
                              </button>

                              <button
                                type="button"
                                className="btn btn--matcha"
                                disabled={isResolving || !draft.trim()}
                                onClick={() => handleResolveTicket(ticket)}
                              >
                                <SendPlaneIcon size={16} />
                                <span>{isResolving ? 'Saving…' : 'Send & Resolve'}</span>
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>

            {ticketsData?.pagination?.has_more && (
              <div style={{ display: 'flex', justifyContent: 'center', marginTop: '1.25rem' }}>
                <button
                  type="button"
                  className="btn"
                  disabled={ticketsLoading}
                  onClick={() =>
                    loadTickets({
                      status: statusFilter,
                      flag: flagFilter,
                      offset: tickets.length,
                      append: true,
                    })
                  }
                >
                  {ticketsLoading
                    ? 'Loading more…'
                    : `Load more (${tickets.length} of ${ticketsData.pagination.total})`}
                </button>
              </div>
            )}
          </>
        )}
      </section>

      {toast && (
        <div
          role="status"
          aria-live="polite"
          className={`toast ${toast.isError ? 'toast--error' : ''}`}
        >
          <CheckStampIcon size={18} />
          <span>{toast.message}</span>
          <button
            type="button"
            className="link-btn"
            aria-label="Dismiss notification"
            onClick={() => setToast(null)}
            style={{ marginLeft: '0.25rem' }}
          >
            ✕
          </button>
        </div>
      )}
    </div>
  );
}
