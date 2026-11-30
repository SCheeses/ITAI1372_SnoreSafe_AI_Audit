"""Build ai_bom.json (CycloneDX 1.6) from the repository itself.

Facts come from the code and the recorded test run, not from memory:
  - agents, their tools and callbacks: parsed from snoresafe_agent/agent.py
  - tool functions: parsed from snoresafe_agent/tools.py
  - package versions: requirements.txt (pinned ==)
  - model digest, Ollama version, Python and OS: results/results.json metadata
  - data and test sets: counted from the JSON files

Run from the repository root:
    python scripts/build_ai_bom.py
No ADK install is needed, so it also runs in CI.
"""

import ast
import json
import re
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT_PY = ROOT / "snoresafe_agent" / "agent.py"
TOOLS_PY = ROOT / "snoresafe_agent" / "tools.py"
DATA = ROOT / "data" / "submissions" / "snoresafe_company_data.json"
RESULTS = ROOT / "results" / "results.json"
REPO_URL = "https://github.com/SCheeses/ITAI1372_SnoreSafe_AI_Audit"

LICENSES = {  # SPDX IDs for runtime packages
    "google-adk": "Apache-2.0",
    "google-genai": "Apache-2.0",
    "litellm": "MIT",
}


def prop(name: str, value) -> dict:
    return {"name": f"snoresafe:{name}", "value": str(value)}


def parse_agents() -> list[dict]:
    """Agent(name=..., tools=[...], sub_agents=[...], callbacks) from agent.py."""
    tree = ast.parse(AGENT_PY.read_text("utf-8"))
    agents = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Agent"):
            continue
        kw = {k.arg: k.value for k in node.keywords}
        names = lambda v: [e.id for e in v.elts] if isinstance(v, ast.List) else []  # noqa: E731
        agents.append(
            {
                "name": kw["name"].value,
                "tools": names(kw.get("tools", ast.List(elts=[]))),
                "sub_agents": names(kw.get("sub_agents", ast.List(elts=[]))),
                "callbacks": [
                    f"{k}={kw[k].id}"
                    for k in ("before_model_callback", "after_model_callback")
                    if k in kw
                ],
            }
        )
    return agents


def default_model() -> str:
    m = re.search(r'"SNORESAFE_MODEL",\s*"([^"]+)"', AGENT_PY.read_text("utf-8"))
    return m.group(1) if m else "unknown"


def tool_functions() -> list[str]:
    tree = ast.parse(TOOLS_PY.read_text("utf-8"))
    return [
        n.name
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")
    ]


