"""M&A Copilot - Streamlit interface. Run with: streamlit run app.py"""
from __future__ import annotations

import hmac
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import streamlit as st

from copilot.ai import CRITERIA, DEFAULT_MODEL, QUESTIONS, Copilot, CopilotError
from copilot.budget import BudgetReached, DailyBudget
from copilot.facts import NM, fact_sheet, fingerprint, money, per_share, percent, times, unsupported_numbers
from copilot.finance import MissingData, data_warnings, run_deal, sensitivity, valuation
from copilot.models import METRICS, UNVERIFIED, Company, DealTerms, load_example

ROOT = Path(__file__).parent
CURRENCIES = ["EUR", "USD", "GBP", "CHF", "JPY"]

st.set_page_config(page_title="M&A Copilot", page_icon="🤝", layout="wide")


# --- Settings and helpers -------------------------------------------------

def setting(name: str, default: str = "") -> str:
    """Read from Streamlit secrets first, then environment variables."""
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except FileNotFoundError:
        pass
    return os.environ.get(name, default)


def safe(text: str) -> str:
    """Stop Streamlit reading $ as maths, and stop AI text loading remote images."""
    return text.replace("$", "\\$").replace("![", "[")


@st.cache_resource
def get_budget() -> DailyBudget:
    return DailyBudget(ROOT / ".usage" / "budget.json", float(setting("DAILY_BUDGET_USD", "3")))


@st.cache_resource
def get_copilot(api_key: str, model: str) -> Copilot:
    return Copilot(api_key, get_budget(), model)


def start_deal(buyer: Company, target: Company, terms: DealTerms, context: dict, example: bool) -> None:
    s = st.session_state
    s.deal_id = s.get("deal_id", 0) + 1
    s.buyer, s.target, s.terms, s.context, s.example = buyer, target, terms, context, example
    s.brief = s.brief_id = s.card = None
    s.chat = []
    if example:
        s.brief = (ROOT / "data/example_brief.md").read_text(encoding="utf-8")
        s.brief_id = fingerprint(fact_sheet(buyer, target, terms, context))


def open_example() -> None:
    start_deal(*load_example(ROOT / "data/example_deal.json"), example=True)


def call_ai(label: str, function, *args):
    """Run an AI step with a spinner. Returns None and shows a message if it fails."""
    try:
        with st.spinner(label):
            return function(*args)
    except (CopilotError, BudgetReached) as error:
        st.error(safe(str(error)))
        return None


if "deal_id" not in st.session_state:
    open_example()
S = st.session_state


# --- Sidebar --------------------------------------------------------------

api_key = setting("ANTHROPIC_API_KEY")
access_code = setting("ACCESS_CODE")
live = False

with st.sidebar:
    st.header("Choose a deal")
    if st.button("Open the saved example", width="stretch"):
        open_example()
        st.rerun()

    if not api_key:
        st.info("**Demo mode.** The example is fully interactive. Add an API key to research other companies.")
    elif access_code:
        typed = st.text_input("Access code", type="password")
        live = hmac.compare_digest(typed.encode(), access_code.encode())
        if typed and not live:
            st.error("Wrong access code.")
    else:
        live = True
        st.warning("No ACCESS_CODE is set, so anyone with this link can use your API budget.")

    with st.form("research"):
        buyer_name = st.text_input("Buyer", max_chars=80, placeholder="e.g. L'Oréal", disabled=not live)
        target_name = st.text_input("Target", max_chars=80, placeholder="e.g. Puig", disabled=not live)
        deal_currency = st.selectbox("Deal currency", CURRENCIES, disabled=not live)
        research = st.form_submit_button("Research both companies", type="primary", width="stretch", disabled=not live)
    st.caption("Listed companies only. Research can take a few minutes.")

copilot = get_copilot(api_key, setting("CLAUDE_MODEL", DEFAULT_MODEL)) if live else None

