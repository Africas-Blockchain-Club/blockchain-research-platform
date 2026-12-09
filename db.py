"""
Payment and report persistence.

DATABASE_URL drives the backend: a real Postgres URL in production (Fly Postgres),
or left unset for a local SQLite file during development. Same schema, same
functions, either way - only the connection string changes.
"""
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import (
    TIMESTAMP,
    BigInteger,
    Column,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    create_engine,
    func,
    insert,
    select,
    update,
)

load_dotenv()

_ROOT = Path(__file__).resolve().parent
_DATA_DIR = Path(os.getenv("DATA_DIR") or _ROOT)
_DEFAULT_SQLITE_URL = f"sqlite:///{_DATA_DIR / 'local_dev.db'}"

metadata = MetaData()

_PK = BigInteger().with_variant(Integer, "sqlite")  # SQLite only autoincrements a plain INTEGER PK

payments = Table(
    "payments",
    metadata,
    Column("id", _PK, primary_key=True, autoincrement=True),
    Column("request_id", String, nullable=False),
    Column("token_symbol", String, nullable=False),
    Column("payer_address", String, nullable=False),
    Column("recipient_address", String, nullable=False),
    Column("chain_id", Integer, nullable=False),
    Column("asset_contract", String, nullable=False),
    Column("asset_symbol", String, nullable=False),
    Column("amount_atomic", Numeric(38, 0), nullable=False),
    Column("amount_decimal", Numeric(20, 6), nullable=False),
    Column("tx_hash", String, nullable=False, unique=True),
    Column("status", String, nullable=False, server_default="pending"),
    Column("confirmations", Integer, nullable=False, server_default="0"),
    Column("failure_reason", Text),
    Column("payer_email", String),
    # Which check confirmed this payment: "rpc", "etherscan_fallback", or "blockscout_fallback".
    # Lets a future drift in any verification path show up in the data.
    Column("verification_method", String),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    Column("verified_at", TIMESTAMP(timezone=True)),
)
Index("idx_payments_token_status", payments.c.token_symbol, payments.c.status)