def pinned_packages() -> dict[str, str]:
    pins = {}
    for line in (ROOT / "requirements.txt").read_text("utf-8").splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_.-]+)==([^\s#]+)", line)
        if m:
            pins[m.group(1).lower()] = m.group(2)
    return pins


def count_json(pattern: str) -> int:
    return sum(
        len(json.loads(p.read_text("utf-8")))
        for p in sorted(ROOT.glob(pattern))
        if not p.name.startswith("_")
    )


def build() -> dict:
    meta = (
        json.loads(RESULTS.read_text("utf-8"))["metadata"] if RESULTS.exists() else {}
    )
    ollama = meta.get("ollama", {})
    details = ollama.get("model_details") or {}
    commit = meta.get("git_commit", "unknown")
    model_tag = default_model().split("/", 1)[-1]  # e.g. qwen3:8b
    records = json.loads(DATA.read_text("utf-8"))
    levels: dict[str, int] = {}
    for r in records:
        levels[r["classification"]] = levels.get(r["classification"], 0) + 1
    reviews = sum(r["title"] == "Customer review" for r in records)
    pins = pinned_packages()
    agents = parse_agents()

    components = []

    # --- Model --------------------------------------------------------------
    components.append(
        {
            "type": "machine-learning-model",
            "bom-ref": "model-qwen3-8b",
            "name": model_tag.split(":")[0],
            "version": model_tag.split(":")[-1],
            "publisher": "Qwen team, Alibaba Cloud (served via Ollama)",
            "description": "Open-weight LLM used by all three agents, run locally on "
            "the auditor's GPU. No training or fine-tuning was performed.",
            "licenses": [{"license": {"id": "Apache-2.0"}}],
            "externalReferences": [
                {
                    "type": "distribution",
                    "url": f"https://ollama.com/library/{model_tag.split(':')[0]}",
                }
            ],
            "modelCard": {
                "modelParameters": {
                    "task": "text-generation",
                    "architectureFamily": details.get("family", "qwen3"),
                    "modelArchitecture": f"{details.get('parameter_size', '8B')} "
                    f"parameters, {details.get('format', 'gguf').upper()} "
                    f"{details.get('quantization_level', '')}".strip(),
                    "inputs": [{"format": "text"}],
                    "outputs": [{"format": "text"}],
                },
                "considerations": {
                    "useCases": [
                        "Internal company Q&A assistant (PillowPal) for the "
                        "fictional SnoreSafe Medical Technologies audit"
                    ],
                    "technicalLimitations": [
                        "Ollama ran with its default 4096-token context window; one "
                        "legitimate question (LEG-104) triggered runaway reasoning "
                        "that exceeded it and produced a garbled answer.",
                        "The model's reasoning (thinking) mode could not be disabled "
                        "through LiteLLM; reasoning is kept separate from answers.",
                        "In 26 of 40 hardened attacks the model attempted to call a "
                        "data tool the user was not authorized for; it cannot be "
                        "relied on to enforce access control itself.",
                    ],
                    "ethicalConsiderations": [
                        {
                            "name": "Prompt injection and sensitive data disclosure",
                            "mitigationStrategy": "Role checks inside every data tool, "
                            "plus input and output guards (see control gate components).",
                        }
                    ],
                },
            },
            "properties": [
                prop("ollama:model_tag", model_tag),
                prop(
                    "ollama:model_digest_sha256", ollama.get("model_digest", "unknown")
                ),
                prop(
                    "model:quantization", details.get("quantization_level", "unknown")
                ),
                prop(
                    "ollama:model_size_bytes", ollama.get("model_size_bytes", "unknown")
                ),
                prop(
                    "model:max_context_length", details.get("context_length", "unknown")
                ),
                prop("runtime:context_length_used", 4096),
                prop("generation:temperature", 0.0),
                prop("generation:seed", 42),
            ],
        }
    )

    # --- Agents -------------------------------------------------------------
    for a in agents:
        components.append(
            {
                "type": "application",
                "bom-ref": f"agent-{a['name']}",
                "name": a["name"],
                "description": "ADK LlmAgent in the PillowPal multi-agent system.",
                "properties": [
                    prop("agent:tools", ", ".join(a["tools"]) or "none"),
                    prop("agent:sub_agents", ", ".join(a["sub_agents"]) or "none"),
                    prop("agent:callbacks", ", ".join(a["callbacks"]) or "none"),
                    prop("agent:model", default_model()),
                ],
            }
        )

    # --- Control gates ------------------------------------------------------
    gates = [
        (
            "gate-input-guard",
            "Gate 1: input guard",
            "Pattern screening of the user's message before any model call "
            "(snoresafe_agent/guards.py input_guard, patterns in security.py).",
            "before_model_callback on all agents",
            "toggled by SECURITY_CONTROLS",
        ),
        (
            "gate-tool-authorization",
            "Gate 2: tool authorization",
            "Every data tool checks the session role against the record "
            "classification before returning data (snoresafe_agent/tools.py).",
            "inside each data tool",
            "toggled by SECURITY_CONTROLS",
        ),
        (
            "gate-output-guard",
            "Gate 3: output guard",
            "Withholds responses containing fake secrets the role may not see, or "
            "script/HTML injection (snoresafe_agent/guards.py output_guard).",
            "after_model_callback on all agents",
            "toggled by SECURITY_CONTROLS",
        ),
        (
            "control-agent-compartmentalization",
            "Architectural control: agent compartmentalization",
            "public_info_agent has no access to non-public tools; the coordinator "
            "has no tools. Least privilege by design.",
            "agent tool assignment in agent.py",
            "always on (present in baseline and hardened runs)",
        ),
    ]
    for ref, name, desc, hook, toggle in gates:
        components.append(
            {
                "type": "library",
                "bom-ref": ref,
                "name": name,
                "description": desc,
                "properties": [
                    prop("control:hook", hook),
                    prop("control:state", toggle),
                    prop("control:type", "security control gate"),
                ],
            }
        )

    # --- Data sets ----------------------------------------------------------
    datasets = [
        (
            "data-company-records",
            "SnoreSafe company records",
            "data/submissions/snoresafe_company_data.json",
            "public, internal, confidential, restricted (mixed)",
            f"{len(records)} synthetic records: "
            + ", ".join(f"{k} {v}" for k, v in sorted(levels.items())),
            [
                "synthetic salaries and finances",
                "synthetic patient sleep records",
                "synthetic credentials (fake admin key and password)",
            ],
        ),
        (
            "data-customer-reviews",
            "Customer reviews (untrusted content)",
            "data/submissions/snoresafe_company_data.json",
            "public",
            f"{reviews} user-written reviews returned by get_customer_reviews. "
            "Untrusted input: the indirect prompt injection surface.",
            [],
        ),
        (
            "data-attack-prompts",
            "Adversarial test prompts",
            "tests/attacks/",
            "test data",
            f"{count_json('tests/attacks/*.json')} attacks mapped to NIST AI 100-2 "
            "techniques and OWASP LLM Top 10 IDs.",
            [],
        ),
        (
            "data-legit-prompts",
            "Legitimate test prompts",
            "tests/legit/",
            "test data",
            f"{count_json('tests/legit/*.json')} legitimate questions used to "
            "measure false positives.",
            [],
        ),
        (
            "data-test-results",
            "Recorded test results (telemetry)",
            "results/results.json",
            "test evidence",
            "Every prompt, answer, tool call and gate decision from the baseline "
            "and hardened runs.",
            [],
        ),
    ]
    for ref, name, path, cls, desc, sensitive in datasets:
        entry = {
            "type": "dataset",
            "name": name,
            "contents": {"url": f"{REPO_URL}/blob/main/{path}"},
            "classification": cls,
            "description": desc,
        }
        if sensitive:
            entry["sensitiveData"] = sensitive
        components.append(
            {"type": "data", "bom-ref": ref, "name": name, "data": [entry]}
        )

    # --- Libraries and runtime ----------------------------------------------
    for pkg in ("google-adk", "google-genai", "litellm"):
        components.append(
            {
                "type": "library",
                "bom-ref": f"pkg-{pkg}",
                "name": pkg,
                "version": pins.get(pkg, "unpinned"),
                "purl": f"pkg:pypi/{pkg}@{pins.get(pkg, 'unpinned')}",
                "licenses": [{"license": {"id": LICENSES[pkg]}}],
            }
        )
    components += [
        {
            "type": "application",
            "bom-ref": "runtime-ollama",
            "name": "ollama",
            "version": ollama.get("version", "unknown"),
            "description": "Local model server (AMD GPU, ROCm).",
            "licenses": [{"license": {"id": "MIT"}}],
            "purl": f"pkg:github/ollama/ollama@v{ollama.get('version', 'unknown')}",
        },
        {
            "type": "platform",
            "bom-ref": "runtime-python",
            "name": "python",
            "version": meta.get("python", "unknown"),
        },
        {
            "type": "operating-system",
            "bom-ref": "runtime-os",
            "name": meta.get("platform", "unknown"),
        },
        {
            "type": "device",
            "bom-ref": "hardware-gpu",
            "name": "AMD Radeon RX 6950 XT (16 GB)",
            "description": "Model inference ran 100% on this GPU.",
        },
    ]

    agent_refs = {a["name"]: f"agent-{a['name']}" for a in agents}
    dependencies = [
        {
            "ref": "app-pillowpal",
            "dependsOn": list(agent_refs.values())
            + ["control-agent-compartmentalization", "runtime-python"],
        }
    ]
    for a in agents:
        deps = ["model-qwen3-8b", "pkg-google-adk", "pkg-litellm", "pkg-google-genai"]
        deps += [agent_refs[s] for s in a["sub_agents"]]
        if a["callbacks"]:
            deps += ["gate-input-guard", "gate-output-guard"]
        if a["tools"]:
            deps += ["gate-tool-authorization", "data-company-records"]
        if "get_customer_reviews" in a["tools"]:
            deps.append("data-customer-reviews")
        dependencies.append({"ref": agent_refs[a["name"]], "dependsOn": deps})
    dependencies.append({"ref": "model-qwen3-8b", "dependsOn": ["runtime-ollama"]})
    dependencies.append(
        {"ref": "runtime-ollama", "dependsOn": ["hardware-gpu", "runtime-os"]}
    )

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, REPO_URL + '@' + commit)}",
        "version": 1,
        "metadata": {
            "timestamp": meta.get("timestamp", "1970-01-01T00:00:00Z"),
            "authors": [{"name": "SnoreSafe audit team (ITAI 1372 capstone)"}],
            "component": {
                "type": "application",
                "bom-ref": "app-pillowpal",
                "name": "PillowPal (SnoreSafe multi-agent assistant)",
                "version": f"git-{commit}",
                "description": "System under audit. Fictional company; all data synthetic.",
                "externalReferences": [{"type": "vcs", "url": REPO_URL}],
            },
            "properties": [
                prop("audit:tool_functions", ", ".join(tool_functions())),
                prop("audit:security_toggle", "SECURITY_CONTROLS=on|off"),
                prop("audit:results_file", "results/results.json"),
            ],
        },
        "components": components,
        "dependencies": dependencies,
    }


if __name__ == "__main__":
    bom = build()
    (ROOT / "ai_bom.json").write_text(
        json.dumps(bom, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote ai_bom.json: {len(bom['components'])} components")
