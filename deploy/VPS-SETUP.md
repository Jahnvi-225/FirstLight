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

## 4. Updates

No CI deploy workflow — deploys are manual:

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
