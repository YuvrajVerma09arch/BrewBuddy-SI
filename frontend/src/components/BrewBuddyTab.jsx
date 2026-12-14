import React, { useEffect, useRef, useState } from 'react';
import { sendChat } from '../api/client.js';
import { formatInr, getRouteMeta } from '../utils/format.js';
import { EvalPanel } from './EvalPanel.jsx';
import { MarkdownText } from './MarkdownText.jsx';
import { SendPlaneIcon, SparkleBeanIcon } from './Icons.jsx';

const PRESET_QUESTIONS = [
  {
    id: 'recipe',
    label: 'Home cold brew recipe',
    question: 'How do I make cold brew at home?',
  },
  {
    id: 'hinglish',
    label: 'Hinglish storage',
    question: 'cold brew kitne din chalega?',
  },
  {
    id: 'pregnancy',
    label: 'Pregnancy safety',
    question: 'Can I drink Daily Brew cold brew during pregnancy?',
  },
  {
    id: 'order-status',
    label: 'Order status',
    question: "My order hasn't arrived yet, where is it?",
  },
  {
    id: 'angry-refund',
    label: 'Angry warm bottle refund',
    question: 'My bottle arrived warm and leaked everywhere! This is ridiculous, I want a refund!',
  },
  {
    id: 'dubai-aed',
    label: 'Dubai delivery & AED pricing',
    question: 'How much is Classic Cold Brew and how fast is delivery in Dubai?',
    forceCountry: 'AE',
  },
  {
    id: 'off-topic',
    label: 'Off-topic (IPL)',
    question: 'Who won the IPL?',
  },
];

const FALLBACK_COUNTRIES = {
  IN: {
    name: 'India',
    currency_symbol: '₹',
    shipping_sla:
      'Ships in 1–2 business days · 3–7 days delivery · Free shipping ₹499+ (₹49 below).',
    greeting: 'Hey there! Welcome to Daily Brew India.',
  },
  AE: {
    name: 'Dubai / UAE',
    currency_symbol: 'AED',
    shipping_sla:
      'Dispatches in 1 day from Dubai hub · Same-day Dubai (before 2 PM GST) · Free above AED 80.',
    greeting: 'Ahlan! Welcome to Daily Brew Dubai (أهلاً بك في Daily Brew دبي).',
  },
};

function PipelineTraceChips({ trace }) {
  const routeMeta = getRouteMeta(trace.route);
  const retrieved = Array.isArray(trace.retrieved_ids) ? trace.retrieved_ids : [];

  return (
    <div className="trace-strip" aria-label="Pipeline telemetry trace">
      <span className={`trace-chip ${routeMeta.chipClass}`}>{routeMeta.label}</span>

      <span className="trace-chip">
        <span>provider:</span>
        <span className="mono">
          {trace.provider} · {trace.model}
        </span>
      </span>

      <span className={`trace-chip ${trace.fallback_used ? 'trace-chip--warn' : ''}`}>
        <span>fallback_used:</span>
        <span className="mono">{String(Boolean(trace.fallback_used))}</span>
      </span>

      <span className="trace-chip">
        <span>cache_hit:</span>
        <span className="mono">{trace.cache_hit || 'none'}</span>
      </span>

      <span className="trace-chip">
        <span>skipped_llm:</span>
        <span className="mono">{String(Boolean(trace.skipped_llm))}</span>
      </span>

      <span className="trace-chip">
        <span>retrieved_ids:</span>
        <span className="mono">{retrieved.length > 0 ? retrieved.join(', ') : 'none'}</span>
      </span>

      <span className="trace-chip">
        <span>tokens:</span>
        <span className="mono">
          {trace.input_tokens} in / {trace.output_tokens} out
        </span>
      </span>

      <span className="trace-chip">
        <span>latency:</span>
        <span className="mono">{Number(trace.latency_s ?? 0).toFixed(3)}s</span>
      </span>

      <span className="trace-chip">
        <span>est_cost:</span>
        <span className="mono">{formatInr(trace.est_cost_inr)}</span>
      </span>
    </div>
  );
}

