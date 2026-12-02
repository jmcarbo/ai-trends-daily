---
name: ai-trends-daily
description: >-
  Generate, polish, QA-verify, archive to git, and publish today's AI Trends Daily
  edition to the user's LinkedIn account via their currently open Chrome browser.
  Use when the user asks to "create today's trend", "run daily AI trends",
  "publish today's trend to LinkedIn", or during automated daily briefings.
---

# AI Trends Daily — Generate, Verify & Publish

End-to-end daily workflow for `/Users/joanmarc/dailywork/jmca/ai-trends-daily`:
fetch live AI signals, polish deterministic headlines, pass all 14 automated QA gates,
commit and push the archive, and publish the 4:5 Swiss Monolith graphic + caption +
primary-source first comment to LinkedIn in the user's open Chrome browser.

## Prerequisites

- Working directory: repository root (`config.json`, `scripts/`, `editions/`).
- Python 3.11+ with Playwright Chromium (`python3 scripts/generate_daily.py` runs locally).
- Google Chrome open with an authenticated LinkedIn session and `agent-browser` CLI installed.

## Step 1: Generate Today's Edition

Determine `YYYY-MM-DD` in `config.json`'s `timezone` (`Europe/Madrid`). If today's verified edition does not already exist (or the user asks to regenerate), run:

```bash
python3 scripts/generate_daily.py --date YYYY-MM-DD --force
```

If today's `editions/YYYY/MM/DD/` already exists and was verified and the user only asked to publish, skip Step 1 and Step 2 and jump to Step 3 or Step 5.

## Step 2: Review & Polish Editorial Copy

When `GEMINI_API_KEY` is unset, `generate_daily.py` uses deterministic truncation that can clip clauses or leave raw prefixes.

1. Read `.runs/YYYY/MM/DD/edition.json` and check any truncated titles/descriptions against `.runs/YYYY/MM/DD/raw_signals.json` (match by `provenance.cluster_ids`).
2. Edit `.runs/YYYY/MM/DD/edition.json` to tighten awkward or clipped text into crisp, complete Financial Times sentence-case English strictly faithful to the fetched signals (zero fabricated facts, zero emojis, pure ASCII punctuation).
3. Respect all copy budgets enforced by `verify.py` (`G4` and `L1–L7`):

| Field | Target / Hard Cap | Notes |
|---|---|---|
| `masthead.tagline` | `<=70c / <=11w` (cap `78c / 12w`) | Ends with `.` |
| Hero (`rank 1`) `kicker` | `<=24c / <=4w` | Uppercase short tag |
| Hero (`rank 1`) `headline` | `<=54c / <=9w` (cap `62c / 10w`) | Complete clause, no trailing `.` |
| Hero (`rank 1`) `why_it_matters` | `<=78c / <=12w` (cap `88c / 14w`) | Ends with `.` |
| Hero (`rank 1`) `plain_headline` | `<=44c / <=8w` | Ends with `.` (used on LinkedIn PNG) |
| Hero (`rank 1`) `plain_summary` | `<=96c / <=16w` | Ends with `.` (used on LinkedIn PNG) |
| Secondary (`rank 2..7`) `headline` | `<=41c / <=7w` (cap `48c / 8w`) | Complete clause |
| Secondary (`rank 2..7`) `why_it_matters` | `<=56c / <=9w` (cap `68c / 10w`) | Ends with `.` |
| Secondary (`rank 2..7`) `plain_headline` | `<=28c / <=5w` | No trailing `.` |
| All `bubble_label` / `bubble_meta` / `key_metric` | `<=19c / <=3w` (cap `22c / 4w`) / `<=22c` / `<=24c` | Bubble + ledger fit |
| Radar (`repo`/`paper`/`model`) `title` / `note` | `<=28c` (cap `36c`) / `<=52c / <=8w` (cap `60c / 10w`) | `note` ends with `.` |
| Radar `figure` `big_figure` / `note` / `plain_note` | `<=12c` / `<=52c / <=8w` / `<=42c / <=7w` | `plain_note` used in Stat of the Day |

**Do NOT modify** `provenance.cluster_ids`, `source_health`, `delta`, or source HTTPS URLs (Gate `G5` validates exact provenance against `.runs/YYYY/MM/DD/`).

4. If `.runs/YYYY/MM/DD/edition.json` was edited, re-render both graphics, thumbnails, captions, and hierarchical READMEs:

```bash
python3 scripts/render.py .runs/YYYY/MM/DD/edition.json --force
```

## Step 3: Verify All 14 QA Gates, Audit, Tests, and Visuals

Run all deterministic checks:

```bash
python3 scripts/verify.py editions/YYYY/MM/DD --variant both
python3 scripts/audit_repo.py
python3 tests/run_tests.py
```

