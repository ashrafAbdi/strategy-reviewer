# Deploying Strategy Reviewer

The repository ships a three-service Docker Compose stack:

| Service | Image | Role |
| --- | --- | --- |
| `api` | `strategy-reviewer-api` | FastAPI backend on port 8000, SQLite on a named volume |
| `web` | `strategy-reviewer-web` | Next.js frontend on port 3000 |
| `caddy` | `caddy:2-alpine` | TLS termination and reverse proxy on ports 80/443 |

Only Caddy is exposed. It serves the frontend at `https://DOMAIN/` and proxies
`https://DOMAIN/api/*` to the backend with the `/api` prefix stripped. Because the
browser calls the same origin, no CORS configuration is needed.

## Requirements

- A Linux host with Docker Engine 24+ and the Compose plugin, 1 vCPU and 1 GB
  RAM is enough.
- A domain with an `A` record (and `AAAA` if you use IPv6) pointing at the host.
- Ports 80 and 443 reachable from the internet so Caddy can obtain a Let's
  Encrypt certificate.

## First deploy

```bash
git clone https://github.com/ashrafAbdi/strategy-reviewer.git
cd strategy-reviewer

export DOMAIN=strategy-reviewer.example.com
export ACME_EMAIL=you@example.com

docker compose up -d --build
docker compose ps
```

Caddy requests the certificate on first request to the domain. Follow progress
with:

```bash
docker compose logs -f caddy
```

## Configuration

Compose reads these from the environment or a `.env` file next to
`docker-compose.yml`:

| Variable | Required | Purpose |
| --- | --- | --- |
| `DOMAIN` | yes | Public hostname Caddy serves and certifies |
| `ACME_EMAIL` | yes | Let's Encrypt contact address |
| `NEXT_PUBLIC_API_BASE_URL` | no | Defaults to `/api` (same origin). Set to an absolute URL only when hosting the frontend elsewhere |
| `STRATEGY_REVIEWER_CORS_ORIGINS` | no | Only needed for split hosting, for example `https://app.example.com` |

`NEXT_PUBLIC_API_BASE_URL` is inlined into the frontend bundle at build time, so
changing it requires `docker compose build web`.

## Updating

```bash
git pull
docker compose up -d --build
```

Backtest history lives in the `app-data` volume as `/data/strategy_reviewer.db`,
so redeploys do not reset it.

## Backups

```bash
docker compose exec api python -c \
  "import shutil, sqlite3; src=sqlite3.connect('/data/strategy_reviewer.db'); dst=sqlite3.connect('/data/backup.db'); src.backup(dst); dst.close(); src.close()"
docker compose cp api:/data/backup.db ./strategy_reviewer-backup.db
```

## Operating

```bash
docker compose ps                       # health of each service
docker compose logs -f api              # backend logs
docker compose restart api              # restart one service
docker compose down                     # stop, keeps volumes
docker compose down -v                  # stop and DELETE history
```

Both images define `HEALTHCHECK` directives, and `web` waits for `api` to report
healthy before starting.

## Alternative: split hosting

To run the frontend on a platform like Vercel and the backend elsewhere, build
the frontend with an absolute API URL and allow its origin on the backend:

```bash
docker build \
  --build-arg NEXT_PUBLIC_API_BASE_URL=https://api.example.com \
  -t strategy-reviewer-web ./frontend
```

Set `STRATEGY_REVIEWER_CORS_ORIGINS=https://app.example.com` on the backend. With
this layout the API must also be reachable over HTTPS and the SQLite volume must
be on persistent storage; ephemeral filesystems lose run history on redeploy.

## Free deployment (no cost)

Two zero-cost paths exist. Both avoid paid hosting entirely.

### Option 1: Render (API) + Vercel (frontend)

No credit card, about ten minutes, no domain needed — each platform issues an
HTTPS subdomain.

1. On [Render](https://render.com), choose **New -> Blueprint**, point it at this
   repository. `render.yaml` provisions the API as a free Docker web service.
2. Note the API URL, for example `https://strategy-reviewer-api.onrender.com`.
3. On [Vercel](https://vercel.com), **Add New -> Project**, import the repository
   and set **Root Directory** to `frontend`. Add the environment variable
   `NEXT_PUBLIC_API_BASE_URL` with the API URL from step 2, then deploy.
4. Back on Render, set `STRATEGY_REVIEWER_CORS_ORIGINS` to the Vercel URL, for
   example `https://strategy-reviewer.vercel.app`, and redeploy.

Free-tier trade-offs, both worth knowing before you show this to anyone:

- The Render service **spins down after about 15 minutes of inactivity**, so the
  first request afterwards takes 30-60 seconds to wake up.
- The free plan has **no persistent disk**. Backtest history resets whenever the
  service restarts. The deterministic review still works — only `/history` is
  affected.

### Option 2: Oracle Cloud Always Free (keeps everything)

Oracle's *Always Free* tier includes an Ampere or AMD VM that runs this Compose
stack indefinitely at no charge. Oracle asks for a card for identity
verification but does not bill the free shapes.

1. Create an *Always Free* VM with Ubuntu 24.04, open ports 80 and 443 in the
   VCN security list, and install Docker.
2. Get a free hostname: either a `duckdns.org` subdomain or the wildcard-DNS
   address `YOUR_VM_PUBLIC_IP.sslip.io`, which Let's Encrypt will certify.
3. Clone the repository on the VM and run the steps in *First deploy* above with
   `DOMAIN` set to that hostname and a public frontend URL of
   `NEXT_PUBLIC_API_BASE_URL=/api`.

This path keeps the SQLite history and needs no Vercel or Render account.

## Local verification without a domain

The stack can be exercised locally with plain HTTP by overriding the Caddy site
address:

```caddyfile
http://:8080 {
	handle_path /api/* {
		reverse_proxy 127.0.0.1:8000
	}
	handle {
		reverse_proxy 127.0.0.1:3000
	}
}
```

Run `api` and `web` with published ports (`-p 8000:8000`, `-p 3000:3000`) and
Caddy with `--network host`. `GET /`, `GET /api/history`, and
`POST /api/backtest` should all return `200`.
