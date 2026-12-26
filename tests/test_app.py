"""Runs the whole interface without a browser."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import copilot.ai as ai

APP = str(Path(__file__).parent.parent / "app.py")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ACCESS_CODE", "CLAUDE_MODEL"):
        monkeypatch.delenv(name, raising=False)


def run():
    app = AppTest.from_file(APP, default_timeout=60).run()
    assert not app.exception
    return app


def button(app, label):
    return next(b for b in app.button if b.label == label)


def test_demo_works_without_a_key():
    app = run()
    assert "+46.7%" in app.success[0].value
    assert any("Number check passed" in s.value for s in app.success)
    assert button(app, "Research both companies").disabled


def test_changing_an_assumption_marks_the_brief_as_outdated():
    app = run()
    app.number_input[0].set_value(0).run()
    assert not app.exception
    assert "-4.8%" in app.error[0].value
    assert any("out of date" in w.value for w in app.warning)


@pytest.mark.parametrize("synergies", [0, 1, 2, 3, 50, 300])
def test_small_synergies_do_not_break_the_table(synergies):
    app = run()
    app.number_input[0].set_value(synergies).run()
    assert not app.exception


def test_access_code_protects_live_features(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("ACCESS_CODE", "sésame")
    app = run()
    assert button(app, "Research both companies").disabled
    app.text_input[0].set_value("wrong").run()
    assert button(app, "Research both companies").disabled
    app.text_input[0].set_value("sésame").run()
    assert not app.exception
    assert not button(app, "Research both companies").disabled


def test_full_discussion_and_recovery_after_an_error(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    calls = {"n": 0}

    def question(self, facts, brief, chat):
        calls["n"] += 1
        if calls["n"] == 2:
            raise ai.CopilotError("temporary problem")
        return f"Question {calls['n']}"

    card = {c: {"score": 7, "comment": "Good"} for c in ai.CRITERIA} | {"best_answer": "Price", "improve": "Risks"}
    monkeypatch.setattr(ai.Copilot, "manager_question", question)
    monkeypatch.setattr(ai.Copilot, "score", lambda self, facts, brief, chat: card)

    app = run()
    button(app, "Start the discussion").click().run()
    app.text_area[0].set_value("Answer 1")
    button(app, "Send").click().run()
    assert any("temporary problem" in e.value for e in app.error)
    app.run()
    button(app, "Try again").click().run()  # the answer was not lost
    for n in range(2, 6):
        app.text_area[0].set_value(f"Answer {n}")
        button(app, "Send").click().run()
    assert not app.exception
    assert [m.value for m in app.metric if m.value.endswith("/10")] == ["7/10"] * 3


def test_new_research_replaces_the_example(monkeypatch):
    from copilot.models import Company, Figure
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def research(self, name, currency):
        values = dict(revenue=1000, ebitda=200, ebit=150, net_income=100, net_debt=0, shares=100, price=20,
                      fx_financials=1, fx_price=None if name == "Beta" else 1)
        return Company(name, figures={k: Figure(v) for k, v in values.items()})

    monkeypatch.setattr(ai.Copilot, "research", research)
    app = run()
    app.text_input[0].set_value("Alpha")
    app.text_input[1].set_value("Beta")
    button(app, "Research both companies").click().run()
    assert not app.exception
    assert app.subheader[0].value == "Alpha buys Beta"
    assert any("exchange rate" in e.value for e in app.error)  # blocked until filled in
