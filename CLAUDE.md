# QLD Booking Checker — Claude Code Spec

> Drop this file as `CLAUDE.md` in the root of `JaelDS/Automations/qld-booking-checker/`.
> Claude Code reads it as the project constitution before touching anything.

---

## Project Purpose

Hourly automated checker for earlier available driving test slots on the Queensland TMR
booking portal. Runs on GitHub Actions (zero infrastructure, zero cost). Sends push
notifications to an iPhone via ntfy.sh. User can stop alerts by tapping an action button
in the notification itself.

No server. No subscription. No browser on the runner.

---

## Repo Layout — Build Exactly This

```
qld-booking-checker/
├── CLAUDE.md                         ← this file
├── .github/
│   └── workflows/
│       └── check_slots.yml           ← cron trigger + orchestration
├── checker/
│   ├── config.py                     ← all constants, location lists, env reads
│   ├── scrape.py                     ← portal session + slot extraction
│   └── notify.py                     ← ntfy dispatch + GitHub variable update
├── requirements.txt
└── README.md
```

Do not add files outside this structure without a stated reason.

---

## Runtime Environment

- **Runner:** `ubuntu-latest` on GitHub Actions free tier
- **Python:** 3.12
- **Dependencies:** `requests`, `beautifulsoup4`, `lxml` — nothing else
- **No Playwright.** No headless browser. Pure HTTP + HTML parsing only.
- Each workflow run must complete in under 60 seconds. Target: under 20 seconds.

---

## Configuration — GitHub Secrets and Variables

Claude Code must never hardcode credentials. All sensitive values come from environment
variables injected by GitHub Actions. All mutable state comes from GitHub Variables (not
Secrets — Variables are readable and writable via API).

### Secrets (write-only, never logged)

| Secret name        | Type   | Description                                      |
|--------------------|--------|--------------------------------------------------|
| `BOOKING_REF`      | string | TMR booking reference number                     |
| `BOOKING_EMAIL`    | string | Email used to look up the booking                |
| `NTFY_TOPIC`       | string | Private ntfy.sh topic slug (e.g. `jael-qld-x9`) |
| `GH_PAT`           | string | Fine-grained PAT — variables:write scope only    |

### Variables (readable + writable at runtime)

| Variable name      | Initial value       | Description                                      |
|--------------------|---------------------|--------------------------------------------------|
| `STOP_ALERTS`      | `false`             | Set to `true` by iPhone stop button              |
| `BOOKING_DATETIME` | `2026-07-01 09:00`  | Current booking — format `YYYY-MM-DD HH:MM`      |
| `BOOKING_LOCATION` | `Zillmere`          | Display only — shown in notifications            |
| `GH_REPO`          | `JaelDS/Automations`| Used in GitHub API calls                         |

`STOP_ALERTS` and `BOOKING_DATETIME` are the only variables the script ever writes.
Never write to `GH_REPO` or `BOOKING_LOCATION` at runtime.

---

## `config.py` — Spec

Single source of truth for all constants and lists. No logic here — just data.

```python
# All values read from environment — no defaults for secrets
BOOKING_REF      = os.environ["BOOKING_REF"]
BOOKING_EMAIL    = os.environ["BOOKING_EMAIL"]
NTFY_TOPIC       = os.environ["NTFY_TOPIC"]
GH_PAT           = os.environ["GH_PAT"]
GH_REPO          = os.environ.get("GH_REPO", "JaelDS/Automations")
STOP_ALERTS      = os.environ.get("STOP_ALERTS", "false").lower() == "true"
BOOKING_DATETIME = os.environ.get("BOOKING_DATETIME", "")
MOCK_MODE        = os.environ.get("MOCK_MODE", "false").lower() == "true"
DISCOVER_MODE    = os.environ.get("DISCOVER_MODE", "false").lower() == "true"
```

### Location priority lists — build exactly these

```python
URGENT_LOCATIONS = [
    "Zillmere",
    "Toowong",
]

NORMAL_LOCATIONS = [
    "Chermside",
    "Strathpine",
    "Aspley",
    "Brendale",
    "Northgate",
    "Sandgate",
    "Stafford",
    "Kedron",
    "Lutwyche",
]

ALL_TARGET_LOCATIONS = URGENT_LOCATIONS + NORMAL_LOCATIONS
```

