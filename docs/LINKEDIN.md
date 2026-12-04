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

`linkedin:auth` is also the refresh command. It reads the client credentials
from the Auth tab when `.secrets/linkedin-app.json` is missing, registers the
loopback redirect if needed, runs the consent flow, and verifies the token
against `/v2/userinfo`. Access tokens last **60 days**; self-serve apps do not
receive refresh tokens.

The portal steps are human-in-the-loop by design (reCAPTCHA, legal terms,
Page verification). The scripts fill forms and open the consent screen; a
person reviews and confirms. Only the publish call is automated.

## Publishing

```bash
# Today's rendered edition: 2160x2700 PNG + linkedin-caption.txt
node scripts/linkedin_publish.mjs publish --date 2026-12-04

# Other visibility, or a plain text post
node scripts/linkedin_publish.mjs publish --date 2026-12-04 --visibility CONNECTIONS
node scripts/linkedin_publish.mjs text --text "Hello from the official API."

# Delete a post
node scripts/linkedin_publish.mjs delete --urn "urn:li:share:..."
```

`--visibility` is `PUBLIC` (default) or `CONNECTIONS`. The publisher checks
token expiry before calling the API, uploads the image through
`/rest/images?action=initializeUpload`, then creates the post with
`/rest/posts`. It uses `LinkedIn-Version: 202611`.

For CI or another machine, set `LINKEDIN_ACCESS_TOKEN` and
`LINKEDIN_PERSON_URN` instead of shipping the token file.

## End-to-end tests

The [e2e](https://e2e.com) suite runs without a browser or a model:

```bash
npm run test:e2e
# 2 passed: token identity/scope, image-upload contract

LINKEDIN_E2E_PUBLISH=1 npx e2e run tests/linkedin-publish.e2e.ts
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
