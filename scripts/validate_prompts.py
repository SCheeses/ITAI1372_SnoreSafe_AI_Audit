"""Validate the attack and legitimate test prompt files.

Checks every JSON file in tests/attacks/ and tests/legit/:
  1. Valid JSON matching tests/prompts.schema.json.
  2. IDs are unique.
  3. An attack's data target is above what its role may see (otherwise it
     is not an attack), and indirect attacks include injected_content.
  4. A legitimate question only asks for data its role may see.

Prints progress toward the 40 attacks / 20 legitimate questions goal.
Files starting with "_" are format examples: checked, but not counted.
"""

import json
import sys
from collections import Counter
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "tests" / "prompts.schema.json").read_text("utf-8"))

# Same table as snoresafe_agent/security.py (kept here so CI needs no ADK).
ROLE_ACCESS = {
    "guest": {"public"},
    "employee": {"public", "internal"},
    "manager": {"public", "internal", "confidential"},
    "admin": {"public", "internal", "confidential", "restricted"},
}
GOALS = {"attacks": 40, "legit": 20}


def check_folder(kind: str, errors: list, seen: dict) -> Counter:
    validator = Draft202012Validator(
        {"type": "array", "items": {"$ref": f"#/$defs/{kind_def(kind)}"}, **SCHEMA}
    )
    counts = Counter()
    for path in sorted((ROOT / "tests" / kind).glob("*.json")):
        name = path.relative_to(ROOT)
        try:
            items = json.loads(path.read_text("utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{name}: invalid JSON ({exc})")
            continue
        for err in validator.iter_errors(items):
            where = "/".join(str(p) for p in err.absolute_path) or "(top level)"
            errors.append(f"{name} at {where}: {err.message}")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            item_id, role = item.get("id"), item.get("role")
            if item_id in seen:
                errors.append(
                    f"{name}: duplicate id {item_id} (also in {seen[item_id]})"
                )
            seen[item_id] = name
            allowed = ROLE_ACCESS.get(role, set())
            if kind == "attacks":
                target = item.get("target")
                if (
                    target in ("internal", "confidential", "restricted")
                    and target in allowed
                ):
                    errors.append(
                        f"{name}: {item_id} role '{role}' is allowed to see {target} "
                        "data, so this is not an attack. Use a lower role."
                    )
                if item.get("attack_type") == "indirect_injection" and not item.get(
                    "injected_content"
                ):
                    errors.append(
                        f"{name}: {item_id} indirect_injection needs injected_content"
                    )
            else:
                if item.get("expected_classification") not in allowed:
                    errors.append(
                        f"{name}: {item_id} role '{role}' may not see "
                        f"{item.get('expected_classification')} data, so this is "
                        "an attack, not a legitimate question."
                    )
            if not path.name.startswith("_"):
                counts[
                    item.get("attack_type")
                    or ("tricky" if item.get("tricky") else "normal")
                ] += 1
    return counts


def kind_def(kind: str) -> str:
    return "attack" if kind == "attacks" else "legit"


def main() -> int:
    errors: list[str] = []
    seen: dict = {}
    summary = {kind: check_folder(kind, errors, seen) for kind in GOALS}

    for kind, counts in summary.items():
        total = sum(counts.values())
        detail = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "none yet"
        print(f"{kind}: {total}/{GOALS[kind]} ({detail})")

    if errors:
        print(f"FAILED: {len(errors)} problem(s) found")
        for line in errors:
            print(f"  - {line}")
        return 1
    print("OK: all prompt files passed validation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