These are best-guess names based on Brisbane North geography. The actual names shown
in the TMR portal dropdown may differ. See `DISCOVER_MODE` section below — that mode
dumps the real names so the lists can be corrected without rewriting any logic.

### Portal URLs — confirmed from live inspection

```python
BASE_URL    = "https://www.service.transport.qld.gov.au/SBSExternal/public"
WELCOME_URL = f"{BASE_URL}/WelcomeDEReschedule.xhtml"
```

---

## `scrape.py` — Full Spec

### JSF context

The TMR portal runs JavaServer Faces (JSF) with PrimeFaces 5.3.8. Every page transition
requires the `javax.faces.ViewState` token from the previous response. The token changes
on every POST. Scraping must follow the exact sequence below — skipping steps breaks
the session.

### Form field constants — marked as TODO

These field names cannot be confirmed without a live booking + DevTools inspection.
Define them as named constants at the top of `scrape.py`, clearly marked:

```python
# ── TODO: Verify these field names via DevTools Network tab ──────────────────
# Walk through the reschedule flow with a real booking. Capture POST bodies.
# Replace each value below with the real field name from the form data.

FIELD_VIEWSTATE    = "javax.faces.ViewState"         # Standard JSF — likely correct
FIELD_BOOKING_REF  = "TODO_bookingRefField"          # Input field for booking reference
FIELD_EMAIL        = "TODO_emailField"               # Input field for email address
FIELD_LOCATION     = "TODO_locationSelectField"      # Dropdown or select for location
FIELD_CONTINUE_BTN = "TODO_continueButton"           # Submit/continue button component ID
FIELD_FORM_ID      = "TODO_formId"                   # Top-level JSF form ID
# ─────────────────────────────────────────────────────────────────────────────
```

Do not attempt to guess these values. Leave them as TODO constants. The scraper will
fail gracefully with a clear error if any TODO field is still present at runtime.

### Required functions

**`validate_field_constants()`**
Check every `TODO_` prefixed constant. If any remain, raise `ValueError` with a message
listing exactly which fields still need filling. Call this at module import time.
Skip this check if `MOCK_MODE=true` or `DISCOVER_MODE=true`.

**`create_session() -> requests.Session`**
Return a Session with these headers:
```
User-Agent: Mozilla/5.0 (compatible; personal-booking-checker/1.0)
Accept: text/html,application/xhtml+xml
Accept-Language: en-AU,en;q=0.9
```
No cookies manipulation needed — requests.Session handles cookie jar automatically.

**`extract_viewstate(html: str) -> str`**
Parse the page with BeautifulSoup lxml parser. Find:
```html
<input type="hidden" name="javax.faces.ViewState" value="...">
```
Return the value string. Raise `ValueError("ViewState not found")` if missing.
The ViewState format in JSF is typically a long base64-like string. Handle it as opaque.

**`get_welcome_page(session) -> str`**
GET `WELCOME_URL`. Return HTML. Raise on non-200.

**`submit_continue(session, viewstate: str) -> str`**
POST to `WELCOME_URL` with ViewState + the continue button field.
Return response HTML. This is Step 1 → Step 2 in the portal flow.

**`submit_credentials(session, viewstate: str) -> str`**
POST booking ref + email + ViewState.
Return response HTML. This is Step 2 → Step 3 (confirm booking details).

**`parse_current_booking(html: str) -> dict`**
Extract the current booking details from the confirmation page.
Return:
```python
{
    "datetime": "2026-07-01 09:00",   # parsed from page
    "location": "Zillmere",
    "raw_html_snippet": "..."         # first 500 chars of the booking section for debugging
}
```
If parsing fails, return `{"datetime": None, "location": None, "raw_html_snippet": html[:500]}`.

**`get_available_slots(session, viewstate: str, location: str) -> list[dict]`**
POST location selection to navigate to the time selection page.
Parse all available time slots shown.
Return a list of dicts:
```python
[
    {"datetime": "2026-06-28 10:30", "location": "Zillmere"},
    {"datetime": "2026-06-28 14:00", "location": "Zillmere"},
]
```
Empty list if no slots found or page parse fails.
**Critical:** Do NOT click any confirm/submit button. Parse only. Exit after reading slots.

