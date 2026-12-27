# M&A Copilot

I built this to practise the part of M&A I find most interesting: deciding whether a deal makes sense, then defending that view.

Pick two listed companies. The app researches them, works out what the deal does to earnings per share, drafts a one-page brief, and then an AI "M&A manager" questions you on it and scores your answers.

**The AI researches and writes. Python does every calculation.**

https://github.com/user-attachments/assets/76b51c1c-51d2-45f7-9e51-8d4970b044c9

## In the demo: what if LVMH bought Moncler?

This deal is hypothetical, but the company figures come from live web research. In the video, I test an offer of EUR 49.81 per share, or EUR 13.5bn, paid 65% in new LVMH shares:

| | LVMH's EPS |
|---|---|
| With EUR 500m of yearly synergies | **+2.3%** |
| Without synergies | **-1.3%** |
| Synergies needed to break even | **EUR 181m a year** |

So on these terms, the deal only adds to earnings if the synergies are real. The EUR 500m is my test input, not a forecast, and it is exactly the kind of number the manager attacks. In the video, I skip its questions on purpose, so it gives me 0 out of 10 in every category. It doesn't hand out points for nothing.

## How it works

1. **Research:** Claude searches the web for each company's figures and gives a source for each one it finds.
2. **Check:** the figures land in an editable table. The app flags missing data, mixed periods, likely unit mistakes and links that never appeared in the search results.
3. **Calculate:** Python works out the multiples, offer value, ownership split, EPS impact and break-even synergies.
4. **Brief:** Claude writes one page from those results. The app then lists any number that is not in its own data.
5. **Discuss:** the manager asks five questions and scores valuation, rationale and risks out of 10.

## Design choices

- **No AI in the maths.** Language models can get arithmetic wrong with confidence, so every formula is plain Python in [`copilot/finance.py`](copilot/finance.py), with tests.
- **A person checks the inputs.** Web search can return the wrong year or currency, so nothing is hidden between the search and the result.
- **The method is written down.** The M&A playbook, brief format and scoring grid are short text files in [`context/`](context), easy to read and change.
- **The manager is told to disagree.** A chatbot that agrees with everything is no use for practice.

## The core formula

```
Combined net income = buyer + target + synergies x (1 - tax) - new debt x interest x (1 - tax)
Combined EPS = combined net income / (buyer shares + new shares issued)
EPS impact = combined EPS / buyer EPS - 1
```

As a check, the tests compare the model with the published terms of a real deal, FCA and Renault in 2019: 5.328 new shares per Renault share and a 50/50 ownership split.

## Run it

You need **Python 3.10 or later**. Check your version first:

```bash
python3 --version
```

Then:

```bash
git clone https://github.com/ilyas-lam/M-A-Copilot.git
cd M-A-Copilot
python3 -m venv .venv
source .venv/bin/activate # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

The app opens at `http://localhost:8501` with a saved example: Fiat Chrysler's 2019 proposal to merge with Renault. It works without an API key, so you can change the terms and read a brief straight away.

To research other companies, create your own settings file:

```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
```

Open `.streamlit/secrets.toml`, add a [Claude API key](https://platform.claude.com) and restart the app. The file is ignored by Git, so your key stays on your computer.

`ACCESS_CODE` can stay empty when you run the app locally. It is for a hosted version, where it stops strangers from spending the owner's API credit.

To run the tests, which use a simulated API and cost nothing:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

### Common problems

| Message | Fix |
|---|---|
| `No matching distribution found for anthropic` | Your Python is too old, which is common with the version Apple provides on macOS. Install a newer one from [python.org](https://www.python.org/downloads/), open a new terminal, delete the `.venv` folder and start again from `python3 -m venv .venv`. |
| `command not found: python`, `pip` or `streamlit` | The virtual environment is not active. Run `source .venv/bin/activate` from the project folder. |
| `python3` is not recognised on Windows | Use `py` instead of `python3`. |

## Known limits

- Research can be wrong. A confirmed link means the page appeared in the search, not that the figure was read correctly.
- The number check confirms that a number exists in the app's data, not that it is used in the right place.
- The model covers one fully phased year. It leaves out deal fees, integration costs, purchase price amortisation and financing with existing cash.
- Enterprise value is only a rough guide for carmakers and other groups with a financing arm. It is switched off for banks and insurers.
- The saved example leaves out FCA's EUR 2.5bn special dividend, so its 22.2% premium overstates the real one.

## Project structure

```
app.py Streamlit interface
copilot/ Calculations, AI steps, number check and spending limit
context/ M&A playbook, brief format and manager's instructions
data/ Saved example, with sources
docs/ Screenshot
tests/ Tests
```

## About

This is an educational project, not investment advice. It is not affiliated with any company mentioned.

[MIT License](LICENSE)
