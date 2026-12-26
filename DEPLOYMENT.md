# Deployment

How this project runs on [Railway](https://railway.com), in two environments: **dev** and **production**. Each one is a web process, a worker process and its own PostgreSQL database. Every step here was run and checked on 2026-12-26 with Railway CLI 5.91.2. Local development is in the [README](README.md).

## 1. What runs where

| | Production | Dev |
|---|---|---|
| Railway environment | `production` | `dev` |
| Deploys from branch | `prod` | `dev` |
| Public URL | https://web-production-231734b1.up.railway.app | https://web-dev-a6c7bb98.up.railway.app |
| `APP_ENV` | `production` (no API docs) | `development` (API docs at `/docs`) |
| Local settings file | `.env.prod` | `.env.dev` |
| Database | Its own Railway PostgreSQL 18 | Its own Railway PostgreSQL 18 |

Each environment has three Railway services:

| Service | Source | Start command | Notes |
|---|---|---|---|
| `web` | GitHub repo, built from the root `Dockerfile` | `python -m app.web` | API, live updates and the frontend. Exactly **one** replica (it counts grader keys in memory). Public domain on port 8000 |
| `worker` | The same repo and `Dockerfile` | `python -m app.worker` | Poller, jobs, timers, write-back. No domain |
| `Postgres` | Railway image `postgres-ssl:18` | (image default) | Volume at `/var/lib/postgresql/data` |

Both app services run in region `ams`, with one replica each.

## 2. Settings

**App settings** come from the local files `.env.prod` and `.env.dev`. They hold the same variables as `.env.example`, minus the five that Railway sets itself (below). Both files are gitignored by the `.env.*` rule. **Keep them safe:** each holds that environment's `PII_ENCRYPTION_KEY`, and data stored with a lost key cannot be read again.

| Variable | Production | Dev |
|---|---|---|
| `APP_ENV` | `production` | `development` |
| `PII_ENCRYPTION_KEY` | Its own random key | Its own random key, different from production |
| `TMS_API_KEY` | Its own tenant key | A different tenant key, so the two environments never poll or write to the same NDRs |
| `LLM_API_KEY` | Shared by both | Shared by both |
| `EVAL_HOOKS_ENABLED` | `true` (SD-57) | `true` (SD-57) |
| Everything else | As in `.env.example` | As in `.env.example` |

**Railway-only settings**, set once per environment and kept out of the files:

| Variable | Service | Value | Why |
|---|---|---|---|
| `DATABASE_URL` | web, worker | `${{Postgres.DATABASE_URL}}` | A reference: Railway fills in that environment's own database |
| `WEB_HOST` | web | `0.0.0.0` | `::` is refused by Railway's health check |
| `WEB_PORT` | web | `8000` | The port the app listens on |
| `PORT` | web | `8000` | Railway's health check and domain use `PORT` (default 8080), so it must match `WEB_PORT` |

**Service settings** (dashboard, *Settings* tab of each service):

| Service | Setting | Value |
|---|---|---|
| web, worker | Source | Repo `githyuvi/ndr-rescue-agent`, branch `prod` or `dev` |
| web, worker | Builder | Dockerfile |
| web, worker | Wait for CI | On (both environments) |
| worker | Custom start command | `python -m app.worker` |
| web | Custom start command | `python -m app.web` |
| web | Pre-deploy command | `sh -c 'python -m app.cli migrate && python -m app.cli seed-brands && python -m app.cli seed-demo-users'` |
| web | Healthcheck path | `/readyz` |

The pre-deploy command runs before every web deploy goes live. All three steps are safe to repeat: migrations are locked and skip what is applied, brands are only added when missing, and the demo users are reset to their published demo-only passwords (SD-50).

## 3. Releasing

`main` is the only branch where work lands. To release, move `dev` or `prod` forward to `main`. Railway sees the push and deploys that commit to the matching environment once its CI checks pass.

```bash
git switch main && git pull --ff-only
git push origin main:dev     # deploys dev
git push origin main:prod    # deploys production
```

- `git push origin main:dev` pushes your **local** `main` to GitHub's `dev` branch. It does not switch branches or change local files. Pull first, or you release older code.
- It only moves the branch forward. If someone committed directly on `dev` or `prod`, GitHub refuses the push and nothing changes. That keeps the deploy branches equal to points on `main`.
- Any commit can be released the same way (`git push origin <branch>:dev`), as long as it is ahead of what `dev` already has. Anything else needs a force push, which rewrites the deploy branch: don't, except on purpose.
- CI runs on pushes to `main`, `dev` and `prod` and on pull requests, so a released commit always has checks for Railway to wait for.

**Who can release:** the repository is private and its only collaborator is the owner, so only the owner can push to `main`, `dev` or `prod`. GitHub branch protection and rulesets are not available on a free plan for a private personal repository, so this is not enforced by a rule. TBD if the repository becomes public or moves to a paid plan.

## 4. Checking a deployment

```bash
railway status
railway deployment list --service web --environment production --limit 3
railway logs --deployment --latest --lines 40 --service web --environment production
railway logs --build --latest --lines 40 --service web --environment production
curl -s https://web-production-231734b1.up.railway.app/readyz
```

- `/readyz` returns 200 with `"database": true, "migrations": true` and the worker's heartbeat age. `/healthz` only says the process is up.
- The web pre-deploy log should show `migrations: …`, `brands: …` and `demo users: … (demo only)`.
- The worker log shows `tms.request` lines for `/v1/ndr`. A few sandbox 500s are retried. `worker.ingestion_off` means `TMS_API_KEY` is missing.
- Use `--lines N` (or `--since`) to get logs without streaming. `--latest` includes a deploy that failed or is still building.
- Don't paste `railway variable list` output anywhere. It prints values. `railway variable list --kv | cut -d= -f1` shows names only.

## 5. Changing settings

**One app setting:** edit `.env.prod` or `.env.dev`, then set it on both services. Leaving out `--skip-deploys` redeploys them.

```bash
railway variable set EVAL_TURN_TIME_LIMIT=35s --service web --environment production
railway variable set EVAL_TURN_TIME_LIMIT=35s --service worker --environment production
```

For a secret, pass it on stdin so it never appears on the command line or in shell history:

```bash
grep '^TMS_API_KEY=' .env.prod | cut -d= -f2- | railway variable set TMS_API_KEY --stdin --service web --environment production
```

**A whole file** (it overwrites the same names on Railway, nothing else):

```bash
grep -E '^[A-Z0-9_]+=' .env.prod | while read -r line; do k=$(printf %s "$line" | cut -d= -f1); for s in web worker; do printf %s "$line" | cut -d= -f2- | railway variable set "$k" --stdin --service $s --environment production --skip-deploys >/dev/null && echo "$s: $k"; done; done
```

Then redeploy both services (`railway redeploy --service web --environment production --yes`, and the same for `worker`).

**Never change `PII_ENCRYPTION_KEY`** in an environment that has data: everything stored before becomes unreadable.

**Service settings:** change them in the dashboard. `railway environment edit --service-config …` only **stages** a change (the dashboard then shows *Apply N changes*), and for some settings, such as *Wait for CI*, it reports "No changes to apply" and does nothing. Staged changes go live when you click **Deploy** in that bar.

## 6. Setting it up from scratch

For a new Railway project, or to rebuild one. Run from the repository root with the Railway CLI logged in (`railway login --browserless`, then `railway whoami`).

**1. Project, database and empty services.** Services without a source don't deploy, so nothing starts before its settings exist.

```bash
railway init --name ndr-rescue-agent         # links this folder to the project's "production" environment
railway add --database postgres
railway add --service web
railway add --service worker
```

**2. The two settings files**, each with its own encryption key, without the Railway-only variables:

```bash
cp .env.example .env.prod && cp .env.example .env.dev
for f in .env.prod .env.dev; do K=$(python3 -c 'import base64,secrets;print(base64.b64encode(secrets.token_bytes(32)).decode())'); sed -i '' "s|^PII_ENCRYPTION_KEY=.*|PII_ENCRYPTION_KEY=$K|" "$f"; sed -i '' -E '/^(DATABASE_URL|WEB_HOST|WEB_PORT|FRONTEND_DIST|POSTGRES_PASSWORD)=/d' "$f"; done
sed -i '' -E 's/^APP_ENV=.+$/APP_ENV=production/' .env.prod
sed -i '' -E 's/^APP_ENV=.+$/APP_ENV=development/' .env.dev
```

In an editor, fill in `TMS_BASE_URL`, `TMS_API_KEY` (a different tenant key per file) and `LLM_API_KEY`, and set `EVAL_HOOKS_ENABLED=true` (SD-57).

**3. Production variables:** the Railway-only ones, then `.env.prod` with the loop in §5.

```bash
railway variable set 'DATABASE_URL=${{Postgres.DATABASE_URL}}' WEB_HOST=0.0.0.0 WEB_PORT=8000 PORT=8000 --service web --environment production --skip-deploys
railway variable set 'DATABASE_URL=${{Postgres.DATABASE_URL}}' --service worker --environment production --skip-deploys
```

The single quotes keep `${{…}}` as text for Railway to resolve.

**4. Service settings:** in the dashboard, set the start commands, pre-deploy command and health check path from §2 and click **Deploy** in the *Apply changes* bar.

**5. Source.** Create the branch, then in the dashboard connect each service (worker first) to the repo on branch `prod`, choose builder **Dockerfile**, turn on **Wait for CI**, and click **Deploy**.

```bash
git push origin main:prod
```

**6. Domain** for web, on the app's port:

```bash
railway domain --service web --environment production --port 8000
```

Check it with §4.

**7. Dev**, copied from production with its own branch and secrets set at creation, so dev never runs with production's TMS key or encryption key:

```bash
git push origin main:dev
v() { grep -E "^$1=" .env.dev | cut -d= -f2-; }
railway environment new dev --duplicate production \
  --service-config web source.branch dev --service-config worker source.branch dev \
  --service-config web variables.TMS_API_KEY.value "$(v TMS_API_KEY)" --service-config worker variables.TMS_API_KEY.value "$(v TMS_API_KEY)" \
  --service-config web variables.PII_ENCRYPTION_KEY.value "$(v PII_ENCRYPTION_KEY)" --service-config worker variables.PII_ENCRYPTION_KEY.value "$(v PII_ENCRYPTION_KEY)" \
  --service-config web variables.APP_ENV.value development --service-config worker variables.APP_ENV.value development
```

The copy gets its own empty Postgres and its own web domain. Then sync `.env.dev` with the loop in §5 (`--environment dev`), turn on **Wait for CI** for both dev services, and check it with §4.

## 7. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `healthcheck failed … :8080/readyz … connection refused` | `PORT` is not set, so Railway checks its default 8080 | `PORT=8000` on web |
| Same error on `:8000` while the log shows `Uvicorn running on http://[::]:8000` | The app listens on `::` | `WEB_HOST=0.0.0.0` |
| Only one health-check failure is logged, from before the server started, then the deploy fails after 5 minutes | Railway logs the first failure only; later attempts failed the same way | Fix the cause above. To look at the app directly, clear the healthcheck path, deploy, then call `/readyz` on the domain |
| `boot failed: … vm-init not ready` | A Railway platform error | Railway retries by itself. Redeploy if it doesn't recover |
| A setting changed with the CLI doesn't appear in `railway environment config` | The change is only staged | Click **Deploy** in the dashboard's *Apply changes* bar |
| Build log shows Railpack instead of the `Dockerfile` stages | Builder is not set | Settings → Build → Builder: Dockerfile |
| Console login returns 403 | The `Origin` header doesn't match the site | Use the console from its own URL. For `curl`, send `-H "Origin: <the site URL>"` |
