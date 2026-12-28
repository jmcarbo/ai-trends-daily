#!/usr/bin/env bash
# End-to-end daily AI Trends Daily pipeline for a Fly.io Sprite.
#
# Security & reliability model:
#   - ZERO secrets live on the Sprite filesystem, env, argv, or checkpoints.
#   - LinkedIn, GitHub, and optional Gemini API calls route through Fly Sprites
#     Connectors (edge-injected credentials).
#   - Uses a private flock lock so overlapping triggers cannot double-post.
#   - Reconciles any unpushed local linkedin-post.json ledger before resetting
#     git state, and halts loudly on pending/ambiguous markers.
#
# Usage:
#   bash sprite/daily-run.sh [--date YYYY-MM-DD] [--from-run DIR] [--dry-run] [--force] \
#     [--visibility PUBLIC|CONNECTIONS] [--skip-generate] [--skip-polish] \
#     [--skip-push] [--skip-publish] [--skip-pull] [--skip-live-check]
set -euo pipefail

export PATH="$HOME/.opencode/bin:$HOME/.local/bin:$PATH"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

# Parse CLI flags BEFORE acquiring lock so --help / bad flags return immediately.
TARGET_DATE=""
FROM_RUN_DIR=""
DRY_RUN=0
FORCE=0
VISIBILITY_OVERRIDE=""
SKIP_GENERATE=0
SKIP_POLISH=0
SKIP_PUSH=0
SKIP_PUBLISH=0
SKIP_PULL=0
SKIP_LIVE_CHECK=0

while [ $# -gt 0 ]; do
  case "$1" in
    --date)
      TARGET_DATE="${2:?--date requires YYYY-MM-DD}"
      shift 2
      ;;
    --from-run)
      FROM_RUN_DIR="${2:?--from-run requires a directory}"
      shift 2
      ;;
    --visibility)
      VISIBILITY_OVERRIDE="${2:?--visibility requires PUBLIC or CONNECTIONS}"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --force)
      FORCE=1
      shift
      ;;
    --skip-generate)
      SKIP_GENERATE=1
      shift
      ;;
    --skip-polish)
      SKIP_POLISH=1
      shift
      ;;
    --skip-push)
      SKIP_PUSH=1
      shift
      ;;
    --skip-publish)
      SKIP_PUBLISH=1
      shift
      ;;
    --skip-pull)
      SKIP_PULL=1
      shift
      ;;
    --skip-live-check)
      SKIP_LIVE_CHECK=1
      shift
      ;;
    -h|--help)
      sed -n '2,17p' "${BASH_SOURCE[0]}"
      exit 0
      ;;
    *)
      echo "ERROR: unknown flag: $1" >&2
      exit 2
      ;;
  esac
done

# Acquire private exclusive lock; distinguish contention (exit 75) from lock errors.
LOCK_DIR="${XDG_RUNTIME_DIR:-$HOME/.cache}/ai-trends-daily"
( umask 077 && mkdir -p "$LOCK_DIR" )
LOCK_FILE="$LOCK_DIR/run.lock"
exec 9>>"$LOCK_FILE"
set +e
flock -n -E 75 9
LOCK_RC=$?
set -e
if [ "$LOCK_RC" -eq 75 ]; then
  echo "ERROR: another ai-trends-daily run is already in progress ($LOCK_FILE)" >&2
  exit 75
elif [ "$LOCK_RC" -ne 0 ]; then
  echo "ERROR: failed to acquire lock $LOCK_FILE (exit $LOCK_RC)" >&2
  exit 1
fi

CONFIG_FILE="${SPRITE_CONFIG_FILE:-$REPO_DIR/.sprite-config.json}"
if [ ! -f "$CONFIG_FILE" ]; then
  echo "ERROR: missing non-secret runtime config at $CONFIG_FILE" >&2
  exit 1
fi

# Refuse to proceed if .sprite-config.json ever got tracked in git.
if git ls-files --error-unmatch -- "$CONFIG_FILE" >/dev/null 2>&1; then
  echo "ERROR: $CONFIG_FILE is tracked in git; untrack it before running" >&2
  exit 1
fi

cfg_get() {
  node -e '
    const fs = require("node:fs");
    const cfg = JSON.parse(fs.readFileSync(process.argv[1], "utf8"));
    const key = process.argv[2];
    const fallback = process.argv[3] ?? "";
    const val = cfg[key];
    process.stdout.write(val === undefined || val === null ? fallback : String(val));
  ' "$CONFIG_FILE" "$1" "${2:-}"
}

