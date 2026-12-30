import React, { useState } from 'react';
import JobCard from './JobCard.jsx';
import { fmtCost, fmtNum, fmtTime, prettyLabel } from '../utils.js';

// Tiny safe markdown-lite: **bold**, line breaks, bullet lines. No raw HTML.
function renderContent(text) {
  if (!text) return null;
  const lines = String(text).split('\n');
  return lines.map((rawLine, li) => {
    const isBullet = /^\s*[-•*]\s+/.test(rawLine);
    const line = isBullet ? rawLine.replace(/^\s*[-•*]\s+/, '') : rawLine;
    const parts = line.split(/(\*\*[^*]+\*\*)/g).map((part, pi) =>
      part.startsWith('**') && part.endsWith('**')
        ? <strong key={pi}>{part.slice(2, -2)}</strong>
        : <React.Fragment key={pi}>{part}</React.Fragment>,
    );
    return (
      <span key={li} className={isBullet ? 'msg-line bullet' : 'msg-line'}>
        {isBullet ? <>• {parts}</> : parts}
        {li < lines.length - 1 && <br />}
      </span>
    );
  });
}

function ProfileCard({ profile }) {
  if (!profile) return null;
  return (
    <div className="profile-card" aria-label="Extracted resume profile">
      <h4>👤 {profile.name || 'Your profile'}</h4>
      {profile.email && <p className="muted small">{profile.email}</p>}
      {profile.summary && <p className="profile-summary">{profile.summary}</p>}
      <div className="profile-meta">
        {profile.experience_years != null && (
          <span>💼 {profile.experience_years} yrs experience</span>
        )}
        {Array.isArray(profile.education) && profile.education.length > 0 && (
          <span>🎓 {profile.education.join(' · ')}</span>
        )}
      </div>
      {Array.isArray(profile.skills) && profile.skills.length > 0 && (
        <div className="skill-chips" aria-label="Skills from resume">
          {profile.skills.map((s) => <span key={s} className="skill-chip">{s}</span>)}
        </div>
      )}
    </div>
  );
}

const FEEDBACK = [
  { rating: 'happy', icon: '😊', label: 'Happy with this answer' },
  { rating: 'neutral', icon: '😐', label: 'Neutral about this answer' },
  { rating: 'not_happy', icon: '🙁', label: 'Not happy with this answer' },
];

export default function MessageBubble({ message, onFeedback }) {
  const [showSources, setShowSources] = useState(false);
  const [showUsage, setShowUsage] = useState(false);
  const isUser = message.role === 'user';
  const usage = message.usage;
  const citations = Array.isArray(message.citations) ? message.citations : [];
  const jobs = Array.isArray(message.jobs) ? message.jobs : [];

  return (
    <div className={`msg-row ${isUser ? 'user' : 'assistant'}`}>
      <div className={`bubble ${isUser ? 'bubble-user' : 'bubble-assistant'} ${message.pending ? 'pending' : ''}`}>
        {!isUser && message.category && (
          <span className="category-chip">{prettyLabel(message.category)}</span>
        )}

        <div className="msg-content">{renderContent(message.content)}</div>

        {!isUser && <ProfileCard profile={message.profile} />}

        {!isUser && jobs.length > 0 && (
          <div className="job-list" aria-label="Matched jobs">
            {jobs.map((job, i) => <JobCard key={`${job.title}-${i}`} job={job} />)}
          </div>
        )}

        {!isUser && message.grounded != null && (
          <div className={`grounded ${message.grounded ? 'yes' : 'no'}`}>
            {message.grounded
              ? '✓ Grounded in the Alumnx knowledge base'
              : '⚠ Not found in the knowledge base — treat with care'}
          </div>
        )}

        {!isUser && citations.length > 0 && (
          <div className="sources">
            <button type="button" className="expand-btn" aria-expanded={showSources}
              onClick={() => setShowSources((v) => !v)}>
              📚 Sources ({citations.length}) {showSources ? '▴' : '▾'}
            </button>
            {showSources && (
              <ul className="source-list">
                {citations.map((c, i) => (
                  <li key={c.chunk_id || i}>
                    <strong>{c.section || 'Knowledge base'}</strong>
                    {c.score != null && <span className="muted"> · relevance {Number(c.score).toFixed(2)}</span>}
                    {c.snippet && <p>{c.snippet}</p>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        <div className="msg-footer">
          {!isUser && usage && (usage.total_tokens != null || usage.cost_usd != null) && (
            <button type="button" className="usage-chip" aria-expanded={showUsage}
              title="Token and cost breakdown"
              onClick={() => setShowUsage((v) => !v)}>
              {fmtNum(usage.total_tokens ?? ((usage.input_tokens || 0) + (usage.output_tokens || 0)))} tokens
              {' · '}{fmtCost(usage.cost_usd)}{usage.estimated ? ' est.' : ''} {showUsage ? '▴' : '▾'}
            </button>
          )}
          <span className="msg-time">
            {fmtTime(message.created_at)}
            {isUser && (
              <span className={`ticks ${message.pending ? '' : 'read'}`} aria-label={message.pending ? 'Sending' : 'Read'}>
                {message.pending ? '🕐' : '✓✓'}
              </span>
            )}
          </span>
        </div>

        {!isUser && usage && showUsage && (
          <div className="usage-breakdown">
            <div className="usage-row usage-head">
              <span>Stage</span><span>In</span><span>Out</span><span>Cost</span>
            </div>
            {(usage.stages || []).map((s, i) => (
              <div className="usage-row" key={`${s.stage}-${i}`}>
                <span>{prettyLabel(s.stage)}</span>
                <span>{fmtNum(s.input_tokens)}</span>
                <span>{fmtNum(s.output_tokens)}</span>
                <span>{fmtCost(s.cost_usd)}{s.estimated ? ' est.' : ''}</span>
              </div>
            ))}
            <div className="usage-row usage-total">
              <span>Total</span>
              <span>{fmtNum(usage.input_tokens)}</span>
              <span>{fmtNum(usage.output_tokens)}</span>
              <span>{fmtCost(usage.cost_usd)}{usage.estimated ? ' est.' : ''}</span>
            </div>
          </div>
        )}

        {!isUser && !message.pending && message.id && !String(message.id).startsWith('tmp') && (
          <div className="feedback" role="group" aria-label="Rate this answer">
            <span className="feedback-label">Was this helpful?</span>
            {FEEDBACK.map(({ rating, icon, label }) => (
              <button key={rating} type="button" aria-label={label} title={label}
                aria-pressed={message.feedback === rating}
                className={`feedback-btn ${message.feedback === rating ? 'selected' : ''}`}
                onClick={() => onFeedback(message.id, rating)}>
                {icon}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
