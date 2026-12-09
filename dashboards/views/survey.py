"""
"Have your say": five questions on what people would pay for, before any
subscription is built.

Anonymous by default. An email address is kept only when the person gives one
and ticks the consent box, and a school learner is never asked for one: POPIA
(the Protection of Personal Information Act) needs a parent's or guardian's
consent for a child's personal information. No IP address is stored: the limit
on answers per visitor keeps only a salted hash, in memory.

The counts are a guide, not a vote: one person can still answer from two networks.
"""
import hashlib
import logging
import time
import unicodedata
from collections import defaultdict, deque

import streamlit as st

import db
from dashboards.ui.components import notice, page_header
from data_engineering.limits import Window

log = logging.getLogger(__name__)
# Shared by every visitor; enough for a busy workshop, too few for a script flooding the table
ANSWERS = Window(30, 60)
IDEA_MAX = 500
# One device or network answering again and again would skew the counts this survey
# exists to settle. Held in memory only, keyed by a salted hash, so no address is stored.
PER_VISITOR, PER_VISITOR_SECONDS = 3, 3600
_SALT = hashlib.sha256(str(time.time_ns()).encode()).hexdigest()
_seen = defaultdict(deque)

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


def _plain(text):
    """Text as typed, without control characters (which could rewrite the operator's
    terminal when the report is printed); line breaks are kept."""
    return "".join(c for c in text if c == "\n" or unicodedata.category(c)[0] != "C")


def visitor_allowed(client_ip, now=None):
    """At most PER_VISITOR answers from one address an hour. The address is hashed
    with a salt made at start-up and never written anywhere."""
    if not client_ip:
        return True
    now = time.time() if now is None else now
    if len(_seen) > 10000:
        # Forget networks with no answer in the last hour, so the memory stays small
        for k in [k for k, t in _seen.items() if not t or now - t[-1] > PER_VISITOR_SECONDS]:
            del _seen[k]
    key = hashlib.sha256((_SALT + client_ip).encode()).hexdigest()
    times = _seen[key]
    while times and now - times[0] > PER_VISITOR_SECONDS:
        times.popleft()
    if len(times) >= PER_VISITOR:
        return False
    times.append(now)
    return True


def _client_ip():
    # Fly sets Fly-Client-Ip and Caddy passes it on; the app itself only sees the proxy
    try:
        return (st.context.headers.get("Fly-Client-Ip") or "").strip()
    except Exception:
        return ""


def clean_answer(role, uses, features, idea, price, payments, email, consent):
    """The answer as it will be stored, or a message saying what to fix.
    Returns (answer_dict, None) or (None, message)."""
    if role not in ROLES:
        return None, "Choose who you are."
    if price not in PRICES:
        return None, "Choose what you would pay a month, even if it is nothing."
    email = _plain(email or "").strip().lower()
    # Never kept for a school learner, whatever the browser sends
    if role == SCHOOL_LEARNER or not consent:
        email = ""
    if email and ("@" not in email or len(email) > 254 or any(c.isspace() for c in email)):
        return None, "Check the email address, or leave it empty."
    return {
        "role": role,
        "uses": [u for u in uses if u in USES],
        "features": [f for f in features if f in FEATURES],
        "feature_idea": _plain(idea or "").strip()[:IDEA_MAX],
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
        if st.session_state.get("survey_email_dropped"):
            st.info("Your email address was not saved, because the box was not ticked.")
        return

    role = st.radio("1. Who are you?", ROLES, index=None)
    with st.form("survey", border=False):
        uses = st.multiselect("2. What would you use this platform for? Choose any.", USES,
                              placeholder="Choose any that fit")
        features = st.multiselect("3. Which of these would you pay for? Choose any.", FEATURES,
                                  placeholder="Choose any that fit")
        idea = st.text_area("A feature you would love and would pay for (optional)", max_chars=IDEA_MAX,
                            placeholder="Describe it in a sentence or two",
                            help="Please do not put your name or contact details here.")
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
    if not visitor_allowed(_client_ip()):
        st.error("Answers from your network have reached the limit for this hour. Thank you; please try "
                 "again later if this is your first answer.")
        return
    if not ANSWERS.take():
        st.error("Many people are answering right now. Wait a minute and press Send again; your answers are "
                 "still filled in.")
        return
    try:
        db.record_survey_response(**answer)
    except Exception as e:
        # The type only: the error text would carry the answer, email included, into the logs
        log.error("Could not save a survey answer: %s", type(e).__name__)
        st.error("Your answers could not be saved because of a fault on our side. Please try again in a few "
                 "minutes.")
        return
    st.session_state["survey_done"] = True
    st.session_state["survey_email_dropped"] = bool(email.strip()) and not consent and role != SCHOOL_LEARNER
    st.rerun()
