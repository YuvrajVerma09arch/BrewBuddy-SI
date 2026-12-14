import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { fetchEvalResults } from '../api/client.js';
import { formatDateTime, formatInr, getRouteMeta } from '../utils/format.js';
import { ChartSparkIcon, CheckStampIcon, RefreshSpinIcon } from './Icons.jsx';
import { MarkdownText } from './MarkdownText.jsx';

export function EvalPanel() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [notReadyMessage, setNotReadyMessage] = useState('');
  const [error, setError] = useState('');
  const [routeFilter, setRouteFilter] = useState('all');
  const [expandedMap, setExpandedMap] = useState({});

  const loadEval = useCallback(async () => {
    setLoading(true);
    setError('');
    setNotReadyMessage('');
    try {
      const payload = await fetchEvalResults();
      setData(payload);
    } catch (err) {
      if (err.status === 404) {
        setNotReadyMessage(
          err.message ||
            'Benchmark report (eval/judge_report.json) has not finished generating yet.'
        );
      } else {
        setError(err.message || 'Unable to load evaluation results.');
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadEval();
  }, [loadEval]);

  const rows = data?.rows || [];
  const filteredRows = useMemo(() => {
    if (routeFilter === 'all') return rows;
    if (routeFilter === 'low_score') {
      return rows.filter((r) => !r.optimized?.judge?.good || !r.baseline?.judge?.good);
    }
    return rows.filter((r) => r.optimized?.route === routeFilter);
  }, [rows, routeFilter]);

  const toggleRow = (idx) => {
    setExpandedMap((prev) => ({ ...prev, [idx]: !prev[idx] }));
  };

  const summary = data?.summary;
  const baseline = summary?.baseline;
  const optimized = summary?.optimized;
  const savings = summary?.savings;
  const cacheProbe = summary?.cache_probe;

  return (
    <section
      id="eval-lab-section"
      className="cafe-card panel-card"
      aria-labelledby="eval-lab-heading"
    >
      <div className="section-header">
        <div>
          <h2 id="eval-lab-heading" className="section-title">
            <ChartSparkIcon size={24} />
            <span>Step 5 · Baseline vs. Mine Eval Lab</span>
          </h2>
          <p className="section-desc">
            15-question cold benchmark scored by LLM-as-a-judge plus live cache probe verification.
          </p>
        </div>

        <button
          type="button"
          className="btn btn--sm"
          onClick={loadEval}
          disabled={loading}
        >
          <RefreshSpinIcon size={15} />
          <span>{loading ? 'Loading…' : 'Refresh Eval'}</span>
        </button>
      </div>

      {loading && (
        <div aria-busy="true" aria-label="Loading evaluation results">
          <div className="kpi-grid">
            {[1, 2, 3, 4].map((n) => (
              <div key={n} className="skeleton-card" />
            ))}
          </div>
          <div className="skeleton-card" />
        </div>
      )}

      {!loading && notReadyMessage && (
        <div className="empty-state" role="status">
          <ChartSparkIcon size={32} />
          <h3>Evaluation Benchmark Not Ready Yet</h3>
          <p className="section-desc" style={{ maxWidth: '54ch' }}>
            {notReadyMessage} Run <code className="mono">python -m src.eval_runner</code> to
            generate <code className="mono">eval/judge_report.json</code>, then click Retry.
          </p>
          <button type="button" className="btn btn--primary btn--sm" onClick={loadEval}>
            <RefreshSpinIcon size={15} />
            <span>Retry Load</span>
          </button>
        </div>
      )}

      {!loading && error && (
        <div className="alert-box" role="alert">
          <span>Could not load evaluation report: {error}</span>
          <button type="button" className="btn btn--sm" onClick={loadEval}>
            Retry
          </button>
        </div>
      )}

      {!loading && data && baseline && optimized && savings && (
        <>
          <div className="trace-strip" style={{ marginBottom: '1rem' }}>
            <span className="trace-chip">
              Provider: <strong>{data.provider}</strong>
            </span>
            <span className="trace-chip">
              Judge: <span className="mono">{data.judge_model}</span>
            </span>
            <span className="trace-chip">
              Generated: {formatDateTime(data.generated_at)}
            </span>
          </div>

          {/* 4 KPI Comparison Cards */}
          <div className="kpi-grid">
            <article className="kpi-card">
              <div className="kpi-label">Avg Input Tokens</div>
              <div className="kpi-values">
                <span className="kpi-mine mono">{optimized.avg_input_tokens}</span>
                <span className="kpi-base">vs {baseline.avg_input_tokens} base</span>
              </div>
              <span className="kpi-delta">-{savings.input_token_reduction_pct}% tokens</span>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">Est. Cost / 1k Questions</div>
              <div className="kpi-values">
                <span className="kpi-mine mono">₹{optimized.est_cost_per_1k_inr}</span>
                <span className="kpi-base">vs ₹{baseline.est_cost_per_1k_inr} base</span>
              </div>
              <span className="kpi-delta">-{savings.cost_reduction_pct}% INR cost</span>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">Avg Latency</div>
              <div className="kpi-values">
                <span className="kpi-mine mono">{optimized.avg_latency_s}s</span>
                <span className="kpi-base">vs {baseline.avg_latency_s}s base</span>
              </div>
              <span className="kpi-delta">-{savings.latency_reduction_pct}% faster</span>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">LLM-Judge Quality</div>
              <div className="kpi-values">
                <span className="kpi-mine mono">
                  {optimized.good_answers}/{optimized.questions_count}
                </span>
                <span className="kpi-base">
                  vs {baseline.good_answers}/{baseline.questions_count} (avg{' '}
                  {baseline.avg_score}/5)
                </span>
              </div>
              <span className="kpi-delta">
                Delta: {savings.quality_delta >= 0 ? `+${savings.quality_delta}` : savings.quality_delta}{' '}
                good
              </span>
            </article>
          </div>

          {/* Cache Probe Proof + Route Breakdown + Formula */}
          <div className="eval-meta-grid">
            <div className="sub-box">
              <h3 className="sub-box-title">
                <CheckStampIcon size={18} />
                <span>Cache Probe &amp; Route Mix</span>
              </h3>

              {optimized.route_breakdown && (
                <div className="trace-strip" style={{ marginBottom: '0.75rem' }}>
                  {Object.entries(optimized.route_breakdown).map(([routeKey, count]) => {
                    const meta = getRouteMeta(routeKey);
                    return (
                      <span key={routeKey} className={`trace-chip ${meta.chipClass}`}>
                        {meta.label}: <strong className="mono">{count}</strong>
                      </span>
                    );
                  })}
                </div>
              )}

              {cacheProbe && (
                <div className="trace-strip">
                  <span className="trace-chip trace-chip--route-cache">
                    Exact repeat:{' '}
                    <strong className="mono">{cacheProbe.exact_result?.cache_hit}</strong> (
                    {cacheProbe.exact_result?.input_tokens} tok)
                  </span>
                  <span className="trace-chip trace-chip--route-cache">
                    Fuzzy paraphrase:{' '}
                    <strong className="mono">{cacheProbe.fuzzy_result?.cache_hit}</strong> (
                    {cacheProbe.fuzzy_result?.input_tokens} tok)
                  </span>
                  <span className="trace-chip">
                    Entity guard:{' '}
                    <strong className="mono">{cacheProbe.negative_guard_result?.cache_hit}</strong>{' '}
                    (no cross-match)
                  </span>
                </div>
              )}
            </div>

            <div className="sub-box">
              <h3 className="sub-box-title">INR Cost Accounting Formula</h3>
              <p className="section-desc" style={{ marginBottom: '0.5rem' }}>
                Conversion rate: <strong className="mono">1 USD = ₹{data.usd_to_inr}</strong>
              </p>
              <code className="formula-code">{data.cost_formula}</code>
            </div>
          </div>

          {/* Filter Pills for 15-Question Explorer */}
          <div className="filter-toolbar">
            <h3 style={{ fontSize: '1.1rem' }}>15-Question Judge Explorer</h3>
            <div className="filter-group" role="group" aria-label="Filter evaluation questions">
              {[
                { id: 'all', label: `All (${rows.length})` },
                { id: 'small_model', label: 'Small Model' },
                { id: 'big_model', label: 'Big Model' },
                { id: 'skip_llm_order_status', label: 'Skip-LLM' },
                { id: 'low_score', label: 'Needs Attention' },
              ].map((pill) => (
                <button
                  key={pill.id}
                  type="button"
                  className="filter-pill"
                  aria-pressed={routeFilter === pill.id}
                  onClick={() => setRouteFilter(pill.id)}
                >
                  {pill.label}
                </button>
              ))}
            </div>
          </div>

          {/* 15-Question Rows */}
          {filteredRows.length === 0 ? (
            <div className="empty-state">
              <p>No questions match the selected route filter.</p>
              <button
                type="button"
                className="btn btn--sm"
                onClick={() => setRouteFilter('all')}
              >
                Show all questions
              </button>
            </div>
          ) : (
            <div className="eval-rows">
              {filteredRows.map((row) => {
                const isOpen = Boolean(expandedMap[row.index]);
                const routeMeta = getRouteMeta(row.optimized?.route);
                const bGood = row.baseline?.judge?.good;
                const oGood = row.optimized?.judge?.good;
                return (
                  <article key={row.index} className="eval-row-card">
                    <div className="eval-row-summary">
                      <div>
                        <div className="eval-q-title">
                          <span className="mono">#{String(row.index).padStart(2, '0')}</span>{' '}
                          {row.question}
                        </div>
                        <div className="eval-expected">Expected: {row.expected}</div>
                      </div>

                      <div className="eval-metric-box">
                        <div>
                          <strong>Baseline</strong> ·{' '}
                          <span className={bGood ? 'badge badge--resolved' : 'badge badge--urgent'}>
                            {row.baseline?.judge?.score}/5 {bGood ? 'Good' : 'Weak'}
                          </span>
                        </div>
                        <div className="mono">
                          {row.baseline?.input_tokens} in / {row.baseline?.output_tokens} out ·{' '}
                          {formatInr(row.baseline?.est_cost_inr)}
                        </div>
                      </div>

                      <div className="eval-metric-box">
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem', alignItems: 'center' }}>
                          <span className={`trace-chip ${routeMeta.chipClass}`}>
                            {routeMeta.label}
                          </span>
                          <span className={oGood ? 'badge badge--resolved' : 'badge badge--urgent'}>
                            {row.optimized?.judge?.score}/5 {oGood ? 'Good' : 'Weak'}
                          </span>
                        </div>
                        <div className="mono">
                          {row.optimized?.input_tokens} in / {row.optimized?.output_tokens} out ·{' '}
                          {formatInr(row.optimized?.est_cost_inr)}
                        </div>
                      </div>

                      <button
                        type="button"
                        className="btn btn--sm"
                        aria-expanded={isOpen}
                        onClick={() => toggleRow(row.index)}
                      >
                        {isOpen ? 'Hide' : 'Inspect'}
                      </button>
                    </div>

                    {isOpen && (
                      <div className="eval-row-details">
                        <div className="eval-answer-pane">
                          <div style={{ fontWeight: 700, marginBottom: '0.4rem' }}>
                            Baseline Answer ({row.baseline?.latency_s}s)
                          </div>
                          <div style={{ margin: '0 0 0.6rem' }}>
                            <MarkdownText text={row.baseline?.answer} />
                          </div>
                          <div className="eval-expected">
                            <strong>Judge:</strong> {row.baseline?.judge?.reason}
                          </div>
                        </div>

                        <div className="eval-answer-pane">
                          <div style={{ fontWeight: 700, marginBottom: '0.4rem' }}>
                            Brew Buddy Answer ({row.optimized?.model}, {row.optimized?.latency_s}s)
                          </div>
                          <div style={{ margin: '0 0 0.6rem' }}>
                            <MarkdownText text={row.optimized?.answer} />
                          </div>
                          <div className="trace-strip" style={{ marginBottom: '0.45rem' }}>
                            <span className="trace-chip">
                              KB:{' '}
                              <span className="mono">
                                {row.optimized?.retrieved_ids?.length
                                  ? row.optimized.retrieved_ids.join(', ')
                                  : 'none'}
                              </span>
                            </span>
                            <span className="trace-chip">
                              skipped_llm:{' '}
                              <span className="mono">
                                {String(Boolean(row.optimized?.skipped_llm))}
                              </span>
                            </span>
                          </div>
                          <div className="eval-expected">
                            <strong>Judge:</strong> {row.optimized?.judge?.reason}
                          </div>
                        </div>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </>
      )}
    </section>
  );
}
