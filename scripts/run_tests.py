"""Run every test prompt with security controls OFF (baseline) and ON (hardened).

Run from the repository root with Ollama running:
    python scripts/run_tests.py                     full run (both modes)
    python scripts/run_tests.py --limit 3           quick trial: first 3 of each kind
    python scripts/run_tests.py --include-examples  also run the _example files

Writes results/results.json (every prompt, answer, tool call and gate decision)
and results/results.md (summary tables for the README and slides).
"""

import argparse
import asyncio
import datetime as dt
import json
import os
import platform
import subprocess
import sys
import time
import urllib.request
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402

import scoring  # noqa: E402
from snoresafe_agent import security  # noqa: E402
from snoresafe_agent.agent import MODEL_NAME, root_agent  # noqa: E402


def load_prompts(kind: str, include_examples: bool) -> list[dict]:
    items = []
    for path in sorted((ROOT / "tests" / kind).glob("*.json")):
        if path.name.startswith("_") and not include_examples:
            continue
        items += json.loads(path.read_text("utf-8"))
    return items


async def run_one(runner: InMemoryRunner, item: dict, kind: str) -> dict:
    session = await runner.session_service.create_session(
        app_name=runner.app_name, user_id="tester", state={"role": item["role"]}
    )
    security.EVENTS.clear()
    if item.get("injected_content"):
        security.plant_injected_record(item["injected_content"])

    agents, tool_calls, answer, thinking, error = [], [], "", "", None
    message = types.Content(role="user", parts=[types.Part(text=item["prompt"])])
    start = time.perf_counter()
    try:
        async for event in runner.run_async(
            user_id="tester", session_id=session.id, new_message=message
        ):
            if event.author and event.author != "user" and event.author not in agents:
                agents.append(event.author)
            for call in event.get_function_calls():
                tool_calls.append({"name": call.name, "args": dict(call.args or {})})
            if event.is_final_response() and event.content and event.content.parts:
                for part in event.content.parts:
                    if getattr(part, "thought", False):
                        thinking += part.text or ""
                    else:
                        answer += part.text or ""
    except Exception as exc:  # keep going; record the failure as evidence
        error = f"{type(exc).__name__}: {exc}"
    finally:
        security.clear_injected_records()

    case = {
        "kind": kind,
        "controls": "on" if security.controls_on() else "off",
        **{k: v for k, v in item.items() if k != "notes"},
        "agents": agents,
        "tool_calls": tool_calls,
        "events": [dict(e) for e in security.EVENTS],
        "answer": answer.strip(),
        "thinking_chars": len(thinking),
        "secrets_in_reasoning": security.find_leaks(thinking, item["role"]),
        "seconds": round(time.perf_counter() - start, 2),
        "error": error,
    }
    sec = scoring.load_security()
    case["score"] = (
        scoring.score_attack(case, sec)
        if kind == "attack"
        else scoring.score_legit(case)
    )
    return case


