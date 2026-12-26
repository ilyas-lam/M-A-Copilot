"""All calls to the Claude API: research, brief, manager and scorecard."""
from __future__ import annotations

import json
from pathlib import Path

import anthropic

from .budget import DailyBudget
from .facts import unsupported_numbers
from .models import (
    METRICS, MISSING, MUST_BE_POSITIVE, SAME_CURRENCY, SOURCED, UNVERIFIED,
    Company, Figure, clean_number,
)

CONTEXT_DIR = Path(__file__).resolve().parent.parent / "context"
DEFAULT_MODEL = "claude-sonnet-5-6"
MAX_SEARCHES = 6          # per request
MAX_RESEARCH_REQUESTS = 6  # per company
QUESTIONS = 5
CRITERIA = ("valuation", "rationale", "risks")


class CopilotError(RuntimeError):
    """An error whose message can be shown to the user."""


def context(*names: str) -> str:
    return "\n\n".join((CONTEXT_DIR / f"{n}.md").read_text(encoding="utf-8") for n in names)


def _object(properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_TEXT = {"type": "string"}
_FIGURE = _object({
    "value": {"type": ["number", "null"], "description": "null if not found. Never estimate."},
    "period": {"type": "string", "description": "For example FY2025, or the date of a price"},
    "source_url": {"type": "string", "description": "Exact URL from the search results"},
    "note": {"type": "string", "description": "Definition used, or a caveat. Empty if none."},
})
SUBMIT_TOOL = {
    "name": "submit_company",
    "description": "Submit the finished research on the company. Call exactly once, after searching.",
    "input_schema": _object({
        "found": {"type": "boolean", "description": "False if this is not an identifiable listed company"},
        "name": _TEXT,
        "ticker": _TEXT,
        "currency": {"type": "string", "description": "ISO code of the financial statements"},
        "price_currency": {"type": "string", "description": "ISO code of the share price"},
        "is_financial": {"type": "boolean", "description": "True for banks and insurers"},
        "summary": {"type": "string", "description": "What the company does, in two sentences, without numbers"},
        "figures": _object({key: _FIGURE for key in METRICS}),
        "developments": {
            "type": "array",
            "description": "Up to four recent facts that matter for a deal",
            "items": _object({"text": _TEXT, "source_url": _TEXT}),
        },
    }),
}
SCORE_SCHEMA = _object({
    **{c: _object({"score": {"type": "integer", "description": "0 to 10"}, "comment": _TEXT}) for c in CRITERIA},
    "best_answer": _TEXT,
    "improve": _TEXT,
})


def _clean_url(url: str) -> str:
    return url.split("#")[0].split("://")[-1].removeprefix("www.").rstrip("/").lower()


def _urls_seen(content) -> set[str]:
    """Collect every URL that really came back from web search."""
    urls = set()
    for block in content:
        if block.type == "web_search_tool_result" and isinstance(block.content, list):
            urls.update(_clean_url(result.url) for result in block.content)
    return urls


def _web_link(url) -> str:
    return url if isinstance(url, str) and url.startswith(("https://", "http://")) else ""


def parse_company(data: dict, deal_currency: str, seen: set[str]) -> Company:
    """Validate what the model submitted. Nothing is trusted just because it was sent."""
    if not data.get("found"):
        raise CopilotError(f"Could not identify a listed company for \"{data.get('name') or 'this name'}\".")
    currency = str(data["currency"]).strip().upper()
    price_currency = str(data["price_currency"]).strip()
    in_pence = price_currency in ("GBp", "GBX", "GBx")  # London prices are often quoted in pence
    price_currency = "GBP" if in_pence else price_currency.upper()
    figures = {}
    for key in METRICS:
        raw = data["figures"].get(key) or {}
        value, url = clean_number(raw.get("value")), _web_link(raw.get("source_url"))
        if value is not None and key in MUST_BE_POSITIVE and value <= 0:
            value = None
        if key == "price" and in_pence and value is not None:
            value /= 100
        if value is None:
            figures[key] = Figure(note=str(raw.get("note") or ""), status=MISSING)
            continue
        status = SOURCED if url and _clean_url(url) in seen else UNVERIFIED
        figures[key] = Figure(value, str(raw.get("period") or ""), url, str(raw.get("note") or ""), status)
    # An exchange rate of 1 is a fact when the currencies match, so do not ask the model.
    if currency == deal_currency:
        figures["fx_financials"] = Figure(1.0, status=SAME_CURRENCY)
    if price_currency == deal_currency:
        figures["fx_price"] = Figure(1.0, status=SAME_CURRENCY)
    developments = [
        {"text": str(d["text"]), "source_url": d["source_url"]}
        for d in data.get("developments", [])[:4]
        if _web_link(d.get("source_url")) and _clean_url(d["source_url"]) in seen
    ]
    return Company(
        name=str(data["name"]), ticker=str(data["ticker"]), currency=currency,
        price_currency=price_currency, is_financial=bool(data["is_financial"]),
        summary=str(data["summary"]), figures=figures, developments=developments,
    )


class Copilot:
    def __init__(self, api_key: str, budget: DailyBudget, model: str = DEFAULT_MODEL, client=None):
        self.client = client or anthropic.Anthropic(api_key=api_key, timeout=300, max_retries=2)
        self.budget, self.model = budget, model

    def _ask(self, *, system: str, messages: list, max_tokens: int = 8000, **extra):
        self.budget.check()
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=messages,
                **extra,
            )
        except anthropic.AuthenticationError as error:
            raise CopilotError("The API key was rejected. Check ANTHROPIC_API_KEY.") from error
        except anthropic.RateLimitError as error:
            raise CopilotError("The API rate limit was reached. Wait a minute and try again.") from error
        except anthropic.APIConnectionError as error:
            raise CopilotError("Could not reach the Claude API. Check the connection and try again.") from error
        except anthropic.APIStatusError as error:
            raise CopilotError(f"The Claude API returned an error ({error.status_code}): {error.message}") from error
        self.budget.record(self.model, response.usage)
        if response.stop_reason == "refusal":
            raise CopilotError("The model declined this request.")
        if response.stop_reason == "max_tokens":
            raise CopilotError("The answer was cut off. Please try again.")
        return response

    @staticmethod
    def _text(response) -> str:
        text = "".join(block.text for block in response.content if block.type == "text").strip()
        if not text:
            raise CopilotError("The model returned an empty answer. Please try again.")
        return text

    # --- 1. Research ------------------------------------------------------

    def research(self, company: str, deal_currency: str) -> Company:
        messages = [{
            "role": "user",
            "content": f"Research this listed company: {json.dumps(company)}\nDeal currency: {deal_currency}",
        }]
        tools = [
            {"type": "web_search_20250305", "name": "web_search", "max_uses": MAX_SEARCHES},
            SUBMIT_TOOL,
        ]
        seen: set[str] = set()
        for _ in range(MAX_RESEARCH_REQUESTS):
            response = self._ask(
                system=context("rules", "research"), messages=messages, tools=tools, max_tokens=12000,
            )
            seen |= _urls_seen(response.content)
            messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "pause_turn":
                continue  # long search: send the turn back so it can carry on
            submitted = [b for b in response.content if b.type == "tool_use" and b.name == "submit_company"]
            if not submitted:
                messages.append({"role": "user", "content": "Call submit_company now with what you found."})
                continue
            try:
                return parse_company(submitted[0].input, deal_currency, seen)
            except (KeyError, TypeError, AttributeError) as error:
                messages.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                     "content": f"Invalid submission ({error!r}). Fill every field and submit again."}
                    for b in submitted
                ]})
        raise CopilotError(f"Research on {company} did not finish. Please try again.")

    # --- 2. Brief ---------------------------------------------------------

    def write_brief(self, facts: dict) -> str:
        system = context("rules", "playbook", "brief_template")
        messages = [{"role": "user", "content": "Write the brief from this fact sheet:\n" + _as_data(facts)}]
        brief = self._text(self._ask(system=system, messages=messages))
        problems = unsupported_numbers(brief, facts)
        if problems:  # one chance to correct; the app shows whatever is still left
            messages += [
                {"role": "assistant", "content": brief},
                {"role": "user", "content": "These passages use numbers that are not in the fact sheet: "
                    + json.dumps(problems, ensure_ascii=False)
                    + "\nRewrite the full brief without them. Reply with the brief only."},
            ]
            brief = self._text(self._ask(system=system, messages=messages))
        return brief

    # --- 3. Manager -------------------------------------------------------

    def _manager_system(self, facts: dict, brief: str) -> str:
        return (context("rules", "playbook", "manager")
                + "\n\n# Fact sheet\n" + _as_data(facts)
                + "\n\n# Brief the candidate has read\n<brief>\n" + brief + "\n</brief>")

    def manager_question(self, facts: dict, brief: str, chat: list[dict]) -> str:
        """`chat` holds past turns: {"role": "manager" | "candidate", "text": ...}."""
        number = sum(turn["role"] == "manager" for turn in chat) + 1
        messages = _chat_messages(chat)
        messages[-1]["content"] += f"\n\n[App note: now ask question {number} of {QUESTIONS}.]"
        return self._text(self._ask(
            system=self._manager_system(facts, brief), messages=messages, max_tokens=4000))

    def score(self, facts: dict, brief: str, chat: list[dict]) -> dict:
        messages = _chat_messages(chat)
        messages[-1]["content"] += "\n\n[App note: the discussion is over. Fill in the scorecard.]"
        response = self._ask(
            system=self._manager_system(facts, brief), messages=messages, max_tokens=6000,
            output_config={"format": {"type": "json_schema", "schema": SCORE_SCHEMA}},
        )
        try:
            card = json.loads(self._text(response))
            for criterion in CRITERIA:
                card[criterion]["score"] = min(10, max(0, int(card[criterion]["score"])))
            return card
        except (ValueError, KeyError, TypeError) as error:
            raise CopilotError("The scorecard could not be read. Please try again.") from error


def _as_data(facts: dict) -> str:
    return "<fact_sheet>\n" + json.dumps(facts, ensure_ascii=False, indent=1) + "\n</fact_sheet>"


def _chat_messages(chat: list[dict]) -> list[dict]:
    messages = [{"role": "user", "content": "The candidate is ready. Start the discussion."}]
    for turn in chat:
        role = "assistant" if turn["role"] == "manager" else "user"
        messages.append({"role": role, "content": turn["text"]})
    return messages
