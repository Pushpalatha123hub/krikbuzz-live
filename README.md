# Krikbuzz Live

Real-time cricket match centre. FastAPI + WebSockets + PostgreSQL/SQLite + React (Vite) + Groq LLM.

## Run locally
```bash
# 1) backend  (http://localhost:8000, API docs at /docs)
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # optional; export the variables or set them in your shell
# add GROQ_API_KEY to .env (optional). Without it AI uses safe fallbacks
uvicorn app.main:app --reload

# 2) frontend (http://localhost:5173)
cd frontend && npm install && npm run dev
```
Settings are read from `backend/.env`. Set `JWT_SECRET` and `ADMIN_PASSWORD` there (or in your host) before first start. Admin email: `admin@krikbuzz.com` (`ADMIN_EMAIL`).
Upgrading from an older copy: delete `krikbuzz.db` to reset old demo data and the old admin password.
Postgres: set `DATABASE_URL=postgresql+psycopg2://user:pass@host:5432/krikbuzz`.

## Deploy (one service)
`cd frontend && npm run build`, then run `uvicorn app.main:app --host 0.0.0.0 --port $PORT` from `backend/`.
FastAPI serves `frontend/dist` itself. Use Railway / Fly.io / a VPS (avoid hosts that sleep).

## Tests
`cd backend && python -m pytest` (scoreboard, scoring, rate limiter, number guard, full API contract, WS replay).
Load test: `python scripts/load_test.py wss://YOUR-HOST/ws?matchId=demo` (50 fans).

## Code map
| File | What it does |
|---|---|
| `backend/app/main.py` | routes, auth, WebSocket hub, simulator, predictions, chat |
| `backend/app/core.py` | pure logic: scoreboard, bucket scoring, rate limiter |
| `backend/app/ai.py` | commentary, Ask the match, moderation, number guard |
| `backend/app/db.py` | tables |
| `frontend/src/useMatchSocket.js` | WebSocket + reconnect + de-dup |
| `frontend/src/App.jsx`, `styles.css` | all screens and styling |

## Real live matches
Set the keys for ONE provider and restart: Roanuz = `ROANUZ_PROJECT_KEY` + `ROANUZ_API_KEY`; CricketData.org = `CRICKET_API_KEY`. Poll interval: `LIVE_POLL_SECONDS` (default 120 for Roanuz, 900 for CricAPI). Open `/api/live?debug=1` to see one raw match from the provider.

## Walkthrough answers
1. **Reconnect:** client sends `since=<last seq>`. Server subscribes to live events first, replays `seq > since` from the DB in order, then goes live, skipping any seq already sent.
2. **AI inventing stats:** "Ask the match" answers are written by code from stored balls; the LLM only picks which answer fits. Commentary sees one ball, and a guard rejects wrong numbers, names or boundary/wicket claims (it cannot catch every false statement).
3. **100,000 fans:** single-process fan-out and socket limits break first, then reconnect storms on the DB. Fix: many WS instances behind a load balancer + Redis pub/sub, serialise once, replay from a Redis ring buffer, cache leaderboard, queue LLM calls, Redis rate limiter.

## Not done yet (next steps)
Redis pub/sub (G1), innings summary endpoint (`ai.innings_summary` is written but not wired), PWA/push notifications.