GITHUB_REPO="$(cfg_get repo jmcarbo/ai-trends-daily)"
GITHUB_BRANCH="$(cfg_get branch main)"
LINKEDIN_PERSON_URN="$(cfg_get personUrn "")"
LINKEDIN_TOKEN_EXPIRES_AT="$(cfg_get tokenExpiresAt "")"
VISIBILITY="${VISIBILITY_OVERRIDE:-$(cfg_get visibility PUBLIC)}"
LINKEDIN_CONNECTOR="$(cfg_get linkedinConnector linkedin-api)"
LINKEDIN_UPLOAD_CONNECTOR="$(cfg_get linkedinUploadConnector linkedin-upload-api)"
GITHUB_CONNECTOR="$(cfg_get githubConnector github-api)"
GEMINI_CONNECTOR="$(cfg_get geminiConnector gemini)"
OLLAMA_CONNECTOR="$(cfg_get ollamaConnector ollama)"
POLISH_MODEL="$(cfg_get polishModel deepseek-v4.1-flash:1214)"
LINKEDIN_GATEWAY_CFG="$(cfg_get linkedinGatewayUrl "")"
LINKEDIN_UPLOAD_GATEWAY_CFG="$(cfg_get linkedinUploadGatewayUrl "")"
GITHUB_GATEWAY_CFG="$(cfg_get githubGatewayUrl "")"
GEMINI_GATEWAY_CFG="$(cfg_get geminiGatewayUrl "")"
OLLAMA_GATEWAY_CFG="$(cfg_get ollamaGatewayUrl "")"
PAGES_WAIT_ATTEMPTS="$(cfg_get pagesWaitAttempts 40)"
PAGES_WAIT_SECONDS="$(cfg_get pagesWaitSeconds 15)"

case "$VISIBILITY" in
  PUBLIC|CONNECTIONS) ;;
  *) echo "ERROR: visibility must be PUBLIC or CONNECTIONS, got '$VISIBILITY'" >&2; exit 2 ;;
esac

if [[ ! "$GITHUB_BRANCH" =~ ^[A-Za-z0-9_./-]+$ ]] || [[ "$GITHUB_BRANCH" == *..* ]] || [[ "$GITHUB_BRANCH" == -* ]]; then
  echo "ERROR: invalid configured branch '$GITHUB_BRANCH'" >&2
  exit 2
fi
if [[ ! "$PAGES_WAIT_ATTEMPTS" =~ ^[1-9][0-9]*$ ]] || [[ ! "$PAGES_WAIT_SECONDS" =~ ^[1-9][0-9]*$ ]]; then
  echo "ERROR: pagesWaitAttempts and pagesWaitSeconds must be positive integers" >&2
  exit 2
fi
if [ "$DRY_RUN" -eq 0 ] && [ "$SKIP_PUSH" -eq 1 ] && [ "$SKIP_PUBLISH" -eq 0 ] && [ "$SKIP_LIVE_CHECK" -eq 0 ]; then
  echo "ERROR: --skip-push with live publish would wait for an unpublished Pages URL. Pass --skip-live-check explicitly for staging." >&2
  exit 2
fi
if [ -n "$FROM_RUN_DIR" ]; then
  if [ ! -f "$FROM_RUN_DIR/raw_signals.json" ] || [ ! -f "$FROM_RUN_DIR/fetch-log.json" ]; then
    echo "ERROR: --from-run '$FROM_RUN_DIR' must contain raw_signals.json and fetch-log.json" >&2
    exit 2
  fi
fi

PY="$REPO_DIR/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "ERROR: Python virtualenv missing at $PY. Run npm run sprite:deploy first." >&2
  exit 1
fi

