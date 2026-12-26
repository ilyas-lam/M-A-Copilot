# M&A Copilot

Choose two listed companies. The app researches them, calculates what the deal does to earnings per share, drafts a one-page brief, and then an AI "M&A manager" challenges you on it.

**The AI researches and writes. Python does every calculation.**

![Testing a deal](docs/deal.png)

## Try it

The saved example works without an API key. It rebuilds a real deal: Fiat Chrysler's 2019 proposal to merge with Renault, which was withdrawn less than two weeks later.

On the example's assumptions, FCA's EPS rises 46.7% with the full EUR 5bn of synergies, but falls 4.8% without them. Synergies drive almost the whole result.

## How it works

1. **Research.** Claude searches the web for each company's figures and submits them with a source link.
2. **Check.** You review the figures in an editable table. The app flags missing data, mixed periods, likely unit mistakes and source links that never appeared in the search results.
3. **Calculate.** Python works out the multiples, offer value, ownership split, EPS impact, break-even synergies and a sensitivity table.
4. **Brief.** Claude writes one page using only those results. The app then lists any number that is not in its own data.
5. **Discuss.** The manager asks five questions and scores your valuation, rationale and risks out of 10.

## Why not just ask a chatbot?

- The deal method is fixed and written down in [`context/`](context), so every brief has the same structure.
- The calculations are ordinary code with tests, not AI output.
- Figures keep their source, period and definition, and you can correct them.
- The manager is told to challenge you, not to agree.

## The main formula

```
Combined net income = buyer + target + synergies x (1 - tax) - new debt x interest x (1 - tax)
Combined EPS        = combined net income / (buyer shares + new shares issued)
EPS impact          = combined EPS / buyer EPS - 1
```

Positive is accretive, negative is dilutive. One test checks the model against the published FCA terms: 5.328 new shares per Renault share and a 50/50 ownership split.

## Run it on your computer

You need Python 3.10 or later.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

To research other companies, copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and add an API key from the [Claude Console](https://platform.claude.com). That file is ignored by Git. **Never commit it.**

## Put it online

1. Push this repository to GitHub.
2. On [Streamlit Community Cloud](https://share.streamlit.io), create an app from the repository with `app.py` as the main file.
3. Paste the contents of your `secrets.toml` into the app's secrets settings.
4. Set an `ACCESS_CODE`, so only people you give it to can use your API credit.

`DAILY_BUDGET_USD` pauses live features once estimated spending reaches that amount. It is a safety net, not a guarantee: a request already running can go slightly over, and the host may reset the counter when it restarts. Use prepaid API credit without auto-reload as the hard limit.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests use a fake API server, so they need no key and cost nothing.

## Limits

- Web research can be wrong. A confirmed link means the page appeared in the search, not that the figure on it was read correctly.
- The number check confirms that a number exists in the app's data, not that it is used in the right place.
- The model covers one fully phased year. It leaves out deal fees, integration costs, purchase price amortisation and financing with existing cash.
- Enterprise value is a rough measure for carmakers and other groups with a financing arm, and is switched off for banks and insurers.
- In the example, FCA's EUR 2.5bn special dividend is not modelled, so the 22.2% premium is higher than the economic premium in the proposal. Renault's share price before the offer and its EBITDA are derived, as noted in the app.

## Project structure

```
app.py                 Interface
copilot/models.py      Data structures
copilot/finance.py     All calculations and input checks
copilot/facts.py       Fact sheet and number check
copilot/ai.py          Research, brief, manager and scorecard
copilot/budget.py      Daily spending limit
context/               The M&A method, brief format and manager's instructions
data/                  Saved example, with sources
tests/                 Tests
```

Educational project. Not investment advice. Not affiliated with any company mentioned.

## License

[MIT](LICENSE)
