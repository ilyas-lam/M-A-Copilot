from pathlib import Path

from copilot.facts import fact_sheet, fingerprint, money, unsupported_numbers
from copilot.models import load_example

DATA = Path(__file__).parent.parent / "data"
BUYER, TARGET, TERMS, CONTEXT = load_example(DATA / "example_deal.json")
FACTS = fact_sheet(BUYER, TARGET, TERMS, CONTEXT)


def test_money_format():
    assert money(18057, "EUR") == "EUR 18.1bn"
    assert money(-464, "EUR") == "-EUR 464m"
    assert money(None, "EUR") == "n.m."


def test_saved_texts_only_use_supported_numbers():
    for name in ("example_brief.md", "example_questions.md"):
        assert unsupported_numbers((DATA / name).read_text(encoding="utf-8"), FACTS) == []


def test_invented_numbers_are_caught():
    assert unsupported_numbers("EPS rises by 46.7% to EUR 3.40.", FACTS) == []
    assert len(unsupported_numbers("Renault trades at 9.9x and EUR 7bn of savings.", FACTS)) == 2


def test_years_and_small_counts_are_ignored():
    assert unsupported_numbers("1. In 2027 there are 3 reasons.", FACTS) == []


def test_fingerprint_changes_with_the_facts():
    from dataclasses import replace
    other = fact_sheet(BUYER, TARGET, replace(TERMS, premium=0.3), CONTEXT)
    assert fingerprint(FACTS) == fingerprint(FACTS) != fingerprint(other)
