# Environments

Three environments, fully separated. Nothing (database, Vapi org/assistant, Google OAuth client,
secrets, OpenAI project) is shared between them.

| | dev | staging | prod (design) |
| --- | --- | --- | --- |
| Purpose | Local development, text simulator, evals | Demo VPS, end-to-end voice tests | Real clinics, real PHI |
| Data | Synthetic only | Synthetic only | PHI |
| Runs on | `docker compose` on a laptop | Single VPS: compose + Caddy (HTTPS) | AWS (`infra/terraform`) |
| `APP_ENV` | `dev` | `staging` | `prod` |
| Database | Compose Postgres | Postgres container on the VPS | RDS PostgreSQL 16, encrypted with KMS, private subnets |
| Encryption KEK | Fixed dev value (insecure, automatic) | `ENCRYPTION_KEK` env secret | AWS KMS key wraps per-clinic data keys |
| Vapi | Dev org, assistant `dentavoice-dev` | Staging org, assistant `dentavoice-staging` | Prod org with HIPAA mode, assistant `dentavoice-prod` (`compliancePlan.hipaaEnabled: true`) |
| Google OAuth client | Dev project, test users only | Staging project | Prod project, verified OAuth consent screen |
| OpenAI | Any API project (synthetic data) | Any API project (synthetic data) | Org under BAA, Zero Data Retention on the prod project |
| Secrets | `.env` (gitignored) | `.env` on the VPS, root-only | AWS Secrets Manager → ECS task env |
| API docs (`/docs`) | On | Off | Off |
| Cookies | `Secure` off (http://localhost) | `Secure` on | `Secure` on |

## Enforcement in code

- `app/core/config.py`: in `staging` and `prod`, the app refuses to start unless `ENCRYPTION_KEK`,
  `JWT_SECRET` and `VAPI_WEBHOOK_SECRET` are set. Only `dev`/`test` fall back to fixed insecure values.
- `app/vapi/sync.py` names the assistant `dentavoice-<APP_ENV>`, so a sync from one environment
  cannot overwrite another's assistant (each environment also has its own `VAPI_API_KEY`).
- The app connects as the RLS-restricted `dentavoice_app` role in every environment; only
  migrations and the seed script use the owner role.

## Promoting a change

1. Merge to `main`: CI runs lint, types, tests (real Postgres), frontend build; evals run when the
   agent changed.
2. Deploy staging (`infra/deploy/README.md`), run `python -m app.vapi.sync` against staging,
   make a test web call and a test phone call.
3. Prod (design): same image tags promoted to ECS; `app.vapi.sync` with the prod key.
