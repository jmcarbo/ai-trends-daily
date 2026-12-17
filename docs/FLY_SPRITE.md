# Fly.io Sprite Daily Deployment

AI Trends Daily runs its full daily pipeline inside a private, auto-sleeping
[Fly.io Sprite](https://fly.io/docs/sprites/) (`ai-trends-daily`) with **zero
third-party secrets stored inside the VM**.

## Security Architecture

| Layer | Control |
|---|---|
| **Zero secrets in VM** | LinkedIn, GitHub, Ollama Cloud (for OpenCode editorial polish), and optional Gemini credentials live encrypted at rest in Fly.io's organization control plane (**Sprites Connectors**). The Sprite calls the Sprites gateway (`http://sprite.internal/v1/gateway/...` on Sprites 2, `https://api.sprites.dev/v1/gateway/...` on Sprites 1) with no `Authorization` header; Fly's edge proxy authenticates the Sprite cryptographically and injects the token on the fly. |
| **Deny-by-default connector scoping** | Every connector's `access_policy` restricts usage exclusively to Sprites carrying `app:ai-trends-daily` and `role:publisher` (`allow_all: false`), verified by re-reading the connector after every rotation. |
| **No git credentials on disk** | Commits (`README.md`, `editions/`, `linkedin-post.json`) go through the GitHub Git Data REST API (`scripts/github_commit_api.mjs`) via the `github-api` connector. Public `git fetch` needs no token. |
| **Host-enforced egress allowlist** | `sprite/network-policy.json` restricts outbound DNS and TCP/HTTPS connections to `api.sprites.dev`, GitHub fetch hosts (`github.com`, `api.github.com`, `objects.githubusercontent.com`, `raw.githubusercontent.com`, `codeload.github.com`), `jmcarbo.github.io`, and the exact public feed domains in `config.json` (including `latent.space` for the `www.latent.space` 301 redirect). Enforced outside the VM. |
| **Private Sprite URL** | Configured with `--url-auth sprite --private-access admins` (not exposed to the public internet). |
| **Daily scheduling (Sprites 1 & 2)** | On **Sprites 2**, `sprite_deploy.mjs` configures native `fly sprites automations` (`0 9 * * *` `Europe/Madrid`, `--after sleep_if_woken`, paused until resumed). On **Sprites 1** (where native automations and narrowed tokens are not yet available), `.github/workflows/sprite-daily.yml` triggers the Sprite daily at `09:00 Europe/Madrid` (DST-offset gated, `permissions: {}`, paused until `SPRITE_AUTOPUBLISH=true`). |
| **Crash-safe one-post guarantee** | `sprite/daily-run.sh` acquires a private `flock` lock, reconciles any unpushed local `linkedin-post.json` ledgers before resetting git, refuses to proceed on ambiguous `pending`/`replacing` markers, and `linkedin_publish.mjs` persists a `pending` marker before `POST /rest/posts` and writes `postUrn` immediately on `201`. |
| **Verified zero-secret checkpoints** | `sprite_deploy.mjs` verifies `.secrets/` is empty and runs `scripts/scan_secrets.py --fast` before creating a filesystem baseline checkpoint. Note: `fly sprites restore` restores the Sprite's filesystem overlay only (not Fly control-plane policies or connectors). |

## What Runs Daily (`09:00 Europe/Madrid`)

`sprite/daily-run.sh` executes inside `/home/sprite/ai-trends-daily`:

1. Reconciles any unpushed local `linkedin-post.json` ledgers, then syncs `origin/main` and cleans stale untracked artifacts.
2. Resolves Fly Sprites Connector gateway URLs (`sprite-env connectors` on Sprites 2, or non-secret `.sprite-config.json` gateway URLs on Sprites 1).
3. Verifies LinkedIn token liveness, account identity (`/v2/userinfo` `sub` matches `personUrn`), and expiry (`--require-expiry`), warning when `< 21` days remain.
4. Generates today's edition (`scripts/generate_daily.py --force`), then runs the **OpenCode editorial polish harness** (`scripts/polish_with_opencode.mjs` with Ollama Cloud `deepseek-v4.1-flash:1214` via Fly's `ollama` connector) applying the M1–M6 meaning rubric with strict provenance/ASCII/14-gate verification and automatic rollback on any gate failure.
5. Runs final `verify.py`, `audit_repo.py`, and `tests/run_tests.py`, then commits `README.md` + `editions/` to `jmcarbo/ai-trends-daily` via `scripts/github_commit_api.mjs` (triggering GitHub Pages deploy).
6. Polls `prepare_linkedin.py --check --check-live` until the edition's GitHub Pages URL returns HTTP 200.
7. Publishes the 4:5 graphic + briefing link to LinkedIn via `scripts/linkedin_publish.mjs`.
8. Commits `editions/YYYY/MM/DD/linkedin-post.json` back to `main`.

## Provisioning & Updating the Sprite