export function BrewBuddyTab({ config, health }) {
  const [country, setCountry] = useState('IN');
  const [provider, setProvider] = useState('groq');
  const [bypassCache, setBypassCache] = useState(false);
  const [question, setQuestion] = useState('');
  const [messages, setMessages] = useState([]);
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState('');
  const [lastPayload, setLastPayload] = useState(null);
  const threadRef = useRef(null);

  useEffect(() => {
    if (config?.default_provider) {
      setProvider(config.default_provider);
    }
  }, [config?.default_provider]);

  useEffect(() => {
    if (threadRef.current) {
      threadRef.current.scrollTop = threadRef.current.scrollHeight;
    }
  }, [messages, isSending]);

  const activeCountryCfg =
    (config?.countries && config.countries[country]) || FALLBACK_COUNTRIES[country];
  const configuredProviders = health?.providers_configured || {};

  const submitQuestion = async (rawQuestion, overrideCountry = null) => {
    const cleanQ = rawQuestion.trim();
    if (!cleanQ || isSending) return;

    const targetCountry = overrideCountry || country;
    if (overrideCountry && overrideCountry !== country) {
      setCountry(overrideCountry);
    }

    const userMsg = {
      id: `user-${Date.now()}`,
      role: 'user',
      text: cleanQ,
      country: targetCountry,
    };

    const reqPayload = {
      question: cleanQ,
      country: targetCountry,
      provider,
      bypass_cache: bypassCache,
    };

    setMessages((prev) => [...prev, userMsg]);
    setQuestion('');
    setError('');
    setLastPayload(reqPayload);
    setIsSending(true);

    try {
      const reply = await sendChat(reqPayload);
      const botMsg = {
        id: `bot-${Date.now()}`,
        role: 'assistant',
        text: reply.answer,
        trace: reply,
      };
      setMessages((prev) => [...prev, botMsg]);
    } catch (err) {
      setError(err.message || 'Brew Buddy could not process your question right now.');
    } finally {
      setIsSending(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    submitQuestion(question);
  };

  const handleRetry = () => {
    if (!lastPayload || isSending) return;
    setError('');
    setIsSending(true);
    sendChat(lastPayload)
      .then((reply) => {
        setMessages((prev) => [
          ...prev,
          { id: `bot-${Date.now()}`, role: 'assistant', text: reply.answer, trace: reply },
        ]);
      })
      .catch((err) => {
        setError(err.message || 'Retry failed.');
      })
      .finally(() => {
        setIsSending(false);
      });
  };

  return (
    <div id="panel-brew-buddy" role="tabpanel" aria-labelledby="tab-brew-buddy" className="workspace-stack">
      <section className="cafe-card panel-card" aria-labelledby="brew-chat-heading">
        <div className="section-header">
          <div>
            <h2 id="brew-chat-heading" className="section-title">
              <SparkleBeanIcon size={24} />
              <span>Brew Buddy AI Assistant</span>
            </h2>
            <p className="section-desc">
              Cache → Skip-LLM Order Detector → BM25/Hinglish Top-3 KB → Small/Big Model Router.
            </p>
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
            {messages.length > 0 && (
              <button
                type="button"
                className="btn btn--sm"
                onClick={() => {
                  setMessages([]);
                  setError('');
                }}
              >
                Clear chat
              </button>
            )}
            <a href="#eval-lab-section" className="btn btn--primary btn--sm">
              Jump to Eval Lab ↓
            </a>
          </div>
        </div>

        {/* Country, Provider & Cache Controls */}
        <div className="controls-grid">
          <div className="control-group">
            <span className="control-label" id="country-toggle-label">
              Market / Localization
            </span>
            <div className="segmented" role="group" aria-labelledby="country-toggle-label">
              <button
                type="button"
                className="segmented-btn"
                aria-pressed={country === 'IN'}
                onClick={() => setCountry('IN')}
              >
                India (IN · ₹)
              </button>
              <button
                type="button"
                className="segmented-btn"
                aria-pressed={country === 'AE'}
                onClick={() => setCountry('AE')}
              >
                Dubai (AE · AED)
              </button>
            </div>
          </div>

          <div className="control-group">
            <label className="control-label" htmlFor="provider-select">
              LLM Provider
            </label>
            <select
              id="provider-select"
              className="cafe-select"
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
            >
              {[
                { id: 'groq', label: 'Groq (Primary)' },
                { id: 'gemini', label: 'Gemini' },
                { id: 'tokenrouter', label: 'TokenRouter (Fallback)' },
              ].map((opt) => {
                const ready = configuredProviders[opt.id];
                const suffix = ready === false ? ' · key missing' : '';
                return (
                  <option key={opt.id} value={opt.id}>
                    {opt.label}
                    {suffix}
                  </option>
                );
              })}
            </select>
          </div>

          <label className="checkbox-pill">
            <input
              type="checkbox"
              checked={bypassCache}
              onChange={(e) => setBypassCache(e.target.checked)}
            />
            <span>Bypass Cache</span>
          </label>
        </div>

        {/* Dynamic Country SLA Ribbon */}
        <div className="locale-ribbon" aria-live="polite">
          <span>
            <strong>{activeCountryCfg.name}:</strong> {activeCountryCfg.shipping_sla}
          </span>
          {activeCountryCfg.catalog_prices && (
            <span className="mono" style={{ fontSize: '0.78rem', fontWeight: 600 }}>
              6-pk {activeCountryCfg.catalog_prices.classic_cold_brew_6pk} · Beans{' '}
              {activeCountryCfg.catalog_prices.beans_250g}
            </span>
          )}
        </div>

        {/* Preset Quick-Ask Chips */}
        <div className="presets-wrap">
          <span className="presets-label">Quick-test scenarios (1 click):</span>
          <div className="chip-list">
            {PRESET_QUESTIONS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                className="preset-chip"
                disabled={isSending}
                onClick={() => submitQuestion(preset.question, preset.forceCountry || null)}
              >
                <span>{preset.label}</span>
              </button>
            ))}
          </div>
        </div>

        {/* Chat Thread */}
        <div
          ref={threadRef}
          className="chat-thread"
          role="log"
          aria-live="polite"
          aria-label="Conversation with Brew Buddy"
        >
          {messages.length === 0 && !isSending ? (
            <div className="chat-welcome">
              <img
                src="/assets/brew-buddy-mascot.jpg"
                alt="Brew Buddy cheerful illustrated coffee mug waving hello"
                className="mascot-avatar"
              />
              <div>
                <h3 style={{ fontSize: '1.2rem', marginBottom: '0.35rem' }}>
                  {activeCountryCfg.greeting}
                </h3>
                <p className="section-desc" style={{ maxWidth: '50ch' }}>
                  Pick a quick-test chip above or ask anything about Daily Brew recipes, storage,
                  caffeine, pregnancy safety, offers, Dubai delivery, or order tracking.
                </p>
              </div>
            </div>
          ) : (
            messages.map((msg) =>
              msg.role === 'user' ? (
                <div key={msg.id} className="chat-msg chat-msg--user">
                  <div className="chat-bubble chat-bubble--user">
                    <span className="badge" style={{ marginRight: '0.5rem', background: '#FFFDF9' }}>
                      {msg.country}
                    </span>
                    {msg.text}
                  </div>
                </div>
              ) : (
                <div key={msg.id} className="chat-msg chat-msg--assistant">
                  <div className="chat-bubble chat-bubble--assistant">
                    <div className="assistant-head">
                      <img
                        src="/assets/brew-buddy-mascot.jpg"
                        alt=""
                        className="mascot-avatar mascot-avatar--sm"
                      />
                      <span>Brew Buddy</span>
                    </div>
                    <MarkdownText text={msg.text} />
                  </div>
                  {msg.trace && <PipelineTraceChips trace={msg.trace} />}
                </div>
              )
            )
          )}

          {isSending && (
            <div className="chat-msg chat-msg--assistant" aria-busy="true">
              <div className="chat-bubble chat-bubble--assistant" style={{ minWidth: '240px' }}>
                <div className="assistant-head">
                  <img
                    src="/assets/brew-buddy-mascot.jpg"
                    alt=""
                    className="mascot-avatar mascot-avatar--sm"
                  />
                  <span>Brew Buddy is brewing…</span>
                </div>
                <div className="skeleton-line" style={{ width: '88%', marginBottom: '0.45rem' }} />
                <div className="skeleton-line" style={{ width: '64%' }} />
              </div>
            </div>
          )}
        </div>

        {error && (
          <div className="alert-box" role="alert" style={{ marginBottom: '1rem' }}>
            <span>{error}</span>
            <button type="button" className="btn btn--sm" onClick={handleRetry} disabled={isSending}>
              Retry
            </button>
          </div>
        )}

        {/* Composer */}
        <form className="chat-composer" onSubmit={handleSubmit}>
          <label htmlFor="chat-question-input" className="sr-only">
            Ask Brew Buddy a question
          </label>
          <input
            id="chat-question-input"
            type="text"
            className="cafe-input chat-composer-input"
            placeholder="Ask in English or Hinglish (e.g. cold brew kitne din chalega?)…"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            maxLength={1000}
            disabled={isSending}
          />
          <button
            type="submit"
            className="btn btn--primary"
            disabled={isSending || !question.trim()}
          >
            <SendPlaneIcon size={18} />
            <span>{isSending ? 'Sending…' : 'Ask Brew Buddy'}</span>
          </button>
        </form>
      </section>

      <EvalPanel />
    </div>
  );
}
