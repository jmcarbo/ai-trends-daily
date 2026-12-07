---
name: ai-trends-daily
description: >-
  Generate, polish, QA-verify, archive to git, and publish today's AI Trends Daily
  edition to the user's LinkedIn account through a CDP-attached Chrome debug
  instance (127.0.0.1:9222). Use when the user asks to "create today's trend",
  "run daily AI trends", "publish today's trend to LinkedIn", during automated
  daily briefings, or when an already-published edition needs an editorial fix.
---

# AI Trends Daily — Generate, Verify & Publish

End-to-end daily workflow for `/Users/joanmarc/dailywork/jmca/ai-trends-daily`:
fetch live AI signals, polish copy for meaning (not just length), pass all 14 QA
gates, commit and push (which deploys GitHub Pages), then publish the 4:5 Swiss
Monolith graphic with the day's briefing link to LinkedIn through a pinned CDP
session. **No comments, replies, or likes.**

## Non-negotiables

1. **One post per edition.** A `Post` click consumes the edition's single post.
   Never click it twice. Retries before the click (attach, media, Next) are allowed;
   after it, only re-scan and verify. The only exception is the consented 5.11
   replacement, which posts once, verifies, then deletes the old post. If the
   outcome is unclear, re-scan recent activity before doing anything else.
2. **Never bypass auth.** A login wall, security check, or CAPTCHA *pauses* the run
   at any step; resume only after the user confirms they handled it. Same for edit
   and delete. Never attempt a workaround.
3. **Never quit, kill, or replace the user's Chrome without an explicit yes** given
   in this conversation. Copying a live profile and relaunching is destructive.
4. **Never post before the briefing URL returns HTTP 200.**
5. **Meaning before budgets.** A field that passes the gates but says nothing is a
   defect. Gates are necessary, not sufficient.
6. **`$PY` is the only interpreter.** Bare `python3` is 3.9.6 here and will fail.

## Prerequisites and preflight

Validated baseline: macOS, `/opt/homebrew/bin/python3.14`, Playwright 1.65,
Chrome/158 with CDP on `127.0.0.1:9222`, `agent-browser` on PATH.

Run once per shell; idempotent (warm run ≈1s). Ends with `set +eu` so later blocks
can handle expected failures.

```bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

PY=.venv/bin/python
if [ -x "$PY" ] && ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] >= (3,11) else 1)' 2>/dev/null; then
  echo "PREFLIGHT: rebuilding old .venv ($("$PY" -V 2>&1))"; rm -rf .venv
fi
if [ ! -x "$PY" ]; then
  BASE=""
  for c in python3.14 python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 \
       && "$c" -c 'import sys, venv; raise SystemExit(0 if sys.version_info[:2] >= (3,11) else 1)' 2>/dev/null; then
      BASE="$(command -v "$c")"; break
    fi
  done
  [ -n "$BASE" ] || { echo "PREFLIGHT: FAIL - no Python >= 3.11 (python3 is $(python3 -V 2>&1))" >&2; exit 1; }
  "$BASE" -m venv .venv
fi

"$PY" -m pip install -q -r requirements.txt

chromium_ok() {
  "$PY" - <<'PYEOF' >/dev/null 2>&1
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    p.chromium.launch().close()
PYEOF
}
if ! chromium_ok; then
  echo "PREFLIGHT: installing Playwright Chromium (~100 MB, one time)"
  "$PY" -m playwright install chromium
fi
chromium_ok || { echo "PREFLIGHT: FAIL - Chromium will not launch" >&2; exit 1; }

"$PY" -c 'import importlib.metadata, sys; print("PYTHON:", sys.version.split()[0]); print("PLAYWRIGHT:", importlib.metadata.version("playwright"))'
echo "CHROMIUM: OK"
echo "PREFLIGHT: PASS"
set +eu; set +o pipefail
```

Expected: `PYTHON:` ≥3.11, `PLAYWRIGHT:` ≥1.48, `CHROMIUM: OK`, `PREFLIGHT: PASS`.
Any `FAIL` stops the run. Re-run this block in every new shell.

## Step 1: Generate today's edition

```bash
DATE="$(TZ=Europe/Madrid date +%F)"
DAY="$DATE"
RDIR=".runs/${DAY//-//}"
EDIR="editions/${DAY//-//}"
export DAY RDIR EDIR
$PY scripts/generate_daily.py --date "$DAY" --force
```

This one command fetches 23 feeds, curates `edition.json`, renders both graphics,
runs the 14 gates, rebuilds READMEs, and audits. Success = exit 0 **and** all of:

| Marker | Meaning |
|---|---|
| `SUMMARY: ok=… degraded=… unavailable=…` | feeds fetched |
| `VERIFY: PASS \| Pulse NN/100 …` | G1–G7 + L1–L7 pass |
| `AUDIT: PASS` | archive consistent |
| `DONE: …/linkedin.png` (+ `edition.png`, caption) | artifacts written |

On `VERIFY: FAIL` or `AUDIT: FAIL`: **do not commit**. Fix copy (Step 2), then
re-render and re-verify. Do **not** re-run `generate_daily.py --from-run` after
manual edits — it re-curates and silently discards them.

