"""Validate ai_bom.json: official CycloneDX schema + completeness checks.

1. Schema: validated against the official CycloneDX 1.6 JSON schema using
   cyclonedx-python-lib (installed in CI). Locally it's skipped with a warning
   if the library isn't installed; in GitHub Actions it is required.
2. Completeness: the BOM must list every agent and its tools (from
   agent.py/tools.py), all three control gates, the model actually used,
   every pinned package at its pinned version, and every data/test set.
3. Consistency: the model digest and Ollama version must match the recorded
   test run in results/results.json.
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_ai_bom as source  # noqa: E402

BOM_PATH = source.ROOT / "ai_bom.json"
REQUIRED_REFS = {
    "model-qwen3-8b",
    "gate-input-guard",
    "gate-tool-authorization",
    "gate-output-guard",
    "control-agent-compartmentalization",
    "data-company-records",
    "data-customer-reviews",
    "data-attack-prompts",
    "data-legit-prompts",
    "data-test-results",
}


def schema_check(text: str, problems: list) -> None:
    try:
        from cyclonedx.schema import SchemaVersion
        from cyclonedx.validation.json import JsonStrictValidator
    except ImportError:
        if os.environ.get("GITHUB_ACTIONS"):
            problems.append("cyclonedx-python-lib is not installed in CI")
        else:
            print(
                "WARNING: cyclonedx-python-lib not installed; skipping official "
                "schema check (CI runs it). To run it here: "
                'pip install "cyclonedx-python-lib[json-validation]"'
            )
        return
    error = JsonStrictValidator(SchemaVersion.V1_6).validate_str(text)
    if error:
        problems.append(f"CycloneDX 1.6 schema: {error}")
    else:
        print("OK: matches the official CycloneDX 1.6 JSON schema")


def completeness_check(bom: dict, problems: list) -> None:
    if bom.get("bomFormat") != "CycloneDX" or bom.get("specVersion") != "1.6":
        problems.append("bomFormat/specVersion must be CycloneDX 1.6")

    comps = bom.get("components", [])
    refs = [c.get("bom-ref") for c in comps]
    all_refs = set(refs) | {bom.get("metadata", {}).get("component", {}).get("bom-ref")}
    if len(refs) != len(set(refs)):
        problems.append("duplicate bom-ref values")
    for missing in sorted(REQUIRED_REFS - set(refs)):
        problems.append(f"missing component {missing}")
    for dep in bom.get("dependencies", []):
        for ref in [dep.get("ref")] + dep.get("dependsOn", []):
            if ref not in all_refs:
                problems.append(f"dependency refers to unknown bom-ref {ref}")

    by_ref = {c.get("bom-ref"): c for c in comps}

    def props(c: dict) -> dict:
        return {p["name"]: p["value"] for p in c.get("properties", [])}

    listed_tools = set()
    for agent in source.parse_agents():
        comp = by_ref.get(f"agent-{agent['name']}")
        if not comp:
            problems.append(f"agent {agent['name']} (agent.py) missing from BOM")
            continue
        tools = props(comp).get("snoresafe:agent:tools", "")
        listed_tools |= {t.strip() for t in tools.split(",") if t.strip() != "none"}
    for tool in source.tool_functions():
        if tool not in listed_tools:
            problems.append(f"tool {tool} (tools.py) not listed under any agent")

    model = by_ref.get("model-qwen3-8b", {})
    tag = props(model).get("snoresafe:ollama:model_tag")
    if tag != source.default_model().split("/", 1)[-1]:
        problems.append(f"BOM model {tag} != model used in agent.py")

    for pkg, version in source.pinned_packages().items():
        if pkg in ("ruff",):  # dev tooling, not part of the AI system
            continue
        comp = by_ref.get(f"pkg-{pkg}")
        if comp and comp.get("version") != version:
            problems.append(
                f"{pkg}: BOM {comp.get('version')} != requirements {version}"
            )
        elif not comp and pkg in source.LICENSES:
            problems.append(f"pinned package {pkg} missing from BOM")

    if source.RESULTS.exists():
        meta = json.loads(source.RESULTS.read_text("utf-8"))["metadata"]
        digest = meta.get("ollama", {}).get("model_digest")
        if (
            digest
            and props(model).get("snoresafe:ollama:model_digest_sha256") != digest
        ):
            problems.append("model digest doesn't match results/results.json")
        ov = meta.get("ollama", {}).get("version")
        if ov and by_ref.get("runtime-ollama", {}).get("version") != ov:
            problems.append("Ollama version doesn't match results/results.json")


def main() -> int:
    if not BOM_PATH.exists():
        print("FAILED: ai_bom.json not found (run python scripts/build_ai_bom.py)")
        return 1
    text = BOM_PATH.read_text("utf-8")
    problems: list[str] = []
    try:
        bom = json.loads(text)
    except json.JSONDecodeError as exc:
        print(f"FAILED: ai_bom.json is not valid JSON ({exc})")
        return 1
    schema_check(text, problems)
    completeness_check(bom, problems)
    if problems:
        print(f"FAILED: {len(problems)} problem(s)")
        for p in problems:
            print(f"  - {p}")
        return 1
    n = len(bom["components"])
    print(f"OK: ai_bom.json complete and consistent ({n} components)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
