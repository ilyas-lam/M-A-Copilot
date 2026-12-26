"""Stops the public demo from spending more than you allow in a day."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

# USD per million tokens: input, output, cache write, cache read.
# Check https://platform.claude.com/docs/en/about-claude/pricing before changing model.
PRICES = {
    "claude-sonnet-5-6": (2.0, 10.0, 2.5, 0.10),
    "claude-opus-5-6": (4.0, 20.0, 5.0, 0.20),
}
FALLBACK = (10.0, 50.0, 12.5, 1.0)  # unknown model: assume it is expensive
PRICE_PER_SEARCH = 0.01


class BudgetReached(RuntimeError):
    pass


def request_cost(model: str, usage) -> float:
    price_in, price_out, price_write, price_read = PRICES.get(model, FALLBACK)
    get = lambda name: getattr(usage, name, None) or 0  # noqa: E731
    tokens = (
        get("input_tokens") * price_in
        + get("output_tokens") * price_out
        + get("cache_creation_input_tokens") * price_write
        + get("cache_read_input_tokens") * price_read
    ) / 1_000_000
    server = getattr(usage, "server_tool_use", None)
    searches = (getattr(server, "web_search_requests", None) or 0) if server else 0
    return tokens + searches * PRICE_PER_SEARCH


class DailyBudget:
    """Estimated spend per UTC day, kept in a small file.

    Hosts such as Streamlit Community Cloud can clear the file on a restart, so
    prepaid credit without auto-reload in the Claude Console is the real ceiling.
    """

    def __init__(self, path: Path, limit_usd: float):
        self.path, self.limit = Path(path), limit_usd
        self._lock = threading.Lock()

    @staticmethod
    def _today() -> str:
        return datetime.now(timezone.utc).date().isoformat()

    def spent(self) -> float:
        try:
            data = json.loads(self.path.read_text())
            return float(data["usd"]) if data["day"] == self._today() else 0.0
        except (OSError, ValueError, KeyError, TypeError):
            return 0.0

    def check(self) -> None:
        if self.spent() >= self.limit:
            raise BudgetReached("The demo's daily AI budget is used up. The saved example still works.")

    def record(self, model: str, usage) -> None:
        with self._lock:
            total = self.spent() + request_cost(model, usage)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"day": self._today(), "usd": round(total, 6)}))