**`discover_locations(session, viewstate: str) -> list[str]`**
Used only when `DISCOVER_MODE=true`.
Navigate to the location selection page and return all location names exactly as shown
in the dropdown or list. Print them to stdout. This is the calibration tool — run once
with a real booking to get the exact location strings.

**`run_mock() -> dict`**
Return hardcoded fake results for pipeline testing. Simulates finding one urgent and
one normal slot:
```python
return {
    "urgent": [
        {"datetime": "2026-06-20 09:00", "location": "Zillmere"}
    ],
    "normal": [
        {"datetime": "2026-06-22 14:30", "location": "Chermside"}
    ],
    "current_booking": "2026-07-01 09:00",
    "mock": True
}
```

**`run_scraper() -> dict`**
Main entry point. Orchestrates the full session:
1. `create_session()`
2. `get_welcome_page()` → extract ViewState
3. `submit_continue()` → extract ViewState
4. `submit_credentials()` → extract ViewState + parse current booking
5. Loop over `ALL_TARGET_LOCATIONS` → call `get_available_slots()` for each
6. Filter: keep only slots where `slot["datetime"] < current_booking["datetime"]`
7. Categorise: urgent vs normal based on location name
8. Return results dict — same schema as `run_mock()`

If `MOCK_MODE=true`, skip all portal calls and return `run_mock()` directly.
If `DISCOVER_MODE=true`, run steps 1–4 then call `discover_locations()` and exit.

---

## `notify.py` — Full Spec

### ntfy.sh POST format

```python
NTFY_BASE_URL = "https://ntfy.sh"

def send_notification(topic, title, body, priority="default", tags=None, actions=None):
    headers = {
        "Title": title,
        "Priority": priority,
        "Tags": ",".join(tags or []),
    }
    if actions:
        headers["Actions"] = actions
    requests.post(f"{NTFY_BASE_URL}/{topic}", data=body.encode("utf-8"), headers=headers)
```

### Priority mapping

| Slot category | ntfy priority | Tags           |
|---------------|---------------|----------------|
| Urgent        | `urgent`      | `rotating_light,calendar` |
| Normal        | `default`     | `calendar`     |
| Window closed | `high`        | `warning`      |
| Mock test     | `default`     | `test_tube`    |

### Stop Alerts action button

Attach this `Actions` header to every notification that includes a slot:

```
view, Stop Alerts, https://api.github.com/repos/{GH_REPO}/actions/variables/STOP_ALERTS, method=PATCH, body={"value":"true"}, headers.Authorization=Bearer {GH_PAT}, headers.Content-Type=application/json
```

Build this string dynamically using `GH_REPO` and `GH_PAT` from config.
The ntfy iOS app renders this as a tappable button. One tap → GitHub variable updated →
next hourly run exits immediately.

### Required functions

**`format_slot_message(slots: list[dict]) -> str`**
Format a list of slots into a clean notification body:
```
Zillmere — 20 Jun 2026 at 09:00
Chermside — 22 Jun 2026 at 14:30
```
One line per slot. Date format: `DD Mon YYYY at HH:MM`. No trailing newline.

**`notify_urgent(slots, current_booking, topic, gh_repo, gh_pat)`**
Send urgent notification. Title: `🔴 Earlier slot available — {location}`
where location is the first slot's location.

**`notify_normal(slots, current_booking, topic, gh_repo, gh_pat)`**
Send normal notification. Title: `📅 Earlier slot in North Brisbane`

**`notify_window_closed(current_booking, topic)`**
Send one notification when 48hr window is hit. Title: `⏰ Booking window closed`.
Body: `Monitoring stopped — booking at {current_booking} is within 48 hours.`
No action button on this one.

**`notify_mock_test(topic, gh_repo, gh_pat)`**
Send a test notification using mock data. Used during CI dry-run to verify the full
pipeline fires correctly including the Stop Alerts button.
Title: `🧪 Mock test — pipeline OK`