reports = Table(
    "reports",
    metadata,
    Column("id", _PK, primary_key=True, autoincrement=True),
    Column("token_symbol", String, nullable=False),
    Column("payment_id", BigInteger, ForeignKey("payments.id"), nullable=True),
    Column("model", String, nullable=False),
    # Legacy columns from the scored format. Nothing writes them now: the
    # platform no longer rates tokens. Kept so existing databases still load.
    Column("score", Integer),
    Column("verdict", String),
    Column("screenshot_path", String),
    Column("markdown", Text, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
)
Index("idx_reports_token_created", reports.c.token_symbol, reports.c.created_at.desc())

# What people research, for the "What people are researching" list on the Reports
# page. Only the coin and the time: nothing that identifies who searched.
searches = Table(
    "searches",
    metadata,
    Column("id", _PK, primary_key=True, autoincrement=True),
    Column("token_symbol", String, nullable=False),
    Column("name", String),  # the coin's full name, as CoinGecko gives it
    Column("page", String, nullable=False),  # "research" or "attack-cost"
    Column("created_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
)
Index("idx_searches_created", searches.c.created_at)

# The "Have your say" survey. Anonymous unless the person gives an email address
# and ticks the consent box; school learners are never asked for one (POPIA treats
# a child's details as needing a parent's consent). No IP address is stored.
survey_responses = Table(
    "survey_responses",
    metadata,
    Column("id", _PK, primary_key=True, autoincrement=True),
    Column("role", String, nullable=False),
    Column("uses", Text, nullable=False),  # JSON list of choices
    Column("features", Text, nullable=False),  # JSON list of choices
    Column("feature_idea", Text),
    Column("price_band", String, nullable=False),
    Column("payment_methods", Text, nullable=False),  # JSON list of choices
    Column("email", String),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
)

_engine = None


def get_engine():
    """Lazily creates and caches a SQLAlchemy engine from DATABASE_URL, falling
    back to a local SQLite file when unset (matches .env.example's empty default)."""
    global _engine
    if _engine is None:
        database_url = os.getenv("DATABASE_URL") or _DEFAULT_SQLITE_URL
        # SQLite: the research app and the background refresher write the same file, so a
        # writer waits up to 30 seconds for the other instead of failing with "database is locked"
        connect_args = {"timeout": 30} if database_url.startswith("sqlite") else {}
        _engine = create_engine(database_url, connect_args=connect_args)
        # Create missing tables on first use, so the command line and the
        # dashboard both work on a fresh clone with no setup step.
        metadata.create_all(_engine)
    return _engine


def init_db():
    """Creates the payments and reports tables if they do not already exist."""
    metadata.create_all(get_engine())


def record_payment_attempt(
    request_id,
    token_symbol,
    payer_address,
    recipient_address,
    chain_id,
    asset_contract,
    asset_symbol,
    amount_atomic,
    amount_decimal,
    tx_hash,
    payer_email=None,
    verification_method=None,
):
    """Inserts a new payments row with status='pending'. Returns the new payment id.
    Raises sqlalchemy.exc.IntegrityError if tx_hash already exists - this is the
    replay guard; callers must catch it and treat the payment as already used."""
    with get_engine().begin() as conn:
        result = conn.execute(
            insert(payments).values(
                request_id=request_id,
                token_symbol=token_symbol,
                payer_address=payer_address,
                recipient_address=recipient_address,
                chain_id=chain_id,
                asset_contract=asset_contract,
                asset_symbol=asset_symbol,
                amount_atomic=amount_atomic,
                amount_decimal=amount_decimal,
                tx_hash=tx_hash,
                payer_email=payer_email,
                verification_method=verification_method,
            )
        )
        return result.inserted_primary_key[0]


def mark_payment_confirmed(payment_id, confirmations):
    """Sets status='confirmed', verified_at=now(), confirmations=N."""
    with get_engine().begin() as conn:
        conn.execute(
            update(payments)
            .where(payments.c.id == payment_id)
            .values(status="confirmed", confirmations=confirmations, verified_at=func.now())
        )


def mark_payment_failed(payment_id, reason):
    """Sets status='failed', failure_reason=reason."""
    with get_engine().begin() as conn:
        conn.execute(
            update(payments).where(payments.c.id == payment_id).values(status="failed", failure_reason=reason)
        )


def get_payment_by_tx_hash(tx_hash):
    """Looks up an existing payment row by tx_hash. Returns a dict or None."""
    with get_engine().connect() as conn:
        row = conn.execute(select(payments).where(payments.c.tx_hash == tx_hash)).mappings().first()
        return dict(row) if row else None


def save_report(token_symbol, payment_id, model, screenshot_path, markdown):
    """Inserts a row into reports. Returns the new report id."""
    with get_engine().begin() as conn:
        result = conn.execute(
            insert(reports).values(
                token_symbol=token_symbol,
                payment_id=payment_id,
                model=model,
                screenshot_path=screenshot_path,
                markdown=markdown,
            )
        )
        return result.inserted_primary_key[0]


def get_latest_report(token_symbol):
    """Returns the most recent reports row for a token, or None."""
    with get_engine().connect() as conn:
        row = (
            conn.execute(
                select(reports)
                .where(reports.c.token_symbol == token_symbol)
                .order_by(reports.c.created_at.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None


def get_payments_by_payer(payer_address, limit=20):
    """Returns confirmed payments made by a wallet address, newest first.
    Backs the wallet sign-in: your address is your purchase history."""
    with get_engine().connect() as conn:
        rows = (
            conn.execute(
                select(payments)
                .where(payments.c.payer_address == payer_address.lower())
                .where(payments.c.status == "confirmed")
                .order_by(payments.c.created_at.desc())
                .limit(limit)
            )
            .mappings()
            .all()
        )
        return [dict(r) for r in rows]


def list_recent_reports(limit=10):
    """Returns the N most recent reports across all tokens, newest first."""
    with get_engine().connect() as conn:
        rows = conn.execute(select(reports).order_by(reports.c.created_at.desc()).limit(limit)).mappings().all()
        return [dict(r) for r in rows]


def record_search(token_symbol, page, name=None):
    """Count one search for a coin. Stores the coin, its name and the time only."""
    with get_engine().begin() as conn:
        conn.execute(insert(searches).values(token_symbol=token_symbol.upper(), name=name, page=page))


def search_summary(days=30):
    """Coins researched in the last `days` days, most researched first:
    [{"token", "name", "searches", "last"}]."""
    import datetime

    since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    query = (
        select(searches.c.token_symbol.label("token"), func.max(searches.c.name).label("name"),
               func.count().label("searches"),
               func.max(searches.c.created_at).label("last"))
        .where(searches.c.created_at >= since)
        .group_by(searches.c.token_symbol)
        .order_by(func.count().desc(), searches.c.token_symbol)
    )
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(query).mappings().all()]


def count_ai_write_ups():
    """Every AI write-up saved on this platform, paid or not."""
    with get_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(reports).where(reports.c.model != "none")).scalar_one()


def report_exists_for_payment(payment_id):
    """True when a report has already been delivered for this payment. A paid
    write-up that failed can be retried with the same transaction until one is."""
    with get_engine().connect() as conn:
        row = conn.execute(select(reports.c.id).where(reports.c.payment_id == payment_id).limit(1)).first()
        return row is not None


def record_survey_response(role, uses, features, feature_idea, price_band, payment_methods, email=None):
    """Store one survey answer. Lists are stored as JSON; email only when consented
    (the page decides that, see dashboards/views/survey.py)."""
    import json

    with get_engine().begin() as conn:
        conn.execute(insert(survey_responses).values(
            role=role, uses=json.dumps(uses), features=json.dumps(features),
            feature_idea=feature_idea or None, price_band=price_band,
            payment_methods=json.dumps(payment_methods), email=email or None,
        ))


def survey_rows():
    """Every survey answer, oldest first, with the lists decoded."""
    import json

    with get_engine().connect() as conn:
        rows = conn.execute(select(survey_responses).order_by(survey_responses.c.id)).mappings().all()
    return [dict(r, uses=json.loads(r["uses"]), features=json.loads(r["features"]),
                 payment_methods=json.loads(r["payment_methods"])) for r in rows]
