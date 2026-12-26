"""Every calculation in the app. No AI is used in this file."""
from __future__ import annotations

from dataclasses import dataclass, replace

from .models import MUST_BE_POSITIVE, METRICS, Company, DealTerms


class MissingData(ValueError):
    """Raised when the deal cannot be calculated from the figures available."""


def ratio(top: float | None, bottom: float | None) -> float | None:
    """Divide, returning None when the result would be missing or not meaningful."""
    if top is None or bottom is None or bottom <= 0:
        return None
    return top / bottom


# --- Valuation ------------------------------------------------------------

def valuation(company: Company) -> dict[str, float | None]:
    """Trading multiples in the deal currency."""
    get = company.in_deal_currency
    price, shares = get("price"), get("shares")
    market_cap = price * shares if price is not None and shares is not None else None
    ev = None
    # Enterprise value is not a useful measure for banks and insurers.
    if market_cap is not None and get("net_debt") is not None and not company.is_financial:
        ev = market_cap + get("net_debt")
    return {
        "market_cap": market_cap,
        "ev": ev,
        "ev_revenue": ratio(ev, get("revenue")),
        "ev_ebitda": ratio(ev, get("ebitda")),
        "ev_ebit": ratio(ev, get("ebit")),
        "pe": ratio(market_cap, get("net_income")),
        "ebitda_margin": ratio(get("ebitda"), get("revenue")),
        "ebit_margin": ratio(get("ebit"), get("revenue")),
        "net_margin": ratio(get("net_income"), get("revenue")),
        "leverage": None if company.is_financial else ratio(get("net_debt"), get("ebitda")),
    }


# --- Deal -----------------------------------------------------------------

@dataclass
class DealResult:
    offer_price: float
    equity_value: float
    enterprise_value: float | None
    offer_ev_ebitda: float | None
    offer_ev_ebit: float | None
    offer_pe: float | None
    exchange_ratio: float
    new_shares: float
    new_debt: float
    buyer_ownership: float
    target_ownership: float
    buyer_eps: float
    combined_eps: float
    combined_net_income: float
    accretion: float | None           # None when the buyer is loss-making
    breakeven_synergies: float        # before tax; negative = cushion
    combined_leverage: float | None


def run_deal(buyer: Company, target: Company, terms: DealTerms) -> DealResult:
    """Accretion/dilution in a fully phased year, using the latest annual figures."""
    needed = ("price", "shares", "net_income")
    missing = [
        f"{company.name}: {METRICS[key]}"
        for company in (buyer, target)
        for key in needed
        if company.in_deal_currency(key) is None
    ]
    if missing:
        raise MissingData("Missing figure or exchange rate for " + "; ".join(missing))
    for company in (buyer, target):
        for key in ("price", "shares"):
            if company.in_deal_currency(key) <= 0:
                raise MissingData(f"{company.name}: {METRICS[key]} must be above zero")

    b, t = buyer.in_deal_currency, target.in_deal_currency

    # 1. Price paid
    offer_price = t("price") * (1 + terms.premium)
    equity_value = offer_price * t("shares")
    enterprise_value = None
    if t("net_debt") is not None and not target.is_financial:
        enterprise_value = equity_value + t("net_debt")

    # 2. Funding: new shares for one part, new debt for the rest
    new_shares = equity_value * terms.stock_share / b("price")
    new_debt = equity_value * (1 - terms.stock_share)
    total_shares = b("shares") + new_shares

    # 3. Combined earnings
    after_tax = 1 - terms.tax_rate
    interest = new_debt * terms.cost_of_debt
    before_synergies = b("net_income") + t("net_income") - interest * after_tax
    combined_net_income = before_synergies + terms.synergies * after_tax

    # 4. EPS before and after
    buyer_eps = b("net_income") / b("shares")
    combined_eps = combined_net_income / total_shares
    accretion = combined_eps / buyer_eps - 1 if buyer_eps > 0 else None
    breakeven = (buyer_eps * total_shares - before_synergies) / after_tax

    combined_leverage = None
    parts = [b("net_debt"), t("net_debt"), b("ebitda"), t("ebitda")]
    if None not in parts and not (buyer.is_financial or target.is_financial):
        combined_leverage = ratio(parts[0] + parts[1] + new_debt, parts[2] + parts[3])

    return DealResult(
        offer_price=offer_price,
        equity_value=equity_value,
        enterprise_value=enterprise_value,
        offer_ev_ebitda=ratio(enterprise_value, t("ebitda")),
        offer_ev_ebit=ratio(enterprise_value, t("ebit")),
        offer_pe=ratio(equity_value, t("net_income")),
        exchange_ratio=offer_price * terms.stock_share / b("price"),
        new_shares=new_shares,
        new_debt=new_debt,
        buyer_ownership=b("shares") / total_shares,
        target_ownership=new_shares / total_shares,
        buyer_eps=buyer_eps,
        combined_eps=combined_eps,
        combined_net_income=combined_net_income,
        accretion=accretion,
        breakeven_synergies=breakeven,
        combined_leverage=combined_leverage,
    )


def sensitivity(buyer: Company, target: Company, terms: DealTerms):
    """EPS impact for different premiums (rows) and yearly synergies (columns)."""
    premiums = [max(terms.premium + step, -0.5) for step in (-0.10, -0.05, 0, 0.05, 0.10)]
    top = terms.synergies
    if top <= 0:  # no synergies entered: show up to 2% of the target's revenue
        top = max(0.02 * (target.in_deal_currency("revenue") or 0), 1)
    synergies = [top * part for part in (0, 0.25, 0.5, 0.75, 1)] if top > 0 else [0.0]
    grid = [
        [run_deal(buyer, target, replace(terms, premium=p, synergies=s)).accretion
         for s in synergies]
        for p in premiums
    ]
    return premiums, synergies, grid


# --- Checks on the inputs -------------------------------------------------

def data_warnings(company: Company) -> list[str]:
    """Flag figures that look wrong. Unit and currency mistakes are the usual cause."""
    out, name, get = [], company.name, company.get
    for key in MUST_BE_POSITIVE:
        if get(key) is not None and get(key) <= 0:
            out.append(f"{name}: {METRICS[key]} should be above zero.")
    for key in ("fx_financials", "fx_price"):
        if get(key) is None:
            out.append(f"{name}: enter the missing exchange rate ({METRICS[key]}).")
    revenue, ebitda, ebit = get("revenue"), get("ebitda"), get("ebit")
    if ebitda is not None and ebit is not None and ebitda < ebit:
        out.append(f"{name}: EBITDA is below EBIT, so one of them is probably wrong.")
    if revenue and ebitda is not None and ebitda > revenue:
        out.append(f"{name}: EBITDA is above revenue. Check the units.")
    if revenue and get("net_income") is not None and abs(get("net_income")) > revenue:
        out.append(f"{name}: net income is larger than revenue. Check the units.")
    multiple = ratio(valuation(company)["market_cap"], company.in_deal_currency("revenue"))
    if multiple is not None and not 0.02 <= multiple <= 60:
        out.append(
            f"{name}: market cap is {multiple:,.2f}x revenue. Check that shares and "
            "revenue are in millions and the price is not in pence or cents."
        )
    periods = {
        company.figures[k].period
        for k in ("revenue", "ebitda", "ebit", "net_income")
        if k in company.figures and company.figures[k].period
    }
    if len(periods) > 1:
        out.append(f"{name}: figures come from different periods ({', '.join(sorted(periods))}).")
    return out