**`set_stop_alerts(gh_repo, gh_pat, value: str = "true")`**
PATCH GitHub Actions variable directly (not via ntfy button — this is the programmatic
version used by the workflow after the window closes).
```python
requests.patch(
    f"https://api.github.com/repos/{gh_repo}/actions/variables/STOP_ALERTS",
    json={"value": value},
    headers={"Authorization": f"Bearer {gh_pat}", "Accept": "application/vnd.github+json"}
)
```

---

## `check_slots.yml` — Full Workflow Spec

### Triggers

```yaml
on:
  schedule:
    - cron: "0 * * * *"     # every hour, on the hour (UTC)
  workflow_dispatch:          # manual trigger from GitHub UI
    inputs:
      mock_mode:
        description: "Run in mock mode (no real portal call)"
        type: boolean
        default: false
      discover_mode:
        description: "Discover location names (requires real booking)"
        type: boolean
        default: false
```

### Environment block

Pass all secrets and variables as env vars to the Python step:
```yaml
env:
  BOOKING_REF:      ${{ secrets.BOOKING_REF }}
  BOOKING_EMAIL:    ${{ secrets.BOOKING_EMAIL }}
  NTFY_TOPIC:       ${{ secrets.NTFY_TOPIC }}
  GH_PAT:           ${{ secrets.GH_PAT }}
  GH_REPO:          ${{ vars.GH_REPO }}
  STOP_ALERTS:      ${{ vars.STOP_ALERTS }}
  BOOKING_DATETIME: ${{ vars.BOOKING_DATETIME }}
  MOCK_MODE:        ${{ inputs.mock_mode || 'false' }}
  DISCOVER_MODE:    ${{ inputs.discover_mode || 'false' }}
```

### Steps — exact order

```
1. Checkout repo
2. Set up Python 3.12
3. pip install -r requirements.txt
4. [Guard] Check STOP_ALERTS — if "true", echo "Alerts paused" and exit 0
5. [Guard] Check 48hr window — compare now (UTC) against BOOKING_DATETIME minus 48hrs
           if past deadline: run notify_window_closed(), set STOP_ALERTS=true, exit 0
6. Run checker/scrape.py — outputs JSON to stdout, captured to env var SLOTS_JSON
7. Run checker/notify.py — reads SLOTS_JSON, dispatches correct notification
8. On failure: send ntfy notification with priority=high, title="⚠️ Checker error"
              body = first 200 chars of stderr
```

Steps 4 and 5 are shell steps before any Python runs — fast guards that cost nothing.

### Failure handling

Use `continue-on-error: false` on all steps.
The final step uses `if: failure()` to fire the error notification.
Never let a failed run go completely silent.

---

## `requirements.txt`

```
requests==2.32.3
beautifulsoup4==4.12.3
lxml==5.2.2
```

Pin exact versions. The runner environment is ephemeral — unpinned deps cause silent
drift. If a newer version is available at build time, update the pins deliberately.

---

## Error Handling Rules

- Every function that makes an HTTP request must handle `requests.exceptions.RequestException`
- Log the error with `print(f"[ERROR] {context}: {e}", file=sys.stderr)` — never `raise` silently
- If the portal returns a non-200: log URL, status code, first 200 chars of body
- If ViewState extraction fails: log the page title so it's clear which step broke
- If a slot parse fails for one location: log and continue — don't abort the whole run
- If the GitHub variable PATCH fails: log the error but don't fail the workflow (notification already sent)

---

## Logging Rules

All logs go to stdout. Format every line with a prefix:

```
[GUARD]  STOP_ALERTS is true — exiting
[GUARD]  48hr window reached — stopping monitor
[SCRAPE] Session started
[SCRAPE] ViewState extracted — 128 chars
[SCRAPE] Credentials submitted — step 3 reached
[SCRAPE] Zillmere: 3 slots found, 2 earlier than current booking
[SCRAPE] Chermside: 0 earlier slots
[NOTIFY] Urgent notification sent — Zillmere 20 Jun 09:00
[NOTIFY] Stop Alerts button attached
[MOCK]   Mock mode active — skipping portal calls
[ERROR]  scrape.py:submit_credentials: ConnectionError: ...
```

Never log `BOOKING_REF`, `BOOKING_EMAIL`, `GH_PAT`, or `NTFY_TOPIC` — these are secrets.
Log the booking datetime freely — it's not sensitive.

---

## Testing Without a Real Booking