If today's edition already exists and was verified and the user only asked to
publish, set `DAY`/`RDIR`/`EDIR` and skip to Step 5.

## Step 2: Polish for meaning, then for length

If you are in a new shell, re-run the Step 1 variable block first (`DAY`, `RDIR`,
`EDIR`).

When `GEMINI_API_KEY` is unset, copy comes from truncation: budget-safe and
meaning-blind. It will print "Drew 466 points and 431 comments" as a summary, or
collapse a headline to the place name inside it.

Log signals which branch ran: `Applied optional Gemini … editorial polish` = API
key used; `WARN: … skipped` or no line = deterministic copy, **not an error**.

### 2.1 Surface map

| Surface | Fields | Consequence |
|---|---|---|
| Broadsheet `edition.png` | tagline; hero kicker/headline/why_it_matters/key_metric; ranks 2–7 bubble_label, bubble_meta, headline, why_it_matters, key_metric; radar title/note/metric; figure big_figure/note | every headline and every `why_it_matters` is public |
| LinkedIn `linkedin.png` | hero **plain_headline** + **plain_summary**; ranks 2–4 **plain_headline** (2 lines) + **plain_summary** (2 lines); figure big_figure + plain_note + source_label | each mover row carries a full sentence plus its one-sentence explanation, so the idea survives instead of collapsing to a label |
| Web only | ranks 5–7 plain_headline; `detail` in the collapsed provenance panel | low priority |

### 2.2 Meaning tests — run before any budget check

| # | Test | Fails when |
|---|---|---|
| M1 | **News, not applause** (why_it_matters, plain_summary): who did what and why it matters today; still makes sense with every metric digit deleted | "Drew 466 points…", "570 Hacker News points and 129 replies." |
| M2 | **Actor + action** (headline, plain_headline, bubble_label): a reader can name the subject and the event | Bare entity: "Silicon Valley", "HF Space". Event shell with no actor: "Joint statement on post-quantum cryptography" |
| M3 | **Metric quarantine**: no *metric payload* outside key_metric, bubble_meta, metric_label, radar.metric, big_figure, and the bars | "26 points and 5 replies.", "597 likes on a trending HF space." Digits inside product names ("Qwen4-35B-A3B") are fine |
| M4 | **No fragments**: complete thought, ASCII punctuation | Dangling of/for/to/with/in/on/and/by/at/from, ellipsis, raw slug, em dash |

Supporting: **M5 attribution** — a verdict belongs to its author ("The Verge calls
it a disaster"), never laundered into house fact. **M6 register** — FT sentence
case, present tense, no hype, at most one verdict word per edition and only if the
source used it.

One line: a headline is actor + verb; a why/summary is actor + verb + consequence
with no metrics; key_metric is where the digits go.

### 2.3 Recover the facts truncation dropped

1. Find the cluster in `$RDIR/raw_signals.json` by `provenance.cluster_ids[0]`
   (never by title).
2. Read richest-first: `signals[].snippet`, `canonical_title`, signal titles, the
   URL path, then metrics.
3. **The URL path is evidence.** `.../jensen-huang-disastrous-performance-congress`
   supports both the actor and the framing. A path with no name
   (`drawsolve.com/blog/building-with-ai`) supports no actor.
4. Write only what those support. If the actor is unknown, name the action with a
   generic subject ("One builder quits big tech"). Never import outside knowledge
   or infer a title, employer, motive, or number.
5. Any number you keep must already exist in `metric_label` or `metrics`.

### 2.4 Repair patterns

| Field | Weak | Strong |
|---|---|---|
| hero headline | Joint statement on post-quantum cryptography *(event shell)* | OpenAI, Anthropic back post-quantum adoption |
| hero plain_headline | Joint statement on post-quantum. | OpenAI, Anthropic back post-quantum shift. |
| hero plain_summary / why | Drew 466 points and 431 comments… | OpenAI and Anthropic back a post-quantum crypto migration. |
| rank 2–7 headline | Silicon Valley, is this your king? | Jensen Huang's disastrous Congress appearance *(verdict is the source's, per its URL slug)* |
| rank 2–7 plain_headline | Silicon Valley | Jensen Huang's Congress flop |
| rank 2–7 why_it_matters | 26 Hacker News points and 5 replies. | The Verge calls his Congress appearance a disaster. |
| bubble_label | Silicon Valley | Huang in Congress |
| radar note | 2.1k HF likes and 570 HN points. | Open weights, image-text-to-text, top of HN. |
| radar title, big_figure, key_metric, bubble_meta | — | leave alone; bare names and digits belong here |

When you fix a row, fix `headline`, `plain_headline`, and `bubble_label` together so
card, bubble, and broadsheet agree.

### 2.5 Self-check before re-rendering

