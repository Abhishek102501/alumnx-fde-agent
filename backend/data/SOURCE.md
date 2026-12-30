# Knowledge base source

- Source document: https://docs.google.com/document/d/12lz4L7rbOod86ouZ_ir5pd_uwySbnuw6uUKwNaZcd84
- Snapshot file: `knowledge_base.txt` (plain-text export of the document above)
- Fetched: 2026-12-30
- Default export URL used by the backend (`KB_SOURCE_URL`):
  `https://docs.google.com/document/d/12lz4L7rbOod86ouZ_ir5pd_uwySbnuw6uUKwNaZcd84/export?format=txt`

## Re-ingesting

Call `POST /api/kb/reingest`. If `ADMIN_TOKEN` is set in the environment, send it
as the `X-Admin-Token` header. The backend fetches `KB_SOURCE_URL`, validates the
payload, atomically replaces `knowledge_base.txt`, and rebuilds the BM25 index.
On fetch failure it returns 502 and keeps the previous snapshot/index untouched.

To re-ingest manually instead, download the export URL above over
`knowledge_base.txt` and restart the backend (the index is built at startup).
