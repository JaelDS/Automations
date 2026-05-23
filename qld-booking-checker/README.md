# QLD Booking Checker

## What this does

Every hour, a GitHub Actions workflow logs into the Queensland TMR driving-test
portal, checks the listed Brisbane-North test centres for any time slot earlier
than your current booking, and sends a push notification to your iPhone via
ntfy.sh when it finds one. The notification carries a Stop Alerts button — one
tap and the workflow pauses itself until you reset the flag manually. No
server, no subscription, no headless browser; pure HTTP + HTML parsing on a
free GitHub-hosted runner.

## Setup

1. Fork or clone this repo (the workflow lives in `.github/workflows/`, the
   Python code in `qld-booking-checker/`).
2. In the repo's **Settings → Secrets and variables → Actions**, add the
   following **Secrets**:
   - `BOOKING_REF` — your TMR booking reference number
   - `BOOKING_EMAIL` — the email used to look up the booking
   - `NTFY_TOPIC` — a private, hard-to-guess ntfy topic slug (e.g.
     `jael-qld-x9k2p`)
   - `GH_PAT` — a fine-grained personal access token scoped to **this repo
     only**, with `Variables: read & write`
3. In the same settings page, add the following **Variables**:
   - `STOP_ALERTS` = `false`
   - `BOOKING_DATETIME` = `2026-07-01 09:00` (replace with your real datetime)
   - `BOOKING_LOCATION` = `Zillmere` (display only)
   - `GH_REPO` = `JaelDS/Automations` (or your fork's slug)
4. Install the ntfy iOS app from the App Store. In the app, subscribe to the
   same topic you set in `NTFY_TOPIC`.
5. Run a mock test: go to the **Actions** tab → **QLD Booking Checker** → **Run
   workflow** → tick **Run in mock mode** → Run. You should receive a
   notification titled "🧪 Mock test — pipeline OK" within 30 seconds.

## Stopping and resuming alerts

- **From the iPhone:** tap the **Stop Alerts** button inside any notification.
  This fires a `PATCH` to the GitHub API and sets `STOP_ALERTS=true` in the
  repo. The next hourly run will exit at the first guard.
- **From the GitHub web UI:** open **Settings → Variables** and set
  `STOP_ALERTS` to `false` to resume monitoring (or `true` to pause it).
- **From the command line:**
  ```sh
  gh variable set STOP_ALERTS --body false --repo JaelDS/Automations
  ```

## Calibrating location names

The location lists in `checker/config.py` (`URGENT_LOCATIONS` and
`NORMAL_LOCATIONS`) are best guesses based on Brisbane-North geography. The
portal's real dropdown values may differ. To get the exact strings:

1. Make sure you have a live booking and the JSF field names are filled in
   (see next section).
2. Go to **Actions → QLD Booking Checker → Run workflow** and tick **Discover
   location names**.
3. Open the workflow run log. The `Run scraper` step prints lines like:
   ```
   [DISCOVER]   - 'Zillmere — Customer Service Centre'
   [DISCOVER]   - 'Chermside — Test Centre'
   ```
4. Copy the exact strings into `URGENT_LOCATIONS` and `NORMAL_LOCATIONS` in
   `checker/config.py` and commit.

## Filling in TODO fields

The portal is a JavaServer Faces (JSF) application — every form field has a
generated name that can only be confirmed by inspecting a live session. In
`checker/scrape.py` near the top there are six constants prefixed with `TODO_`.
To find the real values:

1. Open the TMR reschedule portal in Chrome on a desktop with a real booking
   loaded.
2. Open **DevTools → Network tab → Fetch/XHR + Doc filter**.
3. Walk through the flow: **Continue** → enter booking ref + email →
   **Submit**.
4. Click each `POST` request and look at the **Form Data** (or **Payload**)
   panel. You'll see the actual field names used by the form.
5. Replace each `TODO_…` constant in `scrape.py` with the real field name. The
   constant `FIELD_VIEWSTATE` is standard JSF and already correct.
6. Commit, then trigger a real (non-mock) run to verify.

If you forget this step, the script fails immediately at import time with a
clear `ValueError` listing every unset field — no silent breakage.

## Adjusting the schedule

The cron expression lives in `.github/workflows/check_slots.yml`:

```yaml
schedule:
  - cron: "0 * * * *"
```

This runs at minute 0 of every hour (UTC). Examples of other patterns:

| Schedule                | Cron               |
|-------------------------|--------------------|
| Every 30 min            | `*/30 * * * *`     |
| Every 2 hours           | `0 */2 * * *`      |
| Weekdays only, hourly   | `0 * * * 1-5`      |
| Daily at 7am Brisbane   | `0 21 * * *`       |

Brisbane is UTC+10 with no daylight savings, so `7am Brisbane = 21:00 UTC` of
the previous day.

## Cost

GitHub Actions free tier gives 2000 minutes/month on private repos and
unlimited on public ones. Each run finishes in well under a minute.

| Runs / month | Seconds / run | Total minutes |
|--------------|---------------|---------------|
| 24 × 30 = 720 | 30 (typical)  | 360 minutes   |

That's 18% of the free tier ceiling on a private repo, free on a public one.
ntfy.sh is free for personal use with no account required.
