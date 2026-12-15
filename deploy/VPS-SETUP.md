# Deploying FirstLight to a single VPS

One docker host runs **FirstLight only**: backend (API + embedded investigation worker) and the Next.js frontend. Monitored systems — Prometheus, Loki, application health endpoints, GitHub — are **external**; each project supplies its own integration URLs in the UI. Nothing monitoring-related needs to run on this host.

## 1. One-time VPS setup (Ubuntu)

```bash
# Docker + compose plugin
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER   # re-login after this

# App directory
sudo mkdir -p /opt/firstlight && sudo chown $USER /opt/firstlight
cd /opt/firstlight
git clone https://github.com/Jahnvi-225/FirstLight.git .

# Env file (never commit!)
cp .env.production.example .env
nano .env    # fill every value - see comments inside
```

## 2. First deploy

```bash
docker compose -f docker-compose.prod.yml --env-file .env up -d --build
```

First build takes several minutes (pip + npm). Backend runs `alembic upgrade head` automatically on start.

## 3. Verify

```bash
docker compose -f docker-compose.prod.yml ps     # both healthy?
curl http://localhost:8000/health                # backend
curl http://localhost:3002                       # frontend
```

Log in at `http://<vps>:3002` → **Projects → Add Project** → enter your monitoring stack's URLs (Prometheus, Loki, app health, GitHub) → **Auto-detect** fills metric mappings → run an investigation.

## 4. CI deploy (self-hosted runner)

Deploys run on a **self-hosted GitHub Actions runner installed on the VPS itself** — no SSH keys, no inbound deploy access. On every push to `main`, `.github/workflows/deploy.yml` checks out the repo, writes `.env` from GitHub secrets, and runs `docker compose up -d --build`.

### One-time runner setup (on the VPS)

```bash
# 1. repo checked out at the runner workdir
cd /opt/firstlight && git clone https://github.com/Jahnvi-225/FirstLight.git .

# 2. install the runner (repo → Settings → Actions → Runners → New self-hosted runner)
mkdir -p ~/actions-runner && cd ~/actions-runner
# download + configure per GitHub's Linux x64 instructions, then:
./svc.sh install $USER
./svc.sh start        # runs as a service, survives reboots

# 3. docker access for the runner user
sudo usermod -aG docker $USER   # re-login / restart svc.sh after this
```

The runner's checkout workspace can live anywhere (GitHub's default `_work` dir is fine) — `docker-compose.prod.yml` uses only relative build contexts (`./backend`, `./frontend`), so it works from the job workspace. `/opt/firstlight` is only needed if you also want a permanent manual-deploy clone.

### GitHub secrets (repo → Settings → Secrets and variables → Actions)

| Secret | Value |
|---|---|
| `PUBLIC_BACKEND_URL` | `http://<vps-ip>:8000` (or domain) — baked into frontend bundle |
| `FRONTEND_ORIGINS` | `http://<vps-ip>:3002` (comma-separate for multiple) |
| `OPILOT_DATABASE_URL` | Supabase asyncpg URL |
| `OPILOT_SUPABASE_URL` | `https://<ref>.supabase.co` |
| `OPILOT_SUPABASE_CONNECTION_STRING` | Supabase postgres URL |
| `OPILOT_JWT_SECRET` | random 48 chars |
| `OPILOT_ENCRYPTION_KEY` | Fernet key |
| `OPILOT_ADMIN_EMAILS` | `jahnvi.mechlin11@gmail.com` |
| `REPO_OWNER` / `REPO_NAME` / `REPO_BRANCH` | repo coords (named `REPO_*` — `GITHUB_` is a reserved secret prefix) |
| `REPO_TOKEN` | PAT for commit evidence |
| `LLM_ENABLED` | `false` (or `true`) |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | optional |
| `LLM_TIMEOUT_SECONDS` / `HTTP_TIMEOUT_SECONDS` / `EVIDENCE_PAYLOAD_MAX_BYTES` | optional, have defaults |

The workflow fails fast if any required secret is empty, writes `.env` with `umask 077`, deploys, health-checks the backend, and prunes dangling images.

**Manual fallback** (no runner needed):

```bash
cd /opt/firstlight
git pull
docker compose -f docker-compose.prod.yml --env-file .env up -d --build
```

## 5. Hardening checklist

- **Only two public ports**: frontend `:3002` and backend `:8000`. For real TLS, add a `deploy/Caddyfile`, uncomment the `caddy` service in `docker-compose.prod.yml`, and use `--profile tls`.
- **Monitoring endpoints stay wherever they already live** — FirstLight reaches them over whatever network path you configure per project (public URL, Tailscale, VPN, etc.). If a Prometheus/Loki has no auth, prefer exposing it via Tailscale Serve/Funnel or a private network rather than opening it to the internet.
- **Rotate every secret** that was ever pasted into chat or committed: Supabase passwords, `GITHUB_TOKEN`, `GEMINI_API_KEY`, `JWT_SECRET`, `ENCRYPTION_KEY`.
- The optional `LEGACY_*` env vars only power the admin-only global dashboard target — safe to leave blank.
