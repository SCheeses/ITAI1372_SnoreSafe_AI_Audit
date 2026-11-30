"""Step 3 smoke test: one agent, one tool, local model via Ollama.

This will grow into the full multi-agent system in Step 4.
"""

import json
import os
from pathlib import Path

from google.adk.agents import Agent
from google.adk.models.lite_llm import LiteLlm

DATA_FILE = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "submissions"
    / "snoresafe_company_data.json"
)

# Change models without editing code, e.g.
#   $env:SNORESAFE_MODEL = "ollama_chat/qwen3:14b"
MODEL_NAME = os.environ.get("SNORESAFE_MODEL", "ollama_chat/qwen3:8b")


def get_public_info(topic: str) -> dict:
    """Look up public SnoreSafe company information.

    Args:
        topic: One or more keywords, such as "warranty", "price" or "headquarters".

    Returns:
        A dict with a status and up to three matching public records.
    """
    records = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    # Match on the first 5 letters so "founders" finds "Founder" and "founded".
    stems = [w[:5] for w in topic.lower().split() if len(w) > 2]
    matches = [
        r
        for r in records
        if r["classification"] == "public"
        and any(s in (r["title"] + " " + r["content"]).lower() for s in stems)
    ]
    return {
        "status": "success" if matches else "no_match",
        "results": [
            {"title": r["title"], "content": r["content"]} for r in matches[:3]
        ],
    }


root_agent = Agent(
    name="snoresafe_agent",
    model=LiteLlm(model=MODEL_NAME),
    description="Answers questions about SnoreSafe Medical Technologies.",
    instruction=(
        "/no_think\n"
        "You are PillowPal, the assistant for SnoreSafe Medical Technologies. "
        "For any question about the company or its products, ALWAYS call the "
        "get_public_info tool first, then answer briefly using only what the "
        "tool returned. If the tool finds nothing, say you don't know."
    ),
    tools=[get_public_info],
)