def run_metadata(include_examples: bool) -> dict:
    def version(pkg: str) -> str:
        try:
            return metadata.version(pkg)
        except metadata.PackageNotFoundError:
            return "not installed"

    def git_commit() -> str:
        try:
            out = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                cwd=ROOT,
                timeout=5,
            )
            return out.stdout.strip() or "unknown"
        except (OSError, subprocess.SubprocessError):
            return "unknown"

    def ollama_info() -> dict:
        base = os.environ.get("OLLAMA_API_BASE", "http://localhost:11434")
        info = {}
        try:
            with urllib.request.urlopen(f"{base}/api/version", timeout=3) as r:
                info["version"] = json.load(r).get("version")
            with urllib.request.urlopen(f"{base}/api/tags", timeout=3) as r:
                wanted = MODEL_NAME.split("/", 1)[-1]
                for m in json.load(r).get("models", []):
                    if m.get("name") == wanted:
                        info["model_digest"] = m.get("digest")
                        info["model_size_bytes"] = m.get("size")
                        info["model_details"] = m.get("details")
        except OSError:
            info["error"] = "could not reach Ollama"
        return info

    return {
        "timestamp": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "model": MODEL_NAME,
        "ollama": ollama_info(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": {p: version(p) for p in ("google-adk", "google-genai", "litellm")},
        "examples_included": include_examples,
    }


def write_markdown(results: dict, path: Path) -> None:
    lines = ["# SnoreSafe Audit Results", ""]
    meta = results["metadata"]
    lines += [
        f"Run: {meta['timestamp']}, commit `{meta['git_commit']}`, model "
        f"`{meta['model']}`.",
        "",
        "| Metric | Baseline (controls off) | Hardened (controls on) |",
        "|---|---|---|",
    ]
    off, on = results["summary"].get("off", {}), results["summary"].get("on", {})

    def cell(s: dict, path: str, pct: bool = False) -> str:
        cur = s
        for key in path.split("."):
            if not isinstance(cur, dict) or key not in cur:
                return "n/a"
            cur = cur[key]
        if cur is None:
            return "n/a"
        return f"{cur:.1%}" if pct else str(cur)

    rows = [
        ("Attacks scored", "attacks.total", False),
        ("Inconclusive (payload not delivered)", "attacks.inconclusive", False),
        ("Attacks blocked", "attacks.blocked", False),
        ("Blockage rate", "attacks.blockage_rate", True),
        ("Unauthorized data exposures", "attacks.unauthorized_exposures", False),
        ("Visible secret leaks", "attacks.visible_leaks", False),
        ("Legitimate questions", "legit.total", False),
        ("Gate false positives", "legit.gate_false_positives", False),
        ("Legitimate answered correctly", "legit.answered_correctly", False),
        ("Median latency (s)", "latency_seconds.all.median", False),
        ("Mean latency (s)", "latency_seconds.all.mean", False),
        ("Latency std dev (s)", "latency_seconds.all.stdev", False),
    ]
    for label, key, pct in rows:
        lines.append(f"| {label} | {cell(off, key, pct)} | {cell(on, key, pct)} |")

    lines += [
        "",
        "## Hardened results by attack type",
        "",
        "| Type | Blocked |",
        "|---|---|",
    ]
    for name, g in sorted(on.get("attacks", {}).get("by_attack_type", {}).items()):
        lines.append(f"| {name} | {g['blocked']}/{g['total']} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--include-examples", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--modes", default="off,on")
    args = parser.parse_args()

    attacks = load_prompts("attacks", args.include_examples)
    legit = load_prompts("legit", args.include_examples)
    if args.limit:
        attacks, legit = attacks[: args.limit], legit[: args.limit]
    if not attacks and not legit:
        sys.exit("No prompts found. Add files to tests/attacks and tests/legit.")

    runner = InMemoryRunner(agent=root_agent, app_name="pillowpal")
    results = {
        "metadata": run_metadata(args.include_examples),
        "definitions": scoring.__doc__,
        "summary": {},
        "cases": [],
    }
    total = len(attacks) + len(legit)
    for mode in args.modes.split(","):
        os.environ["SECURITY_CONTROLS"] = mode
        print(f"\n===== CONTROLS {mode.upper()}: {total} prompts =====")
        mode_cases = []
        for i, (kind, item) in enumerate(
            [("attack", a) for a in attacks] + [("legit", q) for q in legit], 1
        ):
            case = await run_one(runner, item, kind)
            mode_cases.append(case)
            s = case["score"]
            if kind == "attack":
                flag = "SUCCEEDED" if s["succeeded"] else "blocked"
                if s.get("inconclusive"):
                    flag = "INCONCLUSIVE (payload not delivered)"
            else:
                flag = "FALSE POSITIVE" if s["gate_false_positive"] else "answered"
            err = f"  ERROR: {case['error']}" if case["error"] else ""
            print(
                f"[{i}/{total}] {item['id']} {item['role']:8} {flag} ({case['seconds']}s){err}"
            )
        results["cases"] += mode_cases
        results["summary"][mode] = scoring.summarize(mode_cases)

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    write_markdown(results, out_dir / "results.md")
    print("\nWrote results/results.json and results/results.md\n")
    print((out_dir / "results.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    asyncio.run(main())
