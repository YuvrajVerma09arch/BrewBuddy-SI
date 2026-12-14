import React from 'react';
import { CoffeeCupIcon, ParcelBoxIcon, SparkleBeanIcon } from './Icons.jsx';

export function Header({
  activeTab,
  onTabChange,
  health,
  healthError,
  openTicketsCount,
  onRefreshHealth,
}) {
  const readyProviders = health?.providers_configured
    ? Object.entries(health.providers_configured)
        .filter(([, ready]) => Boolean(ready))
        .map(([name]) => name)
    : [];

  return (
    <header className="site-header">
      <div className="topbar">
        <div className="brand-lockup">
          <div className="brand-badge">
            <CoffeeCupIcon size={26} />
          </div>
          <div>
            <div className="brand-name">Daily Brew</div>
            <div className="brand-tagline">Modern Playful Café · AI &amp; Support Studio</div>
          </div>
        </div>

        <nav className="nav-tabs" role="tablist" aria-label="Daily Brew Workspaces">
          <button
            type="button"
            role="tab"
            id="tab-brew-buddy"
            aria-selected={activeTab === 'brew-buddy'}
            aria-controls={activeTab === 'brew-buddy' ? 'panel-brew-buddy' : undefined}
            className="nav-tab"
            onClick={() => onTabChange('brew-buddy')}
          >
            <SparkleBeanIcon size={18} />
            <span>Brew Buddy AI &amp; Eval Lab</span>
          </button>

          <button
            type="button"
            role="tab"
            id="tab-support-desk"
            aria-selected={activeTab === 'support-desk'}
            aria-controls={activeTab === 'support-desk' ? 'panel-support-desk' : undefined}
            className="nav-tab"
            onClick={() => onTabChange('support-desk')}
          >
            <ParcelBoxIcon size={18} />
            <span>Support Desk</span>
            {typeof openTicketsCount === 'number' && (
              <span className="nav-badge" aria-label={`${openTicketsCount} open tickets`}>
                {openTicketsCount} open
              </span>
            )}
          </button>
        </nav>
      </div>

      <section className="hero-card" aria-labelledby="hero-heading">
        <div>
          <span className="hero-eyebrow">
            <SparkleBeanIcon size={15} />
            <span>Part B LLMOps + Part C Order Desk</span>
          </span>
          <h1 id="hero-heading" className="hero-title">
            Sip Smarter. Resolve Orders in Seconds.
          </h1>
          <p className="hero-subtitle">
            Test Brew Buddy across India &amp; Dubai with live pipeline telemetry and our 15-question
            LLM-as-a-judge benchmark, or jump to Support Desk to trace parcels and resolve urgent
            customer flags.
          </p>

          <div className="status-pills" aria-live="polite">
            {health ? (
              <>
                <span className="status-pill status-pill--matcha">
                  <span className="status-dot" aria-hidden="true" />
                  <span>
                    SQLite Ready · <span className="mono">{health.orders_count}</span> orders ·{' '}
                    <span className="mono">{health.tickets_count}</span> tickets
                  </span>
                </span>
                <span className="status-pill status-pill--butter">
                  <span>
                    <span className="mono">{health.kb_count}</span> KB docs indexed
                  </span>
                </span>
                <span className="status-pill">
                  <span>
                    Providers:{' '}
                    {readyProviders.length > 0 ? readyProviders.join(' · ') : 'checking'}
                  </span>
                </span>
              </>
            ) : healthError ? (
              <span className="status-pill status-pill--berry">
                <span className="status-dot status-dot--warn" aria-hidden="true" />
                <span>API reconnecting: {healthError}</span>
                <button type="button" className="link-btn" onClick={onRefreshHealth}>
                  Retry
                </button>
              </span>
            ) : (
              <span className="status-pill">Connecting to Daily Brew API…</span>
            )}
          </div>
        </div>

        <div className="hero-visual-frame">
          <img
            src="/assets/hero-brew-buddy.jpg"
            alt="Daily Brew chilled glass cold brew bottle and iced latte surrounded by roasted coffee beans"
            loading="eager"
          />
          <span className="hero-visual-caption">Fresh Batch · India &amp; Dubai</span>
        </div>
      </section>
    </header>
  );
}