if research and copilot:
    names = [buyer_name.strip(), target_name.strip()]
    if not all(names):
        st.sidebar.error("Enter both companies.")
    elif names[0].lower() == names[1].lower():
        st.sidebar.error("Choose two different companies.")
    else:
        def research_both():
            with ThreadPoolExecutor(max_workers=2) as pool:
                return list(pool.map(lambda n: copilot.research(n, deal_currency), names))

        found = call_ai("Searching for figures and sources...", research_both)
        if found:
            start_deal(*found, DealTerms(currency=deal_currency), {}, example=False)
            st.rerun()


# --- Header ---------------------------------------------------------------

st.title("M&A Copilot")
st.caption("Research two listed companies, test the deal, then defend it to an M&A manager. "
           "The AI researches and writes. Python does every calculation.")
st.subheader(f"{S.buyer.name} buys {S.target.name}")
if S.example:
    st.caption("Saved example: the real 2019 merger proposal, using public figures from that time.")

tab_figures, tab_deal, tab_brief, tab_manager = st.tabs(
    ["1. Check the figures", "2. Test the deal", "3. Read the brief", "4. Face the manager"])


# --- 1. Figures -----------------------------------------------------------

def table_of(companies: list[Company]) -> pd.DataFrame:
    return pd.DataFrame(
        {c.name + f" ({side})": pd.Series([c.get(k) for k in METRICS], dtype="float64")
         for c, side in zip(companies, ("buyer", "target"))}
    ).set_index(pd.Index(METRICS.values(), name="Figure"))


with tab_figures:
    st.write("Search results can hold the wrong year, unit or currency. Correct anything that looks wrong, "
             "and everything else updates.")
    st.caption("Exchange rates: how many units of the deal currency one unit of the company's currency buys.")
    left, right = st.columns(2)
    for column, company in ((left, S.buyer), (right, S.target)):
        column.caption(f"**{company.name}** {company.ticker} · reports in {company.currency}, "
                       f"share price in {company.price_currency}")
    edited = st.data_editor(
        table_of([S.buyer, S.target]), key=f"figures_{S.deal_id}", width="stretch",
        column_config={"_index": st.column_config.TextColumn(disabled=True, width="medium")},
    )
    buyer = S.buyer.with_edits(dict(zip(METRICS, edited.iloc[:, 0])))
    target = S.target.with_edits(dict(zip(METRICS, edited.iloc[:, 1])))

    for message in data_warnings(buyer) + data_warnings(target):
        st.warning(safe(message))
    unverified = [f"{c.name}: {METRICS[k]}" for c in (buyer, target)
                  for k, f in c.figures.items() if f.status == UNVERIFIED]
    if unverified:
        st.warning("The source link did not appear in the search results. Check these first: "
                   + safe("; ".join(unverified)))

    with st.expander("Sources and definitions", expanded=True):
        st.dataframe(
            pd.DataFrame([
                {"Company": c.name, "Figure": METRICS[k], "Period": f.period, "Status": f.status,
                 "Note": f.note, "Source": f.source_url or None}
                for c in (buyer, target) for k, f in c.figures.items() if not k.startswith("fx_") or f.source_url
            ]),
            hide_index=True, width="stretch",
            column_config={"Source": st.column_config.LinkColumn(display_text="Open source")},
        )
    for company in (buyer, target):
        for item in company.developments:
            st.markdown(f"- **{safe(company.name)}:** {safe(item['text'])} ([source]({item['source_url']}))")


# --- 2. Deal --------------------------------------------------------------

