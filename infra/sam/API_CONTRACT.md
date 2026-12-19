# API Gateway HTTP API — integration contract (Phase 7)

This document is the contract Phase 9 will implement through SAM. It
describes what the backend code already implements and what the AWS
configuration must provide. Nothing here has been deployed; all
verification so far is local/Moto.

## Request flow

```
React (Amplify) -> API Gateway HTTP API -> Cognito JWT authorizer
  -> Lambda (handlers.lambda_entry.handler) -> services -> DynamoDB/KMS
```

## Lambda function

- **Handler**: `handlers.lambda_entry.handler` (module
  `backend/handlers/lambda_entry.py`). The package also exports it as
  `handlers.api_handler`; `handlers.health_lambda_handler` is the
  separate health-check Lambda — do NOT point the API function at it.
- **Runtime**: Python 3.12+; package = the project wheel
  (`santaproof-backend`) — it must contain `auth`, `security`,
  `handlers`, `services`, `repositories`, `models`, `matching`,
  `recovery` and the top-level `bootstrap.py` module.
- **Event format**: API Gateway HTTP API **payload format 2.0**.
  The handler also tolerates REST-API-style `httpMethod`/`path`
  fallbacks, but v2 is the target.
- **Cold start**: the entry point builds production dependencies
  lazily on first invocation and caches them for the execution
  environment's lifetime (`bootstrap.build_handler`). Do not
  re-initialize per request.
- **Environment variables** (all required unless noted):

  | Variable | Purpose |
  |---|---|
  | `COGNITO_ISSUER` | Expected JWT `iss` — `https://cognito-idp.<region>.amazonaws.com/<user-pool-id>` |
  | `COGNITO_CLIENT_ID` | Expected access-token `client_id`/`aud` — the Cognito **app client ID** |
  | `KMS_KEY_ID` | KMS key for the envelope cipher (assignments + recovery proposals) |
  | `SANTAPROOF_TABLE_PREFIX` | Optional DynamoDB table-name prefix |
  | `CORS_ALLOWED_ORIGINS` | Optional comma-separated allowed origins for the React app (e.g. `https://<app>.amplifyapp.com`). Unset = no CORS headers. Never `*` for credentialed use — the API never uses cookie credentials, but keep origins explicit. |

## API Gateway HTTP API configuration

- **Type**: HTTP API (not REST API). Stage `$default` recommended so
  `rawPath` matches application routes directly (a named stage prefix
  would need stripping — the code prefers `rawPath`, which excludes
  the stage on HTTP APIs, but `$default` avoids the question entirely).
- **Authorization**: `JWT` authorizer on **all routes except
  `GET /health`**.
  - Issuer: the Cognito user-pool issuer URL (same as
    `COGNITO_ISSUER`).
  - Audience: the Cognito **app client ID** (same as
    `COGNITO_CLIENT_ID`).
  - The authorizer must validate **access tokens** — the backend
    additionally re-checks `token_use == "access"`, `iss`, `sub`
    presence and `client_id`/`aud` inside
    `auth.boundary.LambdaRequestAuthenticator`. Identity comes
    exclusively from `requestContext.authorizer.jwt.claims`; nothing
    is read from body/query/path/headers.
- **Routes**: a single `ANY /{proxy+}` route (or `ANY /`) integrated
  with the Lambda is sufficient — the application performs its own
  method+path routing and returns 404/405 itself. If fine-grained
  routes are preferred, every method below must be listed.

### Route authentication requirements

| Route | Auth | Notes |
|---|---|---|
| `GET /health` | **public** | Liveness only; returns `{"status":"ok","service":"santaproof-backend"}` — no infra details. |
| `POST /users/provision` | JWT (identity) | First-login provisioning; resolves `sub` -> internal `user_id`. |
| All other routes | JWT (actor) | Full identity resolution; unlinked subjects get 401. |

Full route table lives in `backend/handlers/api.py::_routes()`.

## Lambda invoke permission (required, narrowly scoped)

API Gateway needs an explicit resource-based permission — **not**
`lambda:InvokeFunction` for `*` principals:

```yaml
# Conceptual — Phase 9 SAM will express this
Principal: apigateway.amazonaws.com
Action: lambda:InvokeFunction
SourceArn: arn:aws:execute-api:<region>:<account>:<api-id>/*
# or tighter: .../<api-id>/<stage>/ANY/{proxy+}
```

Use `AWS:SourceArn` (or `SourceAccount` + `SourceArn`) so only the
intended API can invoke. Do **not** grant public invoke, do not
create IAM users/access keys, and do not attach broad policies.

## Request/response contract

- Request bodies: JSON object; `isBase64Encoded` bodies are decoded.
  Malformed JSON -> `400 {"error":"bad_request"}`-style machine code.
- Responses: `{"statusCode", "headers", "body"}` — v2 proxy
  integration shape. Errors are `{"error": "<snake_case_code>"}`;
  5xx always returns `internal_error` with no internal detail.
- CORS: preflight `OPTIONS` is answered by the Lambda itself
  (204 + allow headers `content-type,authorization`). Origins are
  exact-match against `CORS_ALLOWED_ORIGINS`; `Vary: Origin` is set.
- No route accepts `seed` (deterministic-test-only service param) and
  no route exposes the full assignment mapping or recovery plan
  payloads.

## Known boundaries / Phase 9 checklist

- Real AWS verification is still pending: actual JWT authorizer
  behavior, `TransactWriteItems` limits, KMS key policy, IAM
  execution role (DynamoDB + KMS permissions), and Lambda packaging
  are all unverified against live AWS.
- The Lambda execution role needs `dynamodb:*` on the SantaProof
  tables, `kms:GenerateDataKey`/`kms:Decrypt` on the envelope key,
  and nothing else.
- Cognito app client must issue **access tokens** for this API
  (authorizer validates the access token, not the ID token).
