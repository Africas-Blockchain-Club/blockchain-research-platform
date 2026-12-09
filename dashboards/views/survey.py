"""
"Have your say": five questions on what people would pay for, before any
subscription is built.

Anonymous by default. An email address is kept only when the person gives one
and ticks the consent box, and a school learner is never asked for one: POPIA
(the Protection of Personal Information Act) needs a parent's or guardian's
consent for a child's personal information. No IP address is stored.
"""
import logging

import streamlit as st

import db
from dashboards.ui.components import notice, page_header
from data_engineering.limits import Window

log = logging.getLogger(__name__)
# Shared by every visitor; enough for a busy workshop, too few for a script flooding the table
ANSWERS = Window(30, 60)
IDEA_MAX = 500

SCHOOL_LEARNER = "School learner"
ROLES = (SCHOOL_LEARNER, "University or college student", "Working", "Teacher or lecturer", "Something else")
USES = (
    "Learning how blockchains work",
    "Researching a blockchain before I use or build on it",
    "Teaching others",
    "Building on a blockchain",
    "Curiosity",
)
FEATURES = (
    "An AI (artificial intelligence) write-up on any blockchain I choose",
    "More blockchains with hand-checked profiles",
    "An email when a network's live figures change sharply",
    "Short lessons and quizzes on blockchain basics",
    "Practice wallet exercises on test networks, with tokens that have no value",
)
PRICES = ("Nothing: I would use only the free parts", "R20 a month", "R50 a month", "R100 a month",
          "More than R100 a month")
PAYMENTS = (
    "Bank card",
    "Instant EFT (Electronic Funds Transfer) from my banking app",
    "Airtime or mobile money",
    "USDC or USDT (stablecoins, tokens built to stay worth one US Dollar) from an exchange or wallet",
    "A crypto debit card",
)


def clean_answer(role, uses, features, idea, price, payments, email, consent):
    """The answer as it will be stored, or a message saying what to fix.
    Returns (answer_dict, None) or (None, message)."""
    if role not in ROLES:
        return None, "Choose who you are."
    if price not in PRICES:
        return None, "Choose what you would pay a month, even if it is nothing."
    email = (email or "").strip()
    # Never kept for a school learner, whatever the browser sends
    if role == SCHOOL_LEARNER or not consent:
        email = ""
    if email and ("@" not in email or len(email) > 254 or any(c.isspace() for c in email)):
        return None, "Check the email address, or leave it empty."
    return {
        "role": role,
        "uses": [u for u in uses if u in USES],
        "features": [f for f in features if f in FEATURES],
        "feature_idea": (idea or "").strip()[:IDEA_MAX],
        "price_band": price,
        "payment_methods": [p for p in payments if p in PAYMENTS],
        "email": email or None,
    }, None


def render():
    page_header(
        "Have your say",
        "What would you pay for?",
        "Five short questions. The answers decide what this platform builds next and what it costs. "
        "You do not need to give your name.",
    )
    if st.session_state.get("survey_done"):
        notice("Thank you", "Your answers are saved. They go straight into deciding what is built next.")
        return

    role = st.radio("1. Who are you?", ROLES, index=None)
    with st.form("survey", border=False):
        uses = st.multiselect("2. What would you use this platform for? Choose any.", USES,
                              placeholder="Choose any that fit")
        features = st.multiselect("3. Which of these would you pay for? Choose any.", FEATURES,
                                  placeholder="Choose any that fit")
        idea = st.text_area("A feature you would love and would pay for (optional)", max_chars=IDEA_MAX,
                            placeholder="Describe it in a sentence or two")
        price = st.radio("4. What would you pay a month?", PRICES, index=None)
        payments = st.multiselect("5. How would you pay? Choose any.", PAYMENTS, placeholder="Choose any that fit")
        email, consent = "", False
        if role == SCHOOL_LEARNER:
            st.caption("We do not ask school learners for an email address.")
        elif role:
            email = st.text_input("Your email address (optional)", placeholder="you@example.com",
                                  help="Only if you want one email when paid features open. Leave it empty to "
                                       "stay anonymous.")
            consent = st.checkbox("Yes, email me once when paid features open. Use my address for nothing else.")
        sent = st.form_submit_button("Send my answers", type="primary", use_container_width=True)

    if not sent:
        return
    answer, problem = clean_answer(role, uses, features, idea, price, payments, email, consent)
    if problem:
        st.error(problem)
        return
    if email and not consent:
        st.info("Your email address was not saved, because the box was not ticked.")
    if not ANSWERS.take():
        st.error("Many people are answering right now. Wait a minute and press Send again; your answers are "
                 "still filled in.")
        return
    try:
        db.record_survey_response(**answer)
    except Exception:
        log.exception("Could not save a survey answer")
        st.error("Your answers could not be saved because of a fault on our side. Please try again in a few "
                 "minutes.")
        return
    st.session_state["survey_done"] = True
    st.rerun()