facts = None
with tab_deal:
    inputs, results = st.columns([1, 2], gap="large")
    with inputs:
        start, key = S.terms, S.deal_id
        cur = start.currency
        premium = st.slider("Premium over the share price (%)", 0.0, 100.0, start.premium * 100, 0.1, key=f"premium_{key}")
        stock = st.slider("Paid in new shares (%)", 0, 100, round(start.stock_share * 100), 5, key=f"stock_{key}",
                          help="The rest is paid in cash, funded with new debt.")
        synergies = st.number_input(f"Yearly synergies before tax ({cur} m)", 0, value=round(start.synergies),
                                    step=100, key=f"synergies_{key}")
        debt_cost = st.slider("Cost of new debt (%)", 0.0, 15.0, start.cost_of_debt * 100, 0.25, key=f"debt_{key}")
        tax = st.slider("Tax rate (%)", 0.0, 50.0, start.tax_rate * 100, 0.5, key=f"tax_{key}")
    terms = DealTerms(cur, round(premium / 100, 6), stock / 100, synergies, round(debt_cost / 100, 6), round(tax / 100, 6))

    with results:
        try:
            deal = run_deal(buyer, target, terms)
        except MissingData as error:
            st.error(f"{safe(str(error))}. Add it in step 1.")
        else:
            facts = fact_sheet(buyer, target, terms, S.context)
            if deal.accretion is None:
                st.info("The buyer is loss-making, so accretion or dilution is not meaningful.")
            elif deal.accretion >= 0:
                st.success(f"**Accretive.** The buyer's EPS changes by {percent(deal.accretion, signed=True)}.")
            else:
                st.error(f"**Dilutive.** The buyer's EPS changes by {percent(deal.accretion, signed=True)}.")
            row = st.columns(3)
            row[0].metric("Offer per share", per_share(deal.offer_price, cur))
            row[1].metric("Offer equity value", money(deal.equity_value, cur))
            row[2].metric("New shares per target share", f"{deal.exchange_ratio:.3f}")
            row = st.columns(3)
            row[0].metric("Buyer EPS before", per_share(deal.buyer_eps, cur))
            row[1].metric("Combined EPS after", per_share(deal.combined_eps, cur))
            row[2].metric("Break-even synergies", money(deal.breakeven_synergies, cur) if deal.accretion is not None else NM,
                          help="Yearly synergies before tax needed to keep EPS unchanged. Negative means none are needed.")
            row = st.columns(3)
            row[0].metric("Buyer shareholders own", percent(deal.buyer_ownership))
            row[1].metric("Target shareholders own", percent(deal.target_ownership))
            row[2].metric("Combined net debt/EBITDA", times(deal.combined_leverage))

    if facts:
        st.markdown("#### EPS impact by premium and yearly synergies")
        premiums, levels, grid = sensitivity(buyer, target, terms)
        shade = lambda v: "" if pd.isna(v) else (  # noqa: E731
            "background-color: rgba(34,139,84,.22)" if v >= 0 else "background-color: rgba(200,60,60,.22)")
        labels = [money(v, cur) for v in levels]
        if len(set(labels)) < len(labels):  # small amounts: show decimals so labels stay different
            labels = [f"{cur} {v:,.2f}m" for v in levels]
        frame = pd.DataFrame(grid, index=[f"{p:.1%} premium" for p in premiums],
                             columns=labels, dtype="float64")
        st.dataframe(frame.style.format(lambda v: percent(None if pd.isna(v) else v, signed=True)).map(shade), width="stretch")

        st.markdown("#### How the companies trade")
        vb, vt = valuation(buyer), valuation(target)
        rows = [
            ("Market cap", money(vb["market_cap"], cur), money(vt["market_cap"], cur), money(deal.equity_value, cur)),
            ("Enterprise value", money(vb["ev"], cur), money(vt["ev"], cur), money(deal.enterprise_value, cur)),
            ("EV/EBITDA", times(vb["ev_ebitda"]), times(vt["ev_ebitda"]), times(deal.offer_ev_ebitda)),
            ("EV/EBIT", times(vb["ev_ebit"]), times(vt["ev_ebit"]), times(deal.offer_ev_ebit)),
            ("P/E", times(vb["pe"]), times(vt["pe"]), times(deal.offer_pe)),
            ("EBIT margin", percent(vb["ebit_margin"]), percent(vt["ebit_margin"]), ""),
            ("Net margin", percent(vb["net_margin"]), percent(vt["net_margin"]), ""),
        ]
        st.dataframe(pd.DataFrame(rows, columns=["", f"{buyer.name} (buyer)", f"{target.name} (target)", "Target at offer price"]),
                     hide_index=True, width="stretch")
        st.caption(f"{NM} = not meaningful or not available. Leaves out deal fees, integration costs, "
                   "purchase price amortisation and lost interest on cash.")