The full pipeline can be verified before having a live booking. Steps:

### Step 1 — Verify ntfy works (run locally or in Actions)

```bash
curl -d "Test from checker" \
     -H "Title: Pipeline test" \
     https://ntfy.sh/YOUR_TOPIC
```

Should appear on iPhone within 5 seconds.

### Step 2 — Run workflow in mock mode

In GitHub UI: Actions → check_slots → Run workflow → tick `mock_mode = true`.

Expected outcome:
- Workflow completes in under 30 seconds
- iPhone receives `🧪 Mock test — pipeline OK` notification
- `[Stop Alerts]` button appears in notification
- Tapping it sets `STOP_ALERTS=true` in repo variables
- Next manual trigger exits at the STOP_ALERTS guard

### Step 3 — Verify stop/resume cycle

1. Trigger mock run → tap Stop Alerts
2. Confirm `STOP_ALERTS=true` in repo Settings → Variables
3. Trigger another mock run → confirm it exits at guard with `[GUARD] STOP_ALERTS is true`
4. Manually reset `STOP_ALERTS=false` in repo Settings → Variables
5. Trigger again → confirm full mock run fires

### Step 4 — Verify 48hr guard (manual test)

Temporarily set `BOOKING_DATETIME` variable to a datetime 47 hours from now.
Trigger the workflow. It should:
- Skip the STOP_ALERTS guard (it's false)
- Hit the 48hr guard
- Send the "window closed" notification
- Set `STOP_ALERTS=true`

Reset `BOOKING_DATETIME` to the real value after.

### Step 5 — Fill in TODO fields and test with real booking

When you have a live booking:
1. Open the TMR reschedule portal in Chrome
2. Open DevTools → Network tab → filter by `Fetch/XHR` and `Doc`
3. Walk through the flow: Continue → enter booking ref + email → submit
4. Inspect each POST request body in the Network tab
5. Note the exact field names for `BOOKING_REF`, `BOOKING_EMAIL`, `ViewState`, and the continue button
6. Replace the `TODO_` constants in `scrape.py` with the real names
7. Run `DISCOVER_MODE=true` once to get the exact location names for `config.py`
8. Set `MOCK_MODE=false` and trigger the workflow

---

## What Claude Code Must Not Do

- Do not add Playwright, Selenium, or any headless browser dependency
- Do not store credentials in any file — secrets only via environment variables
- Do not commit `.env` files
- Do not add retry loops that could hammer the portal — one attempt per location per run
- Do not submit any form changes on the portal — read-only scraping only
- Do not exceed 4 HTTP requests per run to the TMR portal (welcome + continue + credentials + location loop counts as 3+N — keep N minimal)
- Do not add `sleep()` calls inside the scraper — the hourly cron is the rate limiter
- Do not log secret values under any condition

---

## README.md — Required Sections

Write a README that covers exactly:

1. **What this does** — one paragraph, plain language
2. **Setup** — numbered steps: fork repo → add secrets → add variables → install ntfy iOS app → subscribe to topic → run mock test
3. **Stopping and resuming alerts** — how to use the notification button vs manual variable reset
4. **Calibrating location names** — how to run DISCOVER_MODE and update config.py
5. **Filling in TODO fields** — the DevTools inspection step, plain language
6. **Adjusting the schedule** — how to edit the cron expression
7. **Cost** — confirm it's free tier within GitHub Actions limits (table: runs/month × seconds/run = total minutes)

No badges. No screenshots. No emojis in headers.

---

## Definition of Done

The implementation is complete when all of the following are true:

- [ ] All five test steps in "Testing Without a Real Booking" pass
- [ ] No `TODO_` constants remain in production code paths (only in the mock/discover paths where they're irrelevant)
- [ ] `requirements.txt` has pinned versions
- [ ] Every HTTP request has error handling
- [ ] No secrets appear in any log output (verified by reading workflow run logs)
- [ ] README covers all seven required sections
- [ ] `DISCOVER_MODE=true` run prints a location list to stdout without crashing
- [ ] The Stop Alerts button in the ntfy notification successfully updates the GitHub variable

---

*Spec version: 1.0 — May 2026*
*Author: Jael (JaelDS) — part of `JaelDS/Automations` personal tools repo*
