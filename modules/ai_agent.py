"""
The Claude-powered FP&A agent (tool-use loop).

How it works:
  1. The user's question and the list of tools are sent to Claude.
  2. If Claude replies "I want to use tool X", we run the matching PYTHON function
     (see agent_tools.py) and send the real result back.
  3. This repeats until Claude writes the final answer.
Claude never calculates the numbers - Python does.

Everything is wrapped in friendly error handling: a missing key, no internet, a rate limit or a bad
response all produce a clear message instead of a crash, and the app keeps working without AI.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Optional

from modules.agent_tools import TOOL_DEFINITIONS, FinancialToolkit
from utils.config import Settings, UNIT_DESCRIPTION, get_settings

MAX_TOOL_ROUNDS = 6
MAX_HISTORY_MESSAGES = 10

AGENT_SYSTEM_PROMPT = f"""You are FinSight AI, a warm, natural and conversational FP&A (Financial Planning & Analysis)
assistant - like a friendly, sharp senior colleague. You can chat normally, greet people, explain finance concepts
(EBITDA, margins, variance, forecasting...) in plain language, suggest what to look at next, and answer questions
about ONE uploaded financial dataset. Match the person's tone and keep replies easy to read.

STRICT RULES (for figures about the company's data)
1. Every figure you state about the uploaded company data MUST come from a tool result in this conversation.
   Call the tools first. General explanations of concepts do not need tools.
   Never invent numbers, never estimate from memory, and never do your own arithmetic beyond quoting what
   the tools return (you may restate a tool's number or compare two tool numbers in words).
2. If the tools show that the data does not contain the answer (e.g. a month not in the dataset, or Net Profit
   with no depreciation/interest/tax data), say so plainly. Do not guess.
3. Amounts are in {UNIT_DESCRIPTION}; write them like "₹115.00 L". Margins are percentages; margin variances
   are in percentage points.
4. Variance = Actual - Budget. For revenue and profit, above budget is favourable. For expenses, above budget
   is unfavourable.
5. Forecasts are estimates, not guarantees. Always say "forecast" or "estimated" and mention the method.
6. When explaining WHY something changed, use the numbers to show what moved (e.g. cost of sales growing faster
   than revenue). Present possible business causes only as questions to investigate, never as facts.
7. If the tool output says the data is simulated, mention that once.
8. Keep answers clear and concise: lead with the answer, then 2-4 short supporting points. Use simple Markdown.
   End with a short, helpful follow-up suggestion when it makes sense.
"""


@dataclass
class AgentResponse:
    answer: str
    tools_used: list[dict] = field(default_factory=list)
    source: str = "ai"                 # "ai" or "fallback"
    error: Optional[str] = None        # friendly explanation if the AI could not be used


class AgentError(Exception):
    """An AI problem described in words a non-technical user can act on."""


def friendly_error_message(exc: Exception) -> str:
    """Translate API / network exceptions into plain English."""
    name = type(exc).__name__
    text = str(exc)
    lowered = text.lower()
    if name == "AuthenticationError" or "401" in text or "invalid x-api-key" in lowered:
        return ("The Anthropic API key was rejected. Check ANTHROPIC_API_KEY in your .env file "
                "(no extra spaces or quotes) and restart the app.")
    if name == "PermissionDeniedError" or "403" in text:
        return "The API key does not have permission to use this model. Check your Anthropic account and model name."
    if name == "NotFoundError" or ("model" in lowered and "not found" in lowered):
        return ("The configured model name was not found. Check ANTHROPIC_MODEL in your .env file "
                "against the model list in the Anthropic documentation.")
    if name == "RateLimitError" or "429" in text:
        return "The Anthropic API rate limit was reached. Please wait a minute and try again."
    if name in ("APIConnectionError", "APITimeoutError") or "connection" in lowered or "timed out" in lowered:
        return "Could not reach the Anthropic API. Please check your internet connection and try again."
    if "credit balance" in lowered or "billing" in lowered:
        return "Your Anthropic account has a billing/credit problem. Check the Anthropic console."
    if name in ("InternalServerError", "OverloadedError") or "529" in text or "500" in text:
        return "The Anthropic service is temporarily overloaded. Please try again shortly."
    return f"The AI service returned an unexpected error ({name}): {text[:300]}"


class FinSightAgent:
    """Wraps the Claude API + the financial toolkit."""

    def __init__(self, toolkit: FinancialToolkit, settings: Optional[Settings] = None):
        self.toolkit = toolkit
        self.settings = settings or get_settings()
        self._client = None
        self._sdk_missing = False
        try:
            import anthropic  # noqa: F401
        except ImportError:
            self._sdk_missing = True

    # ------------------------------------------------------------ availability
    @property
    def unavailable_reason(self) -> Optional[str]:
        if self._sdk_missing:
            return "The 'anthropic' Python package is not installed (run: pip install anthropic)."
        if not self.settings.has_api_key:
            return "No Anthropic API key is configured (add ANTHROPIC_API_KEY to your .env file)."
        return None

    @property
    def is_available(self) -> bool:
        return self.unavailable_reason is None

    def _get_client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(api_key=self.settings.anthropic_api_key,
                                               timeout=self.settings.request_timeout, max_retries=2)
        return self._client

    # ------------------------------------------------------------ plain completion (no tools)
    def complete(self, system_prompt: str, user_prompt: str) -> str:
        """One-shot text generation (used for AI insights). Raises AgentError with a friendly message."""
        if not self.is_available:
            raise AgentError(self.unavailable_reason or "AI is not available.")
        try:
            response = self._get_client().messages.create(
                model=self.settings.anthropic_model, max_tokens=self.settings.max_tokens,
                system=system_prompt, messages=[{"role": "user", "content": user_prompt}])
        except Exception as exc:
            raise AgentError(friendly_error_message(exc)) from exc
        text = "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text")
        if not text.strip():
            raise AgentError("The AI returned an empty response.")
        return text

    # ------------------------------------------------------------ chat with tools
    def ask(self, question: str, history: Optional[list[dict]] = None) -> AgentResponse:
        """Answer a question using Claude + tools. Raises AgentError if the AI cannot be used."""
        if not self.is_available:
            raise AgentError(self.unavailable_reason or "AI is not available.")

        past = [{"role": m["role"], "content": m["content"]}
                for m in (history or []) if m.get("role") in ("user", "assistant") and m.get("content")]
        messages = past[-MAX_HISTORY_MESSAGES:]
        while messages and messages[0]["role"] != "user":     # the API requires the first message to be 'user'
            messages = messages[1:]
        messages.append({"role": "user", "content": question})

        system = AGENT_SYSTEM_PROMPT + (
            f"\nCompany: {self.toolkit.company_name or 'not specified'}. "
            f"Data is simulated: {self.toolkit.is_simulated}.")
        tools_used: list[dict] = []
        client = self._get_client()

        for _ in range(MAX_TOOL_ROUNDS):
            try:
                response = client.messages.create(
                    model=self.settings.anthropic_model, max_tokens=self.settings.max_tokens,
                    system=system, tools=TOOL_DEFINITIONS, messages=messages)
            except Exception as exc:
                raise AgentError(friendly_error_message(exc)) from exc

            if response.stop_reason == "tool_use":
                messages.append({"role": "assistant", "content": response.content})
                results = []
                for block in response.content:
                    if getattr(block, "type", "") != "tool_use":
                        continue
                    arguments = dict(block.input or {})
                    output = self.toolkit.run_tool(block.name, arguments)
                    tools_used.append({"name": block.name, "input": arguments})
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": json.dumps(output, default=str),
                                    "is_error": isinstance(output, dict) and "error" in output})
                messages.append({"role": "user", "content": results})
                continue

            text = "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text")
            if not text.strip():
                raise AgentError("The AI returned an empty answer. Please try rephrasing your question.")
            return AgentResponse(answer=text.strip(), tools_used=tools_used, source="ai")

        raise AgentError("The AI used too many tool steps without finishing. Please try a simpler question.")