# Discover Fly Sprites Connectors (Sprites 2 sprite-env first, Sprites 1 config fallback).
resolve_connector_from_sprite_env() {
  local target="$1"
  if ! command -v sprite-env >/dev/null 2>&1; then
    return 0
  fi
  local raw=""
  raw="$(sprite-env connectors list 2>/dev/null || true)"
  if [ -n "$raw" ]; then
    local found=""
    found="$(node -e '
      const raw = process.argv[1];
      const target = process.argv[2].toLowerCase();
      try {
        const oi = raw.indexOf("{"), ai = raw.indexOf("[");
        const start = oi >= 0 && ai >= 0 ? Math.min(oi, ai) : Math.max(oi, ai);
        if (start < 0) process.exit(0);
        const end = Math.max(raw.lastIndexOf("}"), raw.lastIndexOf("]"));
        const data = JSON.parse(raw.slice(start, end + 1));
        const list = Array.isArray(data) ? data : (data.connections || data.connectors || []);
        for (const c of list) {
          const names = [c.name, c.provider_account_name, c.provider_account_id, c.provider, c.service, c.id]
            .filter(Boolean)
            .map(s => String(s).toLowerCase());
          if (names.includes(target) && c.gateway_base_url) {
            process.stdout.write(String(c.gateway_base_url));
            process.exit(0);
          }
        }
      } catch {}
    ' "$raw" "$target")"
    if [ -n "$found" ]; then
      printf '%s' "$found"
      return 0
    fi
  fi
  raw="$(sprite-env connectors find "$target" 2>/dev/null || true)"
  if [ -n "$raw" ]; then
    node -e '
      const raw = process.argv[1];
      try {
        const start = raw.indexOf("{");
        const end = raw.lastIndexOf("}");
        if (start < 0 || end < start) process.exit(0);
        const data = JSON.parse(raw.slice(start, end + 1));
        if (data.match === "connected" && data.connector && data.connector.gateway_base_url) {
          process.stdout.write(String(data.connector.gateway_base_url));
        }
      } catch {}
    ' "$raw"
  fi
}

LINKEDIN_API_BASE="${LINKEDIN_API_BASE:-$(resolve_connector_from_sprite_env "$LINKEDIN_CONNECTOR")}"
LINKEDIN_API_BASE="${LINKEDIN_API_BASE:-$LINKEDIN_GATEWAY_CFG}"
LINKEDIN_UPLOAD_API_BASE="${LINKEDIN_UPLOAD_API_BASE:-$(resolve_connector_from_sprite_env "$LINKEDIN_UPLOAD_CONNECTOR")}"
LINKEDIN_UPLOAD_API_BASE="${LINKEDIN_UPLOAD_API_BASE:-$LINKEDIN_UPLOAD_GATEWAY_CFG}"
# Do NOT fall back to un-revokable built-in github OAuth; require explicit githubConnector/config.
GITHUB_API_BASE="${GITHUB_API_BASE:-$(resolve_connector_from_sprite_env "$GITHUB_CONNECTOR")}"
GITHUB_API_BASE="${GITHUB_API_BASE:-$GITHUB_GATEWAY_CFG}"
GEMINI_API_BASE="${GEMINI_API_BASE:-$(resolve_connector_from_sprite_env "$GEMINI_CONNECTOR")}"
GEMINI_API_BASE="${GEMINI_API_BASE:-$GEMINI_GATEWAY_CFG}"
OLLAMA_API_BASE="${OLLAMA_API_BASE:-$(resolve_connector_from_sprite_env "$OLLAMA_CONNECTOR")}"
OLLAMA_API_BASE="${OLLAMA_API_BASE:-$OLLAMA_GATEWAY_CFG}"

echo "[connectors] linkedin=$([ -n "$LINKEDIN_API_BASE" ] && echo connected || echo missing) linkedin_upload=$([ -n "$LINKEDIN_UPLOAD_API_BASE" ] && echo connected || echo missing) github=$([ -n "$GITHUB_API_BASE" ] && echo connected || echo missing) ollama=$([ -n "$OLLAMA_API_BASE" ] && echo connected || echo optional-unset) gemini=$([ -n "$GEMINI_API_BASE" ] && echo connected || echo optional-unset)"

export LINKEDIN_PERSON_URN
export LINKEDIN_TOKEN_EXPIRES_AT
[ -n "$LINKEDIN_API_BASE" ] && export LINKEDIN_API_BASE
[ -n "$LINKEDIN_UPLOAD_API_BASE" ] && export LINKEDIN_UPLOAD_API_BASE
[ -n "$GITHUB_API_BASE" ] && export GITHUB_API_BASE
[ -n "$GEMINI_API_BASE" ] && export GEMINI_API_BASE
[ -n "$OLLAMA_API_BASE" ] && export OLLAMA_API_BASE