```bash
$PY - "$RDIR/edition.json" <<'PY'
import json,re,sys
e=json.load(open(sys.argv[1]))
MET=re.compile(r"\b(points?|comments?|replies|likes?|stars?|upvotes?|cmt|pts|views?|downloads?)\b")
SHELL=re.compile(r"^(joint statement|report|study|paper|announcement|new|update|launch)\b",re.I)
rows=[("masthead.tagline",e["masthead"]["tagline"])]
for t in e["trends"]:
    for k in ("headline","why_it_matters","plain_headline","plain_summary","bubble_label"):
        if t.get(k): rows.append((f"#{t['rank']} {k}",t[k]))
for r in e["radar"]:
    for k in ("note","plain_note"):
        if r.get(k): rows.append((f"radar.{r['slot']} {k}",r[k]))
for f,s in rows:
    n=len(re.findall(r"[A-Za-z0-9]+(?:[./'-][A-Za-z0-9]+)*",s)); fl=[]
    if n<=2: fl.append("ENTITY")
    if (f.endswith("headline") or "bubble_label" in f) and SHELL.match(s): fl.append("EVENT_SHELL")
    if MET.search(s): fl.append("METRIC")
    if re.search(r"\b(of|for|to|with|in|on|and|by|at|from|as)$",s.rstrip(".")): fl.append("DANGLING")
    if re.search(r"[^\x00-\x7f]",s): fl.append("NONASCII")
    print(f"{','.join(fl) or 'ok':<12} {f:<30} {len(s):>3}c {n:>2}w  {s}")
PY
```

`ok` is **not approval**: the script cannot judge news value. Read every line and
label it NEWS, ENTITY, METRIC, or FRAGMENT; then apply the rubric below. A clean
hero line can still be an event shell with no actor. Two known false positives: a
`bubble_label` that is a product name is acceptable when the row's headline carries
the action, and digits inside model names are not metric payloads.

**Do not change** `provenance`, `cluster_ids`, source URLs, or `source_health`
(G5), nor `id`/`rank`/`heat`/`velocity`/`delta` (G4/G7).

### 2.6 Budgets

| Field | Target / cap | Meaning |
|---|---|---|
| `masthead.tagline` | ≤70c/≤11w (78c/12w) | M5/M6, ends `.` |
| hero `kicker` | ≤24c/≤4w | uppercase tag |
| hero `headline` | ≤54c/≤9w (62c/10w) | M2/M4, no trailing `.` |
| hero `why_it_matters` | ≤78c/≤12w (88c/14w) | M1/M3/M5, ends `.` |
| hero `plain_headline` | ≤44c/≤8w | M2/M4, ends `.` |
| hero `plain_summary` | ≤96c/≤16w | M1/M3/M5, ends `.` |
| secondary `headline` | ≤41c/≤7w (48c/8w) | M2/M4 |
| secondary `why_it_matters` | ≤56c/≤9w (68c/10w) | M1/M3/M5 |
| secondary `plain_headline` | ≤52c/≤8w | M2/M4, full sentence, ends `.`, may run 2 lines |
| secondary `plain_summary` | ≤72c/≤11w | M1/M3/M5, the card's mover sub-sentence, ends `.` |
| `bubble_label` / `bubble_meta` / `key_metric` | ≤19c/≤3w (22c/4w) / ≤22c / ≤24c | M2 label; M3 digits |
| radar `title` / `note` | ≤28c (36c) / ≤52c/≤8w (60c/10w) | title may be a name; note needs M1 |
| figure `big_figure` / `note` / `plain_note` | ≤12c / ≤52c/≤8w / ≤42c/≤7w | digits in figure; M1 in notes |

Three hidden traps: G4 counts desktop words (ceiling 270); L5 editorial words
counts headline/why/key_metric/radar and **ignores `plain_*`** (ceiling 185); L5
rendered tokens counts what is painted on the card (ceiling 258). L1 now counts
physical line boxes: a mover headline over 2 lines, a mover sub-sentence over 2
lines, a hero headline over 3, or a hero summary over 4 fails the gate even when
`-webkit-line-clamp` hides the overflow. `verify.py` blocks emoji, not em dashes:
ASCII is on you.

### 2.7 Re-render

```bash
$PY scripts/render.py "$RDIR/edition.json" --force
```

## Step 3: Verify

If you are in a new shell, re-run the Step 1 variable block first (`DAY`, `RDIR`,
`EDIR`).

Step 1 already ran both renders, all 14 gates, READMEs, and the audit. After any
Step 2 edit, re-run all three; with no Step 2 edit, run tests + visual inspection.

```bash
$PY scripts/verify.py "$EDIR" --variant both | tee /tmp/verify.txt
grep -q "HARD GATES:" /tmp/verify.txt && grep -q "LINKEDIN GATES:" /tmp/verify.txt && grep -q "VERIFY: PASS" /tmp/verify.txt || { echo "VERIFY GATE FAILED"; exit 1; }
$PY scripts/audit_repo.py || { echo "AUDIT FAILED"; exit 1; }
$PY tests/run_tests.py || { echo "TESTS FAILED"; exit 1; }
```

The `grep` line is the gate: `VERIFY: PASS` alone is not enough, because a run
without the LinkedIn render can skip L1–L7 and still print it. Then read
`$EDIR/linkedin.png` and `$EDIR/edition.png` and confirm: no clipping, no overlap,
and the three mover rows read as three standalone statements.

