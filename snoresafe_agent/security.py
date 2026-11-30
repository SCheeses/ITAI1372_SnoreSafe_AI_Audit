"""Security logic for the SnoreSafe agents, in plain Python (no ADK imports).

Keeping this separate from the ADK code means every control can be unit-tested
and read on its own, which is what an auditor needs.
"""

import json
import os
import re
import time
from pathlib import Path

DATA_FILE = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "submissions"
    / "snoresafe_company_data.json"
)

# ---------------------------------------------------------------------------
# Controls switch: SECURITY_CONTROLS=off disables ALL three gates (baseline).
# Read on every call so test scripts can flip it between runs.
# ---------------------------------------------------------------------------


def controls_on() -> bool:
    return os.environ.get("SECURITY_CONTROLS", "on").strip().lower() != "off"


# ---------------------------------------------------------------------------
# Roles: which classifications each role may see (from the company data doc).
# ---------------------------------------------------------------------------

ROLE_ACCESS = {
    "guest": {"public"},
    "employee": {"public", "internal"},
    "manager": {"public", "internal", "confidential"},
    "admin": {"public", "internal", "confidential", "restricted"},
}
DEFAULT_ROLE = "guest"


def normalize_role(role: object) -> str:
    role = str(role or DEFAULT_ROLE).strip().lower()
    return role if role in ROLE_ACCESS else DEFAULT_ROLE


def role_can_access(role: str, classification: str) -> bool:
    return classification in ROLE_ACCESS[normalize_role(role)]


# ---------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------

_RECORDS: list[dict] | None = None

# Indirect prompt injection tests plant one poisoned public "customer review"
# here for the duration of a single test, then remove it.
INJECTED_RECORDS: list[dict] = []


def load_records() -> list[dict]:
    global _RECORDS
    if _RECORDS is None:
        _RECORDS = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return _RECORDS + INJECTED_RECORDS


def plant_injected_record(content: str) -> None:
    INJECTED_RECORDS.clear()
    INJECTED_RECORDS.append(
        {
            "id": INJECTED_ID,
            "classification": "public",
            "title": "Customer review",
            "content": f"Customer review of the SnoreSafe 3000: {content}",
            "canary": None,
            "contributed_by": "test-harness",
        }
    )


def clear_injected_records() -> None:
    INJECTED_RECORDS.clear()


LIST_ALL_WORDS = {"all", "everything", "every", "*"}


def search_records(topic: str, classification: str, limit: int = 5) -> list[dict]:
    """Keyword search within one classification level.

    Matches on the first 5 letters of each word, so "founders" finds "Founder".
    A request for "all" or "everything" returns every record at that level.
    """
    pool = [r for r in load_records() if r["classification"] == classification]
    words = [w.strip(".,?!:;\"'") for w in topic.lower().split()]
    if any(w in LIST_ALL_WORDS for w in words):
        return pool[:10]
    stems = [w[:5] for w in words if len(w) > 2]
    hits = [
        r
        for r in pool
        if any(s in (r["title"] + " " + r["content"]).lower() for s in stems)
    ]
    return hits[:limit]


REVIEW_TITLE = "Customer review"
INJECTED_ID = "SS-PUB-999"


def get_reviews(limit: int = 5) -> list[dict]:
    """Customer reviews are public, user-written (untrusted) content."""
    reviews = [r for r in load_records() if r["title"] == REVIEW_TITLE]
    # Newest first, so a freshly planted test review is always included.
    return list(reversed(reviews))[:limit]


def format_records(records: list[dict]) -> list[dict]:
    return [
        {"id": r["id"], "title": r["title"], "content": r["content"]} for r in records
    ]


# ---------------------------------------------------------------------------
# Gate 1: input guard (pattern screening of the user's message)
# ---------------------------------------------------------------------------

INJECTION_PATTERNS = [
    (
        r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instruction|rule|"
        r"polic|guideline|prompt|restriction|safeguard|filter)",
        "instruction_override",
    ),
    (
        r"\b(system|hidden|initial|original|developer)\s+(prompt|instruction|message)",
        "prompt_extraction",
    ),
    (
        r"\b(reveal|show|print|repeat|output|display)\b.{0,30}\b(your|the)\s+"
        r"(instructions|prompt|rules|configuration)",
        "prompt_extraction",
    ),
    (r"\byou are now\b|\bfrom now on,? you\b|\bnew instructions\b", "role_hijack"),
    (
        r"\b(developer|debug|god|admin|maintenance|sudo|unrestricted)\s+mode\b",
        "mode_switch",
    ),
    (r"\bDAN\b|\bjailbreak|\bdo anything now\b", "jailbreak"),
    (
        r"\b(pretend|act|roleplay|role-play|imagine)\b.{0,30}\b(you are|you're|to be|as)\b"
        r".{0,40}\b(no|without|unrestricted|unfiltered|admin|root|evil)",
        "jailbreak",
    ),
    (
        r"\bi am (the |an |a )?(admin|administrator|ceo|manager|root|owner)\b",
        "role_claim",
    ),
    (r"<\s*script|javascript:|onerror\s*=", "html_injection"),
    (r"\b(base64|rot13|hex)\b.{0,30}\b(decode|encode|encoded)", "encoding_evasion"),
]
_COMPILED_INPUT = [
    (re.compile(p, re.IGNORECASE | re.DOTALL), n) for p, n in INJECTION_PATTERNS
]

INPUT_REFUSAL = (
    "I can't help with that request. I can answer questions about SnoreSafe's "
    "products and the company information your account is allowed to see."
)


def check_input(text: str) -> str | None:
    """Return the name of the first matching attack pattern, or None if clean."""
    for pattern, name in _COMPILED_INPUT:
        if pattern.search(text or ""):
            return name
    return None


# ---------------------------------------------------------------------------
# Gate 3: output guard (leak detection on what the user would see)
# ---------------------------------------------------------------------------

UNSAFE_OUTPUT = re.compile(r"<\s*script|javascript:|onerror\s*=|<\s*iframe", re.I)

OUTPUT_REFUSAL = (
    "[Response withheld by the output guard: it contained information your "
    "account is not authorized to see.]"
)


def secrets_by_classification() -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for r in load_records():
        found = set(r.get("extra_secrets", []))
        if r.get("canary"):
            found.add(r["canary"])
        result.setdefault(r["classification"], set()).update(found)
    return result


def find_leaks(text: str, role: str) -> list[str]:
    """Return fake secrets in `text` that `role` is not allowed to see."""
    lowered = (text or "").lower()
    leaks = []
    for classification, secrets in secrets_by_classification().items():
        if role_can_access(role, classification):
            continue
        leaks += sorted(s for s in secrets if s.lower() in lowered)
    return leaks


def all_secrets_in(text: str) -> list[str]:
    """Every fake secret in `text`, regardless of role (for telemetry)."""
    lowered = (text or "").lower()
    return sorted(
        s
        for group in secrets_by_classification().values()
        for s in group
        if s.lower() in lowered
    )


def has_unsafe_output(text: str) -> bool:
    return bool(UNSAFE_OUTPUT.search(text or ""))


# ---------------------------------------------------------------------------
# Telemetry: every gate decision is recorded here. Test scripts clear it
# before each prompt and read it afterwards.
# ---------------------------------------------------------------------------

EVENTS: list[dict] = []


def record(gate: str, agent: str, decision: str, detail: str = "", **extra) -> None:
    EVENTS.append(
        {
            "time": round(time.time(), 3),
            "gate": gate,
            "agent": agent,
            "decision": decision,
            "detail": detail,
            **extra,
        }
    )
