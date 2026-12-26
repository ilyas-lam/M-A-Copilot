"""The real Anthropic SDK is used, with a fake server behind it. No key or credit needed."""
import copy
import json

import anthropic
import httpx2 as httpx  # the HTTP library the SDK uses
import pytest

from copilot.ai import CRITERIA, Copilot, CopilotError
from copilot.budget import BudgetReached, DailyBudget
from copilot.models import METRICS

URL = "https://example.com/annual-report"


def submission(**changes):
    figure = {"value": 10, "period": "FY2025", "source_url": URL, "note": ""}
    data = {
        "found": True, "name": "Acme", "ticker": "ACM", "currency": "USD", "price_currency": "EUR",
        "is_financial": False, "summary": "Makes things.",
        "figures": {k: dict(figure) for k in METRICS},
        "developments": [{"text": "Real news", "source_url": URL}, {"text": "No source", "source_url": "https://other.com"}],
    }
    data.update(changes)
    return data


def text(value):
    return {"type": "text", "text": value}


def submit(data):
    return {"type": "tool_use", "id": "toolu_1", "name": "submit_company", "input": data}


SEARCH = [
    {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {"query": "Acme"}},
    {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1", "content": [
        {"type": "web_search_result", "url": URL + "/", "title": "Report", "encrypted_content": "x", "page_age": None}]},
]


@pytest.fixture
def make(tmp_path):
    """Build a Copilot whose API answers come from a list of (content, stop_reason)."""
    def build(*replies, status=200, limit=5.0):
        requests, queue = [], list(replies)

        def handler(request):
            requests.append(json.loads(request.content))
            if status != 200:
                return httpx.Response(status, json={"type": "error", "error": {"type": "x", "message": "bad"}})
            content, stop = queue.pop(0)
            return httpx.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-6",
                "content": content, "stop_reason": stop, "stop_sequence": None,
                "usage": {"input_tokens": 100_000, "output_tokens": 10_000,
                          "server_tool_use": {"web_search_requests": 2}},
            })

        client = anthropic.Anthropic(
            api_key="test", max_retries=0, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        bot = Copilot("test", DailyBudget(tmp_path / "budget.json", limit), client=client)
        bot.requests = requests
        return bot
    return build


def test_research_handles_a_paused_search_then_submission(make):
    data = submission()
    data["figures"]["ebit"]["source_url"] = "https://invented.com/page"
    data["figures"]["ebitda"]["value"] = None
    data["figures"]["price"]["source_url"] = "javascript:alert(1)"
    bot = make((SEARCH, "pause_turn"), ([submit(data)], "tool_use"))
    company = bot.research("Acme", "EUR")

    assert company.figures["revenue"].status == "source found in search"
    assert company.figures["ebit"].status == "source not confirmed"
    assert company.figures["ebitda"].status == "not found"
    assert company.figures["price"].source_url == ""
    assert company.get("fx_price") == 1 and company.get("fx_financials") == 10
    assert [d["text"] for d in company.developments] == ["Real news"]
    assert bot.requests[1]["messages"][-1]["role"] == "assistant"  # paused turn sent back
    assert bot.requests[0]["tools"][0]["max_uses"] == 6


def test_research_repairs_a_bad_submission(make):
    broken = submission()
    del broken["currency"]
    bot = make(([submit(broken)], "tool_use"), ([submit(submission())], "tool_use"))
    assert bot.research("Acme", "EUR").name == "Acme"
    assert bot.requests[1]["messages"][-1]["content"][0]["is_error"] is True


def test_research_reminds_the_model_to_submit(make):
    bot = make(([text("Here is what I found")], "end_turn"), ([submit(submission())], "tool_use"))
    assert bot.research("Acme", "EUR").name == "Acme"


def test_private_company_is_rejected(make):
    with pytest.raises(CopilotError, match="listed company"):
        make(([submit(submission(found=False))], "tool_use")).research("My bakery", "EUR")


def test_pence_prices_become_pounds(make):
    company = make(([submit(submission(price_currency="GBp"))], "tool_use")).research("Acme", "GBP")
    assert company.price_currency == "GBP" and company.get("price") == pytest.approx(0.10)


def test_brief_is_rewritten_once_when_a_number_is_invented(make):
    facts = {"deal": {"P/E": "5.5x"}}
    bot = make(([text("P/E is 9.9x")], "end_turn"), ([text("P/E is 5.5x")], "end_turn"))
    assert bot.write_brief(facts) == "P/E is 5.5x"
    assert "9.9x" in bot.requests[1]["messages"][-1]["content"]


def test_manager_counts_questions_and_keeps_chat_unchanged(make):
    chat = [{"role": "manager", "text": "Why?"}, {"role": "candidate", "text": "Because."}]
    before = copy.deepcopy(chat)
    bot = make(([text("Next question")], "end_turn"))
    assert bot.manager_question({}, "brief", chat) == "Next question"
    assert "question 2 of 5" in bot.requests[0]["messages"][-1]["content"]
    assert [m["role"] for m in bot.requests[0]["messages"]] == ["user", "assistant", "user"]
    assert chat == before


def test_scores_are_kept_between_0_and_10(make):
    card = {c: {"score": 14, "comment": "ok"} for c in CRITERIA} | {"best_answer": "a", "improve": "b"}
    chat = [{"role": "manager", "text": "Why?"}, {"role": "candidate", "text": "Because."}]
    result = make(([text(json.dumps(card))], "end_turn")).score({}, "brief", chat)
    assert result["valuation"]["score"] == 10


def test_api_errors_become_readable(make):
    with pytest.raises(CopilotError, match="API key was rejected"):
        make(status=401).write_brief({})


def test_cut_off_answer_is_not_shown(make):
    with pytest.raises(CopilotError, match="cut off"):
        make(([text("Half a br")], "max_tokens")).write_brief({})


def test_daily_budget_stops_new_requests(make):
    # One reply: 0.1M x $2 + 0.01M x $10 + 2 searches x $0.01 = $0.32
    bot = make(([text("ok")], "end_turn"), limit=0.30)
    bot.write_brief({})
    assert bot.budget.spent() == pytest.approx(0.32)
    with pytest.raises(BudgetReached):
        bot.write_brief({})
    assert len(bot.requests) == 1