## Step 4: Commit, push, deploy

Only after a clean verify/audit and visual check:

```bash
git add README.md editions/
git diff --cached --quiet || git commit -m "archive: add verified daily edition $DAY"
git pull --rebase
git push
SHA="$(git rev-parse HEAD)"
RID=""
for i in $(seq 1 30); do
  RID="$(gh run list --workflow=pages.yml --limit 20 --json databaseId,headSha \
        --jq ".[] | select(.headSha==\"$SHA\") | .databaseId" | head -1)"
  [ -n "$RID" ] && break; sleep 10
done
[ -n "$RID" ] && gh run watch "$RID" --exit-status --interval 10
```

Filtering by `headSha` prevents watching the previous day's run. Pushing
`editions/**` triggers `.github/workflows/pages.yml`, which deploys
`https://jmcarbo.github.io/ai-trends-daily/editions/$DAY/`.

## Step 5: Publish to LinkedIn

**Chrome must be reachable over CDP on 9222.** A normally-launched Chrome is not
enough on Chrome 136+: the process accepts `--remote-debugging-port` on the default
profile but never opens the port, and writes no `DevToolsActivePort`.

Run 5.2–5.10 **in one shell**: `$PY`, `ab()`, and the payload variables are
shell-local. If a command lands in a new shell, re-run this setup block, then 5.2.

```bash
PY="${PY:-.venv/bin/python}"
[ -x "$PY" ] || { echo "Run the preflight block first"; exit 1; }
DAY="${DAY:-$(TZ=Europe/Madrid date +%F)}"
RDIR=".runs/${DAY//-//}"; EDIR="editions/${DAY//-//}"
export DAY RDIR EDIR
SESSION="${SESSION:-lipost}"
ab() { agent-browser --session "$SESSION" --cdp 9222 --pin-tab "$@"; }
```

### 5.1 Preflight the browser

```bash
curl -fsS --max-time 2 http://127.0.0.1:9222/json/version || echo "NO_CDP"
pgrep -fl "Google Chrome.app/Contents/MacOS/Google Chrome .*remote-debugging-port=9222" | head -1
```

| What you see | Meaning | Action |
|---|---|---|
| `webSocketDebuggerUrl` | healthy debug Chrome | continue |
| Chrome **with** `--user-data-dir=.../.chrome-debug`, no CDP | debug profile, port dead | relaunch it (below) — never re-copy |
| Chrome **without** `--user-data-dir`, no CDP | Chrome ignored the flag on the default profile | stop; offer Way A or B |
| no Chrome, no CDP | no debug instance | stop; offer Way A or B |

Relaunch an existing debug profile. Set `PROFILE` to the `--user-data-dir` seen in
the `pgrep` line. The portless process must be quit first, or `open -na` may hand off
to it and ignore the new port. That is destructive, so ask for an explicit yes:

```bash
PROFILE="${PROFILE:-$HOME/.chrome-debug}"
pkill -f "user-data-dir=$PROFILE --remote-debugging-port=9222"   # ONLY after an explicit yes
sleep 2
open -na "Google Chrome" --args \
  --user-data-dir="$PROFILE" --remote-debugging-port=9222 --restore-last-session
for i in $(seq 1 30); do curl -fsS --max-time 1 http://127.0.0.1:9222/json/version >/dev/null 2>&1 && break; sleep 0.5; done
curl -fsS --max-time 2 http://127.0.0.1:9222/json/version >/dev/null || { echo "CDP FAIL"; exit 1; }
```

**Way A — copy the signed-in profile into a NEW debug directory.** Quitting Chrome
is destructive, so ask first and wait for an explicit yes. Do not run the next
block until then.

```bash
[ ! -e "$HOME/.chrome-debug-waya" ] || { echo "target exists: .chrome-debug-waya"; exit 1; }
osascript -e 'quit app "Google Chrome"'          # ONLY after an explicit yes
rsync -a \
  --exclude 'Default/Cache' --exclude 'Default/Code Cache' --exclude 'Default/GPUCache' \
  --exclude 'Default/Service Worker/CacheStorage' --exclude 'Default/Service Worker/ScriptCache' \
  --exclude 'ShaderCache' --exclude 'GrShaderCache' --exclude 'GraphiteDawnCache' \
  --exclude 'SingletonLock' --exclude 'SingletonSocket' --exclude 'SingletonCookie' \
  --exclude 'Crashpad' \
  "$HOME/Library/Application Support/Google Chrome/" "$HOME/.chrome-debug-waya/"
open -na "Google Chrome" --args \
  --user-data-dir="$HOME/.chrome-debug-waya" --remote-debugging-port=9222 --restore-last-session
for i in $(seq 1 30); do curl -fsS --max-time 1 http://127.0.0.1:9222/json/version >/dev/null 2>&1 && break; sleep 0.5; done
curl -fsS --max-time 2 http://127.0.0.1:9222/json/version >/dev/null || { echo "CDP FAIL"; exit 1; }
```

Never copy into an existing debug directory: it overwrites cookies and can break
that profile's sign-in.

**Way B — fresh debug profile** (no quit; user signs in to LinkedIn once):

