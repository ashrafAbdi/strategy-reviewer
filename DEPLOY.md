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
