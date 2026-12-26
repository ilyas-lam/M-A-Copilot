from dataclasses import replace
from pathlib import Path

import pytest

from copilot.finance import MissingData, data_warnings, run_deal, sensitivity, valuation
from copilot.models import Company, DealTerms, Figure, load_example

EXAMPLE = Path(__file__).parent.parent / "data/example_deal.json"


def company(name="A", **values):
    base = dict(revenue=1000, ebitda=200, ebit=150, net_income=100, net_debt=300,
                shares=100, price=20, fx_financials=1, fx_price=1)
    return Company(name, figures={k: Figure(v) for k, v in {**base, **values}.items()})


BUYER = company("Buyer")
TARGET = company("Target", revenue=500, ebitda=100, ebit=80, net_income=50, net_debt=100, shares=50, price=10)


def test_valuation_by_hand():
    v = valuation(BUYER)
    assert v["market_cap"] == 2000 and v["ev"] == 2300
    assert v["ev_ebitda"] == pytest.approx(11.5)
    assert v["pe"] == 20 and v["leverage"] == 1.5


def test_all_share_deal_by_hand():
    # Offer 10 x 1.2 = 12, equity 600, new shares 600 / 20 = 30, income 150
    d = run_deal(BUYER, TARGET, DealTerms(premium=0.2, stock_share=1))
    assert (d.equity_value, d.new_shares, d.new_debt) == (pytest.approx(600), pytest.approx(30), 0)
    assert d.combined_eps == pytest.approx(150 / 130)
    assert d.accretion == pytest.approx(150 / 130 - 1)


def test_cash_deal_by_hand():
    # Debt 600 at 5% = 30 interest, 22.5 after tax. Income 150 - 22.5 + 40 x 0.75 = 157.5
    d = run_deal(BUYER, TARGET, DealTerms(premium=0.2, stock_share=0, synergies=40))
    assert d.combined_eps == pytest.approx(1.575)
    assert d.combined_leverage == pytest.approx((300 + 100 + 600) / 300)
    assert d.buyer_ownership == 1


@pytest.mark.parametrize("stock_share", [0, 0.4, 1])
def test_breakeven_synergies_give_zero_accretion(stock_share):
    terms = DealTerms(premium=0.5, stock_share=stock_share)
    needed = run_deal(BUYER, TARGET, terms).breakeven_synergies
    assert run_deal(BUYER, TARGET, replace(terms, synergies=needed)).accretion == pytest.approx(0)


def test_currency_conversion_changes_nothing_when_everything_scales():
    # The same target, reported in a currency worth half as much
    half = company("Target", revenue=1000, ebitda=200, ebit=160, net_income=100, net_debt=200,
                   shares=50, price=20, fx_financials=0.5, fx_price=0.5)
    terms = DealTerms(premium=0.2)
    assert run_deal(BUYER, half, terms).combined_eps == pytest.approx(run_deal(BUYER, TARGET, terms).combined_eps)


def test_loss_making_buyer_is_not_meaningful():
    d = run_deal(company(net_income=-10), TARGET, DealTerms())
    assert d.accretion is None
    assert valuation(company(net_income=-10))["pe"] is None


def test_banks_have_no_enterprise_value():
    bank = replace(BUYER, is_financial=True)
    assert valuation(bank)["ev"] is None and valuation(bank)["pe"] == 20


@pytest.mark.parametrize("change", [{"net_income": None}, {"price": None}, {"fx_price": None}, {"shares": 0}])
def test_missing_or_impossible_figures_stop_the_calculation(change):
    with pytest.raises(MissingData, match="Target"):
        run_deal(BUYER, replace(TARGET, figures={**TARGET.figures, **{k: Figure(v) for k, v in change.items()}}), DealTerms())


def test_sensitivity_centre_and_direction():
    terms = DealTerms(premium=0.3, synergies=100)
    premiums, synergies, grid = sensitivity(BUYER, TARGET, terms)
    assert premiums[2] == 0.3 and synergies[-1] == 100
    assert grid[2][-1] == pytest.approx(run_deal(BUYER, TARGET, terms).accretion)
    assert grid[0][0] > grid[-1][0] and grid[0][-1] > grid[0][0]


def test_warnings_catch_unit_mistakes():
    assert not data_warnings(BUYER)
    assert any("pence" in w for w in data_warnings(company(price=20000)))
    assert any("below EBIT" in w for w in data_warnings(company(ebitda=100)))
    assert any("exchange rate" in w for w in data_warnings(company(fx_price=None)))


def test_edits_are_marked():
    edited = BUYER.with_edits({"price": 25, "shares": 100, "ebitda": float("nan")})
    assert edited.figures["price"].status == "edited by user"
    assert edited.figures["shares"] == BUYER.figures["shares"]
    assert edited.get("ebitda") is None and BUYER.get("price") == 20


def test_example_matches_the_published_terms():
    """FCA's 2019 proposal: 5.328 shares per Renault share and 50/50 ownership."""
    buyer, target, terms, _ = load_example(EXAMPLE)
    d = run_deal(buyer, target, terms)
    assert d.exchange_ratio == pytest.approx(5.328, abs=0.001)
    assert d.buyer_ownership == pytest.approx(0.5, abs=0.002)
    assert d.buyer_eps == pytest.approx(2.30, abs=0.03)  # FCA reported 2.30