```bash
open -na "Google Chrome" --args \
  --user-data-dir="$HOME/.chrome-debug-fresh" --remote-debugging-port=9222 \
  --no-first-run --no-default-browser-check
```

### 5.2 Build the payload

```bash
SKILL=.agents/skills/ai-trends-daily/scripts/prepare_linkedin.py
$PY "$SKILL" --date "$DAY" --check || { echo "ARTIFACTS INVALID - not posted"; exit 1; }
OK=0
for i in 1 2 3 4; do
  if $PY "$SKILL" --date "$DAY" --check --check-live; then OK=1; break; fi
  [ "$i" -lt 4 ] && sleep 300
done
[ "$OK" = 1 ] || { echo "PAGES_PENDING - not posted"; exit 1; }

PAYLOAD="$($PY "$SKILL" --date "$DAY" --format json)"
jget() { printf '%s' "$PAYLOAD" | $PY -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }
IMAGE_PATH="$(jget image_path)"; POST_BODY="$(jget post_body)"; PAGES_URL="$(jget pages_url)"
SD_JSON="$(jget short_date | $PY -c 'import json,sys; print(json.dumps(sys.stdin.read().strip()))')"
URL_JSON="$(printf '%s' "$PAGES_URL" | $PY -c 'import json,sys; print(json.dumps(sys.stdin.read().strip()))')"
```

Never post without `live=200`.

### 5.3 Attach and prove the target

```bash
MARK="attach-$(date +%s)"
ab open "about:blank#$MARK"
ab eval 'location.href'          # must contain the marker
curl -fsS http://127.0.0.1:9222/json/list | $PY -c 'import json,sys; m=sys.argv[1]; print(any(m in (t.get("url") or "") for t in json.load(sys.stdin)))' "$MARK"
```

The last line must print `True`: the tab the CLI navigated must appear in the
target list of the Chrome on 9222. `False` means the CLI drove its own browser —
stop, re-run 5.1, then retry once with `SESSION=lipost2` and re-run 5.3. Do not use
`get cdp-url` as proof (it prints "Browser not launched" when attached). Ignore the
`[agent-browser] launched browser` line; it appears even on a successful attach.
Never run `agent-browser close` on this session, and never use `--auto-connect`.

```bash
ab open https://www.linkedin.com/feed/
```

### 5.4 Guards: load, auth, duplicate

Load the page, then classify it **before** judging whether it is empty:

```bash
ab open https://www.linkedin.com/in/me/recent-activity/all/
STATE="$(cat <<'EOF' | ab eval --stdin
(() => { const t=document.body.innerText||'';
  return { auth: /\/login|\/authwall|\/uas\//.test(location.href) || /Sign in|Join now/i.test(t),
           challenge: /checkpoint\/challenge/.test(location.href) || !!document.querySelector('iframe[src*="captcha"]') || /quick security check/i.test(t),
           empty: /haven.t posted|no activity|start by sharing/i.test(t) }; })()
EOF
)"
CHALLENGE="$(printf '%s' "$STATE" | $PY -c 'import json,sys; print(str(json.load(sys.stdin)["challenge"]).lower())')"
AUTH="$(printf '%s' "$STATE" | $PY -c 'import json,sys; print(str(json.load(sys.stdin)["auth"]).lower())')"
EMPTY="$(printf '%s' "$STATE" | $PY -c 'import json,sys; print(str(json.load(sys.stdin)["empty"]).lower())')"
[ "$CHALLENGE" = "true" ] && { echo "STOP: security challenge - complete it manually"; exit 1; }
[ "$AUTH" = "true" ] && { echo "PAUSE: sign in to LinkedIn, then re-run 5.4"; exit 1; }
```

- `challenge:true` → stop immediately; user completes it manually.
- `auth:true` → pause; ask the user to sign in. Re-open the feed once they confirm.
- Otherwise wait for real post anchors (an empty state is a valid "no posts yet"):

```bash
for i in $(seq 1 20); do
  N="$(ab eval "document.querySelectorAll('a[href*=\"urn:li:activity\"],a[href*=\"/posts/\"]').length" | tr -d '"')"
  [ "$N" != "0" ] && break; sleep 0.5
done
if [ "$N" = "0" ] && [ "$EMPTY" != "true" ]; then
  echo "STOP: duplicate state unknown"; exit 1
fi
```

`N=0` on a loaded, non-empty page exits here; never treat an unloaded feed as
"no duplicate".

```bash
cat <<EOF | ab eval --stdin
(() => {
  const text = document.body.innerText, sd = ${SD_JSON};
  const hits = Array.from(document.querySelectorAll('a[href]'))
    .filter(a => /urn:li:activity|\/posts\/|lnkd\.in/.test(a.href))
    .filter(a => (a.closest('li, article, div')?.innerText || '').includes(sd))
    .map(a => a.href.split('?')[0]);
  return { duplicate: text.includes(sd) || hits.length > 0, hits: hits.slice(0,3) };
})()
EOF
```

`duplicate:true` → stop and report `hits[0]`. Repost only in 5.11 replacement mode,
which bypasses this check for `$OLD_URL` alone.

