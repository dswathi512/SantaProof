# AWS SAM infrastructure

SAM template for the SantaProof deployment: Cognito, API Gateway HTTP
API, Lambda, DynamoDB and KMS. See [API_CONTRACT.md](API_CONTRACT.md)
for the API Gateway / Lambda / Cognito JWT contract this implements.

## Prerequisites

- AWS CLI v2 configured with credentials for the target account
  (`aws sts get-caller-identity` should succeed).
- AWS SAM CLI (`sam --version`).
- Docker — required for `sam build --use-container` so Python
  dependencies (notably `cryptography`) are compiled for the Lambda
  (Amazon Linux) platform rather than the host OS. **Not needed if you
  use the Dockerless GitHub Actions build below.**
- The `cryptography` wheel must be resolvable from PyPI during build.

## What the template creates

| Resource | Purpose |
|---|---|
| `AWS::Cognito::UserPool` + `UserPoolClient` | Email sign-up/sign-in for the React SPA (SRP + refresh flows, no client secret) |
| `AWS::KMS::Key` (+ alias) | Envelope cipher key for assignment mappings and recovery proposals |
| 9 × `AWS::DynamoDB::Table` | Users, Exchanges (+`OrganizerIdIndex` GSI), Participants, Restrictions, Wishlists, GiftProgress, Assignments, RecoveryProposals, IdentityLinks — key schemas mirror `backend/repositories/dynamodb/tables.py` |
| `AWS::Serverless::Function` (`ApiFunction`) | `handlers.lambda_entry.handler`, Python 3.12, built from `backend/` via `backend/Makefile` |
| `AWS::Serverless::HttpApi` (`SantaProofApi`) | `$default` stage; JWT authorizer on `ANY /{proxy+}`; public `GET /health` |

Lambda environment variables are wired with CloudFormation references
(`!GetAtt`, `!Ref`, `!Sub`) — no hardcoded resource IDs:

- `KMS_KEY_ID` → KMS key ARN
- `COGNITO_ISSUER` / `COGNITO_CLIENT_ID` → user pool / app client
- `SANTAPROOF_TABLE_PREFIX` → `TablePrefix` parameter (default `SantaProof-`)
- `CORS_ALLOWED_ORIGINS` → `CorsAllowedOrigins` parameter (empty = no CORS)

IAM is least-privilege: DynamoDB access is limited to
GetItem/PutItem/UpdateItem/DeleteItem/Query/TransactWriteItems on the
nine table ARNs and their indexes; KMS access is limited to
`GenerateDataKey` + `Decrypt` on the envelope key. SAM adds the basic
execution role for logs automatically, and a Lambda invoke permission
scoped to the HTTP API.

## Data retention

All nine DynamoDB tables declare `DeletionPolicy: Retain` and
`UpdateReplacePolicy: Retain`. Consequences:

- Deleting the CloudFormation/SAM stack **does not delete the tables
  or their data** — they remain in the account as unmanaged resources.
- Stack deletion is therefore **not** a database cleanup mechanism.
- Retained tables must be deleted deliberately and manually, e.g.:

  ```bash
  aws dynamodb delete-table --table-name SantaProof-Users
  # repeat for each SantaProof-* table (see the 9 table names above)
  ```

- The same applies on resource replacement (e.g. logical-ID changes):
  the old physical table is retained rather than destroyed.

## Deploy sequence

```bash
# from repo root
cd infra/sam

# 1. Validate (optional but recommended)
sam validate --lint

# 2. Build — MUST target Linux x86_64 / Python 3.12
#    Option A (preferred): container build, any host OS
sam build --use-container
#    Option B (Dockerless): hosted Ubuntu runner via GitHub Actions —
#    see "Dockerless build (GitHub Actions)" below.
#    Do NOT run `sam build` without --use-container on Windows/macOS:
#    pip resolves host-platform wheels that cannot run on Lambda.

# 3. Deploy (first time: guided; later: reuse samconfig.toml)
sam deploy --guided
#   Stack name suggestion: santaproof-dev
#   Environment parameter: dev
#   CorsAllowedOrigins: https://<your-amplify-app>.amplifyapp.com
#                     (add http://localhost:5173 for local dev too)
```

## After deployment — frontend configuration

Copy the stack outputs into the frontend environment (`frontend/.env`
locally or Amplify environment variables):

| Output | Frontend variable |
|---|---|
| `ApiEndpoint` | `VITE_API_BASE_URL` |
| `UserPoolId` | `VITE_COGNITO_USER_POOL_ID` |
| `UserPoolClientId` | `VITE_COGNITO_CLIENT_ID` |
| `AwsRegion` | `VITE_AWS_REGION` |

Then rebuild/redeploy the frontend (Amplify picks up env changes on the
next build).

## Dockerless build (GitHub Actions)

`.github/workflows/sam-build.yml` builds the Lambda package on a hosted
`ubuntu-22.04` runner — no Docker, no AWS credentials, no deployment.
It runs `sam validate --lint`, `sam build` (containerless; `make` +
Python 3.12 are installed on the runner), verifies the package contents
(all backend packages + `bootstrap.py` present, `.so` files are ELF
Linux binaries, no `.dll`/`.pyd`), and uploads the result as a workflow
artifact.

**Run it:**

1. Push the workflow to GitHub (it triggers automatically on PRs
   touching `backend/**`, `infra/sam/**`, or the workflow itself).
2. Or run manually: **Actions → SAM Build → Run workflow**.

**Get the artifact:** open the completed run → **Artifacts →
`santaproof-lambda-build`** (retained 14 days). It contains
`.aws-sam/build/` — download and unzip it locally.

**Deploy from the artifact without rebuilding:** download the artifact
and extract it so its contents land in `infra/sam/.aws-sam/build/`
(i.e. `infra/sam/.aws-sam/build/template.yaml` and
`infra/sam/.aws-sam/build/ApiFunction/` must exist). Then from
`infra/sam/`:

```bash
sam deploy --guided   # sam deploy uses .aws-sam/build automatically
```

(Or simply run `sam build --use-container && sam deploy` on any machine
with Docker — the artifact route is for hosts without Docker.)

**Verify before deploying:** confirm the artifact contains
`bootstrap.py`, the eight packages (`auth`, `handlers`, `matching`,
`models`, `recovery`, `repositories`, `security`, `services`),
`cryptography/`, `cffi/`, `pycparser/`, and that all `*.so` files are
ELF Linux binaries. The workflow's "Verify package contents" step
enforces this and fails the run otherwise.

## Local validation without AWS

```bash
# YAML syntax check
python -c "import yaml,sys; yaml.safe_load(open('template.yaml'))"

# Backend tests (unchanged by this phase)
cd ../../backend && python -m pytest tests
```

`sam validate` requires SAM CLI; full deploy-time verification (JWT
authorizer behavior, KMS key policy, `TransactWriteItems` limits,
package contents) can only be confirmed against live AWS.
