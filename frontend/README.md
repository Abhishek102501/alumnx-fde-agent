# Alumnx FDE Agent — Frontend

Premium WhatsApp-style web chat for Alumnx AI Labs, with resume→job matching
and an analytics dashboard (human feedback vs AI-evaluated sentiment kept
separate, token/cost by stage).

**Stack:** React 18 + Vite, plain CSS, inline SVG charts. No chart library,
no Tailwind. Dependencies: `react`, `react-dom` (+ `vite`,
`@vitejs/plugin-react` for dev/build).

## Run (dev)

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

The backend must be running on `http://localhost:8000`; Vite proxies
`/api/*` to it (see `vite.config.js`).

## Build (production)

```bash
npm run build      # outputs dist/
npm run preview    # optional local preview of the build
```

In production the app calls same-origin relative `/api/*` URLs, so serve
`dist/` from the backend (or any static host behind the same origin as the API).

## Structure

- `src/App.jsx` — state, conversation lifecycle, toasts, mobile navigation
- `src/api.js` — API client coded to the backend contract (XHR for resume
  upload progress)
- `src/components/Sidebar.jsx` — branding, status badges, history, Chat/Analytics toggle
- `src/components/ChatView.jsx` — WhatsApp-style chat, empty state, composer, resume upload
- `src/components/MessageBubble.jsx` — citations, grounded indicator, token/cost
  chip with stage breakdown, feedback, profile + job cards
- `src/components/JobCard.jsx` — match-score ring, skills, reasons, Apply link, demo badge
- `src/components/Analytics.jsx` — KPIs, category/daily/stage charts, human vs AI
  sentiment donuts, top questions, per-conversation table
- `src/styles.css` — dark WhatsApp theme, responsive, custom scrollbars

## Notes / contract assumptions

- New chats are lazy-created on first send/upload so empty conversations
  don't pollute history or analytics.
- Resume upload renders the returned `profile` and `jobs` on the assistant
  message (falling back to `assistant_message.jobs` when present).
- `match_score` is accepted on either a 0–1 or 0–100 scale.
- Per-conversation analytics `human_feedback` / `ai_sentiment` are expected
  as objects shaped like the summary's.
