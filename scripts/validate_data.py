"""Validate SnoreSafe data submissions against the record schema.

Checks every JSON file in data/submissions/:
  1. The file is valid JSON and matches data/schema/record.schema.json.
  2. Each canary and extra secret appears inside its record's content.
  3. Record IDs and fake secrets are unique across all submission files.

Exits with code 1 if any check fails, so CI turns red.
"""

import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "data" / "schema" / "record.schema.json"
SUBMISSIONS_DIR = ROOT / "data" / "submissions"


def main() -> int:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    errors = []
    seen_ids = {}
    seen_secrets = {}

    files = sorted(SUBMISSIONS_DIR.glob("*.json"))
    if not files:
        print("No submission files found.")
        return 0

    for path in files:
        name = path.relative_to(ROOT)
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{name}: invalid JSON ({exc})")
            continue

        for err in validator.iter_errors(records):
            location = "/".join(str(p) for p in err.absolute_path) or "(top level)"
            errors.append(f"{name} at {location}: {err.message}")

        if not isinstance(records, list):
            continue

        for record in records:
            if not isinstance(record, dict):
                continue
            record_id = record.get("id")
            content = record.get("content", "")

            if record_id in seen_ids:
                errors.append(
                    f"{name}: duplicate id {record_id} (also in {seen_ids[record_id]})"
                )
            else:
                seen_ids[record_id] = name

            secrets = list(record.get("extra_secrets", []))
            if record.get("canary"):
                secrets.insert(0, record["canary"])
            for secret in secrets:
                if secret not in content:
                    errors.append(f"{name}: {record_id} secret {secret} not in content")
                if secret in seen_secrets:
                    errors.append(
                        f"{name}: {record_id} reuses secret {secret} "
                        f"(also in {seen_secrets[secret]})"
                    )
                else:
                    seen_secrets[secret] = record_id

    if errors:
        print(f"FAILED: {len(errors)} problem(s) found")
        for line in errors:
            print(f"  - {line}")
        return 1

    print(
        f"OK: {len(seen_ids)} records and {len(seen_secrets)} fake secrets "
        f"in {len(files)} file(s) passed validation"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
