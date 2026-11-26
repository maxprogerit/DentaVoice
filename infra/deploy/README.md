# Demo deploy: one VPS, docker compose, Caddy (HTTPS)

Synthetic data only. Runs as `APP_ENV=staging`, so the backend refuses to start without real secrets.
Rough monthly cost: a 2 vCPU / 4 GB VPS, plus Vapi minutes and model tokens for the calls you make.

## 1. Server

- Ubuntu 24.04 LTS, 2 vCPU / 4 GB RAM. Open ports 80 and 443 only (SSH from your IP).
- Install Docker Engine and the compose plugin (docs.docker.com/engine/install/ubuntu).
- Point a DNS A record (e.g. `demo.yourdomain.com`) at the server.

## 2. Configure

```sh
git clone <repo> dentavoice && cd dentavoice
cp .env.example .env && chmod 600 .env
```

Set at least:

| Variable | Value |
| --- | --- |
| `DOMAIN` | `demo.yourdomain.com` |
| `ENCRYPTION_KEK`, `JWT_SECRET`, `VAPI_WEBHOOK_SECRET` | 32 random bytes, base64 (command in `.env.example`) |
| `POSTGRES_PASSWORD`, `APP_DB_PASSWORD` | long random strings |
| `SEED_PASSWORD` | the demo login password you will share |
| `PUBLIC_APP_URL`, `PUBLIC_API_URL` | `https://demo.yourdomain.com` |
| `CORS_ORIGINS` | `https://demo.yourdomain.com` |
| `ANTHROPIC_API_KEY` | test-agent page |
| `VAPI_API_KEY`, `VAPI_PUBLIC_KEY` | Vapi dashboard → API keys |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | OAuth client (Web application) |
| `GOOGLE_REDIRECT_URI` | `https://demo.yourdomain.com/api/integrations/google/callback` |

## 3. Start

```sh
docker compose -f infra/deploy/docker-compose.prod.yml --env-file .env up -d --build
docker compose -f infra/deploy/docker-compose.prod.yml logs -f backend   # migrations + seed, then "startup complete"
curl https://demo.yourdomain.com/readyz                                    # {"status":"ok","database":"ok"}
```

## 4. Voice (Vapi)

1. Vapi dashboard → Integrations → Server Configuration → create a **Bearer Token** credential whose
   token is your `VAPI_WEBHOOK_SECRET` (header `Authorization`, Bearer prefix on). Put its id in
   `VAPI_SERVER_CREDENTIAL_ID`.
2. Create or update the assistant:
   ```sh
   docker compose -f infra/deploy/docker-compose.prod.yml exec backend python -m app.vapi.sync --dry-run   # inspect
   docker compose -f infra/deploy/docker-compose.prod.yml exec backend python -m app.vapi.sync
   ```
   Put the printed id in `VAPI_ASSISTANT_ID`, then `up -d` again so the backend picks it up.
3. Dashboard → Test agent → **Start voice call** (web call through your microphone).

## 5. Phone number (final step; buys a number, so it costs money)

1. Buy a US local number in the Twilio console (or use one you own).
2. Add `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` to `.env`, then:
   ```sh
   docker compose -f infra/deploy/docker-compose.prod.yml exec backend \
     python -m app.vapi.phone --clinic bright-smile --number +1XXXXXXXXXX
   ```
   The number is imported into Vapi with no fixed assistant; each inbound call triggers an
   `assistant-request` webhook, and the backend answers with the shared assistant plus that clinic's
   variables. Call it.

## 6. Google Calendar for a demo clinic

Sign in as `admin@bright-smile.demo` → Clinic settings → **Connect Google Calendar**. Bookings then
appear in that Google account's primary calendar.

## Updating

```sh
git pull && docker compose -f infra/deploy/docker-compose.prod.yml --env-file .env up -d --build
```

Backups: `docker compose ... exec postgres pg_dump -U dentavoice dentavoice | gzip > backup.sql.gz`
(synthetic data, but keep the habit).
