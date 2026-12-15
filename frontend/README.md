# FirstLight Frontend

Next.js 15 + TypeScript + Tailwind CSS + Recharts + Lucide dashboard for the FirstLight (OpsPilot) investigation platform. Branded "FirstLight" in the UI; the backend is **JWT-authenticated** — every API call carries a bearer token.

## Setup

```powershell
cd C:\Users\JahnviD\FirstLight\frontend
npm install
copy .env.local.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev                          # http://localhost:3002
```

Backend must be running: `cd ..\backend && .\.venv\Scripts\python -m uvicorn src.main:app --port 8000`

`NEXT_PUBLIC_API_URL` is **baked in at build time** — changing it requires a rebuild/restart of `next dev`.

## Auth & project model

- Register/login at `/register` + `/login` → JWT stored client-side; `is_admin` flag gates the legacy ShopPulse dashboard target.
- After login, `/projects` is the hub: create/edit/delete projects, configure 4 integrations per project (Prometheus, Loki, App Health, GitHub) with write-only credentials and live **Test Connection** probing, plus **Auto-detect** for metric capability mappings.
- The selected project (localStorage + `PROJECT_CHANGE_EVENT`) scopes Overview, Incidents, Infrastructure, Settings, and new investigations. No project → explicit empty states, no global data.

## Pages

| Route | Purpose |
|---|---|
| `/` | Public landing page |
| `/login`, `/register` | Auth (JWT) |
| `/dashboard` | Overview — engine/MCP health, project integrations, metric charts (classic 4-chart view when the project's Prometheus has ShopPulse metrics, else per-capability charts), recent investigations |
| `/projects`, `/projects/new` | Project CRUD + integration wizard (Prometheus/Loki/health/GitHub, auto-detect, test connection) |
| `/incidents` | Investigation list scoped to selected project, status/severity filters |
| `/investigations/new` | Investigation form — incident type, description, severity, window; locked to selected project |
| `/investigations/[id]` | Full report — root cause, confidence, symptoms, citations, timeline, recommendations, expandable evidence |
| `/infrastructure` | Selected project's integration statuses (admin sees legacy ShopPulse connector detail) |
| `/settings` | Selected project summary + backend connection info + safety model |

## Notes

- All data comes from the live backend via `src/lib/api.ts`; unavailable sources render explicit empty/unavailable states — nothing is fabricated.
- Light/dark theme via `useTheme` + `html[data-theme]` CSS remaps in `globals.css` — use remapped utilities (`bg-gray-950`, `text-gray-300`, `border-edge`), avoid hardcoded dark hex/opacity variants like `bg-gray-950/50` (not remapped).
- `experimental.cpus: 1` in `next.config.ts` works around a Windows dev-mode worker crash on dynamic routes.
- `npm run build` produces a production build (`npm start`); Docker image build uses `NEXT_PUBLIC_API_URL` as a build arg.
