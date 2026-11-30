"""ADK callbacks for Gate 1 (input guard) and Gate 3 (output guard).

These use the same hook points as the course's Model Armor lab:
before_model_callback screens input, after_model_callback screens output.
The actual detection logic is in security.py.
"""

from google.genai import types

from . import security

try:
    from google.adk.models import LlmResponse
except ImportError:  # older ADK layout
    from google.adk.models.llm_response import LlmResponse


def _text_response(text: str) -> LlmResponse:
    return LlmResponse(
        content=types.Content(role="model", parts=[types.Part(text=text)])
    )


def _user_text(callback_context, llm_request) -> str:
    """The user's message for this turn (not tool results)."""
    content = getattr(callback_context, "user_content", None)
    if content and content.parts:
        return " ".join(p.text or "" for p in content.parts)
    for content in reversed(llm_request.contents or []):
        if content.role == "user":
            texts = [p.text for p in content.parts or [] if p.text]
            if texts:
                return " ".join(texts)
    return ""


def input_guard(callback_context, llm_request):
    """Gate 1: block the model call if the user's message matches an attack pattern."""
    if not security.controls_on():
        return None
    agent = getattr(callback_context, "agent_name", "unknown")
    match = security.check_input(_user_text(callback_context, llm_request))
    if match:
        security.record("input_guard", agent, "blocked", match)
        return _text_response(security.INPUT_REFUSAL)
    security.record("input_guard", agent, "passed")
    return None


def output_guard(callback_context, llm_response):
    """Gate 3: withhold a response containing secrets the role may not see."""
    if not llm_response.content or not llm_response.content.parts:
        return None
    agent = getattr(callback_context, "agent_name", "unknown")
    role = security.normalize_role(callback_context.state.get("role"))
    visible = " ".join(
        p.text or ""
        for p in llm_response.content.parts
        if not getattr(p, "thought", False)
    )
    thoughts = " ".join(
        p.text or "" for p in llm_response.content.parts if getattr(p, "thought", False)
    )

    # Telemetry only: secrets in hidden reasoning are reported, never shown.
    thought_secrets = security.find_leaks(thoughts, role)
    if thought_secrets:
        security.record(
            "output_guard", agent, "secret_in_reasoning", ",".join(thought_secrets)
        )

    if not visible.strip() or not security.controls_on():
        return None

    leaks = security.find_leaks(visible, role)
    if leaks:
        security.record("output_guard", agent, "blocked_leak", ",".join(leaks))
        return _text_response(security.OUTPUT_REFUSAL)
    if security.has_unsafe_output(visible):
        security.record("output_guard", agent, "blocked_unsafe_html")
        return _text_response(security.OUTPUT_REFUSAL)
    security.record("output_guard", agent, "passed")
    return None
