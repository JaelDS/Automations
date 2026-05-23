"""TMR portal session + slot extraction.

The portal runs JSF (JavaServer Faces) with PrimeFaces 5.3.8. Every page
transition requires the ViewState token from the previous response — skip a
step and the session breaks.

Read-only by contract: this module never clicks a confirm/submit button on the
slot selection page. It reads the available slots and exits.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Optional

import requests
from bs4 import BeautifulSoup

from . import config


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


HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; personal-booking-checker/1.0)",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-AU,en;q=0.9",
}


# ── Validation ───────────────────────────────────────────────────────────────

def validate_field_constants() -> None:
    """Raise ValueError if any TODO_ constant is still present.

    Skipped automatically when running in MOCK_MODE or DISCOVER_MODE — discover
    mode is precisely the tool used to find the real values.
    """
    if config.MOCK_MODE or config.DISCOVER_MODE:
        return

    todos = {
        "FIELD_BOOKING_REF":  FIELD_BOOKING_REF,
        "FIELD_EMAIL":        FIELD_EMAIL,
        "FIELD_LOCATION":     FIELD_LOCATION,
        "FIELD_CONTINUE_BTN": FIELD_CONTINUE_BTN,
        "FIELD_FORM_ID":      FIELD_FORM_ID,
    }
    still_todo = [name for name, val in todos.items() if val.startswith("TODO_")]
    if still_todo:
        raise ValueError(
            "The following JSF field constants are still unset: "
            + ", ".join(still_todo)
            + ". Inspect the portal in Chrome DevTools (Network tab) and update "
            + "scrape.py with the real field names. Or set DISCOVER_MODE=true."
        )


def validate_secrets() -> None:
    """Confirm all secrets are non-empty when running in real mode."""
    if config.MOCK_MODE:
        return
    missing = [k for k, v in config.required_secrets().items() if not v]
    if missing:
        raise ValueError(f"Missing required env vars: {', '.join(missing)}")


# ── Session + ViewState helpers ──────────────────────────────────────────────

def create_session() -> requests.Session:
    """Return a Session pre-loaded with portal-friendly headers."""
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def extract_viewstate(html: str) -> str:
    """Pull the javax.faces.ViewState value from a JSF response."""
    soup = BeautifulSoup(html, "lxml")
    el = soup.find("input", attrs={"name": FIELD_VIEWSTATE})
    if not el or not el.get("value"):
        # Fall back to a regex match — some JSF setups split form parents
        m = re.search(
            r'name=["\']javax\.faces\.ViewState["\'][^>]*value=["\']([^"\']+)["\']',
            html,
        )
        if m:
            return m.group(1)
        raise ValueError("ViewState not found in response HTML")
    return el["value"]


def _log_response(stage: str, resp: requests.Response) -> None:
    """Log status + first 200 chars of body. Never logs secrets."""
    body_preview = (resp.text or "")[:200].replace("\n", " ")
    print(f"[SCRAPE] {stage}: HTTP {resp.status_code} url={resp.url}", flush=True)
    if resp.status_code != 200:
        print(f"[SCRAPE] {stage}: body[:200]={body_preview!r}", flush=True)


# ── Step-by-step portal navigation ───────────────────────────────────────────

def get_welcome_page(session: requests.Session) -> str:
    """GET the reschedule welcome page (step 1)."""
    resp = session.get(config.WELCOME_URL, timeout=20)
    _log_response("welcome", resp)
    resp.raise_for_status()
    return resp.text


def submit_continue(session: requests.Session, viewstate: str) -> str:
    """POST the Continue button to advance from step 1 → step 2."""
    payload = {
        FIELD_FORM_ID:      FIELD_FORM_ID,
        FIELD_VIEWSTATE:    viewstate,
        FIELD_CONTINUE_BTN: "",  # JSF treats the presence of the key as the click
    }
    resp = session.post(config.WELCOME_URL, data=payload, timeout=20)
    _log_response("continue", resp)
    resp.raise_for_status()
    return resp.text


def submit_credentials(session: requests.Session, viewstate: str) -> str:
    """POST booking ref + email (step 2 → step 3 = confirm booking)."""
    payload = {
        FIELD_FORM_ID:     FIELD_FORM_ID,
        FIELD_VIEWSTATE:   viewstate,
        FIELD_BOOKING_REF: config.BOOKING_REF,
        FIELD_EMAIL:       config.BOOKING_EMAIL,
        FIELD_CONTINUE_BTN: "",
    }
    resp = session.post(config.WELCOME_URL, data=payload, timeout=20)
    _log_response("credentials", resp)
    resp.raise_for_status()
    return resp.text


# ── Parsing ──────────────────────────────────────────────────────────────────

# A loose datetime matcher — refined once we see the real markup.
_DATETIME_RE = re.compile(
    r"(\d{1,2})[\s\-/]+([A-Za-z]{3,9}|\d{1,2})[\s\-/]+(\d{2,4})"
    r"[^\d]+(\d{1,2}):(\d{2})"
)

_BLOCKED_PHRASES = (
    "too many changes",
    "cannot be rescheduled",
    "unable to reschedule",
    "exceeded the maximum",
)


def is_blocked_response(html: str) -> Optional[str]:
    """Return the matched phrase if the portal is refusing reschedules."""
    lower = html.lower()
    for phrase in _BLOCKED_PHRASES:
        if phrase in lower:
            return phrase
    return None


def parse_current_booking(html: str) -> dict:
    """Extract current booking details from the confirmation page."""
    # Defensive default — never crash callers
    result = {"datetime": None, "location": None, "raw_html_snippet": html[:500]}

    blocked = is_blocked_response(html)
    if blocked:
        result["blocked_reason"] = blocked
        return result

    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text(" ", strip=True)

    m = _DATETIME_RE.search(text)
    if m:
        result["datetime"] = m.group(0)

    # Location detection — try matching known location names in the text
    for loc in config.ALL_TARGET_LOCATIONS:
        if loc.lower() in text.lower():
            result["location"] = loc
            break

    return result


def get_available_slots(
    session: requests.Session, viewstate: str, location: str
) -> list[dict]:
    """POST a location selection and parse available time slots.

    Read-only: never clicks confirm/submit. Returns [] on any parse failure.
    """
    try:
        payload = {
            FIELD_FORM_ID:    FIELD_FORM_ID,
            FIELD_VIEWSTATE:  viewstate,
            FIELD_LOCATION:   location,
        }
        resp = session.post(config.WELCOME_URL, data=payload, timeout=20)
        _log_response(f"slots[{location}]", resp)
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "lxml")

        # Strategy: find every element whose text contains a date+time pattern.
        # When real markup is known, replace with a precise selector.
        slots: list[dict] = []
        for el in soup.find_all(["a", "button", "td", "li", "div"]):
            txt = el.get_text(" ", strip=True)
            if not txt or len(txt) > 80:
                continue
            m = _DATETIME_RE.search(txt)
            if m:
                slots.append({"datetime": m.group(0), "location": location, "raw": txt})

        # Dedup
        seen = set()
        unique = []
        for s in slots:
            key = (s["datetime"], s["location"])
            if key not in seen:
                seen.add(key)
                unique.append(s)

        print(f"[SCRAPE] {location}: {len(unique)} slot(s) parsed", flush=True)
        return unique
    except requests.exceptions.RequestException as e:
        print(f"[ERROR] scrape.py:get_available_slots({location}): {e}", file=sys.stderr)
        return []


def discover_locations(session: requests.Session, viewstate: str) -> list[str]:
    """List every location string shown on the location selection page.

    DISCOVER_MODE only. Prints to stdout for easy copying into config.py.
    """
    # After submit_credentials() the next page usually offers a location picker.
    # We do not POST anything extra here — just parse what's already on screen.
    # If your portal flow requires one more click before the picker appears,
    # add that POST here and re-extract ViewState first.
    try:
        # Re-fetch the welcome flow to get a fresh page if needed
        resp = session.get(config.WELCOME_URL, timeout=20)
        soup = BeautifulSoup(resp.text, "lxml")

        names: list[str] = []
        # Common JSF patterns: <select><option>, <li>, <label>
        for sel in soup.find_all("select"):
            for opt in sel.find_all("option"):
                t = opt.get_text(strip=True)
                if t and t not in names:
                    names.append(t)
        for lab in soup.find_all("label"):
            t = lab.get_text(strip=True)
            if t and t not in names and len(t) < 40:
                names.append(t)

        print("[DISCOVER] Candidate location strings:", flush=True)
        for n in names:
            print(f"[DISCOVER]   - {n!r}", flush=True)
        return names
    except requests.exceptions.RequestException as e:
        print(f"[ERROR] scrape.py:discover_locations: {e}", file=sys.stderr)
        return []


# ── Mock + main orchestrator ─────────────────────────────────────────────────

def run_mock() -> dict:
    """Hardcoded fake results for pipeline testing."""
    print("[MOCK]   Mock mode active — skipping portal calls", flush=True)
    return {
        "urgent": [
            {"datetime": "2026-06-20 09:00", "location": "Zillmere"},
        ],
        "normal": [
            {"datetime": "2026-06-22 14:30", "location": "Chermside"},
        ],
        "current_booking": "2026-07-01 09:00",
        "mock": True,
        "blocked": False,
    }


_ISO_DT_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[\sT]+(\d{2}):(\d{2})"
)


def _normalise_dt(s: str) -> str:
    """Best-effort normalisation of a parsed datetime string for comparison.

    Returns 'YYYY-MM-DD HH:MM' on success, or the original string on failure
    (in which case lexicographic comparison may misbehave — callers should
    treat unparseable values as 'unknown, do not alert').
    """
    if not s:
        return ""

    # Fast path: already ISO-ish (e.g. '2026-06-20 09:00' or '2026-06-20T09:00')
    iso = _ISO_DT_RE.match(s)
    if iso:
        y, mo, d, hh, mm = iso.groups()
        return f"{y}-{mo}-{d} {hh}:{mm}"

    months = {
        "jan": "01", "feb": "02", "mar": "03", "apr": "04",
        "may": "05", "jun": "06", "jul": "07", "aug": "08",
        "sep": "09", "oct": "10", "nov": "11", "dec": "12",
    }
    m = _DATETIME_RE.search(s)
    if not m:
        return s
    day, mon, year, hh, mm = m.groups()
    mon_low = mon.lower()[:3]
    mon_num = months.get(mon_low, mon if mon.isdigit() else "")
    if not mon_num:
        return s
    year_full = year if len(year) == 4 else f"20{year}"
    return f"{year_full}-{mon_num.zfill(2)}-{day.zfill(2)} {hh.zfill(2)}:{mm}"


def _is_earlier(slot_dt: str, current_dt: str) -> bool:
    a = _normalise_dt(slot_dt)
    b = _normalise_dt(current_dt)
    if not a or not b:
        return False
    return a < b


def run_scraper() -> dict:
    """Full orchestration. Returns dict with urgent / normal / current_booking / blocked."""
    if config.MOCK_MODE:
        return run_mock()

    validate_field_constants()
    validate_secrets()

    session = create_session()
    print("[SCRAPE] Session started", flush=True)

    html = get_welcome_page(session)
    vs = extract_viewstate(html)
    print(f"[SCRAPE] ViewState extracted — {len(vs)} chars", flush=True)

    html = submit_continue(session, vs)
    vs = extract_viewstate(html)

    html = submit_credentials(session, vs)
    print("[SCRAPE] Credentials submitted — step 3 reached", flush=True)

    blocked = is_blocked_response(html)
    if blocked:
        print(f"[SCRAPE] Portal blocked rescheduling: {blocked!r}", flush=True)
        return {
            "urgent": [],
            "normal": [],
            "current_booking": config.BOOKING_DATETIME,
            "blocked": True,
            "blocked_reason": blocked,
            "mock": False,
        }

    booking = parse_current_booking(html)
    current_dt = booking.get("datetime") or config.BOOKING_DATETIME
    print(f"[SCRAPE] Current booking parsed: {current_dt}", flush=True)

    if config.DISCOVER_MODE:
        vs = extract_viewstate(html)
        discover_locations(session, vs)
        return {
            "urgent": [],
            "normal": [],
            "current_booking": current_dt,
            "mock": False,
            "blocked": False,
            "discover": True,
        }

    urgent: list[dict] = []
    normal: list[dict] = []

    for loc in config.ALL_TARGET_LOCATIONS:
        try:
            vs = extract_viewstate(html)
        except ValueError:
            # Use the most recent ViewState we have
            pass
        slots = get_available_slots(session, vs, loc)
        earlier = [s for s in slots if _is_earlier(s["datetime"], current_dt)]
        if not earlier:
            continue
        if loc in config.URGENT_LOCATIONS:
            urgent.extend(earlier)
        else:
            normal.extend(earlier)

    return {
        "urgent": urgent,
        "normal": normal,
        "current_booking": current_dt,
        "mock": False,
        "blocked": False,
    }


# ── Entry point for the workflow ─────────────────────────────────────────────

def main() -> int:
    try:
        result = run_scraper()
    except ValueError as e:
        print(f"[ERROR] scrape.py: {e}", file=sys.stderr)
        # Emit a result that notify.py can act on
        print(json.dumps({"error": str(e), "urgent": [], "normal": [], "blocked": False}))
        return 1
    except requests.exceptions.RequestException as e:
        print(f"[ERROR] scrape.py: HTTP failure: {e}", file=sys.stderr)
        print(json.dumps({"error": str(e), "urgent": [], "normal": [], "blocked": False}))
        return 1

    # Single line of stdout = the JSON payload the workflow captures
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
