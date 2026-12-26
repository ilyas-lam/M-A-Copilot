"""Turns results into a fact sheet, and checks AI text against it.

The AI receives numbers already calculated and formatted. After it writes,
`unsupported_numbers` lists any number that is not in the material it was given.
"""
from __future__ import annotations

import hashlib
import json
import re

from .finance import run_deal, valuation
from .models import METRICS, Company, DealTerms

NM = "n.m."  # not meaningful or not available


def money(value: float | None, currency: str) -> str:
    if value is None:
        return NM
    sign, size = ("-" if value < 0 else ""), abs(value)
    if size >= 1000:
        return f"{sign}{currency} {size / 1000:,.1f}bn"
    return f"{sign}{currency} {size:,.0f}m"


def times(value: float | None) -> str:
    return NM if value is None else f"{value:.1f}x"


def percent(value: float | None, signed: bool = False) -> str:
    if value is None:
        return NM
    return f"{value:+.1%}" if signed else f"{value:.1%}"


def per_share(value: float | None, currency: str) -> str:
    return NM if value is None else f"{currency} {value:,.2f}"


def company_facts(company: Company, currency: str) -> dict:
    v = valuation(company)
    get = company.in_deal_currency
    return {
        "name": company.name,
        "business": company.summary,
        "revenue": money(get("revenue"), currency),
        "ebitda": money(get("ebitda"), currency),
        "ebit": money(get("ebit"), currency),
        "net income": money(get("net_income"), currency),
        "net debt (negative = net cash)": money(get("net_debt"), currency),
        "share price": per_share(get("price"), currency),
        "market cap": money(v["market_cap"], currency),
        "enterprise value": money(v["ev"], currency),
        "EV/Revenue": times(v["ev_revenue"]),
        "EV/EBITDA": times(v["ev_ebitda"]),
        "EV/EBIT": times(v["ev_ebit"]),
        "P/E": times(v["pe"]),
        "EBITDA margin": percent(v["ebitda_margin"]),
        "EBIT margin": percent(v["ebit_margin"]),
        "net margin": percent(v["net_margin"]),
        "net debt/EBITDA": times(v["leverage"]),
        "periods": {k: f.period for k, f in company.figures.items() if f.period},
        "figures not found": [METRICS[k] for k in METRICS if company.get(k) is None],
        "data notes": {k: f.note for k, f in company.figures.items() if f.note},
        "recent developments": [d["text"] for d in company.developments],
    }


def fact_sheet(buyer: Company, target: Company, terms: DealTerms, context: dict | None = None) -> dict:
    cur, d = terms.currency, run_deal(buyer, target, terms)
    no_synergies = run_deal(
        buyer, target, DealTerms(**{**terms.__dict__, "synergies": 0.0})
    )
    if d.accretion is None:
        verdict = "not meaningful: the buyer is loss-making"
    else:
        verdict = "accretive" if d.accretion >= 0 else "dilutive"
    return {
        "buyer": company_facts(buyer, cur),
        "target": company_facts(target, cur),
        "assumptions": {
            "premium": percent(terms.premium),
            "paid in shares": percent(terms.stock_share),
            "yearly synergies before tax": money(terms.synergies, cur),
            "cost of new debt": percent(terms.cost_of_debt),
            "tax rate": percent(terms.tax_rate),
        },
        "deal": {
            "offer price per target share": per_share(d.offer_price, cur),
            "offer equity value": money(d.equity_value, cur),
            "offer enterprise value": money(d.enterprise_value, cur),
            "offer EV/EBITDA": times(d.offer_ev_ebitda),
            "offer EV/EBIT": times(d.offer_ev_ebit),
            "offer P/E": times(d.offer_pe),
            "new buyer shares per target share": f"{d.exchange_ratio:.3f}",
            "new debt": money(d.new_debt, cur),
            "buyer shareholders own": percent(d.buyer_ownership),
            "target shareholders own": percent(d.target_ownership),
            "buyer EPS before": per_share(d.buyer_eps, cur),
            "combined EPS after": per_share(d.combined_eps, cur),
            "EPS impact": percent(d.accretion, signed=True),
            "EPS impact without synergies": percent(no_synergies.accretion, signed=True),
            "verdict": verdict,
            "break-even synergies before tax (negative = none needed)":
                money(d.breakeven_synergies, cur) if d.accretion is not None else NM,
            "combined net debt/EBITDA": times(d.combined_leverage),
        },
        "background": context or {},
    }


def fingerprint(facts: dict) -> str:
    """Changes whenever any fact changes, so the app can spot an outdated brief."""
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[:16]


# --- Number check ---------------------------------------------------------

_NUMBER = re.compile(r"(?<![\w.])\d+(?:,\d{3})*(?:\.\d+)?")


def _numbers(text: str) -> list[tuple[str, str]]:
    """Return (normalised number, short surrounding text) pairs."""
    text = re.sub(r"https?://\S+", " ", text)
    found = []
    for match in _NUMBER.finditer(text):
        raw = match.group().replace(",", "")
        before, after = text[max(0, match.start() - 4):match.start()], text[match.end():match.end() + 4]
        bare_integer = "." not in raw
        has_unit = bool(re.match(r"\s?(%|x\b|bn|m\b)", after)) or bool(re.search(r"[A-Z]{3}\s$|[€$£]\s?$", before))
        if bare_integer and not has_unit:
            if int(raw) <= 12 or 1900 <= int(raw) <= 2100:
                continue  # list numbers, small counts and years
        value = f"{float(raw):g}" if len(raw) < 7 else raw
        found.append((value, text[max(0, match.start() - 25):match.end() + 12].replace("\n", " ").strip()))
    return found


def unsupported_numbers(text: str, facts: dict) -> list[str]:
    """List passages of `text` holding a number that is not in the fact sheet."""
    allowed = {value for value, _ in _numbers_all(json.dumps(facts, ensure_ascii=False))}
    return [snippet for value, snippet in _numbers(text) if value not in allowed]


def _numbers_all(text: str) -> list[tuple[str, str]]:
    out = []
    for match in _NUMBER.finditer(text):
        raw = match.group().replace(",", "")
        out.append((f"{float(raw):g}" if len(raw) < 7 else raw, ""))
    return out
