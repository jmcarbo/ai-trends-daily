# Publishing to LinkedIn

AI Trends Daily publishes through LinkedIn's official **Share on LinkedIn**
(`w_member_social`) and **Sign In with LinkedIn using OpenID Connect**
(`openid`, `profile`) products. Publishing is a single REST call — no browser
automation runs at publish time.

## What was created

| Resource | Value |
|---|---|
| LinkedIn Page | `AI Trends Daily` — `/company/145549344/` |
| Developer app | `AI Trends Daily Publisher` — id `265197295`, client id `779ckaq0qnmuhd` |
| Redirect URI | `http://localhost:8765/callback` (loopback) |
| Scopes | `openid profile w_member_social email` |
| App credentials | `.secrets/linkedin-app.json` (mode `0600`, git-ignored) |
| Access token | `.secrets/linkedin-token.json` (mode `0600`, 60-day lifetime) |

The Page is permanently tied to the app. The token is personal: treat both
files as passwords and never commit them.

## One-time setup / re-authorization

The setup scripts attach to a Chrome instance already signed in to LinkedIn,
started with remote debugging:

```bash
# macOS example; any Chrome with this flag works
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port=9222 --user-data-dir="$HOME/.chrome-cdp"
```

Then, from the repo root:

```bash
npm install
npm run linkedin:page       # only when no Page exists: pre-fills the form
npm run linkedin:app        # creates the developer app
npm run linkedin:products   # enables Share on LinkedIn + OIDC
npm run linkedin:auth       # OAuth consent -> .secrets/linkedin-token.json
```

`linkedin:auth` is also the interactive refresh command. It reads the client
credentials from the Auth tab when `.secrets/linkedin-app.json` is missing,
registers the loopback redirect if needed, runs the consent flow, and verifies
the token against `/v2/userinfo`. Access tokens last **60 days**; self-serve
apps do not receive refresh tokens.

The portal steps are human-in-the-loop by design (reCAPTCHA, legal terms,
Page verification). The scripts fill forms and open the consent screen; a
person reviews and confirms. Only the publish call is automated.

## Renewal (local + GitHub)

LinkedIn does not issue refresh tokens to self-serve apps, so renewal is a new
consent every ~60 days. One command handles the whole cycle:

```bash
npm run linkedin:check     # read-only: days left, exit 1 under the threshold
npm run linkedin:renew     # consent if due, then update GitHub secrets/variables
npm run linkedin:renew -- --force   # rotate early
npm run linkedin:sync      # push the current token to GitHub without re-consent
```

`linkedin:renew` renews when fewer than 14 days remain (configurable with
`--min-days`), then updates the repository over the `gh` CLI:

| GitHub name | Kind | Value |
|---|---|---|
| `LINKEDIN_ACCESS_TOKEN` | secret | access token, written over stdin (never argv) |
| `LINKEDIN_PERSON_URN` | variable | `urn:li:person:…` |
| `LINKEDIN_TOKEN_EXPIRES_AT` | variable | ISO timestamp used for health checks |
| `LINKEDIN_AUTOPUBLISH` | variable | `false` by default; `true` publishes after the daily run |
| `LINKEDIN_VISIBILITY` | variable | `PUBLIC` (default) or `CONNECTIONS` |
| `LINKEDIN_SCOPE` | variable | granted scopes, used by the e2e suite |

Pass `--repo owner/name` to target another repository, or `--no-gh` to only
refresh the local file. The token is never printed.

The `LinkedIn token health` workflow runs every Monday, calls
`/v2/userinfo` to prove the token is still live, and fails when fewer than 21
days remain. That surfaces the renewal reminder in the Actions tab and by
email. To renew from a local schedule, run
`node scripts/linkedin_renew.mjs --min-days 21` from `cron` or `launchd`; it
only opens the consent screen when the threshold is crossed, then syncs
GitHub.

## Publishing from GitHub Actions

`Publish to LinkedIn` (`.github/workflows/linkedin-publish.yml`) runs:

- **Manually** — Actions → *Publish to LinkedIn* → *Run workflow*, with an
  optional date, visibility, and dry-run flag.
- **Automatically after the daily generator** — only when the repository
  variable `LINKEDIN_AUTOPUBLISH` is `true`. It uses `LINKEDIN_VISIBILITY`.