# --- 3. Brief -------------------------------------------------------------

with tab_brief:
    if not facts:
        st.info("Complete the missing figures in step 1 first.")
    else:
        if live and st.button("Write a new brief" if S.brief else "Write the brief", type="primary"):
            written = call_ai("Writing the brief...", copilot.write_brief, facts)
            if written:
                S.brief, S.brief_id, S.chat, S.card = written, fingerprint(facts), [], None
        if S.brief:
            outdated = S.brief_id != fingerprint(facts)
            if outdated:
                st.warning("The figures or assumptions changed after this brief was written, so its numbers are out of date.")
            else:
                problems = unsupported_numbers(S.brief, facts)
                if problems:
                    st.warning("Number check: these passages use a number that is not in the calculations.")
                    st.code("\n".join(problems), language=None)
                else:
                    st.success("Number check passed: every number in this brief appears in the app's data.")
            with st.container(border=True):
                st.markdown(safe(S.brief))
            st.download_button("Download the brief", S.brief, "deal_brief.md", "text/markdown")
        elif not live:
            st.info("Writing a brief needs the API key and access code.")


# --- 4. Manager -----------------------------------------------------------

with tab_manager:
    ready = bool(facts and S.brief and S.brief_id == fingerprint(facts))
    if S.chat:
        for turn in S.chat:
            with st.chat_message("assistant" if turn["role"] == "manager" else "user"):
                st.markdown(safe(turn["text"]))

    answers = sum(turn["role"] == "candidate" for turn in S.chat)
    if S.card:
        st.markdown("#### Scorecard")
        for column, criterion in zip(st.columns(len(CRITERIA)), CRITERIA):
            column.metric(criterion.capitalize(), f"{S.card[criterion]['score']}/10")
            column.write(safe(S.card[criterion]["comment"]))
        st.markdown(f"**Best answer:** {safe(S.card['best_answer'])}")
        st.markdown(f"**Practise next:** {safe(S.card['improve'])}")
        if st.button("Start again"):
            S.chat, S.card = [], None
            st.rerun()
    elif not live:
        if S.example:
            st.write("Questions the manager could ask about the saved example. With an API key, the manager "
                     "replies to your answers and scores them.")
            st.markdown(safe((ROOT / "data/example_questions.md").read_text(encoding="utf-8")))
        else:
            st.info("The manager needs the API key and access code.")
    elif not ready:
        st.info("Write an up-to-date brief in step 3 first.")
    elif not S.chat:
        st.write(f"The manager asks {QUESTIONS} questions, then scores your valuation, rationale and risks.")
        if st.button("Start the discussion", type="primary"):
            question = call_ai("The manager is reading your brief...", copilot.manager_question, facts, S.brief, [])
            if question:
                S.chat = [{"role": "manager", "text": question}]
                st.rerun()
    else:
        waiting = S.chat[-1]["role"] == "candidate"  # the last AI call failed
        with st.form(f"answer_{S.deal_id}_{len(S.chat)}"):
            answer = "" if waiting else st.text_area(f"Your answer ({answers + 1} of {QUESTIONS})", max_chars=1500)
            sent = st.form_submit_button("Try again" if waiting else "Send", type="primary")
        if sent and (waiting or answer.strip()):
            if not waiting:
                S.chat = S.chat + [{"role": "candidate", "text": answer.strip()}]
                answers += 1
            if answers >= QUESTIONS:
                S.card = call_ai("Scoring your answers...", copilot.score, facts, S.brief, S.chat)
                done = S.card
            else:
                done = call_ai("The manager is thinking...", copilot.manager_question, facts, S.brief, S.chat)
                if done:
                    S.chat = S.chat + [{"role": "manager", "text": done}]
            if done:
                st.rerun()

st.divider()
st.caption("Educational project. AI research can be wrong, so check every figure against its source. Not investment advice.")