All 7 desktop gates (`G1–G7`), all 7 LinkedIn gates (`L1–L7`), `audit_repo.py`, and `tests/run_tests.py` must pass (`VERIFY: PASS`, `AUDIT: PASS`, `OK`).
Visually inspect `editions/YYYY/MM/DD/linkedin.png` and `editions/YYYY/MM/DD/edition.png` (`read_file`) to confirm clean layout and zero clipping or overlap.

## Step 4: Commit & Push the Daily Archive

Unless the user asks not to commit/push, commit and push the generated edition and rebuilt READMEs:

```bash
git add README.md editions/
git commit -m "archive: add verified daily edition YYYY-MM-DD"
git push
```

## Step 5: Publish to LinkedIn via Currently Open Chrome Browser

Use [prepare_linkedin.py](./scripts/prepare_linkedin.py) to validate artifacts and split the briefing + primary sources into ordered comments (`<= 1,200` chars each, safely under LinkedIn's 1,250-char comment cap), then drive the user's running Chrome session via `agent-browser --auto-connect`.

> **Image-First Layout & LinkedIn SDUI Quirks (Verified):**
> 1. **Image appears first:** LinkedIn's feed composer always renders post-body text *above* attached media. To guarantee the `linkedin.png` graphic appears **first** and all text appears **after** the image, publish an image-only post (leave the post composer textbox empty) and post all briefing copy, hashtags, and primary source links sequentially in comments.
> 2. **Never disturb existing tabs:** Always open a dedicated tab with `agent-browser --auto-connect tab new <url>` and keep actions on that tab.
> 3. **Buttons inside the composer/comment UI (`covered by <::after>`):** LinkedIn renders an inner `<span::after>` (`content: ""`) inside SDUI buttons (`Media`, `Next`, `Post`, `Comment` submit), which causes `agent-browser click @eN` to reject the click. Scroll the target into view, read its viewport center `(x, y)` with `eval` (`getBoundingClientRect()`), and click via `mouse move <x> <y>`, `mouse down`, `mouse up`.
> 4. **Multiline ProseMirror text:** Focus the comment `[aria-label="Text editor for creating comment"]` box via mouse coordinates and insert each comment with `keyboard inserttext` (LinkedIn converts newlines into clean `<p>` paragraphs).

1. **Validate & inspect payload:**

```bash
python3 .agents/skills/ai-trends-daily/scripts/prepare_linkedin.py --date YYYY-MM-DD --check
python3 .agents/skills/ai-trends-daily/scripts/prepare_linkedin.py --date YYYY-MM-DD --format json
```

2. **Open a dedicated new tab and run duplicate/auth guards:**

```bash
agent-browser --auto-connect tab new https://www.linkedin.com/in/me/recent-activity/all/
agent-browser --auto-connect wait 3000
agent-browser --auto-connect eval "document.body.innerText.includes('<SHORT_DATE>')"
```

   - **Auth/CAPTCHA safety guard:** If LinkedIn redirects to a login wall, security challenge, or CAPTCHA, **stop immediately** and ask the user to sign in or complete the challenge manually in Chrome. Never attempt to bypass anti-bot or auth gates.
   - **Duplicate guard:** Replace `<SHORT_DATE>` with `short_date` from Step 5.1 (e.g., `2 DEC 2026`). LinkedIn's "All activity" view includes comments you posted containing `<SHORT_DATE>`, so if `true`, stop and report the existing post instead of double-posting.

3. **Open the post composer on LinkedIn Feed** in that same new tab (trigger the React `div[role="button"]` directly via `.click()` so hydration never swallows a pointer click):

```bash
agent-browser --auto-connect open https://www.linkedin.com/feed/
agent-browser --auto-connect wait --text "Start a post"
agent-browser --auto-connect wait 1500
agent-browser --auto-connect eval "Array.from(document.querySelectorAll('[role=button], button')).find(x => x.innerText.trim() === 'Start a post').click()"
agent-browser --auto-connect wait 1500
```

4. **Upload `linkedin.png` (`2160×2700`):**
   - Click the composer's `Media` button using its viewport center coordinates (due to `<span::after>`):

```bash
COORDS="$(agent-browser --auto-connect eval "(() => { const b = document.querySelector('button[aria-label=\"Media\"]'); const r = b.getBoundingClientRect(); return Math.round(r.left + r.width/2) + ' ' + Math.round(r.top + r.height/2); })()" | tr -d '\"')"
agent-browser --auto-connect mouse move ${COORDS%% *} ${COORDS##* }
agent-browser --auto-connect mouse down && agent-browser --auto-connect mouse up
agent-browser --auto-connect wait 1500
```

   - Upload `linkedin.png` to the mounted `input[type="file"]` and advance past the Editor step via `Next` coordinates:

```bash
agent-browser --auto-connect upload 'input[type="file"]' "<IMAGE_PATH>"
agent-browser --auto-connect wait 2500
COORDS="$(agent-browser --auto-connect eval "(() => { const b = Array.from(document.querySelectorAll('button')).find(x => x.innerText.trim() === 'Next' && !x.disabled); const r = b.getBoundingClientRect(); return Math.round(r.left + r.width/2) + ' ' + Math.round(r.top + r.height/2); })()" | tr -d '\"')"
agent-browser --auto-connect mouse move ${COORDS%% *} ${COORDS##* }
agent-browser --auto-connect mouse down && agent-browser --auto-connect mouse up
agent-browser --auto-connect wait 1500
```

5. **Confirm empty post body (image-only) and publish:**
   - Verify `[role=textbox][contenteditable=true]` has zero text (`innerText.trim() === ""`) so the image renders first, verify the attached image preview is present, and click `Post` via mouse coordinates:

```bash
agent-browser --auto-connect eval "document.querySelector('[role=textbox][contenteditable=true]').innerText.trim() === ''"
POST_COORDS="$(agent-browser --auto-connect eval "(() => { const b = Array.from(document.querySelectorAll('button')).find(x => x.innerText.trim() === 'Post' && !x.disabled); const r = b.getBoundingClientRect(); return Math.round(r.left + r.width/2) + ' ' + Math.round(r.top + r.height/2); })()" | tr -d '\"')"
agent-browser --auto-connect mouse move ${POST_COORDS%% *} ${POST_COORDS##* }
agent-browser --auto-connect mouse down && agent-browser --auto-connect mouse up
agent-browser --auto-connect wait 4500
```

6. **Open the post permalink & post all ordered comments after the image:**
   - Extract the `urn:li:activity:...` URL from the `"View post"` toast link (or fall back to `https://www.linkedin.com/in/me/recent-activity/all/`) and open it in the same tab:

```bash
POST_URL="$(agent-browser --auto-connect eval "Array.from(document.querySelectorAll('a')).filter(a => a.innerText.includes('View post')).map(a => a.href).find(u => u.includes('urn:li:activity')) || ''" | tr -d '\"')"
agent-browser --auto-connect open "$POST_URL"
agent-browser --auto-connect wait 3000
```

   - Loop `IDX` from `1` to `COMMENT_COUNT` (from `prepare_linkedin.py --format json`) to post the full briefing, Builder Radar + hashtags, and primary source URLs in order under the image. After each submit, verify the comment editor clears before posting the next comment:

```bash
COMMENT_COUNT="$(python3 -c 'import json,subprocess; print(json.loads(subprocess.check_output(["python3",".agents/skills/ai-trends-daily/scripts/prepare_linkedin.py","--date","YYYY-MM-DD","--format","json"]))["comment_count"])')"
for IDX in $(seq 1 "$COMMENT_COUNT"); do
  COMMENT_TEXT="$(python3 .agents/skills/ai-trends-daily/scripts/prepare_linkedin.py --date YYYY-MM-DD --format comment --comment-index "$IDX")"
  CMT_ED="$(agent-browser --auto-connect eval "(() => { const ed = document.querySelector('[aria-label=\"Text editor for creating comment\"]'); ed.scrollIntoView({block: 'center'}); const r = ed.getBoundingClientRect(); return Math.round(r.left + Math.min(100, r.width/2)) + ' ' + Math.round(r.top + r.height/2); })()" | tr -d '\"')"
  agent-browser --auto-connect mouse move ${CMT_ED%% *} ${CMT_ED##* }
  agent-browser --auto-connect mouse down && agent-browser --auto-connect mouse up
  agent-browser --auto-connect keyboard inserttext "$COMMENT_TEXT"
  agent-browser --auto-connect wait 1000

  CMT_BTN="$(agent-browser --auto-connect eval "(() => { const b = Array.from(document.querySelectorAll('button')).find(x => x.innerText.trim() === 'Comment' && !x.disabled && !x.querySelector('svg')); b.scrollIntoView({block: 'center'}); const r = b.getBoundingClientRect(); return Math.round(r.left + r.width/2) + ' ' + Math.round(r.top + r.height/2); })()" | tr -d '\"')"
  agent-browser --auto-connect mouse move ${CMT_BTN%% *} ${CMT_BTN##* }
  agent-browser --auto-connect mouse down && agent-browser --auto-connect mouse up
  agent-browser --auto-connect wait 3500
  agent-browser --auto-connect eval "document.querySelector('[aria-label=\"Text editor for creating comment\"]').innerText.trim().length"
done
```

   - Reload `$POST_URL` and confirm via `eval` that the post displays the image first (zero body text above it) and that all `$COMMENT_COUNT` comments appear in chronological order under the image. Leave that tab open on `$POST_URL` and report the permalink URL to the user.