# Reconcile any dirty/untracked local linkedin-post.json ledgers BEFORE git reset!
reconcile_local_ledgers() {
  local dirty_ledgers
  dirty_ledgers="$(git status --porcelain=v1 -uall -- 'editions/**/linkedin-post.json' | awk '{print $2}')"
  if [ -z "$dirty_ledgers" ]; then
    return 0
  fi
  echo "[reconcile] Found unpushed local LinkedIn ledger(s) before sync:"
  echo "$dirty_ledgers"
  while IFS= read -r ledger_path; do
    [ -f "$ledger_path" ] || continue
    local state
    state="$(node -e '
      const d = JSON.parse(require("node:fs").readFileSync(process.argv[1], "utf8"));
      if (d && typeof d.postUrn === "string" && d.postUrn) process.stdout.write("live:" + d.postUrn);
      else process.stdout.write("pending:" + (d?.status || (d?.replacing ? "replacing" : "unknown")));
    ' "$ledger_path")"
    if [[ "$state" == pending:* ]]; then
      echo "ERROR: local ledger $ledger_path is in ambiguous state ($state). Inspect LinkedIn profile before retrying!" >&2
      exit 1
    fi
    if [ "$DRY_RUN" -eq 0 ] && [ "$SKIP_PUSH" -eq 0 ]; then
      if [ -z "$GITHUB_API_BASE" ] && [ -z "${GITHUB_TOKEN:-}" ]; then
        echo "ERROR: cannot push pending ledger $ledger_path ($state) because GitHub connector is unavailable" >&2
        exit 1
      fi
      echo "[reconcile] Pushing unrecorded live ledger $ledger_path ($state) to $GITHUB_REPO@$GITHUB_BRANCH..."
      node scripts/github_commit_api.mjs \
        --repo "$GITHUB_REPO" \
        --branch "$GITHUB_BRANCH" \
        --message "publish: recover unpushed LinkedIn ledger ($ledger_path)" \
        --paths "$ledger_path"
    fi
  done <<< "$dirty_ledgers"
}

if [ "$DRY_RUN" -eq 0 ]; then
  reconcile_local_ledgers
fi

# Log every run to a persistent non-secret file on the Sprite for easy post-mortem debugging.
mkdir -p "$REPO_DIR/.runs"
exec > >(tee "$REPO_DIR/.runs/last-run.log") 2>&1

