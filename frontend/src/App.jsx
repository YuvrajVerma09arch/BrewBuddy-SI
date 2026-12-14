import React, { useCallback, useEffect, useState } from 'react';
import { fetchConfig, fetchFlags, fetchHealth } from './api/client.js';
import { BrewBuddyTab } from './components/BrewBuddyTab.jsx';
import { Header } from './components/Header.jsx';
import { SupportDeskTab } from './components/SupportDeskTab.jsx';

export function App() {
  const [activeTab, setActiveTab] = useState('brew-buddy');
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState('');
  const [config, setConfig] = useState(null);
  const [openTicketsCount, setOpenTicketsCount] = useState(null);

  const loadBootstrap = useCallback(async () => {
    setHealthError('');
    try {
      const [healthRes, cfgRes, flagsRes] = await Promise.all([
        fetchHealth(),
        fetchConfig().catch(() => null),
        fetchFlags({ limit: 1, offset: 0 }).catch(() => null),
      ]);
      setHealth(healthRes);
      if (cfgRes) setConfig(cfgRes);
      if (typeof flagsRes?.summary?.open_tickets_count === 'number') {
        setOpenTicketsCount(flagsRes.summary.open_tickets_count);
      } else if (typeof healthRes?.open_tickets_count === 'number') {
        setOpenTicketsCount(healthRes.open_tickets_count);
      }
    } catch (err) {
      setHealthError(err.message || 'Backend offline');
    }
  }, []);

  useEffect(() => {
    loadBootstrap();
  }, [loadBootstrap]);

  return (
    <div className="app-shell">
      <a href="#main-workspace" className="skip-link">
        Skip to main workspace
      </a>

      <Header
        activeTab={activeTab}
        onTabChange={setActiveTab}
        health={health}
        healthError={healthError}
        openTicketsCount={openTicketsCount}
        onRefreshHealth={loadBootstrap}
      />

      <main id="main-workspace">
        {activeTab === 'brew-buddy' ? (
          <BrewBuddyTab config={config} health={health} />
        ) : (
          <SupportDeskTab onOpenCountChange={setOpenTicketsCount} />
        )}
      </main>

      <footer className="site-footer">
        Daily Brew Workspace · Option A Focused Studio · India (₹) &amp; Dubai (AED)
      </footer>
    </div>
  );
}

export default App;
