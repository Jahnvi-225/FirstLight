# Deploying FirstLight + ShopPulse to a single VPS

One docker host runs the whole stack: ShopPulse app, Prometheus/Grafana/Loki/Alloy/cAdvisor, FirstLight backend (API + embedded investigation worker), and the Next.js frontend.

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
docker compose -f docker-compose.prod.yml ps          # all healthy?
curl http://localhost:8000/health                     # backend
curl http://localhost:3000/health/live                # ShopPulse
curl http://localhost:3002                            # frontend
```

Log in at `http://<vps>:3002` → Projects → your seeded ShopPulse project should show integrations connected (internal URLs `prometheus:9090`, `loki:3100`, `shoppulse-api:3000` resolve inside the docker network).

## 4. GitHub Actions auto-deploy

Repo → **Settings → Secrets and variables → Actions**, add:

| Secret | Value |
|---|---|
| `VPS_HOST` | server IP or domain |
| `VPS_USER` | ssh user (e.g. `ubuntu`) |
| `VPS_SSH_KEY` | private key contents (generate a deploy key pair; add pubkey to `~/.ssh/authorized_keys` on the VPS) |
| `VPS_PORT` | `22` (optional) |

On every push to `main`, `.github/workflows/deploy.yml` SSHes in, `git reset --hard origin/main`, and rebuilds.

## 5. Hardening checklist

- **Prometheus/Loki have no public ports** — only reachable inside the docker network. Grafana is bound to `127.0.0.1:3001` → view via `ssh -L 3001:localhost:3001 <vps>`.
- **Expose only what users need**: frontend `:3002` and backend `:8000`. For real TLS, uncomment the `caddy` service in `docker-compose.prod.yml`, add a `deploy/Caddyfile`, and use `--profile tls`.
- **Rotate every secret** that was ever pasted into chat or committed: Supabase passwords, `GITHUB_TOKEN`, `GEMINI_API_KEY`, `JWT_SECRET`, `ENCRYPTION_KEY`, `DEMO_ADMIN_TOKEN`.
- `NODE_ENV=development` on ShopPulse keeps `/__demo/faults` alive — required for the fault-injection demo. Do not set `production` unless you accept losing fault scenarios.
- `SHOPPULSE_DEMO_ADMIN_TOKEN` must equal `SHOPPULSE_DEMO_TOKEN` used by FirstLight's fault-catalog tool.
