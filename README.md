# SantaProof

A privacy-preserving Secret Santa web application. Organize exchanges, share
wishlists, receive private assignments, and recover gracefully when
participants drop out — using purchase-aware, privacy-aware re-matching.

## Stack

- **Frontend:** React, TypeScript, Vite, Tailwind CSS
- **Backend:** Python 3.12, AWS Lambda (SAM), API Gateway
- **AWS:** Cognito, DynamoDB, KMS, Amplify Hosting

## Project layout

```
frontend/    React + TypeScript + Vite app
backend/     Python package: handlers, matching, recovery, services, repositories
tests/       Cross-cutting integration tests
infra/sam/   AWS SAM templates (added in infrastructure phase)
```

## Prerequisites

- Node.js 20+
- Python 3.12+
- npm

## Frontend setup

```bash
cd frontend
npm install
```

Commands:

| Command | Description |
|---|---|
| `npm run dev` | Start the Vite dev server |
| `npm run build` | TypeScript check + production build |
| `npm run typecheck` | TypeScript compilation check only |
| `npm test` | Run Vitest unit tests |
| `npm run lint` | Run ESLint |

## Backend setup

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install pytest pytest-cov ruff
```

Commands (run from `backend/`):

| Command | Description |
|---|---|
| `pytest` | Run unit tests |
| `pytest --cov=handlers --cov=matching --cov=recovery --cov=services --cov=repositories` | Tests with coverage |
| `ruff check .` | Lint |
| `python -m handlers.health` | Serve the health endpoint at `http://localhost:8000/health` |

## Environment variables

Copy `.env.example` to `.env` and fill in values locally. Never commit
real secrets — `.env` is git-ignored.

## CI

GitHub Actions (`.github/workflows/ci.yml`) runs backend pytest + ruff and
frontend typecheck, lint, Vitest, and build on every push and PR.

## Status

Phase 0 complete: project foundation only. No business logic, authentication,
or AWS integrations yet.
