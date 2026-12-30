import React, { useCallback, useEffect, useRef, useState } from 'react';
import Sidebar from './components/Sidebar.jsx';
import ChatView from './components/ChatView.jsx';
import Analytics from './components/Analytics.jsx';
import { api } from './api.js';
import { tempId } from './utils.js';

const FALLBACK_SUGGESTIONS = [
  'What is the FDE Talent Hunt?',
  'What programs does Alumnx offer?',
  'How does placement support work?',
  'What are the fees and payment options?',
];

export default function App() {
  const [view, setView] = useState('chat');
  const [mobileShowMain, setMobileShowMain] = useState(false);
  const [conversations, setConversations] = useState([]);
  const [loadingConvs, setLoadingConvs] = useState(true);
  const [activeId, setActiveId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [status, setStatus] = useState(null);
  const [statusError, setStatusError] = useState(false);
  const [suggestions, setSuggestions] = useState(FALLBACK_SUGGESTIONS);
  const [typing, setTyping] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(null);
  const [toasts, setToasts] = useState([]);
  const activeIdRef = useRef(null);
  activeIdRef.current = activeId;

  const toast = useCallback((message, action) => {
    const id = tempId('toast');
    setToasts((t) => [...t.slice(-2), { id, message, action }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 7000);
  }, []);
  const toastError = useCallback((m) => toast(m), [toast]);

  const refreshConversations = useCallback(async () => {
    try {
      const data = await api.listConversations();
      setConversations(data.conversations || []);
    } catch {
      /* sidebar keeps last known list; status badge shows offline */
    }
  }, []);

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await api.status());
      setStatusError(false);
    } catch {
      setStatusError(true);
    }
  }, []);

  useEffect(() => {
    (async () => {
      setLoadingConvs(true);
      await Promise.allSettled([
        refreshConversations(),
        loadStatus(),
        api.suggestions()
          .then((d) => { if (d.suggestions?.length) setSuggestions(d.suggestions); })
          .catch(() => {}),
      ]);
      setLoadingConvs(false);
    })();
  }, [refreshConversations, loadStatus]);

  const openMain = (v) => { setView(v); setMobileShowMain(true); };

  const handleNewChat = () => {
    // Lazy-create: the conversation is only created on first send/upload,
    // so empty chats never pollute history or analytics.
    setActiveId(null);
    setMessages([]);
    openMain('chat');
  };

  const handleSelect = async (id) => {
    setActiveId(id);
    openMain('chat');
    setLoadingConversation(true);
    try {
      const data = await api.getConversation(id);
      if (activeIdRef.current === id) setMessages(data.messages || []);
    } catch (e) {
      toast(`Couldn’t load that conversation: ${e.message}`, { label: 'Retry', fn: () => handleSelect(id) });
      setMessages([]);
    } finally {
      setLoadingConversation(false);
    }
  };

  const handleDelete = async (conv) => {
    if (!window.confirm(`Delete “${conv.title || 'this conversation'}”? This cannot be undone.`)) return;
    try {
      await api.deleteConversation(conv.id);
      setConversations((cs) => cs.filter((c) => c.id !== conv.id));
      if (activeId === conv.id) { setActiveId(null); setMessages([]); }
      toast('Conversation deleted.');
    } catch (e) {
      toast(`Delete failed: ${e.message}`);
    }
  };

  const ensureConversation = async (titleHint) => {
    if (activeIdRef.current) return activeIdRef.current;
    const conv = await api.createConversation(titleHint?.slice(0, 60));
    setActiveId(conv.id);
    activeIdRef.current = conv.id;
    setConversations((cs) => [conv, ...cs]);
    return conv.id;
  };

  const handleSend = async (content) => {
    const optimistic = {
      id: tempId(), role: 'user', content,
      created_at: new Date().toISOString(), pending: true, citations: [],
    };
    setMessages((m) => [...m, optimistic]);
    setTyping(true);
    try {
      const convId = await ensureConversation(content);
      const data = await api.sendMessage(convId, content);
      setMessages((m) => {
        const without = m.filter((x) => x.id !== optimistic.id);
        const next = [...without];
        if (data.user_message) next.push(data.user_message);
        else next.push({ ...optimistic, pending: false });
        if (data.assistant_message) {
          next.push({
            ...data.assistant_message,
            usage: data.assistant_message.usage || data.usage,
            category: data.assistant_message.category || data.category,
            grounded: data.assistant_message.grounded ?? data.grounded,
          });
        }
        return next;
      });
      refreshConversations();
    } catch (e) {
      setMessages((m) => m.filter((x) => x.id !== optimistic.id));
      toast(`Message failed: ${e.message}`, { label: 'Retry', fn: () => handleSend(content) });
    } finally {
      setTyping(false);
    }
  };

  const handleUpload = async (file) => {
    const optimistic = {
      id: tempId(), role: 'user',
      content: `📄 Uploaded my resume: ${file.name}\nPlease match me to suitable jobs.`,
      created_at: new Date().toISOString(), pending: true, citations: [],
    };
    setMessages((m) => [...m, optimistic]);
    setUploading(true);
    setUploadProgress(0);
    try {
      const convId = await ensureConversation(`Resume match — ${file.name}`);
      const data = await api.uploadResume(convId, file, setUploadProgress);
      setUploadProgress(100);
      setMessages((m) => {
        const next = m.map((x) => (x.id === optimistic.id ? { ...x, pending: false } : x));
        const assistant = data.assistant_message || {
          id: tempId(), role: 'assistant',
          content: 'Here are the roles that match your resume:',
          created_at: new Date().toISOString(), citations: [],
        };
        next.push({
          ...assistant,
          profile: data.profile,
          jobs: assistant.jobs?.length ? assistant.jobs : (data.jobs || []),
          jobs_mode: data.jobs_mode,
          usage: assistant.usage || data.usage,
        });
        return next;
      });
      if (data.jobs_error) toast(`Job search note: ${data.jobs_error}`);
      refreshConversations();
      loadStatus();
    } catch (e) {
      setMessages((m) => m.filter((x) => x.id !== optimistic.id));
      toast(`Resume upload failed: ${e.message}`, { label: 'Retry', fn: () => handleUpload(file) });
    } finally {
      setUploading(false);
      setTimeout(() => setUploadProgress(null), 600);
    }
  };

  const handleFeedback = async (messageId, rating) => {
    const prev = messages.find((m) => m.id === messageId)?.feedback;
    setMessages((m) => m.map((x) => (x.id === messageId ? { ...x, feedback: rating } : x)));
    try {
      await api.feedback(messageId, rating);
    } catch (e) {
      setMessages((m) => m.map((x) => (x.id === messageId ? { ...x, feedback: prev } : x)));
      toast(`Feedback failed: ${e.message}`);
    }
  };

  const busy = typing || uploading;

  return (
    <div className={`app ${mobileShowMain ? 'mobile-main' : 'mobile-list'}`}>
      <Sidebar
        view={view}
        setView={openMain}
        conversations={conversations}
        activeId={activeId}
        loading={loadingConvs}
        status={status}
        statusError={statusError}
        onNewChat={handleNewChat}
        onSelect={handleSelect}
        onDelete={handleDelete}
      />
      <main className="main">
        {view === 'analytics' ? (
          <Analytics toastError={toastError} onBack={() => setMobileShowMain(false)} />
        ) : (
          <ChatView
            messages={messages}
            suggestions={suggestions}
            busy={busy}
            typing={typing}
            uploading={uploading}
            uploadProgress={uploadProgress}
            loadingConversation={loadingConversation}
            onSend={handleSend}
            onUpload={handleUpload}
            onFeedback={handleFeedback}
            onBack={() => setMobileShowMain(false)}
            toastError={toastError}
          />
        )}
      </main>

      <div className="toasts" aria-live="assertive">
        {toasts.map((t) => (
          <div key={t.id} className="toast" role="alert">
            <span>{t.message}</span>
            {t.action && (
              <button type="button" onClick={() => {
                setToasts((x) => x.filter((y) => y.id !== t.id));
                t.action.fn();
              }}>{t.action.label}</button>
            )}
            <button type="button" aria-label="Dismiss"
              onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))}>✕</button>
          </div>
        ))}
      </div>
    </div>
  );
}