### 5.5 Open the composer

```bash
ab open https://www.linkedin.com/feed/
ab wait --text "Start a post"
ab eval "(() => { const b = Array.from(document.querySelectorAll('[role=button],button')).find(x => x.innerText.trim()==='Start a post'); if(!b) return 'no-start'; b.click(); return 'clicked'; })()"
ab wait '[role=textbox][contenteditable=true]' --state visible
```

### 5.6 Media: modal → "Upload from computer" → file input

`Media` does **not** mount a file input. It opens a modal; the input appears only
after clicking `Upload from computer`. Both are plain DOM clicks.

```bash
ab eval "(() => { const b=document.querySelector(\"button[aria-label='Media']\"); if(!b) return 'no-media'; b.click(); return 'clicked'; })()"
ab wait --text "Upload from computer"
ab eval "(() => { const b=Array.from(document.querySelectorAll('button,[role=button]')).find(x=>x.innerText.trim()==='Upload from computer'); if(!b) return 'no-upload'; b.click(); return 'clicked'; })()"
ab wait 'input[type=file][accept^="image/"]' --state attached
ab upload "input[type=file][accept^='image/']" "$IMAGE_PATH"
ab eval "document.querySelector('input[type=file][accept^=image]').files.length"   # 1
ab wait --fn 'Array.from(document.querySelectorAll("img")).some(i=>i.src.startsWith("blob:")&&i.naturalWidth>0)'
```

The blob-image wait is the real success gate: the graphic is decoded in the
composer, not merely queued on the input.

### 5.7 Next (Editor step) by coordinates

`click @eN` fails on these buttons; read the viewport centre and click with the
mouse. The eval refuses missing/disabled targets, and the shell refuses to click
without real coordinates.

```bash
COORDS="$(cat <<'EOF' | ab eval --stdin | tr -d '"'
(() => { const b=Array.from(document.querySelectorAll('button')).find(x=>x.innerText.trim()==='Next'&&x.offsetParent);
  if(!b) return 'no-next';
  if(b.disabled || b.getAttribute('aria-disabled')==='true') return 'disabled';
  b.scrollIntoView({block:'center'}); const r=b.getBoundingClientRect();
  return Math.round(r.left+r.width/2)+' '+Math.round(r.top+r.height/2); })()
EOF
)"
[[ "$COORDS" =~ ^[0-9]+[[:space:]][0-9]+$ ]] || { echo "STOP: $COORDS" >&2; exit 1; }
ab mouse move ${COORDS%% *} ${COORDS##* }; ab mouse down; ab mouse up
ab wait --fn 'Array.from(document.querySelectorAll("button")).some(x=>x.innerText.trim()==="Post")'
```

### 5.8 Insert text: focus assert, then equality assert

A coordinate click can land beside the contenteditable, and the editor re-renders
after the image step — that is how `innerText` stays empty and `Post` stays
disabled. Assert focus before typing.

```bash
cat <<'EOF' | ab eval --stdin
(() => { const ed=Array.from(document.querySelectorAll('[role=textbox][contenteditable=true]'))
    .filter(e=>e.offsetWidth>200&&e.offsetHeight>20)
    .sort((a,b)=>b.offsetWidth*b.offsetHeight-a.offsetWidth*a.offsetHeight)[0];
  if(!ed) return 'no-editor'; ed.focus();
  const r=document.createRange(); r.selectNodeContents(ed); r.collapse(false);
  const s=getSelection(); s.removeAllRanges(); s.addRange(r);
  return (ed===document.activeElement||ed.contains(document.activeElement)) ? 'focused' : 'not-focused'; })()
EOF
```

`no-editor` → the Next screen did not open the composer. Click `Back` once, redo
5.7, then stop if it repeats:

```bash
ab eval "(() => { const b=[...document.querySelectorAll('button')].find(x=>x.innerText.trim()==='Back'); if(!b) return 'no-back'; b.click(); return 'clicked'; })()"
```

`not-focused` → click the editor interior once and re-run this eval; never type
into an unfocused editor.

```bash
ab keyboard inserttext "$POST_BODY"
EXPECT_JSON="$(printf '%s' "$POST_BODY" | $PY -c 'import json,sys; print(json.dumps(sys.stdin.read().strip()))')"
cat <<EOF | ab eval --stdin
(() => { const norm=s=>s.replace(/\u200b/g,'').replace(/\s+/g,' ').trim();
  const ed=Array.from(document.querySelectorAll('[role=textbox][contenteditable=true]'))
    .filter(e=>e.offsetWidth>200&&e.offsetHeight>20)
    .sort((a,b)=>b.offsetWidth*b.offsetHeight-a.offsetWidth*a.offsetHeight)[0];
  if(!ed) return 'no-editor';
  return norm(ed.innerText)===norm(${EXPECT_JSON}) ? 'match' : 'mismatch:'+norm(ed.innerText); })()
EOF
```

Must be `"match"`. On mismatch, clear once and re-insert:

```bash
CLEARED="$(cat <<'EOF' | ab eval --stdin
(() => { const ed=Array.from(document.querySelectorAll('[role=textbox][contenteditable=true]'))
    .filter(e=>e.offsetWidth>200&&e.offsetHeight>20)
    .sort((a,b)=>b.offsetWidth*b.offsetHeight-a.offsetWidth*a.offsetHeight)[0];
  if(!ed) return 'no-editor'; ed.focus();
  const r=document.createRange(); r.selectNodeContents(ed);
  const s=getSelection(); s.removeAllRanges(); s.addRange(r);
  document.execCommand('delete');
  return ed.innerText.trim()==='' ? 'cleared' : 'not-cleared'; })()
EOF
)"
[ "$CLEARED" = '"cleared"' ] || { echo "STOP: could not clear editor"; exit 1; }
ab keyboard inserttext "$POST_BODY"
```

Then re-run the match eval. Still mismatched → stop with the draft open.

### 5.9 Post exactly once

```bash
ab wait --fn '(() => { const b=[...document.querySelectorAll("button")].find(x=>x.innerText.trim()==="Post"); return !!b && !b.disabled && b.getAttribute("aria-disabled")!=="true"; })()'
POST_COORDS="$(cat <<'EOF' | ab eval --stdin | tr -d '"'
(() => { const b=Array.from(document.querySelectorAll('button')).find(x=>x.innerText.trim()==='Post'&&x.offsetParent);
  if(!b) return 'no-post';
  if(b.disabled || b.getAttribute('aria-disabled')==='true') return 'disabled';
  b.scrollIntoView({block:'center'}); const r=b.getBoundingClientRect();
  return Math.round(r.left+r.width/2)+' '+Math.round(r.top+r.height/2); })()
EOF
)"
[[ "$POST_COORDS" =~ ^[0-9]+[[:space:]][0-9]+$ ]] || { echo "STOP: $POST_COORDS" >&2; exit 1; }
ab mouse move ${POST_COORDS%% *} ${POST_COORDS##* }; ab mouse down; ab mouse up
```

Click once. `disabled`/`no-post` → fix 5.8; never click a disabled Post.

### 5.10 Capture the permalink and verify

```bash
POST_URL=""
for i in $(seq 1 20); do
  POST_URL="$(ab eval "(() => { const a=Array.from(document.querySelectorAll('a')).find(x=>/View post/i.test(x.innerText)); return a?a.href:''; })()" | tr -d '"')"
  [ -n "$POST_URL" ] && break; sleep 0.25
done
[ -n "$POST_URL" ] || echo "NO_TOAST"
```

Empty after ~5s → **do not click Post again**. Re-scan recent activity:

```bash
OLD_JSON="$(printf '%s' "${OLD_URL:-}" | $PY -c 'import json,sys; print(json.dumps(sys.stdin.read().strip()))')"
if [ -z "$POST_URL" ]; then
  ab open https://www.linkedin.com/in/me/recent-activity/all/
  for i in $(seq 1 20); do
    N="$(ab eval "document.querySelectorAll('a[href*=\"urn:li:activity\"]').length" | tr -d '"')"
    [ "$N" != "0" ] && break; sleep 0.5
  done
  POST_URL="$(cat <<EOF | ab eval --stdin | tr -d '"'
(() => { const sd=${SD_JSON};
  return Array.from(document.querySelectorAll('a[href*="/feed/update/"]'))
    .map(a=>({u:a.href.split('?')[0], t:(a.closest('li,article,div')?.innerText||'')}))
    .find(x=>x.t.includes(sd) && x.u !== ${OLD_JSON})?.u || ''; })()
EOF
)"
fi
[ -n "$POST_URL" ] || { echo "NOT PUBLISHED - stop and ask"; exit 1; }
if [ -n "${OLD_URL:-}" ] && [ "$POST_URL" = "$OLD_URL" ]; then
  echo "NOT PUBLISHED - only the old post exists"; exit 1
fi
```

Verify on the permalink, scoped to the post container (LinkedIn rewrites the body
URL to `lnkd.in`, so a raw-URL check alone false-negatives; a page-wide check
false-positives):

```bash
ab open "$POST_URL"
ab wait --fn "document.body.innerText.includes(${SD_JSON})"
CHECK="$(cat <<EOF | ab eval --stdin
(() => { const sd=${SD_JSON}, raw=${URL_JSON};
  const post = document.querySelector('[data-urn^="urn:li:activity"]') || document.querySelector('article');
  if (!post) return {ok:false, reason:'no-post-container'};
  const text = post.innerText || '';
  const links = Array.from(post.querySelectorAll('a')).map(a=>a.href);
  const shortlink = /lnkd\.in\//.test(text) || links.some(h=>/lnkd\.in\//.test(h));
  const imgs = Array.from(post.querySelectorAll('img')).map(i=>({w:i.naturalWidth,h:i.naturalHeight}))
    .filter(i=>i.w>=500);
  const portrait = imgs.filter(i=>{const r=i.w/i.h; return r>0.75&&r<0.85;}).length;
  const comments = (text.match(/(\d[\d,]*)\s+comments?/i)||[])[0] || 'none';
  return {date:text.includes(sd), shortlink, portrait, comments, ok:text.includes(sd)&&(shortlink||text.includes(raw))&&portrait>0}; })()
EOF
)"
printf '%s\n' "$CHECK"
printf '%s' "$CHECK" | $PY -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("ok") else 1)' \
  || { echo "POST VERIFY FAILED"; exit 1; }
```

