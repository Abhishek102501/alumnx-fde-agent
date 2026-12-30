import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api.js';
import { fmtCost, fmtNum, fmtRelative, prettyLabel } from '../utils.js';

const COLORS = ['#00a884', '#53bdeb', '#f0b429', '#e26ee5', '#ff7a59', '#7ee787', '#8696a0'];

function Donut({ segments, centerLabel }) {
  const total = segments.reduce((a, s) => a + s.value, 0);
  const r = 42;
  const circ = 2 * Math.PI * r;
  let offset = 0;
  return (
    <div className="donut-wrap">
      <svg width="120" height="120" viewBox="0 0 120 120" role="img"
        aria-label={segments.map((s) => `${s.label}: ${s.value}`).join(', ')}>
        <circle cx="60" cy="60" r={r} fill="none" stroke="rgba(255,255,255,.08)" strokeWidth="16" />
        {total > 0 && segments.map((s) => {
          const frac = s.value / total;
          const dash = `${frac * circ} ${circ}`;
          const el = (
            <circle key={s.label} cx="60" cy="60" r={r} fill="none" stroke={s.color}
              strokeWidth="16" strokeDasharray={dash}
              strokeDashoffset={-offset * circ} transform="rotate(-90 60 60)" />
          );
          offset += frac;
          return el;
        })}
        <text x="60" y="58" textAnchor="middle" className="donut-total">{fmtNum(total)}</text>
        <text x="60" y="76" textAnchor="middle" className="donut-sub">{centerLabel}</text>
      </svg>
      <ul className="legend">
        {segments.map((s) => (
          <li key={s.label}>
            <i style={{ background: s.color }} aria-hidden="true" />
            {s.label}
            <strong>{fmtNum(s.value)}{total ? ` (${Math.round((s.value / total) * 100)}%)` : ''}</strong>
          </li>
        ))}
      </ul>
    </div>
  );
}

function BarRows({ rows, valueFmt }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  if (rows.length === 0) return <p className="muted empty-note">No data yet.</p>;
  return (
    <div className="bar-rows">
      {rows.map((r, i) => (
        <div className="bar-row" key={r.label}>
          <span className="bar-label" title={r.label}>{r.label}</span>
          <div className="bar-track" role="img" aria-label={`${r.label}: ${valueFmt(r.value)}`}>
            <div className="bar-fill" style={{ width: `${(r.value / max) * 100}%`, background: COLORS[i % COLORS.length] }} />
          </div>
          <span className="bar-value">{valueFmt(r.value)}</span>
        </div>
      ))}
    </div>
  );
}