```bash
# Idempotent create/reconcile, bootstrap Python + Playwright Chromium, sync non-secret config,
# enforce egress network policy (restored even on error), configure scheduler, and checkpoint:
npm run sprite:deploy
```

## Seeding & Rotating Secrets

Every secret is rotatable with zero downtime and **never passed on argv or printed**:

### 1. LinkedIn Access Token (60-day lifetime, required)

Option A — Renew OAuth locally and rotate both GitHub & Fly Sprite in one command (pass `--force` to rotate early when ≥14 days remain):

```bash
npm run linkedin:renew -- --force --sprite ai-trends-daily
# Or sync an existing .secrets/linkedin-token.json without re-consent:
npm run linkedin:sync -- --sprite ai-trends-daily
```

Option B — Pipe a token directly over stdin:

```bash
printf '%s' "$NEW_LINKEDIN_TOKEN" | npm run sprite:rotate -- \
  --secret linkedin --stdin \
  --person-urn urn:li:person:dN3GqKb8t2 \
  --expires-at 2027-02-02T17:05:09.343Z
```

`sprite:rotate` tests the token via Fly's connector test endpoint before updating, verifies `allow_all: false` + publisher labels on the saved connector, syncs `.sprite-config.json`, verifies `/v2/userinfo` identity from inside the Sprite through the gateway, and removes any superseded connector IDs.

### 2. GitHub Fine-Grained PAT (required for committing editions & ledgers)

Create a fine-grained PAT scoped **only** to repository `jmcarbo/ai-trends-daily` with **Contents: Read and write** (no other permissions):

```bash
printf '%s' "$NEW_GITHUB_PAT" | npm run sprite:rotate -- --secret github --stdin
```

Rotation verifies `permissions.push === true` on `jmcarbo/ai-trends-daily` from inside the Sprite through the gateway before removing any superseded connector ID.

### 3. Ollama Cloud API Key (for OpenCode `deepseek-v4.1-flash:1214` editorial polish)

Create an API key at [ollama.com/settings/keys](https://ollama.com/settings/keys), then seed/rotate Fly Sprites' built-in `ollama` connector:

```bash
printf '%s' "$NEW_OLLAMA_API_KEY" | npm run sprite:rotate -- --secret ollama --stdin
```

Without an `ollama` connector, `daily-run.sh` keeps the verified baseline copy.

### 4. Gemini API Key (optional — alternative single-shot headline polish in `generate_daily.py`)

```bash
printf '%s' "$NEW_GEMINI_API_KEY" | npm run sprite:rotate -- --secret gemini --stdin
```

### 5. Daily Trigger Token (Sprites 1 GitHub Actions scheduler only — not needed on Sprites 2)

- **On Sprites 2** (narrowed strictly to `ai-trends-daily=read,exec,start`, 90d default):
  ```bash
  npm run sprite:rotate -- --secret trigger
  ```
- **On Sprites 1** (Fly's Sprites 1 orgs do not support token narrowing; switch the org to Sprites 2 in the Fly dashboard for narrowed tokens & native automations, or explicitly opt in to a short-lived 30d rotatable org token):
  ```bash
  npm run sprite:rotate -- --secret trigger --allow-unrestricted-v1 --org personal
  ```

Rotation stores `SPRITE_TRIGGER_TOKEN` in GitHub Secrets over stdin, records `SPRITE_TRIGGER_EXPIRES_AT`, and automatically revokes all superseded `ai-trends-daily-trigger-*` Fly tokens.

### Inspecting or Disconnecting/Revoking Secrets

```bash
# Check connector status, policy compliance, token expiry, and trigger status:
npm run sprite:status

# Immediately disconnect a Fly connector (cuts off Sprite gateway access immediately)
# or revoke all active Fly trigger tokens:
npm run sprite:revoke -- --secret linkedin
npm run sprite:revoke -- --secret github
npm run sprite:revoke -- --secret ollama
npm run sprite:revoke -- --secret gemini
npm run sprite:revoke -- --secret trigger
```

> **Note:** Disconnecting a LinkedIn/GitHub/Gemini connector immediately revokes Sprite access; if an upstream token itself was compromised, also revoke it at LinkedIn / GitHub / Google AI Studio.

## Smoke-Testing & Enabling the Schedule

```bash
# 1. Dry-run inside the Sprite (generates & runs all 14 gates without pushing or posting):
npm run sprite:dry-run

# 2. Optional staging post visible only to LinkedIn Connections (skips git push & live Pages wait):
fly sprites exec -s ai-trends-daily -- \
  bash /home/sprite/ai-trends-daily/sprite/daily-run.sh \
    --visibility CONNECTIONS --skip-push --skip-live-check

# 3. Enable the 09:00 Europe/Madrid schedule:
#    On Sprites 1 (GitHub Actions workflow, paused by default):
gh variable set SPRITE_AUTOPUBLISH --body true
#    On Sprites 2 (native automation, paused by default):
fly sprites automations resume -s ai-trends-daily daily-publish
```
