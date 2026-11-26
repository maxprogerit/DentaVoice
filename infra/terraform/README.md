# infra/terraform: AWS production design (not deployed)

A skeleton of how DentaVoice would run with real PHI. It passes `terraform validate` but has
never been applied. The demo runs on a single VPS instead (`infra/deploy`).

| File | What |
| --- | --- |
| `network.tf` | VPC, 2 public + 2 private subnets, NAT, VPC flow logs (rejects) |
| `kms.tf` | Customer-managed key, rotation on; encrypts RDS, logs, secrets; wraps per-clinic data keys |
| `database.tf` | RDS PostgreSQL 16, Multi-AZ, private, encrypted, TLS forced, statement logging off |
| `secrets_and_logs.tf` | Secrets Manager entries (values set out of band); KMS-encrypted log groups |
| `ecs.tf` | Fargate cluster, backend and frontend services in private subnets, least-privilege roles |
| `alb.tf` | HTTPS-only ALB (TLS 1.3 policy), `/api`, `/vapi` routed to backend, WAF (no sampled bodies) |

Every service is on AWS's HIPAA Eligible Services Reference; see `docs/compliance/baa-plan.md`.

## Validate locally (no AWS account needed)

```sh
docker run --rm --entrypoint sh -v "$PWD:/tf" -w /tf hashicorp/terraform:1.12 \
  -c "terraform fmt -check && terraform init -backend=false && terraform validate"
```

## Before a real apply

1. Accept the AWS BAA in AWS Artifact; use a dedicated prod account.
2. Enable the `backend "s3"` block (encrypted, versioned bucket, DynamoDB lock).
3. Replace `LocalKeyWrapper` in `backend/app/core/crypto.py` with a KMS wrapper (KMS `Encrypt`/`Decrypt`
   on `KMS_KEY_ARN`); `ENCRYPTION_KEK` is then not used.
4. Run migrations as a one-off ECS task with `MIGRATIONS_DATABASE_URL`; the service uses the
   `dentavoice_app` role.
