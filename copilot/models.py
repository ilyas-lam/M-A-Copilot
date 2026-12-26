"""Data structures shared by the whole app.

Units: money in millions, shares in millions, share price in currency units.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

# key -> label shown in the app
METRICS = {
    "revenue": "Revenue (m)",
    "ebitda": "EBITDA (m)",
    "ebit": "EBIT (m)",
    "net_income": "Net income (m)",
    "net_debt": "Net debt (m), minus = cash",
    "shares": "Shares (m)",
    "price": "Share price",
    "fx_financials": "FX: reporting to deal currency",
    "fx_price": "FX: share price to deal currency",
}
MUST_BE_POSITIVE = {"revenue", "shares", "price", "fx_financials", "fx_price"}

SOURCED = "source found in search"
UNVERIFIED = "source not confirmed"
EDITED = "edited by user"
MISSING = "not found"
SAVED = "saved example"
SAME_CURRENCY = "same currency"


def clean_number(value) -> float | None:
    """Return a finite float, or None for anything that is not a number."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


@dataclass
class Figure:
    value: float | None = None
    period: str = ""
    source_url: str = ""
    note: str = ""
    status: str = MISSING


@dataclass
class Company:
    name: str
    ticker: str = ""
    currency: str = "EUR"
    price_currency: str = "EUR"
    is_financial: bool = False
    summary: str = ""
    figures: dict[str, Figure] = field(default_factory=dict)
    developments: list[dict] = field(default_factory=list)  # {"text", "source_url"}

    def get(self, key: str) -> float | None:
        figure = self.figures.get(key)
        return figure.value if figure else None

    def in_deal_currency(self, key: str) -> float | None:
        """Convert a figure into the deal currency. Shares are never converted."""
        value = self.get(key)
        if value is None or key == "shares":
            return value
        fx = self.get("fx_price" if key == "price" else "fx_financials")
        return None if fx is None else value * fx

    def with_edits(self, edits: dict[str, float | None]) -> "Company":
        """Return a copy where every changed value is marked as edited."""
        figures = dict(self.figures)
        for key, raw in edits.items():
            old = figures.get(key, Figure())
            new = clean_number(raw)
            if new == old.value:
                continue
            figures[key] = Figure(new, status=EDITED if new is not None else MISSING)
        return replace(self, figures=figures)

    @classmethod
    def from_dict(cls, data: dict) -> "Company":
        data = dict(data)
        data["figures"] = {k: Figure(**v) for k, v in data.get("figures", {}).items()}
        return cls(**data)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DealTerms:
    currency: str = "EUR"
    premium: float = 0.30        # over the target's share price
    stock_share: float = 0.50    # part of the price paid in new shares
    synergies: float = 0.0       # yearly, before tax, in millions
    cost_of_debt: float = 0.05   # on new debt funding the cash part
    tax_rate: float = 0.25


def load_example(path: Path) -> tuple[Company, Company, DealTerms, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return (
        Company.from_dict(data["buyer"]),
        Company.from_dict(data["target"]),
        DealTerms(**data["terms"]),
        data["context"],
    )