function DailyChart({ daily }) {
  if (!daily?.length) return <p className="muted empty-note">No daily activity yet — ask a question in Chat.</p>;
  const max = Math.max(1, ...daily.map((d) => d.questions || 0));
  const W = 640; const H = 180; const pad = 28;
  const bw = (W - pad * 2) / daily.length;
  return (
    <div className="daily-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img"
        aria-label={`Daily questions: ${daily.map((d) => `${d.date} ${d.questions}`).join(', ')}`}>
        {daily.map((d, i) => {
          const h = ((d.questions || 0) / max) * (H - pad * 2);
          const x = pad + i * bw + bw * 0.18;
          const y = H - pad - h;
          return (
            <g key={d.date}>
              <rect x={x} y={y} width={bw * 0.64} height={Math.max(h, 2)} rx="4" fill="#00a884">
                <title>{`${d.date}: ${d.questions} questions, ${fmtNum(d.tokens)} tokens, ${fmtCost(d.cost_usd)}`}</title>
              </rect>
              <text x={x + bw * 0.32} y={y - 6} textAnchor="middle" className="chart-num">{d.questions}</text>
              {(daily.length <= 14 || i % Math.ceil(daily.length / 14) === 0) && (
                <text x={x + bw * 0.32} y={H - 8} textAnchor="middle" className="chart-label">
                  {String(d.date).slice(5)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export default function Analytics({ toastError, onBack }) {
  const [summary, setSummary] = useState(null);
  const [convs, setConvs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, c] = await Promise.all([api.analyticsSummary(), api.analyticsConversations()]);
      setSummary(s);
      setConvs(c.conversations || []);
    } catch (e) {
      setError(e.message);
      toastError(`Analytics failed to load: ${e.message}`);
    } finally {
      setLoading(false);
    }
  }, [toastError]);

  useEffect(() => { load(); }, [load]);

  const totals = summary?.totals || {};
  const human = summary?.human_feedback || { happy: 0, neutral: 0, not_happy: 0, total: 0 };
  const ai = summary?.ai_sentiment || { positive: 0, neutral: 0, negative: 0, total: 0 };

  return (
    <section className="analytics" aria-label="Analytics dashboard">
      <header className="analytics-header">
        <button type="button" className="back-btn" onClick={onBack} aria-label="Back to chat list">←</button>
        <div>
          <h2>📊 Analytics</h2>
          <p>Usage, token cost, categories and sentiment — human vs AI, kept separate.</p>
        </div>
        <button type="button" className="refresh-btn" onClick={load} disabled={loading}>
          {loading ? <span className="spinner" aria-hidden="true" /> : '↻'} Refresh
        </button>
      </header>

      <div className="analytics-scroll">
        {loading && !summary ? (
          <div className="kpi-grid" aria-label="Loading analytics">
            {[1, 2, 3, 4, 5].map((i) => <div key={i} className="kpi-card skeleton-card"><div className="sk sk-line w60" /><div className="sk sk-line w40 big" /></div>)}
          </div>
        ) : error && !summary ? (
          <div className="panel error-panel">
            <h3>Couldn’t load analytics</h3>
            <p className="muted">{error}</p>
            <button type="button" className="refresh-btn" onClick={load}>Retry</button>
          </div>
        ) : (
          <>
            <div className="kpi-grid">
              {[
                { label: 'Conversations', value: fmtNum(totals.conversations), icon: '💬' },
                { label: 'Questions', value: fmtNum(totals.questions), icon: '❓' },
                { label: 'Total tokens', value: fmtNum(totals.total_tokens), icon: '🪙', sub: `${fmtNum(totals.input_tokens)} in · ${fmtNum(totals.output_tokens)} out` },
                { label: 'Total cost', value: fmtCost(totals.total_cost_usd), icon: '💲' },
                { label: 'Avg cost / question', value: fmtCost(totals.avg_cost_per_question_usd), icon: '📉' },
              ].map((k) => (
                <div className="kpi-card" key={k.label}>
                  <span className="kpi-icon" aria-hidden="true">{k.icon}</span>
                  <span className="kpi-value">{k.value}</span>
                  <span className="kpi-label">{k.label}</span>
                  {k.sub && <span className="kpi-sub">{k.sub}</span>}
                </div>
              ))}
            </div>

            <div className="panel-grid">
              <div className="panel sentiment-human">
                <h3>🧑 Human Provided</h3>
                <p className="panel-sub">Feedback tapped by users on answers (😊 / 😐 / 🙁). This is ground truth.</p>
                <Donut centerLabel="ratings" segments={[
                  { label: 'Happy', value: human.happy || 0, color: '#00a884' },
                  { label: 'Neutral', value: human.neutral || 0, color: '#f0b429' },
                  { label: 'Not happy', value: human.not_happy || 0, color: '#ea4335' },
                ]} />
              </div>

              <div className="panel sentiment-ai">
                <h3>🤖 AI Evaluated</h3>
                <p className="panel-sub">Sentiment inferred by the model from each user message. Shown separately — never mixed with human feedback.</p>
                <Donut centerLabel="messages" segments={[
                  { label: 'Positive', value: ai.positive || 0, color: '#53bdeb' },
                  { label: 'Neutral', value: ai.neutral || 0, color: '#8696a0' },
                  { label: 'Negative', value: ai.negative || 0, color: '#e26ee5' },
                ]} />
              </div>
            </div>

            <div className="panel-grid">
              <div className="panel">
                <h3>Question categories</h3>
                <BarRows valueFmt={fmtNum}
                  rows={(summary?.categories || []).map((c) => ({ label: prettyLabel(c.category), value: c.count }))} />
              </div>
              <div className="panel">
                <h3>Daily activity</h3>
                <p className="panel-sub">Questions per day (hover a bar for tokens &amp; cost).</p>
                <DailyChart daily={summary?.daily || []} />
              </div>
            </div>

            <div className="panel-grid">
              <div className="panel">
                <h3>Tokens by stage</h3>
                {(summary?.token_by_stage || []).length === 0 ? (
                  <p className="muted empty-note">No token usage recorded yet.</p>
                ) : (
                  <div className="table-wrap">
                    <table>
                      <thead><tr><th>Stage</th><th>Input</th><th>Output</th><th>Cost</th></tr></thead>
                      <tbody>
                        {summary.token_by_stage.map((s) => (
                          <tr key={s.stage}>
                            <td>{prettyLabel(s.stage)}</td>
                            <td>{fmtNum(s.input_tokens)}</td>
                            <td>{fmtNum(s.output_tokens)}</td>
                            <td>{fmtCost(s.cost_usd)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                <BarRows valueFmt={(v) => `${fmtNum(v)} tok`}
                  rows={(summary?.token_by_stage || []).map((s) => ({
                    label: prettyLabel(s.stage),
                    value: (s.input_tokens || 0) + (s.output_tokens || 0),
                  }))} />
              </div>

              <div className="panel">
                <h3>Top questions</h3>
                {(summary?.top_questions || []).length === 0 ? (
                  <p className="muted empty-note">No questions yet.</p>
                ) : (
                  <ol className="top-questions">
                    {summary.top_questions.map((q, i) => (
                      <li key={`${q.question}-${i}`}>
                        <span>{q.question}</span>
                        <span className="count-pill">×{fmtNum(q.count)}</span>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            </div>

            <div className="panel">
              <h3>Per-conversation analytics</h3>
              {convs.length === 0 ? (
                <p className="muted empty-note">No conversations yet — start one in Chat.</p>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr><th>Conversation</th><th>Started</th><th>Msgs</th><th>Questions</th><th>Tokens</th><th>Cost</th><th>🧑 Human</th><th>🤖 AI sentiment</th></tr>
                    </thead>
                    <tbody>
                      {convs.map((c) => (
                        <tr key={c.id}>
                          <td className="conv-cell">{c.title || 'Untitled'}</td>
                          <td>{fmtRelative(c.created_at)}</td>
                          <td>{fmtNum(c.message_count)}</td>
                          <td>{fmtNum(c.questions)}</td>
                          <td>{fmtNum(c.tokens)}</td>
                          <td>{fmtCost(c.cost_usd)}</td>
                          <td>{c.human_feedback ? `😊${c.human_feedback.happy || 0} 😐${c.human_feedback.neutral || 0} 🙁${c.human_feedback.not_happy || 0}` : '—'}</td>
                          <td>{c.ai_sentiment ? `+${c.ai_sentiment.positive || 0} · ${c.ai_sentiment.neutral || 0} · −${c.ai_sentiment.negative || 0}` : '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  );
}