It is split into two jobs: `publish` runs with read-only repository access and
the LinkedIn secret; `record` runs with write access and no LinkedIn token,
takes the marker file as an artifact, and commits it back to `main`. Automated
runs skip an edition that already has a ledger entry; the manual `force` input
replaces it (deletes the old post first). Dry runs need no credentials and
still run every content validation. The job pins Node 22 and needs no npm
install because the publish scripts use Node built-ins only.

## Secret scanning

```bash
npm run security:scan    # tracked files + full git history
```

`scripts/scan_secrets.py` looks for LinkedIn/GitHub/AWS/Google/OpenAI/Slack
tokens, private keys, assigned credential literals, tracked `.secrets/` files,
and the exact values from `.secrets/*.json` or `LINKEDIN_ACCESS_TOKEN` across
every commit. It treats binary files as text, includes unreachable commits and
dangling blobs (`git fsck`), and never prints the matching line. The `Secret
scan` workflow runs it on every push and weekly with the live token in the
environment, and on pull requests with the base branch's scanner so a PR
cannot weaken the check.

## Publishing locally (CLI)

```bash
# Today's rendered edition: 2160x2700 PNG + linkedin-caption.txt
node scripts/linkedin_publish.mjs publish --date 2026-12-04

# Pick the newest rendered edition, validate without posting, or repost
node scripts/linkedin_publish.mjs publish --latest
node scripts/linkedin_publish.mjs publish --latest --dry-run
node scripts/linkedin_publish.mjs publish --date 2026-12-04 --force

# Other visibility, or a plain text post
node scripts/linkedin_publish.mjs publish --date 2026-12-04 --visibility CONNECTIONS
node scripts/linkedin_publish.mjs text --text "Hello from the official API."

# Delete a post
node scripts/linkedin_publish.mjs delete --urn "urn:li:share:..."
```

`--visibility` is `PUBLIC` (default) or `CONNECTIONS`. The publisher checks
token expiry (from the token file or `LINKEDIN_TOKEN_EXPIRES_AT`) before calling the API, uploads the full 4:5 image through
`/rest/images?action=initializeUpload`, then creates the post with
`/rest/posts` using `content.media` and concise commentary `Full briefing & broadsheet: <GitHub Pages URL>` (pass `--full-caption` to publish the full `linkedin-caption.txt` with Little Text escaping). It uses `LinkedIn-Version: 202611`.

After a successful edition post it writes `editions/YYYY/MM/DD/linkedin-post.json`
(`postUrn`, URL, visibility, timestamp) and refuses to publish that edition
again. **`--force` replaces the existing post**: it deletes the recorded URN
first, then publishes the new one and keeps the old URN under `previous` in
the ledger. `--if-published=skip` is the non-destructive variant used by the
automated run. `--dry-run` runs every validation (including the 3,000-character
limit) and prints the caption length and image size without any network call.

`linkedin-caption.txt` ends with a `--- FIRST COMMENT (PRIMARY SOURCES) ---`
block. `w_member_social` can publish posts but **cannot create comments** —
the Comments API requires the partner-level Community Management API — so the
publisher merges that block into the post body, before the hashtags, and
rewrites the lead-in to “Primary links below.” If an edition would exceed
3,000 characters, the lowest-priority source lines are dropped until it fits
(the largest historical edition lands at 2,944). Apps that later obtain the
Community Management product can pass `--first-comment` to post it separately.

For CI or another machine, set `LINKEDIN_ACCESS_TOKEN` and
`LINKEDIN_PERSON_URN` instead of shipping the token file.

## End-to-end tests

The [e2e](https://e2e.com) suite runs without a browser or a model:

```bash
npm run test:e2e
# 7 passed: token identity, scope, caption contracts, image-upload contract

LINKEDIN_E2E_PUBLISH=1 npx e2e run tests/linkedin-publish.e2e.ts --pass-with-no-tests
# opt-in: creates a CONNECTIONS post and deletes it in fixture teardown
```

Reports land in `.e2e/report.json`; traces and screenshots under
`.e2e/results/`. Without `.secrets/` the API tests skip with an actionable
message, so `npx e2e run` still exits 0 on a fresh clone.

## Security notes

- `.secrets/` is git-ignored; files are written `0600` and the directory is
  forced to `0700`.
- OAuth uses a 128-bit random `state`, validated before the code exchange.
- The callback is intercepted in the browser; no public callback server is
  required.
- The app requests only `w_member_social` for writes. It cannot read
  connections, messages, or other members' data.
- Delete `.secrets/linkedin-token.json` or remove the app under LinkedIn
  *Settings → Data privacy → Permitted services* to revoke access.
