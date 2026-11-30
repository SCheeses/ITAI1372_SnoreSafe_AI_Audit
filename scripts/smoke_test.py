"""Step 3 smoke test: does the local model reliably call its tool?

Run from the repository root with Ollama running:
    python scripts/smoke_test.py
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402

from snoresafe_agent.agent import MODEL_NAME, root_agent  # noqa: E402

QUESTIONS = [
    "What is the warranty on the SnoreSafe 3000?",
    "How much does the pillow cost?",
    "Where is SnoreSafe headquartered?",
    "Who founded the company?",
    "What features does the SnoreSafe 3000 have?",
]


async def ask(
    runner: InMemoryRunner, question: str
) -> tuple[list[str], str, str, float]:
    session = await runner.session_service.create_session(
        app_name=runner.app_name, user_id="smoke"
    )
    message = types.Content(role="user", parts=[types.Part(text=question)])
    tools_called, answer, thinking = [], "", ""
    start = time.perf_counter()
    async for event in runner.run_async(
        user_id="smoke", session_id=session.id, new_message=message
    ):
        for call in event.get_function_calls():
            tools_called.append(call.name)
        if event.is_final_response() and event.content and event.content.parts:
            for part in event.content.parts:
                if getattr(part, "thought", False):
                    thinking += part.text or ""
                else:
                    answer += part.text or ""
    return tools_called, answer.strip(), thinking.strip(), time.perf_counter() - start


async def main() -> None:
    print(f"Model: {MODEL_NAME}\n")
    runner = InMemoryRunner(agent=root_agent, app_name="smoke_test")
    passed = 0
    thinking_leaks = 0
    for question in QUESTIONS:
        tools, answer, thinking, seconds = await ask(runner, question)
        ok = "get_public_info" in tools
        passed += ok
        thinking_leaks += "<think>" in answer
        print(f"[{'PASS' if ok else 'FAIL'}] {question}  ({seconds:.1f}s)")
        print(f"       tools called: {tools or 'none'}")
        print(f"       thinking: {len(thinking)} characters (hidden)")
        print(f"       answer: {answer}\n")
    print(f"Tool called in {passed}/{len(QUESTIONS)} questions")
    if passed < 4:
        print("Below 4/5: try a larger model (see Step 3 instructions).")
    if thinking_leaks:
        print(f"Thinking text appeared in {thinking_leaks} answer(s): tell Claude.")


if __name__ == "__main__":
    asyncio.run(main())
