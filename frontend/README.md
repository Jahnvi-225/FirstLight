# OpsPilot Frontend

Next.js 15 + TypeScript + Tailwind CSS + Recharts + Lucide dashboard for the OpsPilot investigation platform. Local development only — the backend is unauthenticated.

## Setup

```powershell
cd C:\Users\JahnviD\FirstLight\frontend
npm install
copy .env.local.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev                          # http://localhost:3002
```

Backend must be running: `cd ..\backend && .\.venv\Scripts\python -m uvicorn src.main:app --port 8000`

## Pages

| Route | Purpose |
|---|---|
| `/` | Overview — engine/MCP health, connector status, 4 live Prometheus charts (request rate, error rate, p95 latency, DB pool wait), recent investigations, ShopPulse health, recent commits |
| `/incidents` | Incident list w/ type + status filters, pagination |
| `/investigations` | Investigation history (persisted) |
| `/investigations/new` | Manual investigation form → `POST /api/v1/investigations` |
| `/investigations/[id]` | Full report — root cause, confidence, symptoms, citations, timeline, recommendations, expandable evidence |
| `/infrastructure` | Connector health + ShopPulse health details/build/active faults |
| `/integrations` | All connector health endpoints, GitHub repo + commits, MCP/engine status |
| `/settings` | Config display + safety model notes |

## Notes

- All data comes from the live backend via `src/lib/api.ts`; unavailable sources render explicit empty/unavailable states — nothing is fabricated.
- `experimental.cpus: 1` in `next.config.ts` works around a Windows dev-mode worker crash on dynamic routes.
- `npm run build` produces a production build (`npm start`).
