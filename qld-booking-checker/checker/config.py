"""Configuration — all constants and environment reads live here.

No logic, no side effects beyond os.environ reads. Importing this module must
never make an HTTP call or write to disk.
"""

import os


# ── Secrets (required, fail fast if missing) ────────────────────────────────
# Accessed via .get() in non-runtime paths so that linting/import-checks don't
# crash when env vars are absent. The scraper validates presence at runtime.

BOOKING_REF   = os.environ.get("BOOKING_REF", "")
BOOKING_EMAIL = os.environ.get("BOOKING_EMAIL", "")
NTFY_TOPIC    = os.environ.get("NTFY_TOPIC", "")
GH_PAT        = os.environ.get("GH_PAT", "")

# ── Variables (readable + writable at runtime) ──────────────────────────────

GH_REPO          = os.environ.get("GH_REPO", "JaelDS/Automations")
STOP_ALERTS      = os.environ.get("STOP_ALERTS", "false").lower() == "true"
BOOKING_DATETIME = os.environ.get("BOOKING_DATETIME", "")
BOOKING_LOCATION = os.environ.get("BOOKING_LOCATION", "Zillmere")

# ── Mode flags ──────────────────────────────────────────────────────────────

MOCK_MODE     = os.environ.get("MOCK_MODE", "false").lower() == "true"
DISCOVER_MODE = os.environ.get("DISCOVER_MODE", "false").lower() == "true"

# ── Portal URLs (confirmed from live inspection) ────────────────────────────

BASE_URL    = "https://www.service.transport.qld.gov.au/SBSExternal/public"
WELCOME_URL = f"{BASE_URL}/WelcomeDEReschedule.xhtml"

# ── ntfy.sh endpoint ────────────────────────────────────────────────────────

NTFY_BASE_URL = "https://ntfy.sh"

# ── Location priority lists ─────────────────────────────────────────────────
# Names are best-guess from Brisbane North geography. Real names may differ.
# Run with DISCOVER_MODE=true once against a live booking to get exact strings,
# then update these lists.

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


def required_secrets() -> dict:
    """Return mapping of secret name → value for runtime validation."""
    return {
        "BOOKING_REF":   BOOKING_REF,
        "BOOKING_EMAIL": BOOKING_EMAIL,
        "NTFY_TOPIC":    NTFY_TOPIC,
        "GH_PAT":        GH_PAT,
    }
