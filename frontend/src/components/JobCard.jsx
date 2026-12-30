import React from 'react';
import { normalizeScore } from '../utils.js';

function ScoreRing({ pct }) {
  const r = 16;
  const circ = 2 * Math.PI * r;
  const filled = (pct / 100) * circ;
  const color = pct >= 75 ? '#00a884' : pct >= 50 ? '#f0b429' : '#8696a0';
  return (
    <div className="score-ring" role="img" aria-label={`Match score ${pct} percent`}>
      <svg width="44" height="44" viewBox="0 0 44 44">
        <circle cx="22" cy="22" r={r} fill="none" stroke="rgba(255,255,255,.12)" strokeWidth="4" />
        <circle cx="22" cy="22" r={r} fill="none" stroke={color} strokeWidth="4"
          strokeLinecap="round" strokeDasharray={`${filled} ${circ}`}
          transform="rotate(-90 22 22)" />
      </svg>
      <span className="score-num" style={{ color }}>{pct}%</span>
    </div>
  );
}

export default function JobCard({ job }) {
  const pct = normalizeScore(job.match_score);
  const isDemo = job.source === 'demo';
  return (
    <article className="job-card">
      <div className="job-head">
        <div className="job-title-block">
          <h4>{job.title || 'Untitled role'}</h4>
          <p className="job-company">
            {[job.company, job.location].filter(Boolean).join(' · ') || 'Alumnx partner'}
          </p>
        </div>
        {pct != null && <ScoreRing pct={pct} />}
      </div>

      {isDemo && <span className="demo-badge">Demo data — MCP not connected</span>}

      {job.description && <p className="job-desc">{job.description}</p>}

      {Array.isArray(job.matched_skills) && job.matched_skills.length > 0 && (
        <div className="skill-chips" aria-label="Matched skills">
          {job.matched_skills.map((s) => <span key={s} className="skill-chip">{s}</span>)}
        </div>
      )}

      {Array.isArray(job.match_reasons) && job.match_reasons.length > 0 && (
        <ul className="match-reasons">
          {job.match_reasons.map((r, i) => <li key={i}>{r}</li>)}
        </ul>
      )}

      {job.url && (
        <a className="apply-btn" href={job.url} target="_blank" rel="noopener noreferrer">
          Apply ↗
        </a>
      )}
    </article>
  );
}