Record the evidence (`.runs/` is gitignored; this is advisory, not proof):

```bash
mkdir -p "$RDIR"
cat > "$RDIR/linkedin_state.json" <<EOF
{"date":"$DAY","permalink":"$POST_URL","image_sha256":"$(shasum -a 256 "$EDIR/linkedin.png" | cut -d' ' -f1)"}
EOF
```

Leave the tab open on `$POST_URL`; report it. Do not comment.

### 5.11 Correcting a published post

`Edit post` exposes **text only** — no image element, no file input. Text edits keep
the permalink and engagement; a wrong graphic cannot be replaced.

| Defect | Fix |
|---|---|
| typo, wrong wording, wrong URL | `⋯ → Edit post` → fix text → `Save` |
| wrong graphic, wrong aspect, clipped design | **delete + repost**, with consent |

Replacement is destructive. Ask first, naming what is lost (permalink, reactions,
comments, impressions), and accept only an explicit "delete and repost $DAY".

**Replacement mode.** Capture `OLD_URL` from the 5.4 `hits`, then run 5.5–5.10 once.
5.4 must not block on that permalink: the guard's purpose is to prevent an
*accidental* second post, and this is a deliberate, consented replacement. Publish
the corrected card, verify it in 5.10, and only then delete `$OLD_URL`. If
verification fails, keep the old post.

`$POST_URL` must be a different, verified post before anything is deleted.

Delete, with target assertions:

```bash
[ -n "${OLD_URL:-}" ] && [ "$POST_URL" != "$OLD_URL" ] || { echo "STOP: no verified replacement"; exit 1; }
ab open "$OLD_URL"
ab eval "location.href.replace(/\/$/,'') === '${OLD_URL%/}'"   # must be true
ab eval "document.body.innerText.includes(${SD_JSON})"          # must be true
ab eval "(() => { const b=[...document.querySelectorAll('button')].find(x=>/^Open control menu for post/.test(x.getAttribute('aria-label')||'')); if(!b) return 'no-menu'; b.click(); return 'ok'; })()"
ab wait --fn '[...document.querySelectorAll("[role=menuitem]")].some(e=>e.innerText.trim()==="Delete post")'
ab eval "(() => { const m=[...document.querySelectorAll('[role=menuitem]')].find(e=>e.innerText.trim()==='Delete post'); if(!m) return 'no-item'; m.click(); return 'clicked'; })()"
ab wait --fn 'document.body.innerText.includes("permanently remove this post")'
ab eval "(() => { const t=document.body.innerText||''; const ok=/Delete post\?/.test(t)&&/permanently remove this post/.test(t); if(!ok) return 'no-confirm'; const b=[...document.querySelectorAll('button')].find(x=>x.innerText.trim()==='Delete'&&!x.disabled); if(!b) return 'no-button'; b.click(); return 'confirmed'; })()"
```

If any assertion fails, stop: never delete without confirming the dialog names the
old post. Then prove the swap: `$OLD_URL` shows "no longer available" or redirects
to `/feed/`, and `$POST_URL` still renders.

### 5.12 Failure taxonomy

| Failure | Detection | Action |
|---|---|---|
| no CDP endpoint | curl non-zero | stop; run the 5.1 diagnostics and wait |
| flag ignored on default profile | no `--user-data-dir`, curl fails | stop; offer Way A/B; wait |
| wrong browser attached | marker absent from `/json/list` | stop; fix 5.1; retry once with a new session name |
| auth wall | `/login|/authwall|/uas/` or "Sign in" | pause; user signs in; resume on confirmation |
| CAPTCHA | `/checkpoint/challenge`, captcha iframe | pause; user completes it; never bypass |
| duplicate | guard returns true | stop; report permalink; replace only via 5.11 |
| media modal never opens | `wait --text` exits 1 | reopen composer, retry once, then stop |
| no file input | `wait --state attached` exits 1 | redo Media → Upload once; then stop |
| upload rejected | `files.length` ≠ 1 or blob wait fails | check path + 2160×2700; retry once |
| Next no-ops | `no-next`/`disabled`, Post wait fails | re-read coords, click once, then stop |
| Post disabled | eval returns `disabled` | fix 5.8; never click |
| no toast | `POST_URL` empty after 5s | re-scan activity; never re-click Post |
| tab binding lost | `tab_gone` | `ab tab new "$POST_URL"` to bind a fresh tab, resume |

Retries before the `Post` click are allowed (one per step). After the click, never
click again; only re-scan and verify.

## Reporting

Always report: the permalink (and `lnkd.in` if present), whether the graphic
(portrait 4:5) and link are present, the comment count if shown, any failed state or
retry, whether an old post was deleted and under whose consent, and the tab/URL left
open. Never report success on "Post was clicked" alone — success is a verified
permalink.
