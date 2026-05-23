"""ntfy.sh dispatcher + GitHub Variable updater.

Reads the JSON payload produced by scrape.py from stdin (or from the
SLOTS_JSON env var if stdin is empty) and fires the appropriate notification.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Iterable, Optional

import requests

from . import config


# ── ntfy primitives ──────────────────────────────────────────────────────────

def _build_stop_action(gh_repo: str, gh_pat: str) -> str:
    """Return the ntfy Actions header string for the Stop Alerts button."""
    # ntfy parses 'view' for tappable links / 'http' for direct requests.
    # We use 'http' so the iPhone fires the PATCH itself with no extra hop.
    return (
        f"http, Stop Alerts, "
        f"https://api.github.com/repos/{gh_repo}/actions/variables/STOP_ALERTS, "
        f"method=PATCH, body={{\"name\":\"STOP_ALERTS\",\"value\":\"true\"}}, "
        f"headers.Authorization=Bearer {gh_pat}, "
        f"headers.Accept=application/vnd.github+json, "
        f"headers.Content-Type=application/json, clear=true"
    )


def send_notification(
    topic: str,
    title: str,
    body: str,
    priority: str = "default",
    tags: Optional[Iterable[str]] = None,
    actions: Optional[str] = None,
) -> bool:
    """POST a notification to ntfy.sh. Returns True on HTTP 2xx."""
    headers = {
        "Title": title,
        "Priority": priority,
    }
    tag_list = list(tags or [])
    if tag_list:
        headers["Tags"] = ",".join(tag_list)
    if actions:
        headers["Actions"] = actions

    url = f"{config.NTFY_BASE_URL}/{topic}"
    try:
        resp = requests.post(url, data=body.encode("utf-8"), headers=headers, timeout=15)
        if not resp.ok:
            print(
                f"[ERROR] notify.py:send_notification: HTTP {resp.status_code} {resp.text[:200]!r}",
                file=sys.stderr,
            )
            return False
        return True
    except requests.exceptions.RequestException as e:
        print(f"[ERROR] notify.py:send_notification: {e}", file=sys.stderr)
        return False


# ── Formatting ──────────────────────────────────────────────────────────────

_MONTH_FULL = {
    "01": "Jan", "02": "Feb", "03": "Mar", "04": "Apr",
    "05": "May", "06": "Jun", "07": "Jul", "08": "Aug",
    "09": "Sep", "10": "Oct", "11": "Nov", "12": "Dec",
}


def _pretty_dt(raw: str) -> str:
    """Convert 'YYYY-MM-DD HH:MM' (or close) to 'DD Mon YYYY at HH:MM'."""
    if not raw:
        return "(unknown)"
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[\sT]+(\d{2}):(\d{2})", raw)
    if m:
        y, mo, d, hh, mm = m.groups()
        return f"{int(d)} {_MONTH_FULL.get(mo, mo)} {y} at {hh}:{mm}"
    # Fall back: return raw cleaned-up
    return raw.strip()


def format_slot_message(slots: list[dict]) -> str:
    """Format slots into a clean multi-line body. One line per slot."""
    lines = []
    for s in slots:
        loc = s.get("location", "?")
        when = _pretty_dt(s.get("datetime", ""))
        lines.append(f"{loc} — {when}")
    return "\n".join(lines)


# ── Notification variants ───────────────────────────────────────────────────

def notify_urgent(slots, current_booking, topic, gh_repo, gh_pat) -> bool:
    first_loc = slots[0]["location"] if slots else "?"
    title = f"🔴 Earlier slot available — {first_loc}"
    body = (
        format_slot_message(slots)
        + f"\n\nCurrent booking: {_pretty_dt(current_booking)}"
    )
    return send_notification(
        topic=topic,
        title=title,
        body=body,
        priority="urgent",
        tags=["rotating_light", "calendar"],
        actions=_build_stop_action(gh_repo, gh_pat),
    )


def notify_normal(slots, current_booking, topic, gh_repo, gh_pat) -> bool:
    title = "📅 Earlier slot in North Brisbane"
    body = (
        format_slot_message(slots)
        + f"\n\nCurrent booking: {_pretty_dt(current_booking)}"
    )
    return send_notification(
        topic=topic,
        title=title,
        body=body,
        priority="default",
        tags=["calendar"],
        actions=_build_stop_action(gh_repo, gh_pat),
    )


def notify_window_closed(current_booking, topic) -> bool:
    title = "⏰ Booking window closed"
    body = (
        f"Monitoring stopped — booking at {_pretty_dt(current_booking)} "
        "is within 48 hours."
    )
    return send_notification(
        topic=topic,
        title=title,
        body=body,
        priority="high",
        tags=["warning"],
    )


def notify_mock_test(topic, gh_repo, gh_pat) -> bool:
    title = "🧪 Mock test — pipeline OK"
    body = (
        "Zillmere — 20 Jun 2026 at 09:00\n"
        "Chermside — 22 Jun 2026 at 14:30\n\n"
        "If you see a Stop Alerts button below, the full pipeline is wired up."
    )
    return send_notification(
        topic=topic,
        title=title,
        body=body,
        priority="default",
        tags=["test_tube"],
        actions=_build_stop_action(gh_repo, gh_pat),
    )


def notify_blocked(reason, current_booking, topic) -> bool:
    """Portal refused reschedule (e.g. too many recent changes)."""
    title = "🚫 Reschedule blocked by portal"
    body = (
        f"The TMR portal is refusing to load reschedule options:\n"
        f"{reason!r}\n\n"
        f"Current booking: {_pretty_dt(current_booking)}\n"
        "Will keep checking hourly in case the block lifts."
    )
    return send_notification(
        topic=topic,
        title=title,
        body=body,
        priority="default",
        tags=["no_entry"],
    )


def notify_error(message: str, topic: str) -> bool:
    title = "⚠️ Checker error"
    return send_notification(
        topic=topic,
        title=title,
        body=message[:200],
        priority="high",
        tags=["warning"],
    )


# ── GitHub variable PATCH ───────────────────────────────────────────────────

def set_stop_alerts(gh_repo: str, gh_pat: str, value: str = "true") -> bool:
    """PATCH a GitHub Actions variable. Returns True on success.

    Failure here must never fail the workflow — the notification has already
    been sent and the user can fix the variable manually.
    """
    url = f"https://api.github.com/repos/{gh_repo}/actions/variables/STOP_ALERTS"
    try:
        resp = requests.patch(
            url,
            json={"name": "STOP_ALERTS", "value": value},
            headers={
                "Authorization": f"Bearer {gh_pat}",
                "Accept": "application/vnd.github+json",
            },
            timeout=15,
        )
        if not resp.ok:
            print(
                f"[ERROR] notify.py:set_stop_alerts: HTTP {resp.status_code} {resp.text[:200]!r}",
                file=sys.stderr,
            )
            return False
        print(f"[NOTIFY] STOP_ALERTS set to {value}", flush=True)
        return True
    except requests.exceptions.RequestException as e:
        print(f"[ERROR] notify.py:set_stop_alerts: {e}", file=sys.stderr)
        return False


# ── Dispatcher ──────────────────────────────────────────────────────────────

def dispatch(result: dict) -> int:
    """Route a scraper result to the right notification(s)."""
    topic = config.NTFY_TOPIC
    gh_repo = config.GH_REPO
    gh_pat = config.GH_PAT
    current = result.get("current_booking") or config.BOOKING_DATETIME

    if not topic:
        print("[ERROR] notify.py: NTFY_TOPIC is empty — cannot send", file=sys.stderr)
        return 1

    if "error" in result and result.get("error"):
        notify_error(result["error"], topic)
        return 0

    if result.get("mock"):
        ok = notify_mock_test(topic, gh_repo, gh_pat)
        return 0 if ok else 1

    if result.get("blocked"):
        notify_blocked(result.get("blocked_reason", "unknown"), current, topic)
        return 0

    urgent = result.get("urgent", [])
    normal = result.get("normal", [])

    if not urgent and not normal:
        print("[NOTIFY] No earlier slots — no notification sent", flush=True)
        return 0

    if urgent:
        if notify_urgent(urgent, current, topic, gh_repo, gh_pat):
            print(f"[NOTIFY] Urgent notification sent — {len(urgent)} slot(s)", flush=True)
    if normal:
        if notify_normal(normal, current, topic, gh_repo, gh_pat):
            print(f"[NOTIFY] Normal notification sent — {len(normal)} slot(s)", flush=True)

    return 0


def _read_payload() -> dict:
    """Read JSON payload from $SLOTS_JSON or stdin."""
    raw = os.environ.get("SLOTS_JSON", "").strip()
    if not raw:
        try:
            raw = sys.stdin.read().strip()
        except OSError:
            raw = ""
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"[ERROR] notify.py: bad JSON payload: {e}", file=sys.stderr)
        return {"error": f"bad payload: {e}"}


def main() -> int:
    payload = _read_payload()
    if not payload:
        print("[NOTIFY] Empty payload — nothing to do", flush=True)
        return 0
    return dispatch(payload)


if __name__ == "__main__":
    sys.exit(main())