# Sync repository cleanly to latest origin branch.
if [ "$SKIP_PULL" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
  echo "[sync] Updating $GITHUB_REPO@$GITHUB_BRANCH..."
  git fetch --no-tags origin "refs/heads/$GITHUB_BRANCH:refs/remotes/origin/$GITHUB_BRANCH"
  git reset --hard "refs/remotes/origin/$GITHUB_BRANCH"
  # Remove stale untracked artifacts under README.md/editions/ (without -x, preserving .venv/.runs/.sprite-config.json).
  git clean -fd -- README.md editions
elif [ "$SKIP_PULL" -eq 0 ] && [ "$DRY_RUN" -eq 1 ]; then
  echo "[sync] Dry-run: fetching origin/$GITHUB_BRANCH (no reset)..."
  git fetch --no-tags origin "refs/heads/$GITHUB_BRANCH:refs/remotes/origin/$GITHUB_BRANCH" || true
fi

# Resolve edition date in config.json timezone (Europe/Madrid).
if [ -n "$TARGET_DATE" ]; then
  DAY="$TARGET_DATE"
else
  DAY="$("$PY" -c '
import datetime as dt, json
from zoneinfo import ZoneInfo
cfg = json.load(open("config.json"))
tz = ZoneInfo(cfg.get("timezone", "Europe/Madrid"))
print(dt.datetime.now(tz).strftime("%Y-%m-%d"))
')"
fi

if [[ ! "$DAY" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
  echo "ERROR: invalid date '$DAY'" >&2
  exit 2
fi

EDIR="editions/${DAY//-//}"
LEDGER="$EDIR/linkedin-post.json"
echo "=== AI Trends Daily Sprite Run: $DAY (dry_run=$DRY_RUN visibility=$VISIBILITY) ==="

# Idempotency guard: inspect ledger state explicitly (never skip on pending/replacing!).
if [ -f "$LEDGER" ] && [ "$FORCE" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
  LEDGER_STATE="$(node -e '
    const d = JSON.parse(require("node:fs").readFileSync(process.argv[1],"utf8"));
    if (d && typeof d.postUrn === "string" && d.postUrn) process.stdout.write("live:" + d.postUrn);
    else process.stdout.write("ambiguous:" + (d?.status || (d?.replacing ? "replacing" : "unknown")));
  ' "$LEDGER")"
  if [[ "$LEDGER_STATE" == live:* ]]; then
    echo "SKIP: $DAY already has a live LinkedIn ledger at $LEDGER ($LEDGER_STATE)"
    exit 0
  else
    echo "ERROR: $LEDGER is in non-live state ($LEDGER_STATE); inspect LinkedIn and pass --force if safe" >&2
    exit 1
  fi
fi

# Preflight connector health BEFORE generating/committing (live runs only).
if [ "$DRY_RUN" -eq 0 ] && [ "$SKIP_PUBLISH" -eq 0 ]; then
  if [ -z "$LINKEDIN_API_BASE" ] && [ -z "${LINKEDIN_ACCESS_TOKEN:-}" ]; then
    echo "ERROR: LinkedIn connector '$LINKEDIN_CONNECTOR' is not connected. Seed with: npm run sprite:rotate -- --secret linkedin --stdin" >&2
    exit 1
  fi
  if [ -z "$LINKEDIN_PERSON_URN" ]; then
    echo "ERROR: personUrn is missing in $CONFIG_FILE" >&2
    exit 1
  fi
  echo "[health] Verifying LinkedIn token & expiry via connector gateway..."
  node scripts/linkedin_renew.mjs --check --min-days 1 --live --require-expiry
  set +e
  WARN_OUT="$(node scripts/linkedin_renew.mjs --check --min-days 21 --require-expiry 2>&1)"
  WARN_RC=$?
  set -e
  if [ "$WARN_RC" -ne 0 ]; then
    echo "WARN: LinkedIn token renewal due soon ($WARN_OUT) — rotate via: npm run sprite:rotate -- --secret linkedin --stdin" >&2
  fi
fi

if [ "$DRY_RUN" -eq 0 ] && [ "$SKIP_PUSH" -eq 0 ]; then
  if [ -z "$GITHUB_API_BASE" ] && [ -z "${GITHUB_TOKEN:-}" ]; then
    echo "ERROR: GitHub connector '$GITHUB_CONNECTOR' is not connected. Seed with: npm run sprite:rotate -- --secret github --stdin" >&2
    exit 1
  fi
fi

# Step 1: Generate, optionally polish via OpenCode + Ollama Cloud, verify (14 gates), audit, and test.
if [ "$SKIP_GENERATE" -eq 0 ]; then
  echo "[1/4] Generating daily edition for $DAY..."
  GEN_ARGS=(scripts/generate_daily.py --date "$DAY" --force)
  if [ -n "$FROM_RUN_DIR" ]; then
    echo "[1/4] Reusing saved signals from $FROM_RUN_DIR"
    GEN_ARGS+=(--from-run "$FROM_RUN_DIR")
  fi
  "$PY" "${GEN_ARGS[@]}"
  if [ "$SKIP_POLISH" -eq 0 ] && [ -n "${OLLAMA_API_BASE:-}" ]; then
    if command -v opencode >/dev/null 2>&1; then
      node scripts/polish_with_opencode.mjs --date "$DAY" --model "$POLISH_MODEL" --python "$PY"
    else
      echo "WARN: ollama connector is configured but opencode CLI is not installed; skipping editorial polish." >&2
    fi
  elif [ "$SKIP_POLISH" -eq 0 ]; then
    echo "[polish] Ollama Cloud connector not configured; keeping baseline copy (seed via: npm run sprite:rotate -- --secret ollama --stdin)."
  fi
  "$PY" scripts/verify.py "$EDIR" --variant both
  "$PY" scripts/audit_repo.py
  "$PY" tests/run_tests.py
else
  echo "[1/4] Skipping generation (--skip-generate)."
fi

# Step 2: Commit & push edition artifacts via GitHub Git Data API (zero secret in VM).
if [ "$SKIP_PUSH" -eq 0 ]; then
  echo "[2/4] Committing edition $DAY to $GITHUB_REPO@$GITHUB_BRANCH..."
  COMMIT_ARGS=(
    scripts/github_commit_api.mjs
    --repo "$GITHUB_REPO"
    --branch "$GITHUB_BRANCH"
    --message "archive: add verified daily edition $DAY"
    --paths "README.md,editions/"
  )
  if [ "$DRY_RUN" -eq 1 ]; then
    COMMIT_ARGS+=(--dry-run)
  fi
  node "${COMMIT_ARGS[@]}"
  if [ "$DRY_RUN" -eq 0 ]; then
    git fetch --no-tags origin "refs/heads/$GITHUB_BRANCH:refs/remotes/origin/$GITHUB_BRANCH"
    git reset --hard "refs/remotes/origin/$GITHUB_BRANCH"
  fi
else
  echo "[2/4] Skipping GitHub push (--skip-push)."
fi

# Step 3: Validate artifacts and wait for GitHub Pages URL to return HTTP 200.
PREPARE_SCRIPT=".agents/skills/ai-trends-daily/scripts/prepare_linkedin.py"
if [ "$SKIP_PUBLISH" -eq 0 ]; then
  echo "[3/4] Validating LinkedIn artifacts for $DAY..."
  "$PY" "$PREPARE_SCRIPT" --date "$DAY" --check

  if [ "$DRY_RUN" -eq 0 ] && [ "$SKIP_LIVE_CHECK" -eq 0 ]; then
    echo "[3/4] Waiting for GitHub Pages URL to return HTTP 200 (up to $((PAGES_WAIT_ATTEMPTS * PAGES_WAIT_SECONDS))s)..."
    LIVE_OK=0
    for ((i = 1; i <= PAGES_WAIT_ATTEMPTS; i++)); do
      if "$PY" "$PREPARE_SCRIPT" --date "$DAY" --check --check-live; then
        LIVE_OK=1
        break
      fi
      if [ "$i" -lt "$PAGES_WAIT_ATTEMPTS" ]; then
        sleep "$PAGES_WAIT_SECONDS"
      fi
    done
    if [ "$LIVE_OK" -ne 1 ]; then
      echo "ERROR: GitHub Pages URL for $DAY did not return HTTP 200 in time — aborting before LinkedIn publish." >&2
      exit 1
    fi
  elif [ "$SKIP_LIVE_CHECK" -eq 1 ]; then
    echo "[3/4] Skipping live GitHub Pages check (--skip-live-check)."
  fi

  # Step 4: Publish to LinkedIn via official API through connector gateway.
  echo "[4/4] Publishing $DAY to LinkedIn (visibility=$VISIBILITY, dry_run=$DRY_RUN)..."
  PUB_ARGS=(
    scripts/linkedin_publish.mjs
    publish
    --date "$DAY"
    --visibility "$VISIBILITY"
    --if-published=skip
  )
  if [ "$DRY_RUN" -eq 1 ]; then
    PUB_ARGS+=(--dry-run)
  fi
  if [ "$FORCE" -eq 1 ]; then
    PUB_ARGS+=(--force)
  fi

  set +e
  node "${PUB_ARGS[@]}"
  PUB_RC=$?
  set -e

  # Commit any updated ledger/tombstone even if replace failed mid-way, so remote stays truthful.
  if [ "$DRY_RUN" -eq 0 ] && [ "$SKIP_PUSH" -eq 0 ] && [ -f "$LEDGER" ]; then
    if git status --porcelain=v1 -uall -- "$LEDGER" | grep -q .; then
      echo "[4/4] Recording LinkedIn ledger ($LEDGER) to $GITHUB_REPO@$GITHUB_BRANCH..."
      if node scripts/github_commit_api.mjs \
        --repo "$GITHUB_REPO" \
        --branch "$GITHUB_BRANCH" \
        --message "publish: record LinkedIn post $DAY" \
        --paths "$LEDGER"; then
        git fetch --no-tags origin "refs/heads/$GITHUB_BRANCH:refs/remotes/origin/$GITHUB_BRANCH"
        git reset --hard "refs/remotes/origin/$GITHUB_BRANCH"
      else
        echo "ERROR: LinkedIn ledger commit failed; local ledger retained at $LEDGER for next-run reconciliation." >&2
        cat "$LEDGER" >&2 || true
        exit 1
      fi
    fi
  elif [ "$DRY_RUN" -eq 0 ] && [ "$SKIP_PUSH" -eq 1 ] && [ -f "$LEDGER" ]; then
    echo "WARN: staging run (--skip-push) did NOT commit $LEDGER to GitHub." >&2
  fi

  if [ "$PUB_RC" -ne 0 ]; then
    exit "$PUB_RC"
  fi
else
  echo "[3/4 & 4/4] Skipping LinkedIn publish (--skip-publish)."
fi

echo "=== DONE: AI Trends Daily Sprite Run ($DAY) ==="
