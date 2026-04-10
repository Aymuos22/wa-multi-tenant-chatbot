# EC2 deployment (FastAPI + WAHA)

Lean stack for **~2GB RAM** instances: **API + WAHA** in Docker. **Weaviate is not bundled** — set `WEAVIATE_URL` (and `WEAVIATE_API_KEY`) in `.env` to **Weaviate Cloud** or another reachable cluster.

WAHA posts webhooks to the API on the Docker network: `http://api:8000/api/v1/webhooks/waha/messages`.

Compose forces **`WAHA_BASE_URL=http://waha:3000`** for the API (co-located WAHA). It does **not** override `WEAVIATE_URL`.

## One-time on the instance

1. **Instance size**: 2GB RAM is tight for **building** images. Add **swap** (example 2G) before first `docker compose build`:

   ```bash
   sudo dd if=/dev/zero of=/swapfile bs=1M count=2048 status=progress
   sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
   ```

2. **Security group**: TCP 22 from your IP; **80** (and optionally **8000**) for the API. Compose maps **host 80 → container 8000** so `http://<public-ip>/api/...` works without `:8000`.

3. **Bootstrap Docker**: `sudo bash scripts/ec2-bootstrap.sh`

4. **Clone** this repo (avoid **depth 1** on the server so deploys can checkout any `prod` commit):

   ```bash
   sudo mkdir -p /opt/chatbot-engine && sudo chown "$USER:$USER" /opt/chatbot-engine
   git clone <your-repo-url> /opt/chatbot-engine
   ```

5. **`.env`** at repo root: `DATABASE_URL`, `WEAVIATE_URL`, `WEAVIATE_API_KEY`, `WAHA_API_KEY`, LLM keys, S3, `SECRET_KEY`, etc. (see `.env.example`).

6. **First start** (removes any old **local Weaviate** container from earlier compose if present):

   ```bash
   cd /opt/chatbot-engine
   docker compose -f deploy/docker-compose.ec2.yml down --remove-orphans
   docker compose -f deploy/docker-compose.ec2.yml up -d --build
   ```

7. **WAHA**: `127.0.0.1:3000` only — SSH tunnel for QR: `ssh -L 3000:127.0.0.1:3000 ec2-user@YOUR_HOST`

### Memory limits (compose)

- API: **512MB** cap, **1** Uvicorn worker.
- WAHA: **1024MB** cap, **256mb** shared memory (browser engine). If WAHA restarts with OOM, move WAHA to another host or upsize the instance.

## GitHub Actions pipeline

Workflow: [`.github/workflows/deploy-ec2.yml`](../.github/workflows/deploy-ec2.yml).

**Triggers:** push to **`prod`**, or manual **Run workflow**.

- SSH **command timeout** is **45m** so a slow `docker compose build` on 2GB can finish.

### Repository secrets

| Secret | Required | Description |
|--------|----------|-------------|
| `EC2_HOST` | Yes | Public DNS or IP. |
| `EC2_USER` | Yes | e.g. `ec2-user`, `ubuntu`. |
| `EC2_SSH_PRIVATE_KEY` | Yes | Full private key (with `BEGIN`/`END` lines). |
| `EC2_DEPLOY_PATH` | No | Defaults to `/opt/chatbot-engine`. |

`scripts/deploy-remote.sh` runs on the server: `git fetch`, checks out the ref (`GITHUB_SHA` on push, or your input), then `docker compose build` / `up`.

## Sending WhatsApp messages

Outbound: `WAHAClient` → `http://waha:3000`. Inbound: WAHA → internal webhook URL; DB must map WAHA session name → company.
