import React, { useEffect, useRef, useState } from 'react';
import MessageBubble from './MessageBubble.jsx';
import { fmtDateLabel } from '../utils.js';

const MAX_RESUME_BYTES = 10 * 1024 * 1024;

export default function ChatView({
  messages, suggestions, busy, typing, uploading, uploadProgress,
  loadingConversation, onSend, onUpload, onFeedback, onBack, toastError,
}) {
  const [draft, setDraft] = useState('');
  const scrollRef = useRef(null);
  const fileRef = useRef(null);
  const textareaRef = useRef(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  }, [messages, typing, uploading]);

  useEffect(() => {
    const ta = textareaRef.current;
    if (ta) {
      ta.style.height = 'auto';
      ta.style.height = `${Math.min(ta.scrollHeight, 140)}px`;
    }
  }, [draft]);

  const submit = () => {
    const text = draft.trim();
    if (!text || busy) return;
    setDraft('');
    onSend(text);
  };

  const handleFile = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    const okType = /\.(pdf|docx)$/i.test(file.name);
    if (!okType) {
      toastError('Please upload a PDF or DOCX resume.');
      return;
    }
    if (file.size > MAX_RESUME_BYTES) {
      toastError('Resume is too large — please keep it under 10 MB.');
      return;
    }
    if (file.size === 0) {
      toastError('That file looks empty. Please choose another resume.');
      return;
    }
    onUpload(file);
  };

  let lastDate = null;

  return (
    <section className="chat" aria-label="Chat with Alumnx AI Assistant">
      <header className="chat-header">
        <button type="button" className="back-btn" onClick={onBack} aria-label="Back to chat list">←</button>
        <div className="chat-avatar" aria-hidden="true">A</div>
        <div className="chat-header-text">
          <h2>Alumnx AI Assistant</h2>
          <p className={typing || uploading ? 'typing-status' : ''} aria-live="polite">
            {uploading
              ? `Reading your resume${uploadProgress != null && uploadProgress < 100 ? ` · uploading ${uploadProgress}%` : '…'}`
              : typing ? 'typing…' : 'online'}
          </p>
        </div>
        <span className="chat-header-badge" aria-hidden="true">FDE Talent Hunt</span>
      </header>

      <div className="chat-scroll" ref={scrollRef}>
        {loadingConversation ? (
          <div className="chat-skeleton" aria-label="Loading conversation">
            <div className="sk-bubble left" /><div className="sk-bubble right" /><div className="sk-bubble left short" />
          </div>
        ) : messages.length === 0 ? (
          <div className="empty-state">
            <div className="empty-logo" aria-hidden="true">A</div>
            <h2>Hi, I’m the Alumnx AI Assistant 👋</h2>
            <p>
              Ask me about Alumnx programs, the FDE Talent Hunt, fees, or placements —
              every answer is grounded in our knowledge base, with sources and token costs shown.
            </p>
            {suggestions.length > 0 && (
              <div className="suggestion-chips" aria-label="Suggested questions">
                {suggestions.map((s) => (
                  <button key={s} type="button" className="suggestion-chip"
                    disabled={busy} onClick={() => onSend(s)}>
                    {s}
                  </button>
                ))}
              </div>
            )}
            <button type="button" className="resume-cta" disabled={busy}
              onClick={() => fileRef.current?.click()}>
              📄 Upload your resume — get matched to jobs
            </button>
            <p className="muted small">PDF or DOCX, up to 10 MB. Matches are re-ranked against your skills.</p>
          </div>
        ) : (
          <>
            {messages.map((m) => {
              const label = fmtDateLabel(m.created_at);
              const showSep = label && label !== lastDate;
              lastDate = label || lastDate;
              return (
                <React.Fragment key={m.id}>
                  {showSep && <div className="date-sep" aria-hidden="true"><span>{label}</span></div>}
                  <MessageBubble message={m} onFeedback={onFeedback} />
                </React.Fragment>
              );
            })}
            {(typing || uploading) && (
              <div className="msg-row assistant" aria-label="Assistant is typing">
                <div className="bubble bubble-assistant typing-bubble">
                  <span className="typing-dots"><i /><i /><i /></span>
                  {uploading && (
                    <span className="upload-note">
                      Analysing resume &amp; matching jobs
                      {uploadProgress != null && uploadProgress < 100 ? ` (${uploadProgress}%)` : '…'}
                    </span>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {uploading && uploadProgress != null && (
        <div className="upload-bar" role="progressbar" aria-valuenow={uploadProgress}
          aria-valuemin="0" aria-valuemax="100" aria-label="Resume upload progress">
          <div style={{ width: `${uploadProgress}%` }} />
        </div>
      )}

      <div className="composer">
        <input ref={fileRef} type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          className="hidden-input" aria-label="Upload resume PDF or DOCX" onChange={handleFile} />
        <button type="button" className="attach-btn" disabled={busy}
          aria-label="Attach resume (PDF or DOCX)" title="Attach resume (PDF or DOCX)"
          onClick={() => fileRef.current?.click()}>
          📎
        </button>
        <label className="sr-only" htmlFor="composer-input">Message Alumnx AI Assistant</label>
        <textarea id="composer-input" ref={textareaRef} rows="1" value={draft}
          placeholder="Message Alumnx AI Assistant…"
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              submit();
            }
          }} />
        <button type="button" className="send-btn" onClick={submit}
          disabled={busy || !draft.trim()} aria-label="Send message" title="Send (Enter)">
          {busy ? <span className="spinner" aria-hidden="true" /> : '➤'}
        </button>
      </div>
      <p className="composer-hint">Enter to send · Shift+Enter for a new line · 📎 to match your resume to jobs</p>
    </section>
  );
}
